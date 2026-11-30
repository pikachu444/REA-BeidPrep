"""Independent, non-destructive CAD operations on Open CASCADE shapes."""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any
import numpy as np


@dataclass
class CadOperationResult:
    shape: Any
    operation: str
    metadata: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    vendor_equivalence_verified: bool = False
    subresults: list[Any] = field(default_factory=list)


def subshapes(shape, kind):
    from OCC.Core.TopExp import TopExp_Explorer
    buckets={};result=[];iterator=TopExp_Explorer(shape,kind)
    while iterator.More():
        item=iterator.Current();key=item.HashCode(2147483647)
        if not any(item.IsSame(result[i]) for i in buckets.get(key,[])):
            buckets.setdefault(key,[]).append(len(result));result.append(item)
        iterator.Next()
    return result


def compound(shapes):
    from OCC.Core.BRep import BRep_Builder
    from OCC.Core.TopoDS import TopoDS_Compound
    values=list(shapes)
    if not values:raise ValueError('At least one shape is required')
    builder=BRep_Builder();result=TopoDS_Compound();builder.MakeCompound(result)
    for shape in values:
        if shape is None or shape.IsNull():raise ValueError('Empty shapes cannot be combined')
        builder.Add(result,shape)
    return result


def _positive(value,label):
    value=float(value)
    if not math.isfinite(value) or value<=0:raise ValueError(label+' must be finite and positive')
    return value


def _valid(shape):
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    if shape is None or shape.IsNull():raise ValueError('CAD operation returned empty geometry')
    if not BRepCheck_Analyzer(shape).IsValid():raise ValueError('CAD operation returned invalid topology')
    return shape


def topology_report(shape):
    from OCC.Core.TopAbs import TopAbs_FACE,TopAbs_EDGE,TopAbs_VERTEX,TopAbs_SHELL,TopAbs_SOLID
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.TopoDS import topods
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.BRepGProp import brepgprop
    from OCC.Core.GProp import GProp_GProps
    from OCC.Core.Bnd import Bnd_Box
    from OCC.Core.BRepBndLib import brepbndlib
    faces=subshapes(shape,TopAbs_FACE);edges=subshapes(shape,TopAbs_EDGE);owners=[[] for _ in edges]
    buckets={}
    for i,edge in enumerate(edges):buckets.setdefault(edge.HashCode(2147483647),[]).append(i)
    for i,face in enumerate(faces):
        for edge in subshapes(face,TopAbs_EDGE):
            index=next(j for j in buckets[edge.HashCode(2147483647)] if edges[j].IsSame(edge));owners[index].append(i)
    free=[];seams=[];degenerate=[]
    for i,(edge,attached) in enumerate(zip(edges,owners)):
        edge=topods.Edge(edge)
        if BRep_Tool.Degenerated(edge):degenerate.append(i);continue
        if len(attached)==1:
            if BRep_Tool.IsClosed(edge,topods.Face(faces[attached[0]])):seams.append(i)
            else:free.append(i)
    area=GProp_GProps();volume=GProp_GProps();brepgprop.SurfaceProperties(shape,area);brepgprop.VolumeProperties(shape,volume)
    bounds=Bnd_Box();brepbndlib.Add(shape,bounds)
    denominator=max(1,len(edges)-len(seams)-len(degenerate))
    return {'valid':bool(BRepCheck_Analyzer(shape).IsValid()),'face_count':len(faces),'edge_count':len(edges),
            'vertex_count':len(subshapes(shape,TopAbs_VERTEX)),'shell_count':len(subshapes(shape,TopAbs_SHELL)),
            'solid_count':len(subshapes(shape,TopAbs_SOLID)),'free_edge_indices':free,'free_edge_count':len(free),
            'seam_edge_indices':seams,'degenerate_edge_indices':degenerate,'adjusted_free_edge_ratio':len(free)/denominator,
            'adjustment':'Closed seam edges and degenerate edges excluded; natural sheet boundaries remain open edges',
            'surface_area':float(area.Mass()),'signed_volume':float(volume.Mass()),'bounds':None if bounds.IsVoid() else list(bounds.Get())}


def _shells_to_solids(shape):
    from OCC.Core.TopAbs import TopAbs_SHELL,TopAbs_SOLID,TopAbs_COMPOUND,TopAbs_COMPSOLID
    from OCC.Core.TopoDS import topods,TopoDS_Iterator
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCC.Core.BRepLib import breplib
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    count=0
    def visit(item):
        nonlocal count
        if item.ShapeType()==TopAbs_SOLID:return item
        if item.ShapeType()==TopAbs_SHELL:
            shell=topods.Shell(item)
            if BRep_Tool.IsClosed(shell):
                maker=BRepBuilderAPI_MakeSolid(shell)
                if maker.IsDone():
                    solid=maker.Solid();breplib.OrientClosedSolid(solid)
                    if BRepCheck_Analyzer(solid).IsValid():count+=1;return solid
            return item
        if item.ShapeType() in (TopAbs_COMPOUND,TopAbs_COMPSOLID):
            children=[];iterator=TopoDS_Iterator(item)
            while iterator.More():children.append(visit(iterator.Value()));iterator.Next()
            return compound(children) if children else item
        return item
    return visit(shape),count


def sew(shapes, tolerance=1e-5, *, make_solids=True):
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Sewing
    tolerance=_positive(tolerance,'Sewing tolerance');values=list(shapes)
    source=compound(values);before=topology_report(source)
    operation=BRepBuilderAPI_Sewing(tolerance)
    for shape in values:operation.Add(shape)
    operation.Perform();shape=operation.SewedShape();created=0
    if make_solids:shape,created=_shells_to_solids(shape)
    _valid(shape)
    return CadOperationResult(shape,'sew',{'tolerance':tolerance,'before':before,'after':topology_report(shape),'closed_shells_promoted_to_solids':created})


def imprint(shapes,tolerance=1e-7,*,glue='off'):
    from OCC.Core.BOPAlgo import BOPAlgo_Builder,BOPAlgo_GlueOff,BOPAlgo_GlueShift,BOPAlgo_GlueFull
    from OCC.Core.TopTools import TopTools_ListOfShape,TopTools_ListIteratorOfListOfShape
    tolerance=_positive(tolerance,'Imprint tolerance');values=list(shapes)
    if not values:raise ValueError('At least one shape is required')
    if len(values)==1:
        if glue not in ('off','shift','full'):raise ValueError('Glue mode must be off, shift or full')
        return CadOperationResult(_valid(values[0]),'imprint',{'input_shape_count':1,'glue_mode':glue,'tolerance':tolerance,'topology':topology_report(values[0]),'single_body_noop':True},subresults=values)
    modes={'off':BOPAlgo_GlueOff,'shift':BOPAlgo_GlueShift,'full':BOPAlgo_GlueFull}
    if glue not in modes:raise ValueError('Glue mode must be off, shift or full')
    arguments=TopTools_ListOfShape()
    for shape in values:arguments.Append(shape)
    operation=BOPAlgo_Builder();operation.SetArguments(arguments);operation.SetFuzzyValue(tolerance);operation.SetNonDestructive(True);operation.SetRunParallel(False);operation.SetGlue(modes[glue]);operation.SetToFillHistory(True);operation.Perform()
    if operation.HasErrors():raise ValueError('General Fuse imprint failed')
    result=_valid(operation.Shape())
    mapped=[]
    for original in values:
        modified=[];iterator=TopTools_ListIteratorOfListOfShape(operation.Modified(original))
        while iterator.More():modified.append(iterator.Value());iterator.Next()
        mapped.append(compound(modified) if len(modified)>1 else modified[0] if modified else original)
    return CadOperationResult(result,'imprint',{'input_shape_count':len(values),'glue_mode':glue,'tolerance':tolerance,'topology':topology_report(result)},subresults=mapped)


def boolean(shapes,mode='union',tolerance=1e-7):
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Fuse,BRepAlgoAPI_Cut,BRepAlgoAPI_Common
    constructors={'union':BRepAlgoAPI_Fuse,'difference':BRepAlgoAPI_Cut,'intersection':BRepAlgoAPI_Common}
    if mode not in constructors:raise ValueError('Boolean mode must be union, difference or intersection')
    values=list(shapes)
    if len(values)<2:raise ValueError('Boolean operations need at least two input shapes')
    tolerance=_positive(tolerance,'Boolean tolerance');result=values[0]
    for tool in values[1:]:
        operation=constructors[mode](result,tool);operation.SetFuzzyValue(tolerance);operation.SetNonDestructive(True);operation.SetRunParallel(False);operation.Build()
        if not operation.IsDone():raise ValueError('Boolean '+mode+' failed')
        result=_valid(operation.Shape())
    return CadOperationResult(result,'boolean_'+mode,{'input_shape_count':len(values),'tolerance':tolerance,'topology':topology_report(result)})


def offset(shape,distance,tolerance=1e-7,*,join='intersection',make_solid=True):
    from OCC.Core.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
    from OCC.Core.BRepOffset import BRepOffset_Skin
    from OCC.Core.GeomAbs import GeomAbs_Arc,GeomAbs_Intersection
    distance=float(distance)
    if not math.isfinite(distance) or distance==0:raise ValueError('A finite nonzero offset is required')
    if join not in ('intersection','arc'):raise ValueError('Offset join must be intersection or arc')
    operation=BRepOffsetAPI_MakeOffsetShape();operation.PerformByJoin(shape,distance,_positive(tolerance,'Offset tolerance'),BRepOffset_Skin,False,False,GeomAbs_Intersection if join=='intersection' else GeomAbs_Arc,False)
    if not operation.IsDone():raise ValueError('Offset construction failed')
    result=operation.Shape()
    if make_solid:result,_=_shells_to_solids(result)
    return CadOperationResult(_valid(result),'offset',{'distance':distance,'join':join,'topology':topology_report(result)})


def fillet(shape,edge_indices,radius):
    from OCC.Core.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopoDS import topods
    radius=_positive(radius,'Fillet radius');edges=subshapes(shape,TopAbs_EDGE);selected=sorted(set(int(i) for i in edge_indices))
    if not selected or selected[0]<0 or selected[-1]>=len(edges):raise ValueError('Select valid edge indices for filleting')
    operation=BRepFilletAPI_MakeFillet(shape)
    for index in selected:operation.Add(radius,topods.Edge(edges[index]))
    operation.Build()
    if not operation.IsDone():raise ValueError('Requested fillet could not be constructed at this radius')
    return CadOperationResult(_valid(operation.Shape()),'fillet',{'edge_indices':selected,'radius':radius})


def chamfer(shape,edge_indices,distance):
    from OCC.Core.BRepFilletAPI import BRepFilletAPI_MakeChamfer
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopoDS import topods
    distance=_positive(distance,'Chamfer distance');edges=subshapes(shape,TopAbs_EDGE);selected=sorted(set(int(i) for i in edge_indices))
    if not selected or selected[0]<0 or selected[-1]>=len(edges):raise ValueError('Select valid edge indices for chamfering')
    operation=BRepFilletAPI_MakeChamfer(shape)
    for index in selected:operation.Add(distance,topods.Edge(edges[index]))
    operation.Build()
    if not operation.IsDone():raise ValueError('Requested chamfer could not be constructed at this distance')
    return CadOperationResult(_valid(operation.Shape()),'chamfer',{'edge_indices':selected,'distance':distance})


def plane_from_points(points):
    values=np.asarray(points,dtype=float)
    if values.shape!=(3,3) or not np.all(np.isfinite(values)):raise ValueError('Exactly three finite 3D points are required')
    normal=np.cross(values[1]-values[0],values[2]-values[0]);length=float(np.linalg.norm(normal))
    if length<1e-12:raise ValueError('Three collinear or coincident points do not define a plane')
    return values[0].tolist(),(normal/length).tolist()


def plane_from_face(face):
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
    from OCC.Core.GeomAbs import GeomAbs_Plane
    from OCC.Core.TopAbs import TopAbs_REVERSED
    from OCC.Core.TopoDS import topods
    face=topods.Face(face);surface=BRepAdaptor_Surface(face)
    if surface.GetType()!=GeomAbs_Plane:raise ValueError('Trim by Face requires a flat face')
    plane=surface.Plane();p=plane.Location();n=plane.Axis().Direction();normal=np.array([n.X(),n.Y(),n.Z()])
    if face.Orientation()==TopAbs_REVERSED:normal=-normal
    return [p.X(),p.Y(),p.Z()],normal.tolist()


def trim(shape,origin=(0,0,0),normal=(0,0,1),*,keep='positive'):
    from OCC.Core.gp import gp_Pnt,gp_Dir,gp_Pln
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeHalfSpace
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCC.Core.BOPAlgo import BOPAlgo_Splitter
    point=np.asarray(origin,dtype=float);direction=np.asarray(normal,dtype=float)
    if point.shape!=(3,) or direction.shape!=(3,) or not np.all(np.isfinite(point)) or not np.all(np.isfinite(direction)):raise ValueError('A finite 3D plane origin and normal are required')
    length=float(np.linalg.norm(direction))
    if length<1e-12:raise ValueError('Plane normal must be nonzero')
    direction/=length
    if keep not in ('positive','negative','both'):raise ValueError('Trim side must be positive, negative or both')
    bounds=topology_report(shape)['bounds'];diagonal=float(np.linalg.norm(np.array(bounds[3:])-np.array(bounds[:3])))
    size=max(1.,diagonal*3+float(np.linalg.norm(point-np.array(bounds[:3]))))
    plane=gp_Pln(gp_Pnt(*point),gp_Dir(*direction));face=BRepBuilderAPI_MakeFace(plane,-size,size,-size,size).Face()
    if keep=='both':
        operation=BOPAlgo_Splitter();operation.AddArgument(shape);operation.AddTool(face);operation.SetNonDestructive(True);operation.Perform()
        if operation.HasErrors():raise ValueError('Plane split failed')
    else:
        sample=point+direction*(1 if keep=='positive' else -1)*max(1.,diagonal)
        half=BRepPrimAPI_MakeHalfSpace(face,gp_Pnt(*sample)).Solid();operation=BRepAlgoAPI_Common(shape,half);operation.SetNonDestructive(True);operation.Build()
        if not operation.IsDone():raise ValueError('Plane trim failed')
    result=_valid(operation.Shape())
    return CadOperationResult(result,'trim',{'origin':point.tolist(),'normal':direction.tolist(),'keep':keep,'topology':topology_report(result)})


def consolidate(shape,linear_tolerance=1e-7,angular_tolerance=1e-7):
    from OCC.Core.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    operation=ShapeUpgrade_UnifySameDomain(shape,True,True,True);operation.SetLinearTolerance(_positive(linear_tolerance,'Linear tolerance'));operation.SetAngularTolerance(_positive(angular_tolerance,'Angular tolerance'));operation.Build()
    result=_valid(operation.Shape())
    return CadOperationResult(result,'consolidate',{'before':topology_report(shape),'after':topology_report(result)},['Native same-domain unification must run with an external process deadline on complex input.'])


def heal(shape,*,threshold=.10,tolerances=(1e-7,1e-6,1e-5,1e-4),fragment_overlaps=False,provenance='imported',force=False):
    from OCC.Core.TopAbs import TopAbs_FACE
    if not .01<=float(threshold)<=.50:raise ValueError('Face-soup gate threshold must be 0.01..0.50')
    if provenance in ('midsurface','healed'):return CadOperationResult(shape,'heal',{'skipped':True,'reason':'Body is already healed or is a midsurface','provenance':provenance})
    before=topology_report(shape);loose=before['adjusted_free_edge_ratio']>threshold
    if not loose and not force:return CadOperationResult(shape,'heal',{'skipped':True,'reason':'Adjusted free-edge ratio does not exceed the gate','before':before})
    schedule=sorted(set(_positive(value,'Sewing tolerance') for value in tolerances))
    if not schedule:raise ValueError('At least one sewing tolerance is required')
    faces=subshapes(shape,TopAbs_FACE)
    source=imprint(faces).shape if fragment_overlaps else shape
    attempts=[];best=None
    for tolerance in schedule:
        try:
            result=sew([source],tolerance);after=result.metadata['after'];attempts.append({'tolerance':tolerance,'valid':True,'free_edges':after['free_edge_count'],'solid_count':after['solid_count']})
            if best is None or after['free_edge_count']<best.metadata['after']['free_edge_count']:best=result
            if after['free_edge_count']==0:break
        except (ValueError,RuntimeError) as exc:attempts.append({'tolerance':tolerance,'error':str(exc)})
    if best is None:raise ValueError('Graduated sewing failed at every configured tolerance')
    best.operation='heal';best.metadata.update(before=before,gate_threshold=threshold,face_soup_verdict=loose,attempts=attempts,fragment_overlaps=fragment_overlaps)
    if best.metadata['after']['free_edge_count']>=before['free_edge_count']:best.warnings.append('No reduction in open edges; surface boundaries may be intentional or healing remains unresolved.')
    return best
