"""Isolated stock Netgen worker for a single-solid tetrahedral seed."""

import argparse
import math
import os
import re
from pathlib import Path

import numpy as np

from ..reconstruction.cad_mesh_pipeline import CadTopology, read_netgen_mesh
from ..reconstruction.cad_feature_sizing import preserve_trimmed_features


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


def write_seed(source, destination, size, *, feature_sizing=False):
    import netgen
    from netgen.meshing import SetMessageImportance
    from pyngcore import SetNumThreads

    if not math.isfinite(size) or size <= 0:
        raise ValueError("Netgen target size must be finite and positive (mm)")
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
        cad_face_areas=np.asarray([face.mass for face in topology.complete.faces]),
        cad_body_volumes=np.asarray([solid.mass for solid in topology.complete.solids]),
    )
    # A finished Tet seed is an expensive reusable result, even if the later
    # mixed-element audit rejects it. Publish only a complete archive.
    if destination.exists():
        raise FileExistsError(destination)
    pending = destination.with_name(destination.name + ".pending")
    try:
        with pending.open("xb") as stream:
            np.savez_compressed(stream, **arrays)
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(destination)
    finally:
        pending.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("size", type=float)
    parser.add_argument("--feature-sizing", action="store_true")
    args = parser.parse_args()
    write_seed(args.source, args.destination, args.size, feature_sizing=args.feature_sizing)
