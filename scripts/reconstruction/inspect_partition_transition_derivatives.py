#!/usr/bin/env python3
"""Local finite differences across a saved face-to-edge distance transition."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def worker(args):
    sys.path.insert(0, str(ROOT/'src'))
    import numpy as np
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCC.Core.TopAbs import TopAbs_FACE, TopAbs_EDGE
    from OCC.Core.gp import gp_Pnt
    from caelab_prep.reconstruction.cad.io import read_shape
    from caelab_prep.reconstruction.cad.midsurface import _faces, _check_deadline
    from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
    from caelab_prep.reconstruction.cad.transition_patches import MedialTransitionSampler
    from caelab_prep.reconstruction.cad.fit_checkpoint import _brep_digest
    started = time.monotonic()
    def check():
        _check_deadline(started+args.timeout-2, None)
    request = json.loads((args.previous/'request.json').read_text())
    fingerprint = json.loads((args.previous/'transition-points/checkpoint.json').read_text())['fingerprint']
    if fingerprint['pair_indices'] != [request['face_a'], request['face_b']]:
        raise ValueError('Saved request and point anchors do not agree')
    solid = read_shape(request['source'])
    if _brep_digest(solid) != fingerprint['solid_brep_sha256']:
        raise ValueError('The current original solid does not match the saved geometry')
    faces = _faces(solid)
    source, opposite = [faces[i] for i in fingerprint['pair_indices']]
    groups = tuple(tuple(faces[i] for i in side) for side in fingerprint['support_group_indices'])
    # Only this short derivative probe tightens root precision. Its separate
    # fingerprint deliberately cannot reuse the 1e-7 interpolation point cache.
    sample = MedialTransitionSampler(solid, source, opposite, groups,
        input_sha256=request['source_sha256'], point_tolerance=1e-9,
        checkpoint_directory=args.output/'derivative-points', check=check)
    projector = FaceGroupProjector((source,))
    audit = json.loads((args.previous/'patch-1-support-audit.json').read_text())
    worst = max((row for section in audit.values() for row in section['points']), key=lambda row: row['error'])
    surface = BRep_Tool.Surface(_faces(read_shape(args.previous/'patch-1-support.brep'))[0])
    query = GeomAPI_ProjectPointOnSurf(gp_Pnt(*worst['position']), surface)
    if not query.NbPoints() or query.LowerDistance() > 1e-8:
        raise ValueError('The saved worst point is not on its saved support')
    r, t = query.LowerDistanceParameters()
    transition = np.asarray(json.loads((args.previous/'transition-rows.json').read_text())['coordinates'])
    seam_s = float(np.interp(t, transition[:, 1], transition[:, 0]))
    fixed_s = seam_s+(1-seam_s)*r
    with np.load(args.previous/'patch-1-nodes.npz') as data:
        lo, hi = float(data['v_values'][-2]), float(data['v_values'][-1])
    observations = []
    def point(t):
        xyz = sample.point(fixed_s, float(t))
        projector(xyz)
        support = projector.query.SupportOnShape2(1).ShapeType()
        if support not in (TopAbs_FACE, TopAbs_EDGE):
            raise ValueError('The chosen row is not a face-to-edge transition')
        distances = [float(np.linalg.norm(xyz-project(xyz))) for project in sample.projectors]
        observations.append(dict(source_uv=[fixed_s, float(t)], position=xyz.tolist(),
            source_support='face' if support == TopAbs_FACE else 'edge', balance_error=abs(distances[0]-distances[1])))
        return xyz, support
    try:
        if point(lo)[1] != TopAbs_FACE or point(hi)[1] != TopAbs_EDGE:
            raise ValueError('The saved final interval does not bracket a face-to-edge support change')
        lower, upper = lo, hi
        for _ in range(20):
            middle = (lower+upper)/2
            if point(middle)[1] == TopAbs_FACE:
                lower = middle
            else:
                upper = middle
        boundary = (lower+upper)/2
        center = point(boundary)[0]
        initial_h = min(boundary-lo, hi-boundary)/2.1
        rows = []
        for h in (initial_h, initial_h/2, initial_h/4, initial_h/8):
            minus, minus2 = point(boundary-h)[0], point(boundary-2*h)[0]
            plus, plus2 = point(boundary+h)[0], point(boundary+2*h)[0]
            left_first, right_first = (center-minus)/h, (plus-center)/h
            left_second, right_second = (center-2*minus+minus2)/h**2, (plus2-2*plus+center)/h**2
            rows.append(dict(h=h, left_first=left_first.tolist(), right_first=right_first.tolist(),
                first_difference_norm=float(np.linalg.norm(left_first-right_first)),
                left_second=left_second.tolist(), right_second=right_second.tolist(),
                second_difference_norm=float(np.linalg.norm(left_second-right_second))))
        result = dict(fixed_source_s=fixed_s, native_support_transition_t=boundary,
            transition_bracket=[lower, upper], initial_interval=[lo, hi], point_tolerance=1e-9,
            finite_difference_rows=rows, point_observations=observations, solved_points=sample.solved_points,
            maximum_point_balance_error=max(row['balance_error'] for row in observations),
            original_brep_identical=_brep_digest(solid)==fingerprint['solid_brep_sha256'],
            scope='One fixed original-parameter row and finite differences only; no continuous differentiability guarantee')
        (args.output/'observations.json').write_text(json.dumps(result, indent=2)+'\n')
    finally:
        sample.save()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--previous', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--python', type=Path)
    parser.add_argument('--worker', action='store_true')
    parser.add_argument('--timeout', type=float, default=30)
    parser.add_argument('--memory-mib', type=float, default=512)
    arguments = parser.parse_args()
    if arguments.worker:
        worker(arguments)
    else:
        from inspect_partition_error_faces import run
        run(arguments, Path(__file__))
