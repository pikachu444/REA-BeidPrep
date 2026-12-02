#!/usr/bin/env python3
"""Read one rejected anchor's original normal intersections and solid intervals."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]


def worker(args):
    sys.path.insert(0,str(ROOT/'src'))
    import numpy as np
    from OCC.Core.BRepClass import BRepClass_FaceClassifier
    from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
    from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON,TopAbs_OUT
    from OCC.Core.gp import gp_Pnt,gp_Pnt2d,gp_Lin,gp_Dir
    from caelab_prep.reconstruction.cad.io import read_shape
    from caelab_prep.reconstruction.cad.midsurface import _faces,_normal
    from caelab_prep.reconstruction.cad.fit_checkpoint import _brep_digest
    from caelab_prep.reconstruction.cad.transition_patches import MedialTransitionSampler
    plan=json.loads((args.previous/'patch-plan.json').read_text())
    signature=plan['input_point_fingerprint']
    source=Path(plan['source'])
    if hashlib.sha256(source.read_bytes()).hexdigest()!=plan['source_sha256']:
        raise ValueError('Original input changed')
    solid=read_shape(source);faces=_faces(solid)
    if _brep_digest(solid)!=signature['solid_brep_sha256']:
        raise ValueError('Original shape and failed patch fingerprint differ')
    a,b=[faces[i] for i in signature['pair_indices']]
    groups=tuple(tuple(faces[i] for i in side) for side in signature['support_group_indices'])
    classification_method=plan.get('solid_classification_method','native')
    sample=MedialTransitionSampler(solid,a,b,groups,input_sha256=plan['source_sha256'],distance_method=plan['distance_method'],
        solid_classification_method=classification_method)
    if sample.signature!=signature:
        raise ValueError('The diagnostic must use the failed patch point semantics')
    uv=sample.grid(args.s,args.t)
    point,normal=_normal(a,sample.solver.adaptor,*uv)
    anchor=np.array(point.Coord());direction=-normal
    names={TopAbs_IN:'inside',TopAbs_ON:'on',TopAbs_OUT:'outside'}
    native_classifier=BRepClass3d_SolidClassifier();native_classifier.Load(solid)
    def classify(position):
        native_classifier.Perform(gp_Pnt(*map(float,position)),1e-7)
        return names.get(native_classifier.State(),'unknown')
    ray=sample.solver.ray
    ray.Perform(gp_Lin(point,gp_Dir(*direction)),0.,sample.solver.ray_limit)
    hits=[]
    for k in range(1,ray.NbPnt()+1):
        distance=ray.WParameter(k)
        face_index=next(i for i,face in enumerate(faces) if face.IsSame(ray.Face(k)))
        hits.append(dict(parameter=distance,face_index=face_index,uv=[ray.UParameter(k),ray.VParameter(k)],
                         position=(anchor+distance*direction).tolist(),state=classify(anchor+distance*direction)))
    hits.sort(key=lambda row:row['parameter'])
    positive=[]
    for row in hits:
        value=row['parameter']
        if value>sample.solver.ray_tolerance and (not positive or value-positive[-1]>sample.solver.ray_tolerance):positive.append(value)
    boundaries=[0.,*positive,sample.solver.ray_limit]
    intervals=[]
    for low,high in zip(boundaries[:-1],boundaries[1:]):
        probes=[]
        for fraction in (.1,.25,.5,.75,.9):
            parameter=low+(high-low)*fraction
            probes.append(dict(parameter=parameter,state=classify(anchor+parameter*direction)))
        intervals.append(dict(bounds=[low,high],probes=probes))
    result=dict(source_st=[args.s,args.t],anchor_uv=list(uv),anchor=anchor.tolist(),inward_normal=direction.tolist(),
        anchor_solid_state=classify(anchor),anchor_face_state=names.get(BRepClass_FaceClassifier(a,gp_Pnt2d(*uv),1e-7).State(),'unknown'),
        ray_tolerance=sample.solver.ray_tolerance,input_solid_classification_method=classification_method,
        hits=hits,intervals=intervals,fallback_count=ray.fallback_count,
        original_brep_identical=_brep_digest(solid)==signature['solid_brep_sha256'],new_points=0,native_fits=0,
        scope='One original normal and finite native interval classifications only; no inside-gate relaxation or solved midpoint')
    if args.cross_check:
        if not positive:
            raise ValueError('There is no initial native interval to compare')
        witness=anchor+positive[0]/2*direction
        fresh=BRepClass3d_SolidClassifier(solid,gp_Pnt(*map(float,witness)),1e-7)
        probe=dict(position=witness.tolist(),fresh_classifier=names.get(fresh.State(),'unknown'),
                   fresh_rejected=bool(fresh.Rejected()),
                   fresh_face_index=next((i for i,face in enumerate(faces) if face.IsSame(fresh.Face())),None),
                   reused_classifier=classify(witness),reused_rejected=bool(native_classifier.Rejected()),rays=[])
        directions=[direction,np.array([1.,.3141592653589793,.2718281828459045]),
                    np.array([.1618033988749895,1.,.4142135623730951]),np.array([.2718281828459045,.5772156649015329,1.])]
        for index,vector in enumerate(directions):
            vector=vector/np.linalg.norm(vector)
            start=anchor if index==0 else witness
            line=gp_Lin(gp_Pnt(*map(float,start)),gp_Dir(*map(float,vector)))
            ray.Perform(line,0.,sample.solver.ray_limit)
            native_hits=[]
            for k in range(1,ray.NbPnt()+1):
                if ray.WParameter(k)<=1e-7:continue
                owner=next(i for i,face in enumerate(faces) if face.IsSame(ray.Face(k)))
                u,v=ray.UParameter(k),ray.VParameter(k)
                from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
                hit_point,hit_normal=_normal(faces[owner],BRepAdaptor_Surface(faces[owner]),u,v)
                native_hits.append(dict(parameter=ray.WParameter(k),face_index=owner,uv=[u,v],
                    uv_state=names.get(BRepClass_FaceClassifier(faces[owner],gp_Pnt2d(u,v),1e-7).State(),'unknown'),
                    outward_dot_direction=float(np.dot(hit_normal,vector)),
                    surface_ray_residual=float(np.linalg.norm(np.asarray(hit_point.Coord())-(start+ray.WParameter(k)*vector)))))
            exact_hits=[];failures=[]
            for face_index,face in enumerate(faces):
                try:
                    candidates=ray._support_hits(face,line,0.,sample.solver.ray_limit)
                except RuntimeError as exc:
                    failures.append(dict(face_index=face_index,error=str(exc)))
                    continue
                for parameter,_,u,v in candidates:
                    if parameter<=1e-7:continue
                    hit_point,hit_normal=_normal(face,BRepAdaptor_Surface(face),u,v)
                    exact_hits.append(dict(parameter=parameter,face_index=face_index,uv=[u,v],
                        uv_state=names.get(BRepClass_FaceClassifier(face,gp_Pnt2d(u,v),1e-7).State(),'unknown'),
                        outward_dot_direction=float(np.dot(hit_normal,vector)),
                        surface_ray_residual=float(np.linalg.norm(np.asarray(hit_point.Coord())-(start+parameter*vector)))))
            probe['rays'].append(dict(origin=start.tolist(),direction=vector.tolist(),
                native_hits=sorted(native_hits,key=lambda h:h['parameter']),
                independent_support_hits=sorted(exact_hits,key=lambda h:h['parameter']),support_failures=failures))
        result['cross_check']=probe
        result['original_brep_identical']=_brep_digest(solid)==signature['solid_brep_sha256']
    if args.solve_selected_point:
        from caelab_prep.reconstruction.cad.support_classification import CLASSIFICATION_METHOD
        selected=MedialTransitionSampler(solid,a,b,groups,input_sha256=plan['source_sha256'],
            distance_method=plan['distance_method'],solid_classification_method=CLASSIFICATION_METHOD,
            checkpoint_directory=args.output/'transition-points')
        try:
            solved=selected.point(args.s,args.t)
            distances=[float(np.linalg.norm(solved-project(solved))) for project in selected.projectors]
            result['selected_point']=dict(position=solved.tolist(),distances=distances,balance_error=abs(distances[0]-distances[1]),
                native_solid_state=classify(solved),point_fingerprint=selected.signature,
                solved_points=selected.solved_points,promotions=selected.classifier.promotions,rechecks=selected.classifier.rechecks,
                scope='One fresh schema5 anchor; old schema4 points were not loaded; no surface fitting')
            result['new_points']=selected.solved_points
            result['scope']='Original normal interval inspection plus one fresh schema5 point; no surface fitting'
        finally:
            selected.save()
        result['original_brep_identical']=_brep_digest(solid)==signature['solid_brep_sha256']
    if args.support_recheck:
        import inspect
        from caelab_prep.reconstruction.cad.support_classification import SupportRayClassifier, CLASSIFICATION_METHOD
        if not positive:
            raise ValueError('There is no initial interval to recheck')
        witness=anchor+positive[0]/2*direction
        classifier=SupportRayClassifier(solid)
        classifier.Perform(gp_Pnt(*map(float,witness)),1e-7)
        result['selected_classification']=dict(method=CLASSIFICATION_METHOD,
            class_sha256=hashlib.sha256(inspect.getsource(SupportRayClassifier).encode()).hexdigest(),
            position=witness.tolist(),state=names.get(classifier.State(),'unknown'),evidence=classifier.last_evidence,
            promotions=classifier.promotions,rechecks=classifier.rechecks)
        result['original_brep_identical']=_brep_digest(solid)==signature['solid_brep_sha256']
    (args.output/'observations.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--previous',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--python',type=Path)
    parser.add_argument('--s',type=float,required=True)
    parser.add_argument('--t',type=float,required=True)
    parser.add_argument('--worker',action='store_true')
    parser.add_argument('--cross-check',action='store_true')
    parser.add_argument('--support-recheck',action='store_true')
    parser.add_argument('--solve-selected-point',action='store_true')
    args=parser.parse_args()
    if args.worker:worker(args)
    else:
        from inspect_partition_error_faces import run
        extra=['--s',args.s,'--t',args.t]
        if args.cross_check:extra.append('--cross-check')
        if args.support_recheck:extra.append('--support-recheck')
        if args.solve_selected_point:extra.append('--solve-selected-point')
        run(args,worker_script=__file__,worker_arguments=extra)
