#!/usr/bin/env python3
"""Compare optional boundary-completed distances at sixteen saved right-region points."""
from __future__ import annotations
import argparse
import hashlib
import inspect
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]


def worker(previous,output):
    sys.path.insert(0,str(ROOT/'src'))
    import numpy as np
    from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
    from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON
    from OCC.Core.gp import gp_Pnt
    from caelab_prep.reconstruction.cad.io import read_shape
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.fit_checkpoint import _brep_digest
    from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
    from caelab_prep.reconstruction.cad.boundary_distance import FaceBoundaryProjector,DISTANCE_METHOD

    request=json.loads((previous/'request.json').read_text())
    preceding=Path(request['command'][request['command'].index('--previous')+1])
    original_request=json.loads((preceding/'request.json').read_text())
    signature=json.loads((previous/'transition-points/checkpoint.json').read_text())['fingerprint']
    if signature['pair_indices'] != [original_request['face_a'],original_request['face_b']]:
        raise ValueError('Stored right-region points and original anchors disagree')
    source=Path(original_request['source'])
    if hashlib.sha256(source.read_bytes()).hexdigest()!=original_request['source_sha256']:
        raise ValueError('Original input changed')
    solid=read_shape(source)
    if _brep_digest(solid)!=signature['solid_brep_sha256']:
        raise ValueError('Original geometry and saved point fingerprint disagree')
    faces=_faces(solid)
    groups=tuple(tuple(faces[i] for i in group) for group in signature['support_group_indices'])
    old=[FaceGroupProjector(group) for group in groups]
    new=[FaceBoundaryProjector(group) for group in groups]
    classifier=BRepClass3d_SolidClassifier();classifier.Load(solid)
    saved=json.loads((previous/'whole-region-audit.json').read_text())
    observations=[]
    for kind,section in saved.items():
        rows=section['points'];count=len(rows)
        selected=list(dict.fromkeys([max(range(count),key=lambda i:rows[i]['error']),0,count//3,2*count//3]))
        selected.extend(i for i in (count-1,count//2,1) if i not in selected)
        for index in selected[:4]:
            xyz=np.asarray(rows[index]['position'])
            before=[float(np.linalg.norm(xyz-project(xyz))) for project in old]
            after=[float(np.linalg.norm(xyz-project(xyz))) for project in new]
            classifier.Perform(gp_Pnt(*map(float,xyz)),1e-7)
            observations.append(dict(kind=kind,saved_index=index,position=xyz.tolist(),saved_error=rows[index]['error'],
                native_distances=before,completed_boundary_distances=after,
                native_balance=abs(before[0]-before[1]),completed_boundary_balance=abs(after[0]-after[1]),
                completed_candidates=[project.last_candidate for project in new],
                inside=classifier.State() in (TopAbs_IN,TopAbs_ON)))
            (output/'observations.partial.json').write_text(json.dumps(observations,indent=2)+'\n')
    result=dict(status='sixteen_saved_points_compared',new_points=0,native_fits=0,metric=DISTANCE_METHOD,
        metric_code_sha256=hashlib.sha256((inspect.getsource(FaceGroupProjector)+inspect.getsource(FaceBoundaryProjector)).encode()).hexdigest(),
        original_brep_identical=_brep_digest(solid)==signature['solid_brep_sha256'],
        source_group_indices=signature['support_group_indices'],saved_audit_sha256=hashlib.sha256((previous/'whole-region-audit.json').read_bytes()).hexdigest(),
        scope='Four stored points in each of right-region interior/boundary/retained-cell/strip-cell sections, including its prior worst; no full-region acceptance under the new metric',
        max_native_balance=max(row['native_balance'] for row in observations),
        max_completed_boundary_balance=max(row['completed_boundary_balance'] for row in observations),
        max_distance_change=max(abs(a-b) for row in observations for a,b in zip(row['native_distances'],row['completed_boundary_distances'])),
        above_tolerance=sum(row['completed_boundary_balance']>1e-4 for row in observations),
        outside_count=sum(not row['inside'] for row in observations),observations=observations)
    (output/'observations.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--previous',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--python',type=Path)
    parser.add_argument('--worker',action='store_true')
    args=parser.parse_args()
    if args.worker:worker(args.previous,args.output)
    else:
        from inspect_partition_error_faces import run
        run(args,worker_script=__file__)
