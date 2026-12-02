"""Build a hybrid assembly from a saved, complete Netgen CAD boundary.

CAD ownership and core clearance run in the original Netgen OCC runtime. A
separate Gmsh process fills the fixed PLC; it never imports or renumbers CAD.
"""
import hashlib
from dataclasses import replace
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from uuid import uuid4

from ..adapters.gmsh_backend import cad_coordinate_length_unit
from ..adapters.netgen_hybrid_worker import digest, write_json
from ..cae_core.errors import PrepError
from ..reconstruction.cad_mesh_archive import ARRAYS, CadMeshArchive
from ..reconstruction.geometry_runtime import netgen_runtime
from ..reconstruction.meshing_process import OwnedMeshingProcess, check_cancelled
from .hybrid_assembly import HybridAssemblyCandidate
from .hybrid_hex_core import _check_export, _native_mesh
from .mesh_candidates import AssetDigest


def _input_metadata(archive, package_folder):
    source = Path(archive.mesh.report["source_path"]).resolve()
    original = archive.mesh.report.get("source_original_path") or str(source)
    files = [("cad", source), ("report", package_folder / "report.json"), ("mesh", package_folder / "mesh.npz")]
    if (package_folder / "archive.json").is_file():
        files.append(("manifest", package_folder / "archive.json"))
    entries = [{"role": role, "path": str(path.resolve()), "sha256": digest(path)} for role, path in files]
    paths = list(dict.fromkeys([str(Path(original).expanduser().resolve()), *(row["path"] for row in entries)]))
    return {"original_input_paths": paths, "boundary_input_files": entries,
            "boundary_input_sha256": {Path(row["path"]).name: row["sha256"] for row in entries}}


def _preparation_signature(request, code_hashes):
    # Location is provenance for source protection, not a geometric input. A
    # byte-identical package and completed cache can move to a new workspace.
    settings = {key: value for key, value in request.items()
                if key not in {"timeout", "original_input_paths", "boundary_input_files"}}
    settings["boundary_input_files"] = [{"role": row["role"], "sha256": row["sha256"]}
                                         for row in request["boundary_input_files"]]
    return hashlib.sha256(json.dumps({"request": settings, "code": code_hashes}, sort_keys=True).encode()).hexdigest()


def _snapshot_hashes(folder):
    names = ["report.json", "mesh.npz"]
    if (folder / "archive.json").is_file():
        names.append("archive.json")
    sources = [p.name for p in folder.glob("source.*") if p.is_file()]
    if len(sources) != 1:
        raise PrepError("candidate_changed", "The boundary snapshot needs exactly one captured CAD file.")
    return {name: digest(folder / name) for name in (*names, *sources)}


def _check_snapshot(folder, request, report):
    expected = request.get("boundary_snapshot_sha256")
    if not expected or expected != report.get("boundary_snapshot_sha256") or _snapshot_hashes(folder) != expected:
        raise PrepError("candidate_changed", "The captured boundary package differs from the saved result.")


def read_saved_netgen_hybrid_candidate(report_path, output_dir, *, boundary_package=None, cancel_event=None):
    """Recover a completed candidate without meshing, including legacy inputs.

    Older saved-boundary results need their original boundary package selected
    once. Its recorded CAD/report/array hashes must match. Protection metadata
    is published in a new complete copy; the original result is never edited.
    """
    from .generated_mesh_adoption import read_generated_solid_candidate
    check_cancelled(cancel_event)
    path = Path(report_path).expanduser().resolve()
    report = json.loads(path.read_text(encoding="utf8"))
    assets = report.get("assets", {})
    for role in ("source", "request", "msh"):
        entry = assets.get(role, {})
        name = entry.get("name")
        if not isinstance(name, str) or Path(name).name != name or digest(path.parent / name) != entry.get("sha256"):
            raise PrepError("candidate_changed", f"Saved hybrid {role} asset does not match its report.")
    request = json.loads((path.parent / assets["request"]["name"]).read_text())
    if request.get("boundary_backend") != "saved_netgen_cad_boundary":
        raise PrepError("invalid_candidate", "Choose a hybrid result generated from a saved Netgen CAD boundary.")
    if boundary_package is None:
        if not request.get("original_input_paths") or not request.get("boundary_snapshot_sha256"):
            raise PrepError("boundary_source_required", "Choose the saved boundary package before reopening this older result.")
        _check_snapshot(path.parent / "boundary-input", request, report)
        candidate = read_generated_solid_candidate(path)
        check_cancelled(cancel_event)
        return candidate
    selected = Path(boundary_package).expanduser().resolve()
    folder = selected if selected.is_dir() else selected.parent
    archive = CadMeshArchive.load(selected, cancel_event)
    metadata = _input_metadata(archive, folder)
    before = request.get("boundary_input_sha256", {})
    for row in metadata["boundary_input_files"]:
        name = Path(row["path"]).name
        if (row["role"] != "manifest" or name in before) and before.get(name) != row["sha256"]:
            raise PrepError("candidate_changed", "The selected boundary package is not the one used by this saved hybrid result.")
    if archive.mesh.report["source_sha256"] != assets["source"]["sha256"]:
        raise PrepError("candidate_changed", "The selected boundary CAD differs from the generated source snapshot.")
    metadata["original_input_paths"] = list(dict.fromkeys([
        *request.get("original_input_paths", []), *metadata["original_input_paths"], report["source_original_path"]]))
    if (request.get("boundary_snapshot_sha256") and
            all(request.get(key) == value and report.get(key) == value for key, value in metadata.items())):
        _check_snapshot(path.parent / "boundary-input", request, report)
        candidate = read_generated_solid_candidate(path)
        check_cancelled(cancel_event)
        return candidate
    output = Path(output_dir).expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    destination = output / f"hybrid-recovered-{uuid4()}"
    with TemporaryDirectory(prefix=".hybrid-recovery-", dir=output) as temporary:
        staged = Path(temporary)
        for role in ("source", "request", "msh"):
            name = assets[role]["name"]
            shutil.copyfile(path.parent / name, staged / name)
        snapshot = path.parent / "boundary-input"
        if snapshot.is_dir():
            import numpy as np
            saved = CadMeshArchive.load(snapshot, cancel_event)
            # A historical captured report has different paths but must retain
            # every original array, ownership field and generation setting.
            original_report = dict(archive.mesh.report)
            saved_report = dict(saved.mesh.report)
            for record in (original_report, saved_report):
                record.pop("source_path", None)
                record.pop("source_original_path", None)
            if (saved.options != archive.options or original_report != saved_report or
                    any(not np.array_equal(getattr(saved.mesh, name), getattr(archive.mesh, name)) for name in ARRAYS)):
                raise PrepError("candidate_changed", "The captured boundary does not match the selected original package.")
        else:
            snapshot = folder
        snapshot_hashes = _snapshot_hashes(snapshot)
        (staged / "boundary-input").mkdir()
        for name, expected in snapshot_hashes.items():
            shutil.copyfile(snapshot / name, staged / "boundary-input" / name)
            if digest(staged / "boundary-input" / name) != expected:
                raise PrepError("candidate_changed", "The boundary snapshot changed while it was copied.")
            check_cancelled(cancel_event)
        metadata["boundary_snapshot_sha256"] = snapshot_hashes
        request.update(metadata)
        report.update(metadata)
        report["boundary_reuse"].update(boundary_input_sha256=metadata["boundary_input_sha256"],
            protected_sources_recovered=True)
        write_json(staged / assets["request"]["name"], request)
        report["assets"]["request"]["sha256"] = digest(staged / assets["request"]["name"])
        write_json(staged / "report.json", report)
        check_cancelled(cancel_event)
        # Validate neutral cells, ownership, source hashes and SDK quality before
        # exposing a copy as a recoverable candidate.
        checked = read_generated_solid_candidate(staged / "report.json")
        check_cancelled(cancel_event)
        native = replace(checked.native, assets=tuple(AssetDigest(asset.kind,
            str(destination / Path(asset.path).name), asset.sha256) for asset in checked.native.assets))
        staged.rename(destination)
    return HybridAssemblyCandidate(native, checked.report, destination / assets["msh"]["name"], destination / "report.json")


def _phase(phase, source, run, request_file, interpreter, environment, deadline, cancel):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise PrepError("mesh_timeout", "Saved-boundary hybrid exceeded its worker time limit.")
    command = [interpreter, "-B", "-m", "caelab_prep.adapters.netgen_hybrid_worker",
               phase, str(source), str(run), str(request_file)]
    try:
        process = OwnedMeshingProcess(command, env=environment, cancel=cancel, timeout=remaining).run(
            log_path=run / f"{phase}.log")
    except subprocess.TimeoutExpired as error:
        raise PrepError("mesh_timeout", f"Saved-boundary hybrid {phase} exceeded its worker time limit.") from error
    try:
        result = json.loads((run / f"{phase}-report.json").read_text())
    except (OSError, ValueError) as error:
        raise PrepError("hybrid_worker", f"Saved-boundary hybrid {phase} produced no readable report.",
                        {"exit_code": process.returncode, "log_tail": process.stdout[-2000:]}) from error
    if process.returncode or not result.get("ok"):
        raise PrepError("hybrid_hex_core", result.get("error", "Saved-boundary hybrid worker failed."))
    return result


def generate_hybrid_from_netgen_boundary(package, output_dir, *, core_size, length_unit=None,
        tet_size=None, safety_margin=0., min_scaled_jacobian=.025, min_tet_sicn=.08,
        relative_volume_tolerance=.03, allow_tet_fallback=False, adaptive_core=False,
        interface_policy="conformal", cancel_event=None, timeout=180.):
    """Reuse all triangular CAD faces from a portable ``CadMeshArchive``.

    Both surface and Tet archives are accepted, but stored Tet cells are never
    reused as a purported hybrid result. Generation settings of the old surface
    remain independent of these core/fill settings. Independent policy retains
    separate body nodes and unresolved contacts/overlap; conformal policy needs
    already shared original CAD interfaces and refuses geometric overlap.
    Completed boundary/core certification remains resumable after fill failure.
    ``tet_size`` caps the new volume fill and defaults to ``core_size``; it does
    not change or claim the original generation size of the saved surface.
    """
    check_cancelled(cancel_event)
    archive = CadMeshArchive.load(package, cancel_event)
    source = Path(archive.mesh.report["source_path"])
    unit = cad_coordinate_length_unit(source, length_unit or archive.mesh.report["coordinate_unit"])
    if unit != archive.mesh.report["coordinate_unit"]:
        raise PrepError("unit_mismatch", "Saved boundary coordinates cannot be relabeled.")
    tet_size = core_size if tet_size is None else tet_size
    numbers = {"core_size": core_size, "tet_size": tet_size, "safety_margin": safety_margin,
               "min_scaled_jacobian": min_scaled_jacobian, "min_tet_sicn": min_tet_sicn,
               "relative_volume_tolerance": relative_volume_tolerance, "timeout": timeout}
    if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in numbers.values()):
        raise PrepError("invalid_hybrid_request", "Core size, tolerances and timeout must be finite nonnegative numbers.")
    if min(core_size, tet_size, timeout) <= 0 or max(min_scaled_jacobian, min_tet_sicn, relative_volume_tolerance) > 1:
        raise PrepError("invalid_hybrid_request", "Positive core size/timeout and quality/tolerance values at most one are required.")
    if type(adaptive_core) is not bool:
        raise PrepError("invalid_hybrid_request", "Adaptive core requires a boolean setting.")
    if type(allow_tet_fallback) is not bool or interface_policy not in {"conformal", "independent"}:
        raise PrepError("invalid_hybrid_request", "Tet fallback must be explicit; choose conformal or independent interfaces.")
    from .fixed_boundary_quality import require_fixed_boundary_quality
    boundary_quality = require_fixed_boundary_quality(archive.mesh,
        minimum_scaled_jacobian=min_scaled_jacobian, minimum_tet_sicn=min_tet_sicn, cancel=cancel_event)
    selected = Path(package).expanduser().resolve()
    package_folder = selected if selected.is_dir() else selected.parent
    input_metadata = _input_metadata(archive, package_folder)
    input_hashes = input_metadata["boundary_input_sha256"]
    code_root = Path(__file__).resolve().parents[1]
    code_hashes = {name: digest(code_root / name) for name in (
        "adapters/netgen_hybrid_geometry.py", "adapters/netgen_hybrid_worker.py", "adapters/netgen_hybrid_checkpoint.py",
        "adapters/hybrid_hex_core_geometry.py", "adapters/hybrid_core_frames.py", "adapters/hybrid_hex_core_worker.py",
        "reconstruction/cad_mesh_pipeline.py", "reconstruction/cad_meshing.py", "reconstruction/cad_mesh_archive.py")}
    request = {**numbers, "length_unit": unit, "assembly": True, "allow_tet_fallback": allow_tet_fallback, "adaptive_core": adaptive_core,
               "interface_policy": interface_policy, "boundary_backend": "saved_netgen_cad_boundary",
               **input_metadata, "boundary_generation_options": archive.options}
    signature = _preparation_signature(request, code_hashes)
    output = Path(output_dir).expanduser().resolve()
    recovery = output / ".netgen-hybrid-recovery"
    identifier = uuid4()
    run = recovery / "runs" / str(identifier)
    run.mkdir(parents=True)
    request.update(preparation_signature=signature, prepared_cache=str(recovery / "prepared" / signature))
    write_json(run / "request.json", request)
    write_json(run / "progress.json", {"state": "capturing_saved_boundary"})
    deadline = time.monotonic() + timeout
    try:
        captured = archive.save(run, cancel_event)
        python, netgen_env, prefix = netgen_runtime()
        src = str(code_root.parent)
        netgen_env["PYTHONPATH"] = os.pathsep.join(filter(None, (src, netgen_env.get("PYTHONPATH"))))
        netgen_env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        prepared = _phase("prepare", captured, run, run / "request.json", python, netgen_env, deadline, cancel_event)
        gmsh_env = os.environ.copy()
        gmsh_env["PYTHONPATH"] = os.pathsep.join(filter(None, (src, gmsh_env.get("PYTHONPATH"))))
        gmsh_env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        report = _phase("fill", Path(prepared["prepared"]), run, run / "request.json",
                        sys.executable, gmsh_env, deadline, cancel_event)
        raw = _check_export(run / "mesh.msh", report, assembly=True, interface_policy=interface_policy)
        for name, value in input_hashes.items():
            if digest(package_folder / name) != value:
                raise PrepError("candidate_changed", "The saved boundary package changed during hybrid meshing.")
        check_cancelled(cancel_event)
        folder = output / f"hybrid-{identifier}"
        stage = run / "candidate"
        stage.mkdir()
        source_name = f"source{source.suffix.lower()}"
        shutil.copyfile(captured / source_name, stage / source_name)
        shutil.copyfile(run / "mesh.msh", stage / "mesh.msh")
        shutil.copyfile(run / "request.json", stage / "request.json")
        # The original complete archive remains available for another boundary
        # reuse; it is not a replacement for the newly computed volume result.
        shutil.copytree(captured, stage / "boundary-input")
        request["boundary_snapshot_sha256"] = _snapshot_hashes(stage / "boundary-input")
        write_json(stage / "request.json", request)
        report.update(mesh_uuid=str(identifier),
            source_original_path=archive.mesh.report.get("source_original_path", str(source)),
            boundary_snapshot_sha256=request["boundary_snapshot_sha256"],
            boundary_quality_necessary_conditions=boundary_quality,
            **input_metadata)
        report["boundary_reuse"].update(prepared_checkpoint_reused=prepared["reused"],
            boundary_checkpoint_reused=prepared.get("boundary_reused", prepared["reused"]),
            reused_core_solids=prepared.get("reused_core_solids", []),
            boundary_input_sha256=input_hashes, native_runtime={"python": python, "prefix": prefix})
        names = {"source": source_name, "request": "request.json", "msh": "mesh.msh", "report": "report.json"}
        report["assets"] = {kind: {"name": name, "sha256": digest(stage / name)}
                            for kind, name in names.items() if kind != "report"}
        write_json(stage / "report.json", report)
        assets = tuple(AssetDigest(kind, str(folder / name), digest(stage / name)) for kind, name in names.items())
        native = _native_mesh(raw, identifier, unit, assets, assembly=True)
        stage.rename(folder)
        write_json(run / "progress.json", {"state": "candidate_verified", "candidate": str(folder)})
        return HybridAssemblyCandidate(native, report, folder / "mesh.msh", folder / "report.json")
    except Exception as error:
        write_json(run / "failure.json", {"state": "failed", "error": str(error),
                                         "completed_candidate": False})
        raise
