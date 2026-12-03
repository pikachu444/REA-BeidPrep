"""A local original-face transition split, using verified global point evidence.

The output is a two-patch experiment on an explicit source-parameter subdomain,
not a replacement for an incomplete whole-source or whole-solid extraction.
"""
from __future__ import annotations

import json
from pathlib import Path
import time


def inspect_group_split(request,solid,folder,support_groups=None):
    import numpy as np
    from scipy.optimize import brentq
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace,BRepBuilderAPI_Sewing
    from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON
    from OCC.Core.gp import gp_Pnt
    from caelab_prep.reconstruction.cad.io import write_brep
    from caelab_prep.reconstruction.cad.midsurface import _faces,_check_deadline
    from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
    from caelab_prep.reconstruction.cad.fit_checkpoint import MedialPointCheckpoint,point_fingerprint,point_fingerprints_match
    from caelab_prep.reconstruction.cad.normal_medial import NormalMedialSolver
    from caelab_prep.reconstruction.cad.trimmed_grid import OriginalTrimGrid
    from caelab_prep.reconstruction.cad.freeform import _tensor_surface,_trim_medial_surface,_boundary_samples
    from caelab_prep.reconstruction.cad.audit import surface_samples,surface_area,topology_summary
    started=time.monotonic();deadline=started+request['timeout']-3
    def check():_check_deadline(deadline,None)
    def save(name,value):(folder/name).write_text(json.dumps(value,indent=2)+'\n')
    seed=Path(request['audit_checkpoint']);manifest=json.loads((seed/'checkpoint.json').read_text());signature=manifest['fingerprint']
    if signature.get('pair_indices')!=[request['face_a'],request['face_b']]:
        raise ValueError('Requested original anchor pair does not match the split seed')
    faces=_faces(solid);groups=tuple(tuple(faces[index] for index in side) for side in signature['support_group_indices'])
    if request.get('support_groups') and support_groups is None:
        raise ValueError('Explicit support groups must be validated before split sampling')
    if support_groups is not None:
        ordered=[[next((i for i,face in enumerate(faces) if face.IsSame(target)),None)
                  for target in group] for group in support_groups]
        if ordered!=signature['support_group_indices']:
            raise ValueError('Requested original support groups do not match the split seed')
    a,b=[faces[index] for index in signature['pair_indices']]
    expected=point_fingerprint(solid,a,b,signature['point_tolerance'],signature['parameter_bounds'],
         input_sha256=request['source_sha256'],support_groups=groups,group_point_method=signature['group_point_method'])
    if not point_fingerprints_match(signature, expected):
        raise ValueError('Split experiment requires matching original geometry and a compatible point algorithm')
    cached=MedialPointCheckpoint(seed,expected).load()
    if cached is None:raise ValueError('The seed point checkpoint did not validate')
    original_u,original_v,cache=cached;seed_count=len(cache);seed_keys=set(cache);reused=set()
    s0,s1,t0,t1=request['split_domain'];split_index=request['split_face']
    if not (0<=s0<s1<=1 and 0<=t0<t1<=1):raise ValueError('Split domain must be inside the original unit parameter square')
    if split_index not in signature['support_group_indices'][1]:raise ValueError('Split face must belong to the original opposing group')
    rest=tuple(faces[index] for index in signature['support_group_indices'][1] if index!=split_index)
    if not rest:raise ValueError('A split requires competing original opposing faces')
    selected=FaceGroupProjector((faces[split_index],));other=FaceGroupProjector(rest)
    projectors=[FaceGroupProjector(group) for group in groups]
    grid=OriginalTrimGrid(a);solver=NormalMedialSolver(solid,a,groups,signature['point_tolerance'],check)
    split_fingerprint=dict(expected,point_usage='local_split_diagnostic',
                           split_face=split_index,split_domain=request['split_domain'])
    resumed_count=0
    if request.get('resume_split_checkpoint'):
        previous=MedialPointCheckpoint(Path(request['resume_split_checkpoint']),split_fingerprint)
        loaded=previous.load()
        if loaded is None:
            raise ValueError('Split checkpoint did not validate: '+previous.state)
        resumed=loaded[2]
        for key,value in resumed.items():
            if key in cache and (not np.array_equal(value[0],cache[key][0]) or value[1]!=cache[key][1]):
                raise ValueError('Split checkpoint conflicts with verified original-grid points')
        cache.update(resumed);resumed_count=len(resumed)
    initial_count=len(cache);initial_keys=set(cache);used=set()
    storage=MedialPointCheckpoint(folder/'split-point-checkpoint',split_fingerprint)
    saved_at=time.monotonic()
    def persist():
        nonlocal saved_at
        # This scattered diagnostic cache is explicitly a different usage
        # fingerprint; its union coordinates are not an automatic fit plan.
        storage.save(np.array(sorted({key[0] for key in cache})),np.array(sorted({key[1] for key in cache})),cache)
        saved_at=time.monotonic()
    def point(s,t):
        check();key=float(s),float(t)
        if key in seed_keys:reused.add(key)
        if key in initial_keys:used.add(key)
        if key not in cache:
            xyz,thickness=solver(*grid(*key));cache[key]=(xyz,thickness,True)
            if time.monotonic()-saved_at>5:persist()
        return cache[key][0]
    def difference(s,t):
        xyz=point(s,t)
        return float(np.linalg.norm(xyz-other(xyz))-np.linalg.norm(xyz-selected(xyz)))
    classifier=BRepClass3d_SolidClassifier();classifier.Load(solid)
    def audit(shape,count=31):
        records={}
        for name,positions in [('interior',surface_samples(shape,count)),('boundary',_boundary_samples(shape,101))]:
            errors=[];outside=0
            for position in positions:
                check();xyz=np.asarray(position.Coord());ds=[float(np.linalg.norm(xyz-project(xyz))) for project in projectors]
                errors.append(abs(ds[0]-ds[1]));classifier.Perform(position,1e-7)
                outside+=classifier.State() not in (TopAbs_IN,TopAbs_ON)
            records[name]=dict(samples=len(errors),maximum_balance_error=max(errors,default=None),
                               above_tolerance=sum(error>1e-4 for error in errors),outside_count=outside)
        return records
    write_brep(solid,folder/'original-before.brep')
    try:
        v=np.unique(np.concatenate(([t0],original_v[(original_v>t0)&(original_v<t1)],[t1])))
        if len(v)<5:v=np.linspace(t0,t1,5)
        seams=[]
        for t in v:
            left,right=difference(s0,t),difference(s1,t)
            if left>=0 or right<=0:raise ValueError('The selected local domain does not bracket the same original-face transition')
            s=brentq(lambda x:difference(x,t),s0,s1,xtol=1e-10,maxiter=60)
            xyz=point(s,t);seams.append(dict(uv=[float(s),float(t)],position=xyz.tolist(),competing_distance_difference=difference(s,t)))
            save('transition-rows.json',seams)
        # Measure the directional tangent on both sides of the central native
        # transition. These are finite differences, not a smoothness theorem.
        middle=len(v)//2;t=float(v[middle]);s=seams[middle]['uv'][0];p0=point(s,t)
        derivative_rows=[]
        for h in (1e-3,5e-4,2.5e-4,1.25e-4):
            left=(p0-point(s-h,t))/h;right=(point(s+h,t)-p0)/h
            derivative_rows.append(dict(h=h,left=left.tolist(),right=right.tolist(),difference_norm=float(np.linalg.norm(left-right))))
        save('transition-directional-derivatives.json',dict(uv=[s,t],rows=derivative_rows))
        parameters=np.linspace(0.,1.,13);t_parameters=(v-t0)/(t1-t0);surfaces=[];patches=[]
        for side in (0,1):
            nodes=[]
            for r in parameters:
                nodes.append([point(s0+(row['uv'][0]-s0)*r if side==0 else row['uv'][0]+(s1-row['uv'][0])*r,t)
                              for row,t in zip(seams,v)])
            values=np.asarray(nodes);np.savez_compressed(folder/f'patch-{side}-nodes.npz',r_values=parameters,t_values=t_parameters,points=values)
            surface=_tensor_surface(parameters,t_parameters,values);surfaces.append(surface)
            face=BRepBuilderAPI_MakeFace(surface,1e-7).Face();write_brep(face,folder/f'patch-{side}-untrimmed.brep')
            measurements=audit(face);save(f'patch-{side}-untrimmed-audit.json',measurements)
            if any(row['above_tolerance'] or row['outside_count'] for row in measurements.values()):
                raise ValueError('Local split patch still fails distance or original-solid containment checks')
            trimmed=_trim_medial_surface(surface,solid);write_brep(trimmed,folder/f'patch-{side}-trimmed.brep')
            measurements=audit(trimmed);save(f'patch-{side}-trimmed-audit.json',measurements)
            if not BRepCheck_Analyzer(trimmed).IsValid() or any(row['above_tolerance'] or row['outside_count'] for row in measurements.values()):
                raise ValueError('Local split patch failed its actual trimmed BREP audit')
            patches.extend(_faces(trimmed))
        seam_distances=[surfaces[0].Value(1.,float(t)).Distance(surfaces[1].Value(0.,float(t))) for t in np.linspace(0,1,201)]
        join=BRepBuilderAPI_Sewing(1e-6)
        for face in patches:join.Add(face)
        join.Perform();result=join.SewedShape();write_brep(result,folder/'joined-local-patches.brep')
        final_audit=audit(result,51)
        write_brep(solid,folder/'original-after.brep')
        topology=topology_summary(result);valid=BRepCheck_Analyzer(result).IsValid()
        passed=(valid and max(seam_distances)<=1e-6 and topology['components_by_shared_edges']==1
                and topology['face_count']==2 and topology['edge_counts']['branch_interface']==0
                and all(not row['above_tolerance'] and not row['outside_count'] for row in final_audit.values()))
        save('split-result.json',dict(status='local_candidate' if passed else 'local_unaccepted',source_parameter_domain=request['split_domain'],
            split_face=split_index,patch_nodes=[13,len(v)],seam_rows=len(v),shared_curve_samples=201,
            maximum_shared_curve_gap=max(seam_distances),topology=topology,
            area=surface_area(result),valid=valid,final_audit=final_audit,
            seed_points=seed_count,reused_seed_points=len(reused),resumed_split_points=resumed_count,
            reused_points=len(used),new_solved_points=len(cache)-initial_count,
            original_brep_identical=(folder/'original-before.brep').read_bytes()==(folder/'original-after.brep').read_bytes(),
            seconds=time.monotonic()-started,scope='Two local patches around one original-face transition only; not whole face82 or whole duct coverage'))
        save('worker-result.json',json.loads((folder/'split-result.json').read_text()))
    finally:
        persist()
