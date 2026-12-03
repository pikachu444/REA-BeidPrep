"""Read-only fit/error/nearest-original-face analysis of saved group point grids."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time


def inspect_group_fit(request,solid,folder,support_groups=None):
    import numpy as np
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
    from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopAbs import TopAbs_EDGE,TopAbs_VERTEX,TopAbs_IN,TopAbs_ON
    from OCC.Core.gp import gp_Pnt
    from caelab_prep.reconstruction.cad.io import read_shape,write_brep
    from caelab_prep.reconstruction.cad.midsurface import _faces,_check_deadline
    from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
    from caelab_prep.reconstruction.cad.fit_checkpoint import MedialPointCheckpoint,point_fingerprint,point_fingerprints_match
    from caelab_prep.reconstruction.cad.trimmed_grid import OriginalTrimGrid
    from caelab_prep.reconstruction.cad.normal_medial import NormalMedialSolver
    started=time.monotonic();deadline=started+request['timeout']-3
    def check():_check_deadline(deadline,None)
    def save(name,value):(folder/name).write_text(json.dumps(value,indent=2)+'\n')
    directory=Path(request['audit_checkpoint']);manifest=json.loads((directory/'checkpoint.json').read_text())
    signature=manifest['fingerprint']
    if signature.get('pair_indices')!=[request['face_a'],request['face_b']]:
        raise ValueError('Requested original anchor pair does not match the interpolation audit seed')
    faces=_faces(solid)
    if request.get('support_groups') and support_groups is None:
        raise ValueError('Explicit support groups must be validated before interpolation auditing')
    if support_groups is not None:
        ordered=[[next((i for i,face in enumerate(faces) if face.IsSame(target)),None)
                  for target in group] for group in support_groups]
        if ordered!=signature['support_group_indices']:
            raise ValueError('Requested original support groups do not match the interpolation audit seed')
    groups=tuple(tuple(faces[index] for index in side) for side in signature['support_group_indices'])
    a,b=[faces[index] for index in signature['pair_indices']]
    expected=point_fingerprint(solid,a,b,signature['point_tolerance'],signature['parameter_bounds'],
        input_sha256=request['source_sha256'],support_groups=groups,group_point_method=signature['group_point_method'])
    if not point_fingerprints_match(signature, expected):
        raise ValueError('Saved points require matching original geometry and a compatible point algorithm')
    checkpoint=MedialPointCheckpoint(directory,expected);saved=checkpoint.load()
    if saved is None:raise ValueError('Saved points did not pass their checksum and format checks')
    u,v,cache=saved
    if len(cache)!=len(u)*len(v):raise ValueError('This interpolation audit requires a completed point grid')
    fitted=read_shape(request['inspect_fitted_support']);surface=BRep_Tool.Surface(_faces(fitted)[0])
    projectors=[FaceGroupProjector(group) for group in groups]
    owners={}
    for index in set(sum(signature['support_group_indices'],[])):
        shapes=[faces[index]]
        for kind in (TopAbs_EDGE,TopAbs_VERTEX):
            iterator=TopExp_Explorer(faces[index],kind)
            while iterator.More():shapes.append(iterator.Current());iterator.Next()
        for shape in shapes:
            bucket=owners.setdefault(shape.HashCode(2147483647),[])
            existing=next((item for item in bucket if item[0].IsSame(shape)),None)
            if existing is not None:existing[1].add(index)
            else:bucket.append((shape,{index}))
    def distances(point):
        values=[];labels=[]
        for projector,side in zip(projectors,signature['support_group_indices']):
            closest=projector(point);values.append(float(np.linalg.norm(point-closest)))
            support=projector.query.SupportOnShape2(1)
            attached=set()
            for candidate,indices in owners.get(support.HashCode(2147483647),[]):
                if candidate.IsSame(support):attached.update(indices)
            attached&=set(side)
            if not attached:raise ValueError('A native nearest support cannot be mapped to its original source faces')
            labels.append(sorted(attached))
        return values,labels
    classifier=BRepClass3d_SolidClassifier();classifier.Load(solid)
    def inside(point):
        classifier.Perform(gp_Pnt(*point),1e-7)
        return classifier.State() in (TopAbs_IN,TopAbs_ON)
    write_brep(solid,folder/'audit-original-before.brep')
    points=np.array([[cache[float(x),float(y)][0] for y in v] for x in u])
    node_errors=np.empty((len(u),len(v)));node_labels=[];node_inside=[]
    for i,row in enumerate(points):
        labels=[];states=[]
        for j,point in enumerate(row):
            check();ds,ids=distances(point)
            node_errors[i,j]=abs(ds[0]-ds[1]);labels.append(ids);states.append(inside(point))
        node_labels.append(labels);node_inside.append(states)
    transitions=np.zeros((len(u)-1,len(v)-1),dtype=bool)
    for i in range(len(u)-1):
        for j in range(len(v)-1):
            labels=[tuple(tuple(side) for side in node_labels[x][y]) for x,y in ((i,j),(i+1,j),(i,j+1),(i+1,j+1))]
            transitions[i,j]=len(set(labels))>1
    np.savez_compressed(folder/'node-audit.npz',u_values=u,v_values=v,medial_points=points,balance_errors=node_errors,
                        inside=np.asarray(node_inside),transition_cells=transitions)
    save('node-labels.json',node_labels)
    probes=set()
    for x in (u[:-1]+u[1:])/2:
        for y in v[np.unique(np.linspace(0,len(v)-1,min(7,len(v))).astype(int))]:probes.add((float(x),float(y)))
    for y in (v[:-1]+v[1:])/2:
        for x in u[np.unique(np.linspace(0,len(u)-1,min(7,len(u))).astype(int))]:probes.add((float(x),float(y)))
    probes.update((float(x),float(y)) for x in (np.arange(19)+.5)/19 for y in (np.arange(19)+.5)/19)
    records=[]
    for x,y in sorted(probes):
        check();point=np.asarray(surface.Value(x,y).Coord());ds,labels=distances(point)
        i=int(np.clip(np.searchsorted(u,x)-1,0,len(u)-2));j=int(np.clip(np.searchsorted(v,y)-1,0,len(v)-2))
        records.append(dict(uv=[x,y],position=point.tolist(),balance_error=abs(ds[0]-ds[1]),distances=ds,
                            nearest_original_faces=labels,inside=inside(point),cell=[i,j],transition_cell=bool(transitions[i,j])))
    save('fit-probes.json',records)
    failures=[row for row in records if row['inside'] and row['balance_error']>1e-4]
    worst=sorted((row for row in records if row['inside']),key=lambda row:row['balance_error'],reverse=True)[:12]
    grid=OriginalTrimGrid(a);solver=NormalMedialSolver(solid,a,groups,signature['point_tolerance'],check)
    comparisons=[]
    for row in worst:
        check();x,y=row['uv'];centre,thickness=solver(*grid(x,y));ds,labels=distances(centre)
        # Check selected worst fit/root points against each original face,
        # independently of the compound query's support selection.
        independent=[]
        for point in (row['position'],centre):
            vertex=BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Vertex()
            values=[]
            for side in signature['support_group_indices']:
                choices=[]
                for index in side:
                    query=BRepExtrema_DistShapeShape(vertex,faces[index])
                    if not query.IsDone():raise ValueError('Independent original face distance failed')
                    choices.append((query.Value(),index))
                values.append(min(choices))
            independent.append(values)
        comparisons.append(dict(**row,direct_root=centre.tolist(),direct_root_thickness=thickness,
            direct_root_balance_error=abs(ds[0]-ds[1]),direct_root_inside=inside(centre),direct_root_nearest_faces=labels,
            fit_to_root_distance=float(np.linalg.norm(centre-row['position'])),independent_per_face=independent))
        save('worst-fit-vs-root.json',comparisons)
    write_brep(solid,folder/'audit-original-after.brep')
    summary=dict(status='completed',seconds=time.monotonic()-started,grid=[len(u),len(v)],node_count=len(cache),
        maximum_node_balance_error=float(np.max(node_errors)),node_outside_count=sum(not state for row in node_inside for state in row),
        transition_cells=int(transitions.sum()),cell_count=int(transitions.size),probe_count=len(records),
        inside_probes=sum(row['inside'] for row in records),failed_inside_probes=len(failures),
        failed_in_transition_cells=sum(row['transition_cell'] for row in failures),
        maximum_fit_balance_error=max(row['balance_error'] for row in records if row['inside']),
        maximum_error_outside_detected_transition_cells=max((row['balance_error'] for row in records if row['inside'] and not row['transition_cell']),default=None),
        original_brep_identical=(folder/'audit-original-before.brep').read_bytes()==(folder/'audit-original-after.brep').read_bytes(),
        checkpoint_payload_sha256=manifest['payload_sha256'],fitted_support_sha256=hashlib.sha256(Path(request['inspect_fitted_support']).read_bytes()).hexdigest(),
        scope='Finite saved-node and interpolation probes; node-label cells bound sampled transitions, not exact transition curves or a global smoothness proof')
    save('fit-audit-result.json',summary)
    save('worker-result.json',summary)
