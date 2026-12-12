"""Bounded, resumable original-CAD simplex seed generator for a single solid.

Example: PYTHONPATH=src python scripts/research/industrial_tet.py part.step work --size 3
Repeat with the same settings and --resume after interruption. This alternative
to Gmsh's pointwise curvature field sizes circles and curved edges directly.
Size is Gmsh's target cap, not a certified maximum edge or CAD distance bound.
The exported seed is for repair, never a production quality approval.
"""
from __future__ import annotations

import argparse
import math
import os
from pathlib import Path

from gmsh_surface_batches import (
    atomic_json, configure_limits, digest, load_json, native_face_completion, work_lock,
)


def _settings(args):
    if not math.isfinite(args.size) or args.size <= 0:
        raise ValueError("Size must be finite and positive")
    if args.circle_points < 12 or args.curve_points < 3 or not 0 <= args.retries <= 10:
        raise ValueError("Expected >=12 circle points, >=3 curve points and 0..10 retries")
    return {
        "Mesh.MeshSizeMax": args.size, "Mesh.MeshSizeMin": 0,
        "Mesh.MeshSizeFromCurvature": 0, "Mesh.MeshSizeFromPoints": 0,
        "Mesh.MinimumCirclePoints": args.circle_points,
        "Mesh.MinimumCurvePoints": args.curve_points,
        "Mesh.MeshSizeExtendFromBoundary": 1,
        "Mesh.Algorithm": args.algorithm, "Mesh.Algorithm3D": 1,
        "Mesh.Optimize": 1, "Mesh.MaxRetries": args.retries,
        "Mesh.SaveAll": 1, "Mesh.SaveParametric": 1,
        "Mesh.Binary": 1, "Mesh.MshFileVersion": 4.1,
    }


def _checkpoint(gmsh, work, binding, name):
    model = gmsh.model
    pending = work / (name + ".pending.msh")
    final = work / (name + ".msh")
    gmsh.write(str(pending))
    with pending.open("rb") as stream:
        os.fsync(stream.fileno())
    pending.replace(final)
    record = dict(binding, mesh_sha256=digest(final), stage=name,
                  nodes=len(model.mesh.getNodes()[0]),
                  lines=len(model.mesh.getElementsByType(1)[0]),
                  triangles=len(model.mesh.getElementsByType(2)[0]),
                  tetrahedra=len(model.mesh.getElementsByType(4)[0]))
    atomic_json(final.with_suffix(".json"), record)
    print(name, record["nodes"], record["triangles"], record["tetrahedra"], flush=True)


def _resume(gmsh, work, binding):
    for dim, name in ((3, "raw"), (2, "surface"), (1, "curve")):
        path = work / (name + ".msh")
        if path.with_suffix(".json").exists():
            record = load_json(path.with_suffix(".json"))
            if (any(record.get(k) != v for k, v in binding.items())
                    or record["stage"] != name or record["mesh_sha256"] != digest(path)):
                raise ValueError("CAD source, mesh bytes or settings differ from checkpoint")
            gmsh.merge(str(path))
            return dim
    return 0


def _generate(gmsh, args, binding):
    from caelab_prep.adapters.gmsh_joint_repair import _load, _measure, _save

    model = _load(gmsh, args.source)
    for key, value in binding["settings"].items():
        gmsh.option.setNumber(key, value)
    work = args.work
    dim = _resume(gmsh, work, binding) if args.resume else 0
    if dim == 0:
        model.mesh.generate(1)
        _checkpoint(gmsh, work, binding, "curve")
    if dim < 2:
        model.mesh.generate(2)
        _checkpoint(gmsh, work, binding, "surface")
    faces = [tag for _, tag in model.getEntities(2)]
    status = native_face_completion(model, faces)
    failed = {tag: row for tag, row in status.items() if not row["complete"]}
    if failed:
        atomic_json(work / "failed-faces.json", failed)
        raise ValueError(f"Incomplete CAD face perimeters: {len(failed)}")
    if dim < 3:
        gmsh.option.setNumber("Mesh.MeshOnlyEmpty", 1)
        gmsh.option.setNumber("Mesh.MeshOnlyVisible", 1)
        model.setVisibility(model.getEntities(), 0, recursive=False)
        model.setVisibility(model.getEntities(3), 1, recursive=False)
        model.mesh.generate(3)
        _checkpoint(gmsh, work, binding, "raw")
        # The 3D kernel may alter the surface while recovering constraints.
        if any(not r["complete"] for r in native_face_completion(model, faces).values()):
            raise ValueError("3D boundary recovery broke the CAD face perimeter")
    if binding["source_sha256"] != digest(args.source):
        raise ValueError("CAD source changed during meshing")
    stats = _measure(model)
    seed = _save(gmsh, args.source, work / "seed.msh", stats, {})
    atomic_json(work / "result.json", dict(binding, seed=seed, faces=len(faces),
                production_approved=False, quality_deficits=stats["below"]))
    print("verified seed", stats["tets"], "deficient", stats["below"], flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("--size", type=float, required=True)
    parser.add_argument("--circle-points", type=int, default=20)
    parser.add_argument("--curve-points", type=int, default=3)
    parser.add_argument("--algorithm", type=int, choices=(5, 6), default=5)
    parser.add_argument("--retries", type=int, default=7)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--seconds", type=float, default=180)
    args = parser.parse_args(argv)
    settings = _settings(args)
    configure_limits(args.seconds)
    import gmsh

    binding = dict(source_policy="original_geometry", source_sha256=digest(args.source),
                   gmsh_version=gmsh.__version__, settings=settings)
    if not args.resume:
        args.work.mkdir(parents=True)
    with work_lock(args.work):
        gmsh.initialize(["", "-nt", "1"], readConfigFiles=False)
        try:
            gmsh.option.setNumber("General.Verbosity", 2)
            _generate(gmsh, args, binding)
        finally:
            gmsh.finalize()


if __name__ == "__main__":
    main()
