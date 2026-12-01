#!/usr/bin/env python3
"""Reproduce Hex attempts on unchanged public CAD, retaining rejected inputs.

Use the common manifest produced by download_complex_mesh_inputs.py. Published
MSH connectivity is preserved in NPZ for complex_mesh_comparison.py rendering.
Every case runs in an isolated process; pure Hex, mixed Hex and explicit Tet
fallback are classified from the actual complete volume-cell inventory.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import hashlib
from functools import cached_property
import platform
from datetime import datetime, timezone
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import traceback

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
METHODS = (
    "prepared_hex",
    "revolved_hex",
    "hybrid_hex",
    "hybrid_assembly",
    "hybrid_hex_tet_fallback",
    "hybrid_assembly_tet_fallback",
)
METHOD_TITLES = {
    "prepared_hex": "준비된 CAD 블록 · 순수 Hex",
    "revolved_hex": "자동 회전 분할 · 순수 Hex",
    "hybrid_hex": "Hex-Core · 혼합 Hex/Pyramid/Tet",
    "hybrid_assembly": "조립체 Hex-Core · 혼합 Hex/Pyramid/Tet",
    "hybrid_hex_tet_fallback": "Hex-Core · Tet fallback 허용",
    "hybrid_assembly_tet_fallback": "조립체 Hex-Core · Tet fallback 허용",
}
FAMILIES = {
    2: ("triangles", 3),
    3: ("quads", 4),
    4: ("tetrahedra", 4),
    5: ("hexahedra", 8),
    6: ("wedges", 6),
    7: ("pyramids", 5),
}

# Query the selected worker interpreter, not the driver's Python environment.
# Imports and library fingerprints happen before timed meshing processes start.
RUNTIME_PROBE = r"""
import hashlib, importlib, json, os, platform, sys
from pathlib import Path
import gmsh, numpy
try:
    numpy_native = importlib.import_module('numpy._core._multiarray_umath')
except ImportError:
    numpy_native = importlib.import_module('numpy.core._multiarray_umath')
def identity(path):
    path = Path(path).resolve()
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return {'path': str(path), 'content': digest}
gmsh.initialize(readConfigFiles=False, interruptible=False)
try:
    engine = {key: gmsh.option.getString('General.' + key) for key in ('Version', 'BuildInfo')}
    names = [gmsh.option.getString('General.' + key) for key in ('OptionsFileName', 'SessionFileName')]
finally:
    gmsh.finalize()
directories = {Path.home(), Path.cwd()}
for key in ('GMSH_HOME', 'XDG_CONFIG_HOME', 'APPDATA', 'USERPROFILE'):
    if os.environ.get(key):
        root = Path(os.environ[key])
        directories.update((root, root / 'gmsh'))
configs = sorted({str((directory / name).resolve()) for directory in directories for name in names})
print(json.dumps({'python': identity(sys.executable), 'version': sys.version,
    'prefix': sys.prefix, 'platform': platform.platform(),
    'numpy_version': numpy.__version__, 'numpy_module': identity(numpy.__file__),
    'numpy_native': identity(numpy_native.__file__),
    'gmsh_wrapper': identity(gmsh.__file__), 'gmsh_library': identity(gmsh.libpath),
    'gmsh_engine': engine,
    'gmsh_configurations': {path: identity(path)['content'] if Path(path).is_file() else None for path in configs}}))
"""


def product_code_identity():
    """Conservative content stamp, including dirty/new product Python sources."""
    paths = list((REPO / "src" / "caelab_prep").rglob("*.py"))
    paths.extend(
        REPO / "scripts" / "reconstruction" / name
        for name in ("complex_mesh_geometry_metrics.py", "complex_mesh_comparison.py")
    )
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.relative_to(REPO).as_posix().encode() + b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def write_json(path, value):
    temporary = Path(str(path) + ".tmp")
    temporary.write_text(
        json.dumps(value, indent=2, allow_nan=False, default=str), encoding="utf8"
    )
    temporary.replace(path)


def source_path(model):
    for key in ("path", "local_path", "actual_source_path", "source_path"):
        if model.get(key):
            return str(Path(model[key]).resolve())
    raise ValueError("A model requires an existing original CAD path.")


class PublishedMeshArchive:
    """Read every supported physical cell and preserve its original owner IDs."""

    def __init__(self, raw, path):
        self.raw, self.path = raw, Path(path)

    def save(self):
        raw, path = self.raw, self.path
        import numpy as np
        from complex_mesh_geometry_metrics import hex_metrics

        nodes = raw["nodes"]
        ids = np.asarray(nodes["ids"], dtype=np.int64)
        points = np.asarray(nodes["coordinates"], dtype=np.float64).reshape(-1, 3)
        if len(ids) != len(points) or len(set(map(int, ids))) != len(ids):
            raise ValueError("Invalid published node identity inventory.")
        remap = {int(identifier): i for i, identifier in enumerate(ids)}
        groups = {name: [] for name, _ in FAMILIES.values()}
        element_ids = {name: [] for name in groups}
        entity_tags = {name: [] for name in groups}
        physical_tags = {name: [] for name in groups}
        volume_inventory = Counter()
        unsupported = Counter()
        for block in raw.get("blocks", raw.get("element_blocks", [])):
            dimension, typ = int(block["dimension"]), int(block["element_type"])
            rows = block["connectivity"]
            if not rows:
                continue
            if dimension == 3:
                volume_inventory[typ] += len(rows)
            if dimension < 2:
                continue
            if typ not in FAMILIES:
                unsupported[typ] += len(rows)
                continue
            name, width = FAMILIES[typ]
            if any(len(row) != width for row in rows):
                raise ValueError("Published connectivity has an unexpected node count.")
            groups[name].extend([[remap[int(node)] for node in row] for row in rows])
            element_ids[name].extend(block["ids"])
            entity_tags[name].extend([int(block["entity_tag"])] * len(rows))
            physical_tags[name].extend(
                [list(map(int, block.get("physical_tags", [])))] * len(rows)
            )
        arrays = {"points": points, "original_node_ids": ids}
        for name, width in FAMILIES.values():
            arrays[name] = np.asarray(groups[name], dtype=np.int64).reshape(-1, width)
            arrays[name + "_element_ids"] = np.asarray(
                element_ids[name], dtype=np.int64
            )
            arrays[name + "_entity_tags"] = np.asarray(
                entity_tags[name], dtype=np.int64
            )
            arrays[name + "_physical_tag_offsets"] = np.r_[
                0,
                np.cumsum([len(tags) for tags in physical_tags[name]], dtype=np.int64),
            ]
            arrays[name + "_physical_tags"] = np.asarray(
                [tag for tags in physical_tags[name] for tag in tags], dtype=np.int64
            )
        np.savez_compressed(path, **arrays)
        counts = {name: len(arrays[name]) for name, _ in FAMILIES.values()}
        volume_count = sum(volume_inventory.values())
        family_set = set(volume_inventory)
        actual = (
            "pure_hex"
            if family_set == {5}
            else (
                "tet_only"
                if family_set == {4}
                else (
                    "hybrid_hex"
                    if 5 in family_set
                    else "other_volume" if family_set else "no_volume"
                )
            )
        )
        used = set(
            int(i)
            for name in ("tetrahedra", "hexahedra", "wedges", "pyramids")
            for i in arrays[name].ravel()
        )
        expected_volumes = {
            int(entity["tag"])
            for entity in raw.get("entities", [])
            if int(entity["dimension"]) == 3
        }
        actual_volumes = {
            int(tag)
            for name in ("tetrahedra", "hexahedra", "wedges", "pyramids")
            for tag in arrays[name + "_entity_tags"]
        }
        metrics = {
            "nodes": len(points),
            "stored_points": len(points),
            "referenced_nodes": len(used),
            "active_volume_nodes": len(used),
            "elements": counts,
            **counts,
            "array_bytes": sum(array.nbytes for array in arrays.values()),
            "volume_elements": volume_count,
            "actual_family": actual,
            "gmsh_volume_type_counts": dict(volume_inventory),
            "unsupported_type_counts": dict(unsupported),
            "volume_entities_with_no_cells": sorted(expected_volumes - actual_volumes),
            "physical_groups": raw.get("physical_groups", []),
            "mesh_entities": raw.get("entities", []),
            "hex_element_fraction": (
                counts["hexahedra"] / volume_count if volume_count else 0.0
            ),
            "sampled_hex_geometry": hex_metrics(points, arrays["hexahedra"]),
        }
        return metrics


class HexComparisonWorker:
    """Own one product API request and its exact published-mesh diagnostics."""

    def __init__(self, request_path, directory):
        self.request_path, self.directory = Path(request_path), Path(directory)

    def execute(self):
        request_path, directory = self.request_path, self.directory
        sys.path.insert(0, str(REPO / "src"))
        # Preserve the native worker's Python stack if its CAD library crashes.
        os.environ["PYTHONFAULTHANDLER"] = "1"
        request = json.loads(Path(request_path).read_text())
        model, method = request["model"], request["method"]
        directory = Path(directory)
        path = source_path(model)
        size = float(
            request.get("size_mm", model.get("size_mm", model.get("mesh_size", 0)))
        )
        row = {
            "model": model["id"],
            "model_metadata": model,
            "model_id": model["id"],
            "method": method,
            "method_title": METHOD_TITLES.get(method, method),
            "actual_source_path": path,
            "status": "failed",
            "seconds": None,
            "attempted": True,
            "geometry_substitution": False,
            "source_geometry_modifications": [],
            "size_mm": size,
            "threads": 1,
            "metrics": {},
            "reason": None,
            "fallback_allowed": method.endswith("_tet_fallback"),
            "fallback_reasons": [],
            "engine": "Gmsh compiled engine with BeidPrep geometry preparation",
            "npz_path": None,
            "measurement_scope": "API generation and published-mesh extraction in isolated process",
        }
        started = time.monotonic()
        try:
            if method not in METHODS:
                raise ValueError("Unknown Hex experiment method: " + method)
            if not Path(path).is_file() or size <= 0:
                raise ValueError(
                    "Existing original CAD and positive explicit mesh size are required."
                )
            expected_identity = request.get("input_identity") or input_identity(path)
            if input_identity(path) != expected_identity:
                raise ValueError(
                    "The source CAD changed before the comparison worker started."
                )
            from caelab_prep.adapters.msh_worker import read_msh

            assets = directory / "assets"
            api_started = time.monotonic()
            timeout = float(request.get("api_timeout", 150))
            if method in ("prepared_hex", "revolved_hex"):
                from caelab_prep.adapters.gmsh_backend import GmshBackend

                raw = GmshBackend(timeout=timeout).generate(
                    path,
                    assets,
                    size,
                    dimension=3,
                    structured_blocks=True,
                    block_partition="revolved" if method == "revolved_hex" else None,
                    element_order=1,
                    quality_diagnostics=True,
                    expected_coordinate_length_unit=model.get(
                        "unit", model.get("brep_unit", "mm")
                    ),
                )
                row["api_seconds"] = time.monotonic() - api_started
                captured_source = Path(raw["source"]["captured_path"])
                published = Path(raw["assets"]["msh"])
                row["backend_quality"] = raw.get("quality", {})
                row["backend_recipe"] = raw.get("recipe", {})
                row["cad_volume"] = sum(
                    float(v["volume"]) for v in raw.get("volumes", [])
                )
                row["meshed_volume_entity_count"] = len(raw.get("volumes", []))
                row["volume_entities"] = raw.get("volumes", [])
                row["mesh_volume"] = sum(
                    float(v.get("measure", 0))
                    for key, v in row["backend_quality"].get("by_type", {}).items()
                    if key == "hex8"
                )
                row["topology_preparation"] = (
                    "Exact OCC meridional partition of original solid"
                    if method == "revolved_hex"
                    else "Existing CAD block topology; no external partition supplied"
                )
                row["interface_checks"] = raw.get("interface_checks", [])
            else:
                from caelab_prep.application.hybrid_hex_core import (
                    generate_hybrid_hex_core,
                )
                from caelab_prep.application.hybrid_assembly import (
                    generate_hybrid_assembly,
                )

                assembly = method.startswith("hybrid_assembly")
                generate = (
                    generate_hybrid_assembly if assembly else generate_hybrid_hex_core
                )
                candidate = generate(
                    path,
                    assets,
                    length_unit=model.get("unit", model.get("brep_unit", "mm")),
                    core_size=float(
                        request.get("core_size_mm", model.get("core_size_mm", size))
                    ),
                    boundary_size=float(
                        request.get(
                            "boundary_size_mm", model.get("boundary_size_mm", size)
                        )
                    ),
                    allow_tet_fallback=row["fallback_allowed"],
                    timeout=timeout,
                )
                row["api_seconds"] = time.monotonic() - api_started
                published = candidate.mesh_path
                report = json.loads(candidate.report_path.read_text())
                captured_source = (
                    candidate.report_path.parent / report["assets"]["source"]["name"]
                )
                row["backend_quality"] = report.get("quality", {})
                row["backend_report_path"] = str(candidate.report_path)
                row["cad_volume"] = report.get("cad_volume")
                row["mesh_volume"] = report.get("mesh_volume")
                row["face_audit"] = report.get("face_audit", {})
                row["core_audit"] = report.get("core_audit", {})
                row["topology_preparation"] = (
                    "Original CAD; conformal assembly fragmentation"
                    if assembly
                    else "Original CAD solid; internal Cartesian core with pyramid transition and tet boundary"
                )
                if assembly:
                    row["part_reports"] = report.get("parts", {})
                    row["backend_quality_by_part"] = {
                        key: part.get("quality", {})
                        for key, part in row["part_reports"].items()
                    }
                    row["cad_volume"] = sum(
                        float(part["cad_volume"])
                        for part in row["part_reports"].values()
                    )
                    row["mesh_volume"] = sum(
                        float(part["mesh_volume"])
                        for part in row["part_reports"].values()
                    )
                    row["meshed_volume_entity_count"] = len(row["part_reports"])
                    row["assembly_preparation"] = report.get("preparation", {})
                    row["fallback_reasons"] = [
                        part["fallback_reason"]
                        for part in report.get("parts", {}).values()
                        if part.get("fallback_reason")
                    ]
                elif report.get("fallback_reason"):
                    row["fallback_reasons"] = [report["fallback_reason"]]
            if input_identity(captured_source) != expected_identity:
                raise ValueError(
                    "The product CAD snapshot differs from the requested source."
                )
            row["source_snapshot_path"] = str(captured_source)
            row["published_mesh_path"] = str(published)
            row["metrics"] = PublishedMeshArchive(
                read_msh(published), directory / "mesh.npz"
            ).save()
            row["npz_path"] = str(directory / "mesh.npz")
            metrics = row["metrics"]
            if (
                metrics["unsupported_type_counts"]
                or not metrics["volume_elements"]
                or metrics["volume_entities_with_no_cells"]
            ):
                raise ValueError(
                    "Published mesh contains unsupported cells or no volume cells; not a complete Hex result."
                )
            if (
                method in ("prepared_hex", "revolved_hex")
                and metrics["actual_family"] != "pure_hex"
            ):
                raise ValueError(
                    "Requested pure Hex but the actual volume inventory is "
                    + metrics["actual_family"]
                )
            if (
                method.startswith("hybrid")
                and not row["fallback_allowed"]
                and not metrics["elements"]["hexahedra"]
            ):
                raise ValueError("Strict Hybrid Hex request returned no Hex cells.")
            if input_identity(path) != expected_identity:
                raise ValueError("The source CAD changed during this comparison.")
            row["status"] = "generated"
        except Exception as exc:
            if "api_started" in locals() and "api_seconds" not in row:
                row["api_seconds"] = time.monotonic() - api_started
            row["error_type"] = type(exc).__name__
            row["reason"] = str(exc)
            row["error_code"] = getattr(exc, "code", None)
            row["error_details"] = getattr(exc, "details", {})
            code = str(row["error_code"] or "").lower()
            message = str(exc).lower()
            if "timeout" in code or "timeout" in message or "time limit" in message:
                row["status"] = "timeout"
            elif any(
                word in message
                for word in (
                    "requires",
                    "require ",
                    "partition",
                    "unsupported",
                    "outside supported",
                    "core pitch",
                    "extent",
                    "too many",
                    "grid voxel",
                    "six-face",
                    "revolution axis",
                    "annular",
                    "meridian",
                    "unowned faces",
                    "no safe core",
                    "no core",
                    "no positive core",
                    "no connected hexahedral core",
                )
            ):
                row["status"] = (
                    "not_applicable"
                    if method in ("prepared_hex", "revolved_hex")
                    else "rejected"
                )
                row["backend_outcome"] = "rejected"
            else:
                row["status"] = "failed"
            traceback.print_exc()
        finally:
            row["seconds"] = time.monotonic() - started
            write_json(directory / "result.json", row)
        return 0


class IsolatedHexRunner:
    """Serial processes with process-group cleanup and sampled RSS limits."""

    def __init__(
        self,
        wall_timeout=180.0,
        rss_limit_gib=2.5,
        *,
        python_executable=None,
        worker_script=None,
    ):
        self.wall_timeout, self.rss_limit_gib = float(wall_timeout), float(
            rss_limit_gib
        )
        if not (
            0 < self.wall_timeout < float("inf")
            and 0 < self.rss_limit_gib < float("inf")
        ):
            raise ValueError("Time and memory limits must be finite positive numbers.")
        self.python_executable = os.fspath(
            python_executable
            or os.environ.get("CAELAB_COMPARISON_PYTHON")
            or sys.executable
        )
        self.worker_script = Path(worker_script or __file__).resolve()

    @staticmethod
    def worker_environment():
        env = os.environ.copy()
        env.update(
            {
                key: "1"
                for key in (
                    "OMP_NUM_THREADS",
                    "OPENBLAS_NUM_THREADS",
                    "MKL_NUM_THREADS",
                    "NUMEXPR_NUM_THREADS",
                )
            }
        )
        env["PYTHONPATH"] = os.pathsep.join(
            [str(REPO / "src"), env.get("PYTHONPATH", "")]
        )
        return env

    @cached_property
    def runtime_context(self):
        try:
            probe = subprocess.run(
                [self.python_executable, "-c", RUNTIME_PROBE],
                env=self.worker_environment(),
                capture_output=True,
                text=True,
                encoding="utf8",
                errors="replace",
                timeout=20,
                check=True,
            )
            return json.loads(probe.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            details = getattr(exc, "stderr", "") or str(exc)
            raise ValueError(
                "Input/settings changed or worker runtime unavailable; cannot inspect "
                f"selected Python {self.python_executable}: {details[-2000:]}"
            ) from exc

    @property
    def execution_settings(self):
        import psutil

        env = self.worker_environment()
        names = {
            "PATH",
            "PYTHONPATH",
            "PYTHONHOME",
            "PYTHONUSERBASE",
            "PYTHONNOUSERSITE",
            "VIRTUAL_ENV",
            "CONDA_PREFIX",
            "LD_LIBRARY_PATH",
            "LD_PRELOAD",
            "DYLD_LIBRARY_PATH",
            "DYLD_FALLBACK_LIBRARY_PATH",
            "DYLD_INSERT_LIBRARIES",
            "HOME",
            "USERPROFILE",
            "APPDATA",
            "XDG_CONFIG_HOME",
        }
        names.update(
            key
            for key in env
            if key.startswith(
                (
                    "GMSH_",
                    "OMP_",
                    "OPENBLAS_",
                    "MKL_",
                    "NUMEXPR_",
                    "VECLIB_",
                    "BLIS_",
                    "NPY_",
                )
            )
        )
        environment_identity = hashlib.sha256(
            json.dumps(
                {key: env.get(key) for key in sorted(names)}, sort_keys=True
            ).encode()
        ).hexdigest()
        return {
            "wall_timeout_seconds": self.wall_timeout,
            "rss_limit_gib": self.rss_limit_gib,
            "worker_python": self.python_executable,
            "worker_script_identity": input_identity(self.worker_script),
            "product_code_identity": product_code_identity(),
            "runtime_context": self.runtime_context,
            "environment_identity": environment_identity,
            "rss_monitor_version": psutil.__version__,
            "threads_per_case": 1,
            "rss_sample_interval_seconds": 0.1,
        }

    @staticmethod
    def stop_group(process):
        import psutil

        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                for child in psutil.Process(process.pid).children(recursive=True):
                    try:
                        child.kill()
                    except psutil.Error:
                        pass
                process.kill()
        except (ProcessLookupError, PermissionError, psutil.Error):
            pass

    def execute(self, request, directory):
        wall_timeout, rss_limit_gib = self.wall_timeout, self.rss_limit_gib
        import psutil

        request = dict(request)
        request.setdefault(
            "input_identity", input_identity(source_path(request["model"]))
        )
        request.setdefault("execution_settings", self.execution_settings)
        directory = Path(directory).resolve()
        directory.mkdir(parents=True, exist_ok=False)
        write_json(directory / "request.json", request)
        env = self.worker_environment()
        started = time.monotonic()
        peak_rss, timeout, resource_limit = 0, False, False
        with (directory / "worker.log").open("w", encoding="utf8") as log:
            group = None
            process = subprocess.Popen(
                [
                    self.python_executable,
                    str(self.worker_script),
                    "--worker",
                    str(directory / "request.json"),
                    "--out",
                    str(directory),
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
                env=env,
                start_new_session=os.name == "posix",
                creationflags=0x00000004 if os.name == "nt" else 0,
            )
            try:
                if os.name == "nt":
                    from caelab_prep.reconstruction.runner._windows import (
                        _WindowsRunGroup,
                        _resume_owned_windows_process,
                    )

                    group = _WindowsRunGroup(process)
                    _resume_owned_windows_process(process)
                tracked = psutil.Process(process.pid)
                while process.poll() is None:
                    try:
                        family = [tracked, *tracked.children(recursive=True)]
                        total = 0
                        for child in family:
                            try:
                                total += child.memory_info().rss
                            except psutil.Error:
                                pass
                        peak_rss = max(peak_rss, total)
                        if total > rss_limit_gib * 1024**3:
                            resource_limit = True
                            self.stop_group(process)
                            break
                    except psutil.Error:
                        pass
                    if time.monotonic() - started > wall_timeout:
                        timeout = True
                        self.stop_group(process)
                        break
                    time.sleep(0.1)
            finally:
                from caelab_prep.reconstruction.meshing_process import (
                    OwnedMeshingProcess,
                )

                # The owned group can still contain children after the parent
                # exited; cleanup must not depend on process.poll().
                OwnedMeshingProcess._reap(process, group)
        result_path = directory / "result.json"
        if result_path.is_file():
            row = json.loads(result_path.read_text())
        else:
            row = {
                "model": request["model"]["id"],
                "model_metadata": request["model"],
                "model_id": request["model"]["id"],
                "method": request["method"],
                "method_title": METHOD_TITLES.get(request["method"], request["method"]),
                "actual_source_path": source_path(request["model"]),
                "metrics": {},
                "npz_path": None,
                "status": "timeout" if timeout else "failed",
                "reason": (
                    "Isolated process exceeded hard wall timeout."
                    if timeout
                    else "Isolated process exited without a result."
                ),
            }
        wall_seconds = time.monotonic() - started
        row.update(
            seconds=wall_seconds,
            wall_seconds=wall_seconds,
            returncode=process.returncode,
            wall_timeout_seconds=wall_timeout,
            sampled_process_tree_rss_bytes=peak_rss,
            peak_tree_rss_bytes=peak_rss,
            memory_measurement="Maximum sum of process-tree RSS sampled at 100 ms; shared pages can be counted twice.",
            timing_definition="api_seconds: complete product API call; wall_seconds/seconds: isolated process including imports, extraction, diagnostics and NPZ compression.",
            log_path=str(directory / "worker.log"),
            result_path=str(result_path),
        )
        if process.returncode != 0:
            row["worker_result_status"] = row["status"]
            if row["status"] == "generated":
                row.update(
                    status="failed",
                    reason=f"Worker exited abnormally after writing its result (exit {process.returncode}).",
                )
        if timeout:
            row.update(
                status="timeout", reason="Isolated process exceeded hard wall timeout."
            )
        if resource_limit:
            row.update(
                status="resource_limit",
                reason=f"Isolated process-tree RSS exceeded {rss_limit_gib:g} GiB.",
            )
        row["rss_limit_gib"] = rss_limit_gib
        write_json(result_path, row)
        return row


def read_models(paths):
    """Use the same manifest normalization as the surface/Tet comparison."""
    from complex_mesh_comparison import Model

    return [model.data for model in Model.read(paths)]


def input_identity(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", action="append", type=Path, default=[])
    parser.add_argument("--one-request", type=Path)
    parser.add_argument("--worker", type=Path)
    parser.add_argument(
        "--work-directory", "--out", dest="directory", type=Path, required=True
    )
    parser.add_argument(
        "--methods", nargs="+", default=["prepared_hex", "revolved_hex", "hybrid_hex"]
    )
    parser.add_argument("--models", help="Comma-separated model IDs")
    parser.add_argument(
        "--timeout", "--wall-timeout", dest="timeout", type=float, default=180.0
    )
    parser.add_argument("--api-timeout", type=float, default=165.0)
    parser.add_argument(
        "--memory-gib", "--rss-limit-gib", dest="memory_gib", type=float, default=2.5
    )
    parser.add_argument(
        "--python",
        dest="python_executable",
        help="Worker interpreter; defaults to CAELAB_COMPARISON_PYTHON or this interpreter",
    )
    args = parser.parse_args()
    if args.worker:
        return HexComparisonWorker(args.worker, args.directory).execute()
    runner = IsolatedHexRunner(
        args.timeout, args.memory_gib, python_executable=args.python_executable
    )
    if args.one_request:
        row = runner.execute(json.loads(args.one_request.read_text()), args.directory)
        print(
            json.dumps(
                {
                    key: row.get(key)
                    for key in (
                        "model",
                        "method",
                        "status",
                        "api_seconds",
                        "wall_seconds",
                        "reason",
                        "result_path",
                    )
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        return 0
    if not args.manifest:
        parser.error("--manifest or --one-request is required")
    if not 0 < args.api_timeout < args.timeout:
        parser.error("--api-timeout must be positive and shorter than --timeout")
    methods = [method for item in args.methods for method in item.split(",")]
    if not methods or any(method not in METHODS for method in methods):
        parser.error("Methods must be chosen from: " + ", ".join(METHODS))
    selected = set(args.models.split(",")) if args.models else None
    models = [
        model
        for model in read_models(args.manifest)
        if selected is None or model["id"] in selected
    ]
    if not models:
        parser.error("No manifest models selected")
    root = args.directory.resolve()
    root.mkdir(parents=True, exist_ok=True)
    metadata_path = root / "run-metadata.json"
    run_policy = {
        "api_timeout_seconds": args.api_timeout,
        "execution_settings": runner.execution_settings,
    }
    if metadata_path.exists():
        metadata = json.loads(metadata_path.read_text())
        if any(metadata.get(key) != value for key, value in run_policy.items()):
            raise ValueError(
                "Input/settings changed; use a new work directory: " + str(root)
            )
    if not metadata_path.exists():
        write_json(
            metadata_path,
            {
                "started_utc": datetime.now(timezone.utc).isoformat(),
                "python": platform.python_version(),
                "worker_python": runner.python_executable,
                "platform": platform.platform(),
                "threads_per_case": 1,
                "repetitions": 1,
                "api_timeout_seconds": args.api_timeout,
                "wall_timeout_seconds": args.timeout,
                "rss_limit_gib": args.memory_gib,
                "rss_sample_interval_seconds": 0.1,
                **run_policy,
                "timing": "Product API time and complete worker wall time are recorded separately.",
                "geometry": "Original source or explicitly named component; no shape substitution or automatic Tet fallback.",
            },
        )
    results = []
    for model in models:
        identity = input_identity(source_path(model))
        for method in methods:
            settings = runner.execution_settings
            if settings != run_policy["execution_settings"]:
                raise ValueError(
                    "Input/settings changed during the run; use a new work directory."
                )
            request = {
                "model": model,
                "method": method,
                "api_timeout": args.api_timeout,
                "input_identity": identity,
                "execution_settings": settings,
            }
            directory = root / model["id"] / method
            if (directory / "result.json").is_file():
                if json.loads((directory / "request.json").read_text()) != request:
                    raise ValueError(
                        "Input/settings changed; use a new work directory: "
                        + str(directory)
                    )
                row = json.loads((directory / "result.json").read_text())
            else:
                row = runner.execute(request, directory)
            results.append(row)
            write_json(root / "results.json", results)
            print(
                json.dumps(
                    {
                        key: row.get(key)
                        for key in (
                            "model",
                            "method",
                            "status",
                            "api_seconds",
                            "wall_seconds",
                            "reason",
                        )
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
