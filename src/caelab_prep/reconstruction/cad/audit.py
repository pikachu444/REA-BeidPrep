"""Geometry comparisons independent of face numbering or decomposition."""
from __future__ import annotations
from dataclasses import dataclass
import math
import numpy as np


def surface_area(shape):
    from OCC.Core.BRepGProp import brepgprop
    from OCC.Core.GProp import GProp_GProps
    value=GProp_GProps();brepgprop.SurfaceProperties(shape,value)
    return float(value.Mass())


def _face_samples(face,grid):
    """Sample every trimmed face, including narrow strips missed by a UV grid.

    UV parameter boxes are not area distributions. A valid thin annulus can
    contain none of the coarse grid points even though its area is substantial.
    Adaptive grids and inward boundary offsets retain exact surface points. A
    copied face's tessellation supplies final fallback UV locations only; it
    never replaces the exact distance target.
    """
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
    from OCC.Core.BRepClass import BRepClass_FaceClassifier
    from OCC.Core.BRepTools import breptools
    from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON
    from OCC.Core.gp import gp_Pnt2d
    adaptor=BRepAdaptor_Surface(face);u0,u1,v0,v1=breptools.UVBounds(face)
    if not all(math.isfinite(v) for v in (u0,u1,v0,v1)):
        raise ValueError('surface audit requires finite trimmed parameter bounds')
    for size in (grid,2*grid+1,4*grid+1):
        points=[]
        for a in (np.arange(size)+.5)/size:
            for b in (np.arange(size)+.5)/size:
                u=float(u0+(u1-u0)*a);v=float(v0+(v1-v0)*b)
                if BRepClass_FaceClassifier(face,gp_Pnt2d(u,v),1e-8).State() in (TopAbs_IN,TopAbs_ON):
                    points.append(adaptor.Value(u,v))
        if points:return points,{'method':'uv_grid','grid':size}
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopoDS import topods
    from OCC.Core.gp import gp_Vec2d
    points=[];iterator=TopExp_Explorer(face,TopAbs_EDGE)
    scale=np.array([u1-u0,v1-v0],dtype=float)
    while iterator.More():
        edge=topods.Edge(iterator.Current());iterator.Next()
        curve,first,last=BRep_Tool.CurveOnSurface(edge,face)
        if curve is None or not all(math.isfinite(v) for v in (first,last)) or np.any(scale<=0):continue
        for fraction in (np.arange(grid)+.5)/grid:
            point=gp_Pnt2d();tangent=gp_Vec2d()
            curve.D1(float(first+(last-first)*fraction),point,tangent)
            direction=np.array([tangent.X(),tangent.Y()])/scale
            length=float(np.linalg.norm(direction))
            if length<1e-15:continue
            inward=np.array([-direction[1],direction[0]])/length*scale
            found=False
            for exponent in range(2,11):
                for sign in (-1,1):
                    u,v=np.array([point.X(),point.Y()])+sign*10.**(-exponent)*inward
                    if BRepClass_FaceClassifier(face,gp_Pnt2d(float(u),float(v)),1e-8).State()==TopAbs_IN:
                        points.append(adaptor.Value(float(u),float(v)));found=True;break
                if found:break
    if points:return points,{'method':'boundary_inset_uv','grid':grid}
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
    from OCC.Core.TopLoc import TopLoc_Location
    from OCC.Core.Bnd import Bnd_Box
    from OCC.Core.BRepBndLib import brepbndlib
    copied=topods.Face(BRepBuilderAPI_Copy(face).Shape())
    bounds=Bnd_Box();brepbndlib.Add(copied,bounds)
    extent=bounds.Get();diagonal=float(np.linalg.norm(np.array(extent[3:])-np.array(extent[:3])))
    BRepMesh_IncrementalMesh(copied,max(diagonal*1e-3,1e-9),False,.2,False)
    triangulation=BRep_Tool.Triangulation(copied,TopLoc_Location())
    points=[]
    if triangulation is not None and triangulation.HasUVNodes():
        for index in range(1,triangulation.NbTriangles()+1):
            nodes=[triangulation.UVNode(i) for i in triangulation.Triangle(index).Get()]
            u=sum(p.X() for p in nodes)/3;v=sum(p.Y() for p in nodes)/3
            if BRepClass_FaceClassifier(face,gp_Pnt2d(u,v),1e-8).State() in (TopAbs_IN,TopAbs_ON):
                points.append(adaptor.Value(u,v))
    if not points:raise ValueError('a trimmed face has no verified interior audit sample')
    return points,{'method':'triangle_uv_centroids','grid':None}


def surface_sample_report(shape,grid=5):
    from .midsurface import _faces
    if isinstance(grid,bool) or not isinstance(grid,int) or grid<1:
        raise ValueError('surface audit grid must be a positive integer')
    records=[];points=[]
    for index,face in enumerate(_faces(shape)):
        sampled,method=_face_samples(face,grid)
        records.append({'face_index':index,'samples':len(sampled),**method})
        points.extend(sampled)
    if not records:raise ValueError('no faces to sample')
    return points,records


def surface_samples(shape,grid=5):
    points,_=surface_sample_report(shape,grid)
    yield from points


def sampled_distance(source,target,grid=5):
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
    distances=[];points,records=surface_sample_report(source,grid)
    for point in points:
        distance=BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(point).Vertex(),target)
        if not distance.IsDone():raise RuntimeError('point-to-surface audit failed')
        distances.append(distance.Value())
    if not distances:raise ValueError('no valid surface samples')
    return {'samples':len(distances),'max_distance':float(max(distances)),'mean_distance':float(np.mean(distances)),
            'sampled_faces':len(records),'per_face_sampling':records}


def compare_surfaces(reference,candidate,grid=5):
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    ref_area=surface_area(reference);area=surface_area(candidate)
    return {'reference_area':ref_area,'candidate_area':area,'absolute_area_error':abs(area-ref_area),
            'relative_area_error':abs(area-ref_area)/max(ref_area,1e-30),
            'reference_to_candidate':sampled_distance(reference,candidate,grid),
            'candidate_to_reference':sampled_distance(candidate,reference,grid),
            'candidate_valid':bool(BRepCheck_Analyzer(candidate).IsValid()),
            'reference_topology':topology_summary(reference),'candidate_topology':topology_summary(candidate),
            'reference_edges_to_candidate':edge_distance(reference,candidate),
            'candidate_edges_to_reference':edge_distance(candidate,reference),
            'method':'Every face sampled by UV grid with adaptive, boundary-inset or triangle-UV fallback, plus exact point-to-BRep distance; not a certified continuous Hausdorff bound'}


def topology_summary(shape):
    """Measure actual shared topology; coincident but distinct edges remain separate."""
    from .midsurface import _faces
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.BRepGProp import brepgprop
    from OCC.Core.GProp import GProp_GProps
    faces=_faces(shape);edges=[];owners=[];buckets={}
    for i,face in enumerate(faces):
        iterator=TopExp_Explorer(face,TopAbs_EDGE)
        while iterator.More():
            edge=iterator.Current()
            key=edge.HashCode(2147483647) if hasattr(edge, "HashCode") else hash(edge)
            index=next((j for j in buckets.get(key,[]) if edges[j].IsSame(edge)),None)
            if index is None:
                index=len(edges);edges.append(edge);owners.append(set());buckets.setdefault(key,[]).append(index)
            owners[index].add(i);iterator.Next()
    parents=list(range(len(faces)))
    def root(i):
        while parents[i]!=i:parents[i]=parents[parents[i]];i=parents[i]
        return i
    lengths={'boundary':0.,'two_face_interface':0.,'branch_interface':0.};counts={k:0 for k in lengths}
    for edge,attached in zip(edges,owners):
        tag='boundary' if len(attached)==1 else 'two_face_interface' if len(attached)==2 else 'branch_interface'
        prop=GProp_GProps();brepgprop.LinearProperties(edge,prop)
        lengths[tag]+=float(prop.Mass());counts[tag]+=1
        for i in attached:parents[root(i)]=root(next(iter(attached)))
    return {'face_count':len(faces),'unique_edge_count':len(edges),'edge_counts':counts,'edge_lengths':lengths,
            'components_by_shared_edges':len({root(i) for i in range(len(faces))}),
            'limitation':'Face partition can differ while geometry agrees. Shared-edge connectivity is measured, not inferred from coincidence.'}


def edge_samples(shape,points_per_edge=5,shared_only=False):
    from .midsurface import _faces
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    edges=[];owners=[]
    for i,face in enumerate(_faces(shape)):
        iterator=TopExp_Explorer(face,TopAbs_EDGE)
        while iterator.More():
            edge=topods.Edge(iterator.Current());index=next((j for j,e in enumerate(edges) if e.IsSame(edge)),None)
            if index is None:index=len(edges);edges.append(edge);owners.append(set())
            owners[index].add(i);iterator.Next()
    for edge,attached in zip(edges,owners):
        if shared_only and len(attached)<2:continue
        try:
            curve=BRepAdaptor_Curve(edge);a=curve.FirstParameter();b=curve.LastParameter()
            if not math.isfinite(a) or not math.isfinite(b):continue
            for fraction in np.linspace(0,1,points_per_edge):yield curve.Value(float(a+(b-a)*fraction))
        except RuntimeError:continue


def edge_distance(source,target,points_per_edge=5,shared_only=False):
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
    distances=[]
    for point in edge_samples(source,points_per_edge,shared_only):
        query=BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(point).Vertex(),target)
        if not query.IsDone():raise RuntimeError('edge-to-surface audit failed')
        distances.append(float(query.Value()))
    return {'samples':len(distances),'max_distance':max(distances) if distances else None,
            'mean_distance':float(np.mean(distances)) if distances else None,'shared_edges_only':shared_only}
