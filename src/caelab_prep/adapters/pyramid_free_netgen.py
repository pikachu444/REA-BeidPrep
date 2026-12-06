"""Isolated stock Netgen worker for a single-solid tetrahedral seed."""

import argparse
from hashlib import sha256
import json
import math
import os
import re
from pathlib import Path

import numpy as np

from ..reconstruction.cad_mesh_pipeline import CadTopology, read_netgen_mesh
from ..reconstruction.cad_feature_sizing import preserve_trimmed_features
from ..reconstruction.tet_seed_repair import apply_edge_retry_plan, plan_tangent_edge_retry


def summarize_netgen_log(path):
    """Report native observations; a last face is not itself a failed face."""
    face_pattern = re.compile(r"Face (\d+) / (\d+) \(([^)]+)\)")
    last_face = None
    surface_errors = []
    reason = ""
    last_line = ""
    with path.open(encoding="utf8", errors="replace") as stream:
        for raw in stream:
            line = raw.strip()
            if not line:
                continue
            last_line = line[-600:]
            face = face_pattern.fullmatch(line)
            if face:
                last_face = dict(number=int(face[1]), total=int(face[2]), projection=face[3])
            elif "Problem in Surface mesh generation" in line and last_face is not None:
                surface_errors.append(last_face["number"])
            elif ("failed with error:" in line or "OCC-Triangulation could not be built" in line
                  or line.startswith("Fatal Python error:")):
                reason = last_line
    return dict(last_reported_face=last_face, surface_error_faces=sorted(set(surface_errors)),
                kernel_message=reason or last_line)


def _save_seed(destination, arrays):
    """Publish the complete archive; interrupted writes keep their pending name."""
    pending = destination.with_name(destination.name + ".pending")
    try:
        with pending.open("xb") as stream:
            np.savez_compressed(stream, **arrays)
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(destination)
    finally:
        pending.unlink(missing_ok=True)


def _save_plan(destination, plan):
    path = destination.with_suffix(".plan.json")
    pending = path.with_suffix(".json.pending")
    with pending.open("x", encoding="utf8") as stream:
        json.dump(plan, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    pending.replace(path)


def write_seed(source, destination, size, *, feature_sizing=False, repair_seed=None, repair_kind="tangent"):
    import netgen
    from netgen.meshing import SetMessageImportance
    from pyngcore import SetNumThreads

    if not math.isfinite(size) or size <= 0:
        raise ValueError("Netgen target size must be finite and positive (mm)")
    if destination.exists():
        raise FileExistsError(destination)
    if repair_kind not in {"tangent", "cavity"} or (repair_kind == "cavity" and repair_seed is None):
        raise ValueError("A cavity retry requires a completed seed")
    source_sha256 = sha256(source.read_bytes()).hexdigest()
    if repair_seed is not None:
        with np.load(repair_seed, allow_pickle=False) as original:
            if "source_sha256" not in original or str(original["source_sha256"]) != source_sha256:
                raise ValueError("Retry requires a Tet seed from these exact original CAD bytes")
    if repair_kind == "cavity":
        from ..reconstruction.tet_topology_repair import repair_three_to_two

        with np.load(repair_seed, allow_pickle=False) as original:
            arrays = {key: original[key] for key in original}
        old = arrays["tetrahedra"]
        if (arrays["cad_body_volumes"].shape != (1,) or arrays["body_ids"].shape != (len(old),)
                or np.any(arrays["body_ids"] != 0)):
            raise ValueError("Cavity retry requires one complete original CAD body")
        cells, plan = repair_three_to_two(arrays["points"], old, arrays["triangles"])
        _save_plan(destination, plan)
        if np.array_equal(cells, old):
            raise ValueError("No improving fixed-boundary three-to-two cavity was found")
        arrays.update(tetrahedra=cells, body_ids=np.zeros(len(cells), dtype=arrays["body_ids"].dtype),
                      seed_retry_plan=np.asarray(json.dumps(plan, allow_nan=False)))
        _save_seed(destination, arrays)
        print("Published a boundary-preserving three-to-two Tet seed retry", flush=True)
        return
    SetNumThreads(1)
    SetMessageImportance(4)
    print("Reading CAD topology", flush=True)
    topology = CadTopology({"path": str(source), "dimension": 3})
    if topology.solid_count != 1:
        raise ValueError("Select one closed CAD solid")
    if feature_sizing:
        sizing = preserve_trimmed_features(topology, size)
        print(f"Trim sizing applied to {len(sizing['edge_size_bounds'])} CAD edges. "
              f"Unsampled curve IDs: {sizing['unsampled_curve_edge_ids']}", flush=True)
    retry_plan = None
    if repair_seed is not None:
        with np.load(repair_seed, allow_pickle=False) as original:
            retry_plan = plan_tangent_edge_retry(topology, original, size)
        # Keep the diagnosis even when there is no eligible local retry.
        _save_plan(destination, retry_plan)
        print(retry_plan["reason"], flush=True)
        apply_edge_retry_plan(topology, retry_plan)
    print("Generating Netgen mesh", flush=True)
    mesh = topology.geometry.GenerateMesh(
        maxh=size, grading=0.3, curvaturesafety=2, segmentsperedge=1, quad_dominated=False
    )
    arrays, _ = read_netgen_mesh(mesh, topology)
    # The shared reader accepts only Tri3 skin, Tet4 volume and linear CAD edges.
    arrays.update(
        hexahedra=np.empty((0, 8), int),
        wedges=np.empty((0, 6), int),
        pyramids=np.empty((0, 5), int),
        netgen_version=np.asarray(netgen.__version__),
        source_sha256=np.asarray(source_sha256),
        cad_face_areas=np.asarray([face.mass for face in topology.complete.faces]),
        cad_body_volumes=np.asarray([solid.mass for solid in topology.complete.solids]),
    )
    if retry_plan is not None:
        arrays["seed_retry_plan"] = np.asarray(json.dumps(retry_plan, allow_nan=False))
    # A finished Tet seed is an expensive reusable result, even if the later
    # mixed-element audit rejects it. Publish only a complete archive.
    _save_seed(destination, arrays)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("size", type=float)
    parser.add_argument("--feature-sizing", action="store_true")
    parser.add_argument("--repair-seed", type=Path,
                        help="Repair a completed seed from the same CAD using the selected bounded method")
    parser.add_argument("--repair-kind", choices=("tangent", "cavity"), default="tangent")
    args = parser.parse_args()
    write_seed(args.source, args.destination, args.size, feature_sizing=args.feature_sizing,
               repair_seed=args.repair_seed, repair_kind=args.repair_kind)
