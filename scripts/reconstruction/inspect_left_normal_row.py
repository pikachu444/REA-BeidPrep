#!/usr/bin/env python3
"""Resolve one bounded boundary row while preserving all original normal points."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def worker(previous, output, distance_method='native'):
    sys.path.insert(0, str(ROOT / 'src'))
    import numpy as np
    from OCC.Core.TopAbs import TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX, TopAbs_IN, TopAbs_ON
    from OCC.Core.gp import gp_Pnt
    from caelab_prep.reconstruction.cad.io import read_shape
    from caelab_prep.reconstruction.cad.midsurface import _faces, _normal, _check_deadline
    from caelab_prep.reconstruction.cad.fit_checkpoint import _brep_digest
    from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
    from caelab_prep.reconstruction.cad.transition_patches import MedialTransitionSampler
    from caelab_prep.reconstruction.cad.boundary_distance import FaceBoundaryProjector, DISTANCE_METHOD

    deadline = time.monotonic()+27
    request = json.loads((previous/'request.json').read_text())
    signature = json.loads((previous/'transition-points/checkpoint.json').read_text())['fingerprint']
    if request['transition_side'] != 'left' or signature['pair_indices'] != [request['face_a'],request['face_b']]:
        raise ValueError('This row inspection requires the recorded original left partition anchors')
    source = Path(request['source'])
    if hashlib.sha256(source.read_bytes()).hexdigest() != request['source_sha256']:
        raise ValueError('Original input bytes changed')
    solid = read_shape(source)
    faces = _faces(solid)
    a,b = [faces[i] for i in signature['pair_indices']]
    groups = tuple(tuple(faces[i] for i in group) for group in signature['support_group_indices'])
    sample = MedialTransitionSampler(solid,a,b,groups,input_sha256=request['source_sha256'],
        checkpoint_directory=output/'transition-points',
        seed_directories=(previous/'transition-points',) if distance_method=='native' else (),
        check=lambda: _check_deadline(deadline,None),distance_method=distance_method)
    projector_type=FaceGroupProjector if distance_method=='native' else FaceBoundaryProjector
    projectors = {i: projector_type((faces[i],)) for group in signature['support_group_indices'] for i in group}
    native_projectors=[FaceGroupProjector(group) for group in groups]
    names={TopAbs_FACE:'face',TopAbs_EDGE:'edge',TopAbs_VERTEX:'vertex'}
    coordinates=[0.,.0001,.0002,.0005,.001,.0015,.002,.0025,.003,.0035,.004,.0045,.005,
                 1/192,.0055,.006,.0065,.007,.0075,.008,.0085,.009,.0095,.01,1/96,
                 .011,.012,.013,.014,.015,.016,.018,1/48,.025,.03]
    if distance_method==DISTANCE_METHOD:
        coordinates=[0.,.0001,.0005,.001,.002,.003,.004,.006,.008,.0095,.01,1/96,.0106,.0108,.011,.012]
    t=1/96
    rows=[]
    try:
        for s in coordinates:
            xyz=sample.point(s,t)
            uv=sample.grid(s,t)
            anchor,normal=_normal(a,sample.solver.adaptor,*uv)
            closest={i:project(xyz) for i,project in projectors.items()}
            distances={i:float(np.linalg.norm(xyz-position)) for i,position in closest.items()}
            minima=[min(distances[i] for i in group) for group in signature['support_group_indices']]
            support=[]
            for group,minimum in zip(signature['support_group_indices'],minima):
                candidates=[]
                for i in group:
                    if distances[i]-minimum>1e-8:continue
                    projector=projectors[i]
                    native=projector if distance_method=='native' else projector.native
                    kind=names.get(native.query.SupportOnShape2(1).ShapeType(),'other')
                    if distance_method!= 'native' and projector.last_candidate['kind']=='parametric_boundary':
                        kind='parametric_boundary'
                    candidates.append(dict(original_face=i,kind=kind,nearest=closest[i].tolist()))
                support.append(candidates)
            sample.classifier.Perform(gp_Pnt(*map(float,xyz)),1e-7)
            rows.append(dict(source_st=[s,t],anchor_uv=list(uv),position=xyz.tolist(),anchor=list(anchor.Coord()),
                inward_normal=(-normal).tolist(),distances=minima,error=abs(minima[0]-minima[1]),
                native_distances=[float(np.linalg.norm(xyz-project(xyz))) for project in native_projectors],
                inside=sample.classifier.State() in (TopAbs_IN,TopAbs_ON),nearest_supports=support))
            (output/'observations.partial.json').write_text(json.dumps(rows,indent=2)+'\n')
        secants=[]
        for left,right in zip(rows[:-1],rows[1:]):
            h=right['source_st'][0]-left['source_st'][0]
            secants.append(dict(source_s_interval=[left['source_st'][0],right['source_st'][0]],
                root_derivative=((np.array(right['position'])-left['position'])/h).tolist(),
                anchor_derivative=((np.array(right['anchor'])-left['anchor'])/h).tolist(),
                normal_derivative=((np.array(right['inward_normal'])-left['inward_normal'])/h).tolist()))
        if _brep_digest(solid)!=signature['solid_brep_sha256']:
            raise ValueError('The original CAD changed during row inspection')
        result=dict(status='row_observed',original_brep_identical=True,scope=f'One original T=1/96 row, S={coordinates[0]}..{coordinates[-1]}; no surface fit or whole-region acceptance',
            distance_method=distance_method,source_s_range=[coordinates[0],coordinates[-1]],point_fingerprint=sample.signature,
            initial_points=len(sample.initial_keys),new_points=sample.solved_points,reused_points=len(sample.reused),
            maximum_balance_error=max(row['error'] for row in rows),outside_count=sum(not row['inside'] for row in rows),
            observations=rows,secants=secants)
        (output/'observations.json').write_text(json.dumps(result,indent=2)+'\n')
    finally:
        sample.save()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--previous',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--python',type=Path)
    parser.add_argument('--worker',action='store_true')
    parser.add_argument('--distance-method',choices=('native','native_plus_parametric_boundaries'),default='native')
    args=parser.parse_args()
    if args.worker:worker(args.previous,args.output,args.distance_method)
    else:
        from inspect_partition_error_faces import run
        run(args,worker_script=__file__,worker_arguments=('--distance-method',args.distance_method))
