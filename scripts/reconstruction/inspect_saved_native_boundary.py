#!/usr/bin/env python3
"""Read a saved normal row and distinguish native edge/pcurve distance supports."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]


def worker(previous,output):
    sys.path.insert(0,str(ROOT/'src'))
    import numpy as np
    from scipy.optimize import minimize_scalar
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.BRepClass import BRepClass_FaceClassifier
    from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCC.Core.TopAbs import TopAbs_FACE,TopAbs_EDGE,TopAbs_VERTEX,TopAbs_IN,TopAbs_ON,TopAbs_OUT
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    from OCC.Core.gp import gp_Pnt,gp_Pnt2d
    from caelab_prep.reconstruction.cad.io import read_shape
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.fit_checkpoint import _brep_digest
    from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector

    request=json.loads((previous/'request.json').read_text())
    original_work=Path(request['command'][request['command'].index('--previous')+1])
    original_request=json.loads((original_work/'request.json').read_text())
    signature=json.loads((previous/'transition-points/checkpoint.json').read_text())['fingerprint']
    if signature['pair_indices'] != [original_request['face_a'],original_request['face_b']]:
        raise ValueError('Saved row and original requested anchors differ')
    source=Path(original_request['source'])
    if hashlib.sha256(source.read_bytes()).hexdigest()!=original_request['source_sha256']:
        raise ValueError('Original input bytes changed')
    solid=read_shape(source)
    faces=_faces(solid)
    if _brep_digest(solid)!=signature['solid_brep_sha256']:
        raise ValueError('Saved row and original CAD differ')
    rows=json.loads((previous/'observations.json').read_text())['observations']
    names={TopAbs_FACE:'face',TopAbs_EDGE:'edge',TopAbs_VERTEX:'vertex'}
    states={TopAbs_IN:'inside',TopAbs_ON:'on',TopAbs_OUT:'outside'}
    observations=[]
    for face_index in signature['pair_indices']:
        face=faces[face_index]
        surface=BRep_Tool.Surface(face)
        projector=FaceGroupProjector((face,))
        edges=[]
        it=TopExp_Explorer(face,TopAbs_EDGE)
        while it.More():
            edge=topods.Edge(it.Current());it.Next()
            if not any(edge.IsSame(old) for old in edges):edges.append(edge)
        for row in rows:
            s,t=row['source_st']
            if s not in (0.,.0005,.001,.0095,.01,1/96,.011,.012):continue
            xyz=np.asarray(row['position']);point=gp_Pnt(*map(float,xyz))
            native=projector(xyz)
            support=projector.query.SupportOnShape2(1)
            record=dict(original_face=face_index,source_st=[s,t],native_kind=names[support.ShapeType()],
                        native_distance=float(np.linalg.norm(xyz-native)),native_nearest=native.tolist())
            interior=GeomAPI_ProjectPointOnSurf(point,surface)
            if interior.NbPoints():
                uv=interior.LowerDistanceParameters()
                record['support_projection']=dict(uv=list(uv),distance=interior.LowerDistance(),
                    classification=states.get(BRepClass_FaceClassifier(face,gp_Pnt2d(*uv),BRep_Tool.Tolerance(face)).State(),'unknown'))
            if support.ShapeType()==TopAbs_EDGE:
                edge=topods.Edge(support)
                index=next(i for i,e in enumerate(edges) if e.IsSame(edge))
                parameter=projector.query.ParOnEdgeS2(1)
                pc,first,last=BRep_Tool.CurveOnSurface(edge,face)
                curve=BRepAdaptor_Curve(edge)
                uv=pc.Value(parameter).Coord();on_surface=surface.Value(*uv)
                record['native_edge']=dict(local_index=index,parameter=parameter,range=[first,last],
                    tolerance=BRep_Tool.Tolerance(edge),same_parameter=BRep_Tool.SameParameter(edge),
                    same_range=BRep_Tool.SameRange(edge),curve_pcurve_gap=curve.Value(parameter).Distance(on_surface),
                    pcurve_position=list(on_surface.Coord()),pcurve_same_parameter_distance=point.Distance(on_surface))
                # A separate numeric diagnostic of this original surface-bound
                # pcurve, not an accepted projector and not a CAD repair.
                def squared(q):return point.SquareDistance(surface.Value(*pc.Value(float(q)).Coord()))
                grid=np.linspace(first,last,101);values=np.array([squared(q) for q in grid]);k=int(np.argmin(values))
                lo,hi=grid[max(0,k-1)],grid[min(len(grid)-1,k+1)]
                result=minimize_scalar(squared,bounds=(lo,hi),method='bounded',options={'xatol':1e-13})
                candidates=[(squared(first),first),(squared(last),last),(float(result.fun),float(result.x))]
                distance,param=min(candidates)
                record['pcurve_local_minimum']=dict(distance=float(np.sqrt(distance)),parameter=param,
                    sampled_bracket=[float(lo),float(hi)],status=bool(result.success),
                    scope='Sample-selected local scalar minimization, not a global extremum guarantee')
            observations.append(record)
    result=dict(original_brep_identical=_brep_digest(solid)==signature['solid_brep_sha256'],
        new_points=0,native_fits=0,scope='Saved positions on one normal row and two unchanged original faces only',observations=observations)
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
