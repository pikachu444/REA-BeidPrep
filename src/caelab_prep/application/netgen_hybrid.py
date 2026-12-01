"""Build a hybrid assembly from a saved, complete Netgen CAD boundary.

CAD ownership and core clearance run in the original Netgen OCC runtime. A
separate Gmsh process fills the fixed PLC; it never imports or renumbers CAD.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from uuid import uuid4

from ..adapters.gmsh_backend import cad_coordinate_length_unit
from ..adapters.netgen_hybrid_worker import digest, write_json
from ..cae_core.errors import PrepError
from ..reconstruction.cad_mesh_archive import CadMeshArchive
from ..reconstruction.geometry_runtime import netgen_runtime
from ..reconstruction.meshing_process import OwnedMeshingProcess, check_cancelled
from .hybrid_assembly import HybridAssemblyCandidate
from .hybrid_hex_core import _check_export, _native_mesh
from .mesh_candidates import AssetDigest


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
        relative_volume_tolerance=.03, allow_tet_fallback=False,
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
    if type(allow_tet_fallback) is not bool or interface_policy not in {"conformal", "independent"}:
        raise PrepError("invalid_hybrid_request", "Tet fallback must be explicit; choose conformal or independent interfaces.")
    selected = Path(package).expanduser().resolve()
    package_folder = selected if selected.is_dir() else selected.parent
    input_hashes = {p.name: digest(p) for p in (source, package_folder / "report.json", package_folder / "mesh.npz")}
    code_root = Path(__file__).resolve().parents[1]
    code_hashes = {name: digest(code_root / name) for name in (
        "adapters/netgen_hybrid_geometry.py", "adapters/netgen_hybrid_worker.py", "adapters/netgen_hybrid_checkpoint.py",
        "adapters/hybrid_hex_core_geometry.py", "adapters/hybrid_hex_core_worker.py",
        "reconstruction/cad_mesh_pipeline.py", "reconstruction/cad_meshing.py", "reconstruction/cad_mesh_archive.py")}
    request = {**numbers, "length_unit": unit, "assembly": True, "allow_tet_fallback": allow_tet_fallback,
               "interface_policy": interface_policy, "boundary_backend": "saved_netgen_cad_boundary",
               "boundary_input_sha256": input_hashes, "boundary_generation_options": archive.options}
    signature_data = {"request": {k: v for k, v in request.items() if k != "timeout"}, "code": code_hashes}
    signature = hashlib.sha256(json.dumps(signature_data, sort_keys=True).encode()).hexdigest()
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
        report.update(mesh_uuid=str(identifier),
            source_original_path=archive.mesh.report.get("source_original_path", str(source)))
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
