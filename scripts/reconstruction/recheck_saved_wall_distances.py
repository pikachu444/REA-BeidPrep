"""Measure a saved medial BREP with the corrected nearest-wall query, without refitting it."""
import argparse
import json
import time
from pathlib import Path

import numpy as np
from OCC.Core.BRep import BRep_Tool
from scipy.spatial import cKDTree

from caelab_prep.reconstruction.cad.adaptive_medial_patches import monomials
from caelab_prep.reconstruction.cad.adaptive_midmesh import NativeMedialOracle
from caelab_prep.reconstruction.cad.io import read_shape, unique_solids
from caelab_prep.reconstruction.cad.midsurface import _faces
from caelab_prep.reconstruction.cad.span_boundary_distance import SpanBoundaryFaceDistance


def audit(folder, output):
    started = time.monotonic()
    request = json.loads((folder / 'request.json').read_text())
    saved_faces = _faces(read_shape(folder / 'medial-patches.brep'))
    surfaces = [BRep_Tool.Surface(face) for face in saved_faces]
    with np.load(folder / 'midmesh.npz', allow_pickle=False) as arrays:
        centres = monomials((1/3, 1/3, 1/3)) @ arrays['coefficients']
    located = np.array([surface.Value(2/3, .5).Coord() for surface in surfaces])
    distance, matched = cKDTree(located).query(centres)
    if len(centres) != len(surfaces) or len(set(matched)) != len(surfaces) or distance.max() > 1e-7:
        raise ValueError('Saved faces and fitted patches do not match one to one.')
    solid = unique_solids(read_shape(request['source']))[0]
    faces = _faces(solid)
    groups = tuple(tuple(faces[int(i)] for i in request[key].split(',')) for key in ('group_a', 'group_b'))
    oracle = NativeMedialOracle(solid, faces[request['face']], groups)
    oracle.solver.projectors = tuple(SpanBoundaryFaceDistance(group) for group in groups)
    # Same six non-fitting samples per actual face used by verify_medial_patches.
    weights = np.asarray(((1,4,6), (6,1,4), (4,6,1), (2,3,6), (6,2,3), (3,6,2)), dtype=float) / 11
    errors = []
    for i, index in enumerate(matched, start=1):
        for _, b, c in weights:
            point = surfaces[index].Value(b+c, c/(b+c))
            errors.append(float(oracle.error(np.array(point.Coord()))))
        if i % 200 == 0:
            print(i, 'faces checked', 'max', max(errors), flush=True)
    data = np.asarray(errors)
    result = dict(scope='Same saved BREP, same six independent samples per face, corrected boundary query',
                  faces=len(surfaces), samples=len(errors), maximum_mm=float(data.max()),
                  median_mm=float(np.median(data)), p95_mm=float(np.quantile(data,.95)),
                  above={str(t):int(np.count_nonzero(data > t)) for t in (0.0001, 0.001, 0.01)},
                  seconds=time.monotonic()-started)
    output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    audit(args.folder, args.output)
