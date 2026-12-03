"""Build and reopen a pyramid-free MSH from a single STEP/BREP or REA Tet4 checkpoint.

Run with PYTHONPATH=src and the project's [cad] dependencies. The output directory
must be new. It contains report.json and, on acceptance, mesh.msh (MSH 4.1).
"""

import argparse
import json
import math
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import gmsh
import numpy as np

from caelab_prep.adapters.pyramid_free_mesh import audit_reopened_model, refine_tetrahedral_model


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


def fresh_netgen_seed(source, output, size, python, timeout, report):
    src = str(Path(__file__).resolve().parents[2] / "src")
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (src, env.get("PYTHONPATH"))))
    with TemporaryDirectory(dir=output) as directory:
        seed = Path(directory) / "tet.npz"
        command = [
            str(python or sys.executable),
            "-m",
            "caelab_prep.adapters.pyramid_free_netgen",
            str(source),
            str(seed),
            str(size),
        ]
        start = monotonic()
        try:
            result = subprocess.run(
                command,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise ValueError(f"Netgen seed exceeded {timeout:g} s") from error
        finally:
            report["seed_seconds"] = round(monotonic() - start, 3)
        if result.returncode or not seed.is_file():
            lines = result.stdout.decode("utf8", errors="replace").strip().splitlines()
            reason = lines[-1][-600:] if lines else "No diagnostic returned"
            raise ValueError(f"Netgen seed failed (exit {result.returncode}): {reason}")
        with np.load(seed, allow_pickle=False) as data:
            report["netgen"] = str(data["netgen_version"])
        return checkpoint_seed(seed)


def build(source, output, *, reference_cad=None, netgen_size=None, netgen_python=None, seed_timeout=None):
    if source.suffix.lower() not in {".step", ".stp", ".brep", ".npz"} or not source.is_file():
        raise ValueError("Expected a STEP, BREP or REA Tet4 NPZ input")
    if reference_cad is not None and source.suffix.lower() != ".npz":
        raise ValueError("A separate original CAD reference is used only with a Tet4 checkpoint")
    if netgen_size is not None:
        if source.suffix.lower() == ".npz" or not math.isfinite(netgen_size) or netgen_size <= 0:
            raise ValueError("Use a positive Netgen target size in mm with a STEP/BREP input")
    elif netgen_python is not None or seed_timeout is not None:
        raise ValueError("Netgen worker options require --netgen-size-mm")
    if seed_timeout is not None and (not math.isfinite(seed_timeout) or seed_timeout <= 0):
        raise ValueError("Seed timeout must be finite and positive")
    output.mkdir(parents=True, exist_ok=False)
    start = monotonic()
    report = {
        "input": source.name,
        "sha256": sha256(source.read_bytes()).hexdigest(),
        "gmsh": gmsh.__version__,
        "method": "ordered-simplex-thirding",
        "seed": "REA Tet4 checkpoint" if source.suffix.lower() == ".npz" else "Gmsh Delaunay",
    }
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
        gmsh.model.add("seed")
        if netgen_size is not None:
            exact = fresh_netgen_seed(source, output, netgen_size, netgen_python, seed_timeout, report)
        else:
            exact = checkpoint_seed(source) if source.suffix.lower() == ".npz" else cad_seed(source)
        if reference is not None:
            report.update(reference_cad=reference, checkpoint_cad_volume=exact)
            if reference["faces"] != len(gmsh.model.getEntities(2)):
                raise ValueError("Face count does not match the supplied original CAD reference")
        face_counts = {
            tag: len(gmsh.model.mesh.getElementsByType(2, tag)[0]) for _, tag in gmsh.model.getEntities(2)
        }
        seed_info, expected_skin = refine_tetrahedral_model(gmsh.model)
        curves = seed_info.pop("oriented_curves")
        report.update(seed_info)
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
    except Exception as error:  # noqa: BLE001 - Gmsh reports CAD kernel failures as Exception.
        report.update(accepted=False, error=str(error))
    finally:
        gmsh.finalize()
    report["seconds"] = round(monotonic() - start, 3)
    (output / "report.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )
    return report


if __name__ == "__main__":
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
    args = parser.parse_args()
    report = build(
        args.source.resolve(),
        args.output.resolve(),
        reference_cad=args.reference_cad,
        netgen_size=args.netgen_size_mm,
        netgen_python=args.netgen_python,
        seed_timeout=args.seed_timeout,
    )
    print(json.dumps(report))
    raise SystemExit(0 if report["accepted"] else 1)
