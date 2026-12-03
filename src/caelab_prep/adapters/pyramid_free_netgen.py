"""Isolated stock Netgen worker for a single-solid tetrahedral seed."""

import argparse
import math
from pathlib import Path

import numpy as np

from ..reconstruction.cad_mesh_pipeline import CadTopology, read_netgen_mesh


def write_seed(source, destination, size):
    import netgen
    from pyngcore import SetNumThreads

    if not math.isfinite(size) or size <= 0:
        raise ValueError("Netgen target size must be finite and positive (mm)")
    SetNumThreads(1)
    topology = CadTopology({"path": str(source), "dimension": 3})
    if topology.solid_count != 1:
        raise ValueError("Select one closed CAD solid")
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
    with destination.open("xb") as stream:
        np.savez_compressed(stream, **arrays)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("size", type=float)
    args = parser.parse_args()
    write_seed(args.source, args.destination, args.size)
