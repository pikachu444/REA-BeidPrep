"""Build and reopen a pyramid-free MSH from a single STEP/BREP or REA Tet4 checkpoint.

Run with PYTHONPATH=src and the project's [cad] dependencies. The output directory
must be new. It contains report.json and, on acceptance, mesh.msh (MSH 4.1).
"""

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import gmsh
import numpy as np

from caelab_prep.adapters.pyramid_free_mesh import (
    MIN_TET_SICN, audit_reopened_model, inherited_tet_quality, refine_tetrahedral_model,
)
from caelab_prep.adapters.pyramid_free_netgen import summarize_netgen_log
from caelab_prep.adapters.pyramid_free_provenance import (
    bind_gmsh_seed, generation_record, validate_seed_source,
)
from caelab_prep.reconstruction.tet_seed_repair import fixed_facet_sicn_bounds


def save_report(output, report):
    """Keep the last completed stage readable if meshing or the host stops."""
    pending = output / "report.json.pending"
    with pending.open("w", encoding="utf8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    pending.replace(output / "report.json")


def cad_seed(source):
    model = gmsh.model
    gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
    model.occ.importShapes(str(source))
    model.occ.synchronize()
    solids = model.getEntities(3)
    if len(solids) != 1:
        raise ValueError("Select one closed CAD solid")
    box = model.getBoundingBox(-1, -1)
    diagonal = math.dist(box[:3], box[3:])
    for name, value in {
        "Mesh.MeshSizeMax": diagonal / 20,
        "Mesh.MeshSizeMin": diagonal / 200,
        "Mesh.MeshSizeFromCurvature": 12,
        "Mesh.Algorithm3D": 1,
        "Mesh.Optimize": 1,
        "Mesh.OptimizeNetgen": 1,
    }.items():
        gmsh.option.setNumber(name, value)
    model.mesh.generate(3)
    return model.occ.getMass(*solids[0])


def checkpoint_seed(source):
    """Restore the archived Netgen Tet4 domain and every zero-based CAD face ID."""
    model = gmsh.model
    with np.load(source, allow_pickle=False) as data:
        if any(len(data[key]) for key in ("hexahedra", "wedges", "pyramids", "quads")):
            raise ValueError("Checkpoint must contain only Tet4 cells and a Tri3 skin")
        exact, body_ids = data["cad_body_volumes"], data["body_ids"]
        tets, faces, ids, points = (data[k] for k in ("tetrahedra", "triangles", "face_ids", "points"))
        if exact.shape != (1,) or body_ids.shape != (len(tets),) or np.any(body_ids != 0):
            raise ValueError("Expected one complete checkpoint body")
        if not np.isfinite(exact[0]) or exact[0] <= 0:
            raise ValueError("Expected positive finite checkpoint CAD volume")
        if not np.isfinite(points).all() or points.ndim != 2 or points.shape[1] != 3:
            raise ValueError("Invalid checkpoint coordinates")
        if tets.ndim != 2 or tets.shape[1] != 4 or faces.ndim != 2 or faces.shape[1] != 3:
            raise ValueError("Invalid checkpoint connectivity")
        if ids.shape != (len(faces),) or ids.dtype.kind not in "iu":
            raise ValueError("Invalid checkpoint CAD face labels")
        tags = np.unique(ids)
        if not np.array_equal(tags, np.arange(len(data["cad_face_areas"]))):
            raise ValueError("Incomplete CAD face groups in checkpoint")
        if any(
            block.dtype.kind not in "iu"
            or not len(block)
            or block.min() < 0
            or block.max() >= len(points)
            for block in (tets, faces)
        ):
            raise ValueError("Invalid checkpoint node index")
        edges, edge_ids = None, None
        if "boundary_edge_ids" in data:
            edge_ids, edges = data["boundary_edge_ids"], data["boundary_edges"]
            if (
                edges.ndim != 2
                or edges.shape[1] != 2
                or edges.dtype.kind not in "iu"
                or edge_ids.shape != (len(edges),)
                or edge_ids.dtype.kind not in "iu"
                or (len(edges) and (edges.min() < 0 or edges.max() >= len(points) or edge_ids.min() < 0))
            ):
                raise ValueError("Invalid checkpoint CAD curve connectivity")
            for tag in np.unique(edge_ids):
                model.addDiscreteEntity(1, int(tag) + 1)
        for tag in tags:
            model.addDiscreteEntity(2, int(tag) + 1)
        model.addDiscreteEntity(3, 1, (tags + 1).tolist())
        model.mesh.addNodes(3, 1, np.arange(1, len(points) + 1), points.ravel())
        if edges is not None:
            for tag in np.unique(edge_ids):
                model.mesh.addElementsByType(int(tag) + 1, 1, [], (edges[edge_ids == tag] + 1).ravel())
        for tag in tags:
            model.mesh.addElementsByType(int(tag) + 1, 2, [], (faces[ids == tag] + 1).ravel())
        model.mesh.addElementsByType(1, 4, [], (tets + 1).ravel())
        model.mesh.reclassifyNodes()
        return float(exact[0])


def original_cad_reference(path):
    if path.suffix.lower() not in {".step", ".stp", ".brep"} or not path.is_file():
        raise ValueError("Expected the original STEP or BREP reference")
    gmsh.model.add("reference-cad")
    try:
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        gmsh.model.occ.importShapes(str(path))
        gmsh.model.occ.synchronize()
        solids = gmsh.model.getEntities(3)
        if len(solids) != 1:
            raise ValueError("Expected one solid in original CAD reference")
        return {
            "input": path.name,
            "sha256": sha256(path.read_bytes()).hexdigest(),
            "volume": gmsh.model.occ.getMass(*solids[0]),
            "faces": len(gmsh.model.getEntities(2)),
        }
    finally:
        gmsh.model.remove()


def fresh_netgen_seed(source, output, size, python, timeout, report, sizing="auto"):
    from caelab_prep.reconstruction.geometry_runtime import netgen_runtime
    python, env, _ = netgen_runtime(python=python)
    src = str(Path(__file__).resolve().parents[2])
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (src, env.get("PYTHONPATH"))))
    # Keep completed seed archives outside the temporary mixed-mesh staging
    # area. They can be resumed through the existing NPZ input path.
    policies = ("stock", "trim") if sizing == "auto" else (sizing,)
    attempts = report["seed_attempts"] = []
    start = monotonic()

    def generate(policy, *, feature_sizing=False, repair_seed=None):
        seed = output / f"seed-{policy}.npz"
        log = output / f"netgen-{policy}.log"
        command = [str(python), "-u", "-X", "faulthandler", "-m",
                   "caelab_prep.adapters.pyramid_free_netgen", str(source), str(seed), str(size)]
        if feature_sizing:
            command.append("--feature-sizing")
        if repair_seed is not None:
            command.extend(("--repair-seed", str(repair_seed)))
            if policy == "cavity":
                command.extend(("--repair-kind", "cavity"))
            else:
                command.extend(("--repair-kind", "boundary"))
        attempt_start = monotonic()
        remaining = None if timeout is None else timeout - (attempt_start - start)
        if remaining is not None and remaining <= 0:
            raise ValueError(f"Netgen seed exceeded {timeout:g} s")
        report.update(stage="seed_running", active_seed_policy=policy)
        save_report(output, report)
        with log.open("wb") as stream:
            try:
                result = subprocess.run(command, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                        timeout=remaining, check=False)
                code = result.returncode
            except subprocess.TimeoutExpired:
                code = None
        report["seed_seconds"] = round(monotonic() - start, 3)
        attempt = dict(sizing=policy, log=log.name, seconds=round(monotonic() - attempt_start, 3),
                       exit_code=code, timed_out=code is None, **summarize_netgen_log(log))
        plan = seed.with_suffix(".plan.json")
        if plan.is_file():
            attempt["retry_plan"] = json.loads(plan.read_text(encoding="utf8"))
        attempts.append(attempt)
        save_report(output, report)
        if code == 0 and seed.is_file():
            return seed, attempt
        if code == 0:
            raise ValueError(f"Netgen worker returned without a Tet4 seed (see {log.name})")
        return None, attempt

    def select(seed, attempt):
        with np.load(seed, allow_pickle=False) as data:
            report["netgen"] = str(data["netgen_version"])
        report.update(stage="seed_saved", seed_checkpoint=seed.name,
                      selected_seed_policy=attempt["sizing"],
                      seed_checkpoint_sha256=sha256(seed.read_bytes()).hexdigest())
        save_report(output, report)

    for policy in policies:
        seed, attempt = generate(policy, feature_sizing=policy == "trim")
        code = attempt["exit_code"]
        if seed is not None:
            select(seed, attempt)
            exact = checkpoint_seed(seed)
            quality = attempt["quality"] = inherited_tet_quality(gmsh.model)
            save_report(output, report)
            break
        if code is None:
            raise ValueError(f"Netgen seed exceeded {timeout:g} s (see {attempt['log']})")
        if code <= 0 or not (attempt["surface_error_faces"] or
                             "boundary mesh is overlapping" in attempt["kernel_message"]):
            break
    if seed is None:
        raise ValueError(f"Netgen seed failed (exit {code}): {attempt['kernel_message']} (see {attempt['log']})")

    # First distinguish an obstruction in the fixed boundary from one in the
    # Tet connectivity. Both bounded repairs share the total seed budget.
    def score(value):
        return min(value["min_abs_sicn"] / MIN_TET_SICN, value["min_corner_sj"] / .025)

    if sizing == "auto" and score(quality) < 1 - 1e-10:
        if timeout is not None and monotonic() - start >= timeout:
            report["quality_retry_skipped"] = "Shared seed time budget exhausted"
        else:
            with np.load(seed, allow_pickle=False) as data:
                bounds = fixed_facet_sicn_bounds(data["points"], data["triangles"])
            repair = "tangent" if np.any(bounds < MIN_TET_SICN) else "cavity"
            candidate, retry = generate(repair, feature_sizing=policy == "trim", repair_seed=seed)
            if candidate is not None:
                original_model = gmsh.model.getCurrent()
                candidate_model = repair + "-seed"
                gmsh.model.add(candidate_model)
                try:
                    new_exact = checkpoint_seed(candidate)
                    new_quality = retry["quality"] = inherited_tet_quality(gmsh.model)
                    if score(new_quality) > score(quality):
                        gmsh.model.setCurrent(original_model)
                        gmsh.model.remove()
                        gmsh.model.setCurrent(candidate_model)
                        exact, seed, attempt = new_exact, candidate, retry
                        retry["selected"] = True
                    else:
                        gmsh.model.remove()
                        gmsh.model.setCurrent(original_model)
                        retry["selected"] = False
                except Exception:
                    # A malformed retry cannot discard the completed first
                    # seed. Preserve it for a subsequent diagnostic/restart.
                    gmsh.model.remove()
                    gmsh.model.setCurrent(original_model)
                    raise
            select(seed, attempt)
    return exact


def build(source, output, *, reference_cad=None, netgen_size=None, netgen_python=None,
          seed_timeout=None, netgen_sizing="auto", audit_rejected_seed=False):
    if source.suffix.lower() not in {".step", ".stp", ".brep", ".npz"} or not source.is_file():
        raise ValueError("Expected a STEP, BREP or REA Tet4 NPZ input")
    if reference_cad is not None and source.suffix.lower() != ".npz":
        raise ValueError("A separate original CAD reference is used only with a Tet4 checkpoint")
    if netgen_size is not None:
        if source.suffix.lower() == ".npz" or not math.isfinite(netgen_size) or netgen_size <= 0:
            raise ValueError("Use a positive Netgen target size in mm with a STEP/BREP input")
    elif netgen_python is not None or seed_timeout is not None or netgen_sizing != "auto":
        raise ValueError("Netgen worker options require --netgen-size-mm")
    if netgen_sizing not in {"auto", "stock", "trim"}:
        raise ValueError("Netgen sizing must be auto, stock or trim")
    if seed_timeout is not None and (not math.isfinite(seed_timeout) or seed_timeout <= 0):
        raise ValueError("Seed timeout must be finite and positive")
    legacy_record = generation_record(source.parent) if source.suffix.lower() == ".npz" else None
    output.mkdir(parents=True, exist_ok=False)
    start = monotonic()
    report = {
        "input": source.name,
        "source_original_path": str(source.resolve()),
        "original_input_paths": [str(source.resolve())] + ([str(reference_cad.resolve())] if reference_cad is not None else []),
        "sha256": sha256(source.read_bytes()).hexdigest(),
        "gmsh": gmsh.__version__,
        "method": "ordered-simplex-thirding",
        "seed": "REA Tet4 checkpoint" if source.suffix.lower() == ".npz" else "Gmsh Delaunay",
        "stage": "initializing",
    }
    if source.suffix.lower() != ".npz":
        saved_source = output / ("source" + source.suffix.lower())
        shutil.copyfile(source, saved_source)
        report["source_cad"] = saved_source.name
        # Both native readers use the archived bytes, so a caller changing the
        # original path cannot silently change a retry's geometry.
        source = saved_source
    elif reference_cad is not None:
        saved_source = output / ("source" + reference_cad.suffix.lower())
        shutil.copyfile(reference_cad, saved_source)
        report["source_cad"] = saved_source.name
        reference_cad = saved_source
    if source.suffix.lower() == ".npz":
        saved_seed = output / "seed-input.npz"
        shutil.copyfile(source, saved_seed)
        source = saved_seed
        report.update(seed_checkpoint=saved_seed.name,
                      seed_checkpoint_sha256=sha256(saved_seed.read_bytes()).hexdigest())
    report["sha256"] = sha256(source.read_bytes()).hexdigest()
    save_report(output, report)
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.option.setNumber("Mesh.Binary", 1)
        gmsh.option.setNumber("Mesh.MshFileVersion", 4.1)
        gmsh.option.setNumber("Mesh.SaveAll", 1)
        if netgen_size is not None:
            reference_cad = source
            report.update(seed="Netgen OCC", netgen_size_mm=netgen_size)
        reference = original_cad_reference(reference_cad) if reference_cad is not None else None
        if source.suffix.lower() == ".npz" and reference_cad is not None:
            report["seed_source_binding"] = validate_seed_source(source, reference_cad, record=legacy_record)
        gmsh.model.add("seed")
        if netgen_size is not None:
            exact = fresh_netgen_seed(source, output, netgen_size, netgen_python, seed_timeout, report,
                                      netgen_sizing)
            report["seed_source_binding"] = validate_seed_source(output / report["seed_checkpoint"], source)
        else:
            exact = checkpoint_seed(source) if source.suffix.lower() == ".npz" else cad_seed(source)
        if reference is not None:
            report.update(reference_cad=reference, checkpoint_cad_volume=exact)
            if reference["faces"] != len(gmsh.model.getEntities(2)):
                raise ValueError("Face count does not match the supplied original CAD reference")
        seed_quality = inherited_tet_quality(gmsh.model)
        report.update(seed_tets=seed_quality["count"], seed_quality=seed_quality)
        report["stage"] = "seed_quality_checked"
        save_report(output, report)
        # Leave borderline cases to the saved-mesh audit to allow for roundoff.
        if not audit_rejected_seed and (seed_quality["min_abs_sicn"] < MIN_TET_SICN - 1e-10
                                       or seed_quality["min_corner_sj"] < .025 - 1e-10):
            problems = (["Tet4 SICN"] if seed_quality["min_abs_sicn"] < MIN_TET_SICN - 1e-10 else [])
            if seed_quality["min_corner_sj"] < .025 - 1e-10:
                problems.append("Tet4 corner Jacobian")
            report.update(failed=problems, rejected_stage="seed_quality")
            raise ValueError(
                f"Parent Tet4 SICN {seed_quality['min_abs_sicn']:.8g} (limit {MIN_TET_SICN:g}), "
                f"corner Jacobian {seed_quality['min_corner_sj']:.8g} (limit 0.025); "
                "its similar Tet4 children inherit this quality"
            )
        face_counts = {
            tag: len(gmsh.model.mesh.getElementsByType(2, tag)[0]) for _, tag in gmsh.model.getEntities(2)
        }
        # A Gmsh-created seed has no Netgen NPZ. Preserve its actual mesh before
        # subdivision so reopening never needs to regenerate an earlier stage.
        if "seed_checkpoint" not in report:
            seed_path = output / "seed.msh"
            gmsh.write(str(seed_path))
            bind_gmsh_seed(seed_path, source)
            report["seed_source_binding"] = validate_seed_source(seed_path, source)
            report.update(seed_checkpoint=seed_path.name,
                          seed_checkpoint_sha256=sha256(seed_path.read_bytes()).hexdigest())
        report["stage"] = "subdividing"
        save_report(output, report)
        seed_info, expected_skin = refine_tetrahedral_model(gmsh.model)
        curves = seed_info.pop("oriented_curves")
        report.update(seed_info)
        report["stage"] = "auditing_saved_mesh"
        save_report(output, report)
        with TemporaryDirectory(dir=output) as directory:
            candidate = Path(directory) / "mesh.msh"
            gmsh.write(str(candidate))
            gmsh.clear()
            gmsh.open(str(candidate))
            report.update(
                audit_reopened_model(
                    gmsh.model,
                    cad_volume=reference["volume"] if reference else exact,
                    source_face_counts=face_counts,
                    expected_skin=expected_skin,
                    expected_curves=curves,
                )
            )
            if reference is not None:
                mesh_volume = sum(q["volume"] for q in report["quality"].values())
                report["relative_checkpoint_volume_error"] = abs(mesh_volume / exact - 1)
                if report["relative_checkpoint_volume_error"] > 0.03:
                    report["failed"].append("checkpoint CAD volume")
                    report["accepted"] = False
            if report["accepted"]:
                candidate.replace(output / "mesh.msh")
                report["mesh_sha256"] = sha256((output / "mesh.msh").read_bytes()).hexdigest()
    except Exception as error:  # noqa: BLE001 - Gmsh reports CAD kernel failures as Exception.
        report.update(accepted=False, error=str(error))
    finally:
        gmsh.finalize()
    report["seconds"] = round(monotonic() - start, 3)
    report["stage"] = "complete" if report.get("accepted") else "rejected"
    save_report(output, report)
    return report


def main():
    memory_limit = os.environ.get("REA_MESH_MEMORY_LIMIT_MIB")
    if memory_limit and os.name != "nt":
        import resource
        memory_bytes = int(memory_limit) * 1024 ** 2
        resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--reference-cad", type=Path, help="Original STEP/BREP for a checkpoint CAD volume comparison"
    )
    parser.add_argument(
        "--netgen-size-mm", type=float, help="Use stock Netgen OCC for a fresh Tet4 seed at this size"
    )
    parser.add_argument(
        "--netgen-python",
        type=Path,
        help="Interpreter with NumPy and netgen-mesher; defaults to the current interpreter",
    )
    parser.add_argument("--seed-timeout", type=float, help="Seconds allowed for the Netgen seed worker")
    parser.add_argument("--netgen-sizing", choices=("auto", "stock", "trim"), default="auto",
                        help="Auto retries surface failures or diagnosed boundary/connectivity quality issues within one budget")
    parser.add_argument("--audit-rejected-seed", action="store_true",
                        help="Subdivide and audit even when parent Tet4 SICN already precludes acceptance")
    args = parser.parse_args()
    report = build(
        args.source.resolve(),
        args.output.resolve(),
        reference_cad=args.reference_cad,
        netgen_size=args.netgen_size_mm,
        netgen_python=args.netgen_python,
        seed_timeout=args.seed_timeout,
        netgen_sizing=args.netgen_sizing,
        audit_rejected_seed=args.audit_rejected_seed,
    )
    print(json.dumps(report))
    raise SystemExit(0 if report["accepted"] else 1)


if __name__ == "__main__":
    main()
