"""Map measured wall thickness on each exact CAD support surface.

The sampled field is interpolated in surface coordinates. No nearest-value
fill or extrapolation silently supplies an unmeasured thickness.
"""
from __future__ import annotations
from collections import defaultdict
import numpy as np


def validate_field(field, *, source_sha256, length_unit):
    if not isinstance(field,dict) or field.get('schema')!=1:
        raise ValueError('Unknown CAD thickness field schema.')
    if field.get('state')!='current' or field.get('geometry_sha256')!=source_sha256:
        raise ValueError('CAD thickness field belongs to different or edited geometry.')
    if field.get('coordinate_space')!='cad' or field.get('length_unit')!=length_unit:
        raise ValueError('CAD thickness samples must use the current CAD coordinate unit.')
    records=field.get('faces',[])
    if not isinstance(records,list):raise ValueError('CAD thickness face records must be a list.')
    identities=set();constant_faces=set()
    for record in records:
        if not isinstance(record,dict) or type(record.get('face_id')) is not int or record['face_id']<0 or record['face_id'] in identities:
            raise ValueError('CAD thickness face records need unique native face identities.')
        identities.add(record['face_id'])
        if record.get('value_kind','samples') not in {'constant','samples'}:raise ValueError('Unknown CAD thickness field value kind.')
        if record.get('value_kind')=='constant':
            value=record.get('thickness')
            if not isinstance(value,(int,float)) or isinstance(value,bool) or not np.isfinite(value) or value<=0 or not record.get('value_method'):
                raise ValueError('An exact constant thickness needs a positive value and its geometric method.')
            constant_faces.add(record['face_id'])
    if any(record.get('periodic') and record.get('value_kind')!='constant' for record in records):
        raise ValueError('Periodic thickness fields require a seam-aware interpolation contract.')
    samples=field.get('samples')
    if not isinstance(samples,list) or (not samples and not constant_faces):raise ValueError('CAD thickness field has no measured values.')
    for sample in samples:
        if not isinstance(sample,dict) or type(sample.get('face_id')) is not int or sample['face_id']<0:
            raise ValueError('Thickness samples need native zero-based face identities.')
        if sample['face_id'] in constant_faces:raise ValueError('A CAD face cannot declare both sampled and exact constant thickness.')
        position=np.asarray(sample.get('position'),float);thickness=sample.get('thickness')
        if position.shape!=(3,) or not np.isfinite(position).all() or not isinstance(thickness,(float,int)) or isinstance(thickness,bool) or not np.isfinite(thickness) or thickness<=0:
            raise ValueError('Thickness samples require finite coordinates and positive thickness.')
    return field


def interpolate_face(surface,samples,queries,reference_xyz,reference_uv):
    """Return positive element-centre values, with NaNs outside sample coverage."""
    from ..application.storage import require_memory
    require_memory(len(reference_xyz)*64+len(samples)*1024+len(queries)*192,
                   label='CAD thickness projection and surface interpolation')
    from scipy.spatial import cKDTree,QhullError
    from scipy.interpolate import LinearNDInterpolator
    from .surface_geometry import surface_projection
    reference_xyz=np.asarray(reference_xyz,float);reference_uv=np.asarray(reference_uv,float)
    positions=np.array([row['position'] for row in samples],float)
    values=np.array([row['thickness'] for row in samples],float)
    query=np.asarray(queries,float).reshape(-1,3)
    tolerance=max(np.ptp(reference_xyz,axis=0).max()*1e-8,1e-11)
    tree=cKDTree(reference_xyz)
    if all('uv' in sample for sample in samples):
        uv=np.asarray([sample['uv'] for sample in samples],float)
        if uv.shape!=(len(samples),2) or not np.isfinite(uv).all():raise ValueError('Invalid CAD thickness surface parameters.')
        projected=np.array([tuple(surface.Value(float(u),float(v))) for u,v in uv])
    else:
        projected,uv=surface_projection(surface,positions,reference_uv[tree.query(positions)[1]],tolerance=tolerance*.01)
    if np.max(np.linalg.norm(projected-positions,axis=1))>tolerance:
        raise ValueError('Thickness samples are not on the stated CAD support surface.')
    _,query_uv=surface_projection(surface,query,reference_uv[tree.query(query)[1]],tolerance=tolerance*.01)
    span=np.ptp(uv,axis=0)
    if np.any(span<=np.finfo(float).eps):raise ValueError('Thickness samples do not span a surface region.')
    origin=uv.min(axis=0);uv=(uv-origin)/span;query_uv=(query_uv-origin)/span
    unique={}
    for point,value in zip(uv,values):
        key=tuple(np.round(point,12))
        if key in unique and not np.isclose(unique[key],value,rtol=1e-8,atol=1e-12):
            raise ValueError('Conflicting thickness samples share a surface location.')
        unique[key]=float(value)
    if len(unique)<3:raise ValueError('At least three noncollinear thickness samples are required.')
    try:
        interpolator=LinearNDInterpolator(np.array(list(unique)),np.array(list(unique.values())),fill_value=np.nan)
        output=np.asarray(interpolator(query_uv),float)
    except QhullError as exc:raise ValueError('Thickness samples do not form a valid surface triangulation.') from exc
    if np.any(np.isfinite(output)&(output<=0)):raise ValueError('Thickness interpolation produced a non-positive value.')
    return output


def map_mesh_thickness(geometry,field,points,triangles,triangle_faces,quads,quad_faces,
                       reference_points,reference_triangles,reference_faces,reference_uv):
    """Evaluate every selected shell centroid and retain explicit coverage gaps."""
    from ..application.storage import require_memory,ResourceCapacityError
    require_memory((len(triangles)+len(quads))*256+len(reference_triangles)*128+len(field['samples'])*128,
                   label='CAD thickness mesh mapping inventory')
    samples=defaultdict(list);references=defaultdict(list);destinations=defaultdict(list)
    constants={record['face_id']:record for record in field.get('faces',[]) if record.get('value_kind')=='constant'}
    for sample in field['samples']:samples[sample['face_id']].append(sample)
    for index,face in enumerate(reference_faces):references[face].append(index)
    for kind,cells,faces in (('triangle',triangles,triangle_faces),('quad',quads,quad_faces)):
        for index,(cell,face) in enumerate(zip(cells,faces)):destinations[int(face)].append((kind,index,cell))
    arrays={'triangle':np.full(len(triangles),np.nan),'quad':np.full(len(quads),np.nan)};diagnostics={}
    for face,rows in destinations.items():
        records=samples[face];diagnostic={'sample_count':len(records),'element_count':len(rows)}
        try:
            if face in constants:
                record=constants[face];value=float(record['thickness'])
                for kind,index,_ in rows:arrays[kind][index]=value
                diagnostic.update(missing_elements=0,adoptable=True,minimum=value,maximum=value,value_kind='constant',value_method=record['value_method'])
                diagnostics[str(face)]=diagnostic
                continue
            if not records:raise ValueError('No thickness samples cover this CAD face.')
            source=references[face]
            require_memory(len(source)*144+len(rows)*64+len(records)*128,label='CAD thickness face working arrays')
            xyz=np.asarray(reference_points)[np.asarray(reference_triangles)[source]].reshape(-1,3)
            uv=np.asarray(reference_uv)[source].reshape(-1,2)
            values=interpolate_face(geometry.faces[face].surf,records,np.array([points[cell].mean(axis=0) for _,_,cell in rows]),xyz,uv)
            for (kind,index,_),value in zip(rows,values):arrays[kind][index]=value
            missing=int(np.isnan(values).sum());diagnostic.update(missing_elements=missing,adoptable=missing==0)
            if missing:diagnostic['reason']='Element centres lie outside measured thickness sample coverage.'
            if np.isfinite(values).any():diagnostic.update(minimum=float(np.nanmin(values)),maximum=float(np.nanmax(values)))
        except ResourceCapacityError:raise
        except ValueError as exc:diagnostic.update(missing_elements=len(rows),adoptable=False,reason=str(exc))
        diagnostics[str(face)]=diagnostic
    return arrays,{'method':'piecewise-linear-in-exact-surface-parameters','evaluation':'element-centroid',
        'extrapolation':False,'adoptable':all(row['adoptable'] for row in diagnostics.values()),
        'source_coverage_verified':bool(field.get('coverage_verified',False)),'faces':diagnostics}
