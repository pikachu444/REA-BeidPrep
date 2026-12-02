"""Compare two pcurve projectors on the same measured CAD patch locations."""
import argparse
import hashlib
import json
from pathlib import Path
import time

import numpy as np


def measure(source, request, previous, root_uv, output):
    from caelab_prep.reconstruction.cad.adaptive_medial_patches import CubicMedialPatches, monomials
    from caelab_prep.reconstruction.cad.adaptive_midmesh import NativeMedialOracle
    from caelab_prep.reconstruction.cad.io import read_shape, unique_solids
    from caelab_prep.reconstruction.cad.medial_transition_chart import MedialTransitionChart
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.parametric_face_distance import ParametricFaceDistance
    from caelab_prep.reconstruction.cad.span_boundary_distance import SpanBoundaryFaceDistance

    solid, = unique_solids(read_shape(str(source)))
    faces = _faces(solid)
    groups = tuple(tuple(faces[int(i)] for i in request[key].split(','))
                   for key in ('group_a', 'group_b'))
    result = dict(source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(), face=request['face'],
                  source_root_uv=list(root_uv), tolerance=request['tolerance'], cases={})
    # These samples use a different denominator from the fit's degree-seven
    # stencil, and are not cubic interpolation points.
    probes = np.array(((1, 4, 6), (6, 1, 4), (4, 6, 1), (2, 2, 7), (7, 2, 2), (2, 7, 2)))/11.
    for name, distance in (('original', ParametricFaceDistance), ('span_search', SpanBoundaryFaceDistance)):
        started = time.monotonic()
        oracle = NativeMedialOracle(solid, faces[request['face']], groups, cached_distances=True)
        oracle.solver.projectors = tuple(distance(group) for group in groups)
        chart = MedialTransitionChart(oracle, faces[request['transition_face']])
        model = CubicMedialPatches(chart.point, oracle.error, tolerance=request['tolerance']*.75,
                                  boundary_tolerance=request['tolerance']*.75)
        case = dict(patches=[])
        result['cases'][name] = case
        try:
            point, thickness = oracle.point(*root_uv)
            case['root'] = dict(point=point.tolist(), thickness=thickness, residual=oracle.error(point))
        except ValueError as exc:
            case['root'] = dict(error=str(exc))
        for patch in previous:
            item = dict(parameters=patch['parameters'], archived_error=patch['error'])
            case['patches'].append(item)
            try:
                tri = tuple(model.vertex(uv) for uv in patch['parameters'])
                item['fit_stencil_max'] = model.audit(tri)
                item['independent'] = [oracle.error(p) for p in monomials(probes) @ model.patch(tri)]
            except ValueError as exc:
                item['error'] = str(exc)
            case['seconds'] = time.monotonic()-started
            output.write_text(json.dumps(result, indent=2, allow_nan=False)+'\n', encoding='utf8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--request', required=True, type=Path)
    parser.add_argument('--worst-patches', required=True, type=Path)
    parser.add_argument('--root', required=True, type=float, nargs=2)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    measure(args.source, json.loads(args.request.read_text()), json.loads(args.worst_patches.read_text()),
            args.root, args.output)
