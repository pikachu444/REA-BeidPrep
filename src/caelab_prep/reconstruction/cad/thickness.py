"""Portable spatial shell-thickness fields tied to an exact CAD BREP revision."""
from __future__ import annotations

import math
import numpy as np


def planar_variable_supports(source_faces, middle_face):
    """Return two nonparallel plane supports when the output is their bisector."""
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
    from OCC.Core.GeomAbs import GeomAbs_Plane
    middle=BRepAdaptor_Surface(middle_face)
    if middle.GetType()!=GeomAbs_Plane:return None
    groups=[]
    for face in source_faces:
        adaptor=BRepAdaptor_Surface(face)
        if adaptor.GetType()!=GeomAbs_Plane:return None
        plane=adaptor.Plane();normal=np.asarray(plane.Axis().Direction().Coord())
        if not any(abs(float(np.dot(normal,np.asarray(old.Axis().Direction().Coord()))))>1-1e-12 and old.Distance(plane.Location())<1e-7 for old,_ in groups):
            groups.append((plane,face))
    if len(groups)!=2:return None
    first,second=[item[0] for item in groups]
    n1=np.asarray(first.Axis().Direction().Coord());n2=np.asarray(second.Axis().Direction().Coord())
    if abs(float(np.dot(n1,n2)))>1-1e-12:return None
    target=middle.Plane();point=np.asarray(target.Location().Coord());normal=np.asarray(target.Axis().Direction().Coord())
    d1=float(np.dot(n1,point-np.asarray(first.Location().Coord())));d2=float(np.dot(n2,point-np.asarray(second.Location().Coord())))
    for sign in (-1,1):
        candidate=n1-sign*n2;length=float(np.linalg.norm(candidate))
        if length>1e-12 and abs(float(np.dot(candidate/length,normal)))>1-1e-12 and abs(d1-sign*d2)/length<1e-7:
            return tuple(item[1] for item in groups)
    return None


def analytic_constant_thickness(source_faces, middle_face):
    """Prove a constant gap for parallel/concentric analytic support pairs.

    A sampled median is deliberately insufficient here. Both source supports
    and the output support must have the same analytic family, two distinct
    source levels, and the exact middle level within kernel tolerance.
    """
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
    from OCC.Core.GeomAbs import (
        GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone,
        GeomAbs_Sphere, GeomAbs_Torus,
    )
    if len(source_faces) < 2:
        return None
    supports = [BRepAdaptor_Surface(face) for face in source_faces]
    middle = BRepAdaptor_Surface(middle_face)
    kind = middle.GetType()
    if any(s.GetType() != kind for s in supports):
        return None

    def xyz(point):
        return np.asarray(point.Coord(), dtype=float)

    def same_direction(a, b, *, oriented=False):
        dot = float(np.dot(xyz(a), xyz(b)))
        return (dot if oriented else abs(dot)) >= 1 - 1e-12

    scale = 1.
    factor = 1.
    if kind == GeomAbs_Plane:
        objects = [s.Plane() for s in supports] + [middle.Plane()]
        axis = objects[0].Axis().Direction()
        if not all(same_direction(s.Axis().Direction(), axis) for s in objects):
            return None
        origin = xyz(objects[0].Location())
        levels = [float(np.dot(xyz(s.Location()) - origin, xyz(axis))) for s in objects]
        method = 'exact parallel plane support spacing'
    elif kind in (GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Torus):
        getter = {GeomAbs_Cylinder: 'Cylinder', GeomAbs_Cone: 'Cone', GeomAbs_Torus: 'Torus'}[kind]
        objects = [getattr(s, getter)() for s in supports + [middle]]
        origin = xyz(objects[0].Location()); axis = objects[0].Axis().Direction()
        tolerance = 1e-7
        for obj in objects:
            delta = xyz(obj.Location()) - origin
            if not same_direction(obj.Axis().Direction(), axis, oriented=kind == GeomAbs_Cone):
                return None
            if np.linalg.norm(delta - xyz(axis) * np.dot(delta, xyz(axis))) > tolerance:
                return None
        if kind == GeomAbs_Cylinder:
            levels = [s.Radius() for s in objects]
            method = 'exact coaxial cylinder radius spacing'
        elif kind == GeomAbs_Cone:
            angle = objects[0].SemiAngle()
            if any(abs(s.SemiAngle() - angle) > 1e-12 for s in objects):
                return None
            levels = [s.RefRadius() - math.tan(angle) * float(np.dot(xyz(s.Location()) - origin, xyz(axis))) for s in objects]
            factor = abs(math.cos(angle))
            method = 'exact coaxial equal-angle cone normal spacing'
        else:
            if any(np.linalg.norm(xyz(s.Location()) - origin) > tolerance or abs(s.MajorRadius() - objects[0].MajorRadius()) > tolerance for s in objects):
                return None
            levels = [s.MinorRadius() for s in objects]
            method = 'exact concentric equal-major-radius torus spacing'
    elif kind == GeomAbs_Sphere:
        objects = [s.Sphere() for s in supports + [middle]]
        origin = xyz(objects[0].Location())
        if any(np.linalg.norm(xyz(s.Location()) - origin) > 1e-7 for s in objects):
            return None
        levels = [s.Radius() for s in objects]
        method = 'exact concentric sphere radius spacing'
    else:
        return None
    scale = max(scale, *(abs(level) for level in levels))
    tolerance = max(1e-7, scale * 1e-10)
    distinct = []
    for level in sorted(levels[:-1]):
        if not distinct or abs(level - distinct[-1]) > tolerance:
            distinct.append(level)
    if len(distinct) != 2 or abs(levels[-1] - sum(distinct) / 2) > tolerance:
        return None
    value = (distinct[1] - distinct[0]) * factor
    if not math.isfinite(value) or value <= tolerance:
        return None
    return {'thickness': float(value), 'value_method': method,
            'verification_tolerance': tolerance}


def build_thickness_field(result,geometry_sha256,*,length_unit='mm',cancel=None):
    """Project sampled thickness onto output faces and add exact boundary values.

    The values are sums of exact distances to the two paired surface supports.
    Boundary coverage is finite and reported; later mesh interpolation must not
    extrapolate silently beyond the sampled UV domain.
    """
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools
    from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCC.Core.BRepClass import BRepClass_FaceClassifier
    from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON,TopAbs_EDGE
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.gp import gp_Pnt,gp_Pnt2d
    from .freeform import _support_bounds,_SupportProjector,_xyz
    from .midsurface import _check_deadline
    if not result.thickness_field_info:return None
    if length_unit not in {'mm','m','cm','um','in'}:raise ValueError('Thickness field requires an explicit CAD length unit')
    if len(geometry_sha256)!=64 or any(c not in '0123456789abcdef' for c in geometry_sha256):raise ValueError('Thickness field requires an exact BREP SHA256')
    fields={item['wall_id']:item for item in result.thickness_field_info if item.get('value_kind')!='constant'}
    constants={item['face_id']:item for item in result.thickness_field_info if item.get('value_kind')=='constant'}
    samples=[];records=[]
    for face_id,midface in enumerate(result.faces):
        constant=constants.get(face_id)
        if constant is not None:
            surface=BRep_Tool.Surface(midface.shape)
            records.append({**constant,'sample_count':0,'boundary_sample_count':0,
                            'uv_bounds':list(breptools.UVBounds(midface.shape)),
                            'periodic':bool(surface.IsUPeriodic() or surface.IsVPeriodic())})
            continue
        info=fields.get(midface.wall_id)
        if info is None:continue
        face=midface.shape;surface=BRep_Tool.Surface(face);bounds=breptools.UVBounds(face)
        supports=info['source_surfaces'];a,b=[BRep_Tool.Surface(s) for s in supports]
        a_bounds,b_bounds=[_support_bounds(surf,breptools.UVBounds(face),.25) for surf,face in zip((a,b),supports)]
        grouped=info.get('support_groups') is not None
        planar=info.get('support_kind')=='plane'
        if grouped:
            from .face_groups import FaceGroupProjector
            project_a,project_b=(FaceGroupProjector(group) for group in info['support_groups'])
        elif not planar:
            project_a,project_b=_SupportProjector(a,a_bounds),_SupportProjector(b,b_bounds)
        points=[(gp_Pnt(*sample['position']),'interior',sample.get('uv')) for sample in result.thickness_samples if sample['wall_id']==midface.wall_id]
        if planar:
            for u in np.linspace(bounds[0],bounds[1],info['sampling_grid']):
                for v in np.linspace(bounds[2],bounds[3],info['sampling_grid']):
                    points.append((surface.Value(float(u),float(v)),'interior',(float(u),float(v))))
            if not grouped:
                from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
                planes=[BRepAdaptor_Surface(s).Plane() for s in supports]
        edge_count=0;iterator=TopExp_Explorer(face,TopAbs_EDGE)
        while iterator.More():
            edge=topods.Edge(iterator.Current());iterator.Next()
            if BRep_Tool.Degenerated(edge):continue
            curve=BRepAdaptor_Curve(edge);first,last=curve.FirstParameter(),curve.LastParameter()
            if not all(math.isfinite(v) for v in (first,last)):raise ValueError('Thickness boundary has an unbounded curve')
            pcurve,_,_=BRep_Tool.CurveOnSurface(edge,face)
            for parameter in np.linspace(first,last,max(17,2*info['sampling_grid']+1)):
                uv=None
                if pcurve is not None:
                    p2d=pcurve.Value(float(parameter));uv=(p2d.X(),p2d.Y())
                points.append((curve.Value(float(parameter)),'boundary',uv))
            edge_count+=1
        seen=set();face_samples=[];skipped=0;errors=[];query=None
        boundary_errors=[];boundary_projection_errors=[]
        balance_tolerance=info.get('balance_tolerance',1e-4)
        if not math.isfinite(balance_tolerance) or balance_tolerance<=0:
            raise ValueError('Thickness field requires a positive distance-balance tolerance')
        def support_distances(point):
            if planar and not grouped:return [plane.Distance(point) for plane in planes]
            xyz=_xyz(point)
            return float(np.linalg.norm(xyz-project_a(xyz))),float(np.linalg.norm(xyz-project_b(xyz)))
        for point,origin,uv in points:
            _check_deadline(math.inf,cancel)
            # Boolean intersection edges can carry a loose 3D approximation
            # while their p-curves lie accurately on the surface. Projection
            # must not hide that error in the final BREP boundary.
            if origin=='boundary':
                da,db=support_distances(point);error=abs(da-db)
                boundary_errors.append(error)
                if error>balance_tolerance:
                    raise ValueError(f'Face {face_id} has a 3D boundary distance balance {error:g} '
                                     f'exceeding {balance_tolerance:g}; projecting the edge is not a repair')
            # Interpolation nodes and edge p-curves already carry parameters.
            # Check their 3D position before using them after splitting/imprint.
            # Legacy samples and changed parameterizations use one cached query.
            p=surface.Value(*map(float,uv)) if uv is not None else None
            if p is not None and point.Distance(p)<=1e-7:
                u,v=map(float,uv)
            else:
                if query is None:
                    query=GeomAPI_ProjectPointOnSurf();query.Init(surface,*bounds,1e-9)
                query.Perform(point)
                if not query.NbPoints():skipped+=1;continue
                u,v=query.LowerDistanceParameters();p=query.NearestPoint()
            if origin=='boundary':boundary_projection_errors.append(point.Distance(p))
            if BRepClass_FaceClassifier(face,gp_Pnt2d(u,v),1e-7).State() not in (TopAbs_IN,TopAbs_ON):skipped+=1;continue
            key=(round(float(u),12),round(float(v),12))
            if key in seen:continue
            seen.add(key);xyz=_xyz(p)
            da,db=support_distances(p)
            if not math.isfinite(da+db) or min(da,db)<=0:raise ValueError('Thickness field has an invalid paired-support distance')
            if abs(da-db)>balance_tolerance:
                raise ValueError(f'Face {face_id} sampled distance balance {abs(da-db):g} exceeds {balance_tolerance:g}')
            errors.append(abs(da-db));face_samples.append({'face_id':face_id,'position':xyz.tolist(),'uv':[float(u),float(v)],'thickness':da+db,'sample_kind':origin})
        if len(face_samples)<3:raise ValueError('A fitted face has insufficient thickness field samples')
        samples.extend(face_samples)
        records.append({'face_id':face_id,'wall_id':midface.wall_id,'value_kind':'samples','sample_count':len(face_samples),'boundary_sample_count':sum(s['sample_kind']=='boundary' for s in face_samples),
                        'boundary_edge_count':edge_count,'skipped_projection_count':skipped,'max_sampled_balance_error':max(errors+boundary_errors),
                        'max_sampled_boundary_balance_error':max(boundary_errors,default=0.),
                        'max_boundary_curve_surface_distance':max(boundary_projection_errors,default=0.),
                        'balance_tolerance':balance_tolerance,'uv_bounds':list(bounds),'periodic':False,
                        'value_method':('sum of minimum distances to two trimmed original face groups' if grouped else
                                        info.get('value_method','sum of exact distances to paired source surface supports'))})
    return {'schema':1,'state':'current','coordinate_space':'cad','length_unit':length_unit,'geometry_sha256':geometry_sha256,
            'samples':samples,'faces':records,'coverage_verified':False,'nominal_face_thickness_is_not_field':True,
            'value_method':'sum of exact distances to paired source surface supports',
            'interpolation_policy':'face-local UV interpolation; reject samples outside the supported domain; no implicit extrapolation'}


def interpolate_field_uv(field,face_id,uv):
    """Linear UV interpolation with NaN for uncovered points, never extrapolation."""
    from scipy.interpolate import LinearNDInterpolator
    from scipy.spatial import QhullError
    query=np.asarray(uv,dtype=float)
    if query.ndim!=2 or query.shape[1]!=2 or not np.isfinite(query).all():raise ValueError('Thickness queries must be finite N by 2 UV coordinates')
    if field.get('state')!='current':return np.full(len(query),np.nan)
    record=next((row for row in field.get('faces',[]) if row['face_id']==face_id),None)
    if record is not None and record.get('value_kind')=='constant':
        value=float(record['thickness'])
        if not math.isfinite(value) or value<=0:raise ValueError('Constant thickness must be finite and positive')
        bounds=np.asarray(record['uv_bounds'],dtype=float)
        if bounds.shape!=(4,) or not np.isfinite(bounds).all():raise ValueError('Constant thickness requires finite UV bounds')
        covered=(query[:,0]>=bounds[0]-1e-9)&(query[:,0]<=bounds[1]+1e-9)&(query[:,1]>=bounds[2]-1e-9)&(query[:,1]<=bounds[3]+1e-9)
        return np.where(covered,value,np.nan)
    rows=[row for row in field.get('samples',[]) if row['face_id']==face_id]
    if len(rows)<3:return np.full(len(query),np.nan)
    coordinates=np.asarray([row['uv'] for row in rows],dtype=float);values=np.asarray([row['thickness'] for row in rows],dtype=float)
    if not np.isfinite(coordinates).all() or not np.isfinite(values).all() or np.any(values<=0):raise ValueError('Thickness samples must have finite coordinates and positive values')
    try:interpolated=np.asarray(LinearNDInterpolator(coordinates,values,fill_value=np.nan)(query),dtype=float)
    except QhullError:interpolated=np.full(len(query),np.nan)
    # Delaunay can omit a boundary point next to a nearly coincident sample.
    # An exact measured coordinate still has its measured value; this does
    # not extend the interpolated field to any unmeasured coordinate.
    known={tuple(point):value for point,value in zip(coordinates,values)}
    for index,point in enumerate(query):
        value=known.get(tuple(point))
        if value is not None:interpolated[index]=value
    return interpolated
