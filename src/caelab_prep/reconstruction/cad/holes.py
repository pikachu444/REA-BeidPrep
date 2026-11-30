"""Exact circular-loop discovery, annular partitions and transactional defeaturing.

A scan is tied to an exact BREP fingerprint. Surface loops and solid bores are
reported separately; preview tessellation is never used as geometry input.
"""
from __future__ import annotations
from dataclasses import dataclass,field
import hashlib,math,tempfile
from pathlib import Path
from .operations import CadOperationResult,subshapes,topology_report


def fingerprint(shape):
    from .io import write_brep
    with tempfile.TemporaryDirectory(prefix='cad-fingerprint-') as folder:
        path=Path(folder)/'shape.brep';write_brep(shape,path)
        return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class HoleLoop:
    id:str
    face_index:int
    wire_index:int
    center:tuple
    normal:tuple
    radius:float
    edge_indices:list[int]
    bore_face_indices:list[int]=field(default_factory=list)
    face:object=field(default=None,repr=False)
    wire:object=field(default=None,repr=False)

    def describe(self):
        return {key:getattr(self,key) for key in ('id','face_index','wire_index','center','normal','radius','edge_indices','bore_face_indices')} | {'diameter':2*self.radius}


@dataclass
class HoleScan:
    source_fingerprint:str
    minimum_diameter:float
    maximum_diameter:float
    holes:list[HoleLoop]
    skipped:list[dict]

    def describe(self):
        return {'source_fingerprint':self.source_fingerprint,'minimum_diameter':self.minimum_diameter,
                'maximum_diameter':self.maximum_diameter,'holes':[hole.describe() for hole in self.holes],
                'skipped':self.skipped,'vendor_equivalence_verified':False}


def _same_index(items,shape):
    return next((index for index,item in enumerate(items) if item.IsSame(shape)),None)


def _circle_of_wire(wire,tolerance=1e-6):
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.GeomAbs import GeomAbs_Circle
    from OCC.Core.TopoDS import topods
    circles=[];span=0.
    for edge in subshapes(wire,TopAbs_EDGE):
        curve=BRepAdaptor_Curve(topods.Edge(edge))
        if curve.GetType()!=GeomAbs_Circle:return None
        circle=curve.Circle();circles.append(circle);span+=abs(curve.LastParameter()-curve.FirstParameter())
    if not circles or abs(span-2*math.pi)>tolerance*10:return None
    reference=circles[0]
    for circle in circles[1:]:
        if reference.Location().Distance(circle.Location())>tolerance or abs(reference.Radius()-circle.Radius())>tolerance:return None
        if abs(reference.Axis().Direction().Dot(circle.Axis().Direction()))<1-tolerance:return None
    return reference


def scan_holes(shape,minimum_diameter=.5,maximum_diameter=12.,*,tolerance=1e-6):
    from OCC.Core.TopAbs import TopAbs_FACE,TopAbs_WIRE,TopAbs_EDGE
    from OCC.Core.TopoDS import topods
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
    from OCC.Core.BRepTools import breptools
    from OCC.Core.GeomAbs import GeomAbs_Plane,GeomAbs_Cylinder,GeomAbs_Cone
    lower=float(minimum_diameter);upper=float(maximum_diameter)
    if not all(math.isfinite(x) for x in (lower,upper)) or not 0<lower<=upper:raise ValueError('Hole diameter range must be positive and ordered')
    faces=subshapes(shape,TopAbs_FACE);edges=subshapes(shape,TopAbs_EDGE);holes=[];skipped=[]
    face_edges=[subshapes(face,TopAbs_EDGE) for face in faces]
    for face_index,raw in enumerate(faces):
        face=topods.Face(raw);surface=BRepAdaptor_Surface(face)
        if surface.GetType()!=GeomAbs_Plane:continue
        outer=breptools.OuterWire(face)
        for wire_index,raw_wire in enumerate(subshapes(face,TopAbs_WIRE)):
            wire=topods.Wire(raw_wire)
            if wire.IsSame(outer):continue
            circle=_circle_of_wire(wire,tolerance)
            if circle is None:
                skipped.append({'face_index':face_index,'wire_index':wire_index,'reason':'inner boundary is not one complete exact circle'})
                continue
            radius=circle.Radius()
            if not lower-tolerance<=2*radius<=upper+tolerance:continue
            loop_edges=subshapes(wire,TopAbs_EDGE)
            bore=[]
            for index,adjacent in enumerate(faces):
                if index==face_index or not any(a.IsSame(b) for a in loop_edges for b in face_edges[index]):continue
                support=BRepAdaptor_Surface(topods.Face(adjacent))
                if support.GetType() in (GeomAbs_Cylinder,GeomAbs_Cone):bore.append(index)
            # Follow coaxial cone/cylinder faces, e.g. a chamfered bore. Planar
            # skins are deliberately excluded so adjacent holes stay distinct.
            changed=True
            while changed:
                changed=False
                for index,adjacent in enumerate(faces):
                    if index in bore:continue
                    support=BRepAdaptor_Surface(topods.Face(adjacent));kind=support.GetType()
                    if kind not in (GeomAbs_Cylinder,GeomAbs_Cone):continue
                    axis=support.Cylinder().Axis() if kind==GeomAbs_Cylinder else support.Cone().Axis()
                    if abs(axis.Direction().Dot(circle.Axis().Direction()))<1-tolerance:continue
                    from OCC.Core.gp import gp_Lin
                    if gp_Lin(axis).Distance(circle.Location())>tolerance:continue
                    if any(a.IsSame(b) for parent in bore for a in face_edges[parent] for b in face_edges[index]):
                        bore.append(index);changed=True
            p=circle.Location();n=surface.Plane().Axis().Direction()
            holes.append(HoleLoop(f'face-{face_index}-wire-{wire_index}',face_index,wire_index,(p.X(),p.Y(),p.Z()),
                                  (n.X(),n.Y(),n.Z()),radius,[_same_index(edges,edge) for edge in loop_edges],sorted(bore),face,wire))
    return HoleScan(fingerprint(shape),lower,upper,holes,skipped)


def _selected(shape,scan,ids):
    if fingerprint(shape)!=scan.source_fingerprint:raise ValueError('CAD body changed; scan holes again before applying edits')
    ids=list(dict.fromkeys(ids));known={hole.id:hole for hole in scan.holes}
    if not ids or any(value not in known for value in ids):raise ValueError('Select one or more IDs from the current hole scan')
    return [known[value] for value in ids]


def _circle_wire(hole,radius):
    from OCC.Core.gp import gp_Pnt,gp_Dir,gp_Ax2,gp_Circ
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire
    return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(*hole.center),gp_Dir(*hole.normal)),radius)).Edge()).Wire()


def make_washers(shape,scan,hole_ids,*,width=3.,tolerance=1e-6):
    from OCC.Core.BRepFeat import BRepFeat_SplitShape
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from .audit import surface_area
    width=float(width)
    if not math.isfinite(width) or not .01<=width<=500:raise ValueError('Washer width must be in 0.01..500 mm')
    _selected(shape,scan,hole_ids)
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Copy
    shape=BRepBuilderAPI_Copy(shape,True,False).Shape()
    scan=scan_holes(shape,scan.minimum_diameter,scan.maximum_diameter)
    holes=_selected(shape,scan,hole_ids);wires=[]
    for index,hole in enumerate(holes):
        radius=hole.radius+width
        for other in holes[:index]:
            distance=math.dist(hole.center,other.center)
            if hole.face.IsSame(other.face) and distance<radius+other.radius+width-tolerance:
                raise ValueError('Selected washer rings overlap; reduce width or exclude a hole')
        wire=_circle_wire(hole,radius);plane=BRepAdaptor_Surface(hole.face).Plane()
        disk=BRepBuilderAPI_MakeFace(plane,wire,True).Face()
        common=BRepAlgoAPI_Common(hole.face,disk);common.Build()
        expected=math.pi*(radius*radius-hole.radius*hole.radius)
        actual=surface_area(common.Shape()) if common.IsDone() else 0.
        if abs(actual-expected)>max(tolerance,expected*1e-6):
            raise ValueError('Washer annulus crosses a boundary, another hole, or a loose face fragment')
        wires.append(wire)
    splitter=BRepFeat_SplitShape(shape)
    for hole,wire in zip(holes,wires):splitter.Add(wire,hole.face)
    splitter.Build()
    if not splitter.IsDone() or not BRepCheck_Analyzer(splitter.Shape()).IsValid():raise RuntimeError('Exact washer face partition failed')
    if abs(surface_area(splitter.Shape())-surface_area(shape))>max(tolerance,surface_area(shape)*1e-8):raise RuntimeError('Washer partition unexpectedly changed surface area')
    return CadOperationResult(splitter.Shape(),'washers',{'hole_ids':[hole.id for hole in holes],'width':width,'annular_area':[math.pi*((h.radius+width)**2-h.radius**2) for h in holes],'topology':topology_report(splitter.Shape())})


def remove_holes(shape,scan,hole_ids,*,single=False):
    from OCC.Core.TopAbs import TopAbs_SOLID,TopAbs_FACE,TopAbs_WIRE
    from OCC.Core.TopoDS import topods
    from OCC.Core.BRepTools import breptools,BRepTools_ReShape
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Defeaturing
    from OCC.Core.TopTools import TopTools_ListOfShape
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    holes=_selected(shape,scan,hole_ids)
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Copy
    shape=BRepBuilderAPI_Copy(shape,True,False).Shape()
    scan=scan_holes(shape,scan.minimum_diameter,scan.maximum_diameter)
    holes=_selected(shape,scan,hole_ids)
    if single and len(holes)!=1:raise ValueError('Single-hole removal requires exactly one selected hole')
    faces=subshapes(shape,TopAbs_FACE)
    if subshapes(shape,TopAbs_SOLID):
        remove=sorted({index for hole in holes for index in hole.bore_face_indices})
        if any(not hole.bore_face_indices for hole in holes):raise ValueError('A selected solid hole has no supported cylindrical or conical bore faces')
        operation=BRepAlgoAPI_Defeaturing();operation.SetShape(shape);items=TopTools_ListOfShape()
        for index in remove:items.Append(faces[index])
        operation.AddFacesToRemove(items);operation.SetRunParallel(False);operation.Build()
        if not operation.IsDone():raise RuntimeError('Solid hole defeaturing failed')
        output=operation.Shape()
    else:
        reshape=BRepTools_ReShape()
        for index in sorted({hole.face_index for hole in holes}):
            face=topods.Face(faces[index]);outer=breptools.OuterWire(face)
            builder=BRepBuilderAPI_MakeFace(BRep_Tool.Surface(face),outer,True)
            selected=[hole.wire for hole in holes if hole.face_index==index]
            for raw_wire in subshapes(face,TopAbs_WIRE):
                if raw_wire.IsSame(outer) or any(raw_wire.IsSame(wire) for wire in selected):continue
                builder.Add(topods.Wire(raw_wire))
            if not builder.IsDone():raise RuntimeError('Surface hole removal could not rebuild the trimmed face')
            replacement=builder.Face();replacement.Orientation(face.Orientation());reshape.Replace(face,replacement)
        output=reshape.Apply(shape)
    if output.IsNull() or not BRepCheck_Analyzer(output).IsValid():raise RuntimeError('Hole removal produced invalid geometry')
    after=scan_holes(output,scan.minimum_diameter,scan.maximum_diameter)
    for hole in holes:
        if any(math.dist(hole.center,item.center)<1e-6 and abs(hole.radius-item.radius)<1e-6 for item in after.holes):raise RuntimeError('Selected hole remained after defeaturing; input was not changed')
    return CadOperationResult(output,'remove_holes',{'hole_ids':[hole.id for hole in holes],'before_count':len(scan.holes),'after_count':len(after.holes),'topology':topology_report(output)})


def repair_projected_holes(shape,reference_shape,*,face_indices=None,matching_tolerance=1.,circle_fit_relative_tolerance=.25):
    """Replace rough projected planar inner loops using an exact source bore.

    The source solid is mandatory: a fitted polygon radius is not sufficient to
    assert an exact hole size. Unsupported loops remain unchanged and reported.
    """
    import numpy as np
    from OCC.Core.TopAbs import TopAbs_FACE,TopAbs_WIRE,TopAbs_EDGE,TopAbs_SOLID
    from OCC.Core.TopoDS import topods
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface,BRepAdaptor_Curve
    from OCC.Core.GeomAbs import GeomAbs_Plane
    from OCC.Core.BRepTools import breptools,BRepTools_ReShape
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Copy,BRepBuilderAPI_MakeFace
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    if not math.isfinite(matching_tolerance) or matching_tolerance<=0:raise ValueError('Hole matching tolerance must be positive')
    if subshapes(shape,TopAbs_SOLID):raise ValueError('Projected-hole repair requires a sheet or midsurface; edit solid bores through defeaturing')
    references=scan_holes(reference_shape,1e-6,1e9).holes
    shape=BRepBuilderAPI_Copy(shape,True,False).Shape();faces=subshapes(shape,TopAbs_FACE)
    selected=set(range(len(faces))) if face_indices is None else set(face_indices)
    if any(not isinstance(i,int) or not 0<=i<len(faces) for i in selected):raise ValueError('Invalid face index')
    reshape=BRepTools_ReShape();repaired=[];unresolved=[]
    for index in sorted(selected):
        face=topods.Face(faces[index]);surface=BRepAdaptor_Surface(face)
        if surface.GetType()!=GeomAbs_Plane:continue
        plane=surface.Plane();ax=plane.Position();origin=np.array(ax.Location().Coord());x=np.array(ax.XDirection().Coord());y=np.array(ax.YDirection().Coord());normal=np.array(ax.Direction().Coord())
        outer=breptools.OuterWire(face);replacement_wires=[];changed=False
        for wi,raw in enumerate(subshapes(face,TopAbs_WIRE)):
            wire=topods.Wire(raw)
            if wire.IsSame(outer):continue
            points=[]
            for raw_edge in subshapes(wire,TopAbs_EDGE):
                curve=BRepAdaptor_Curve(topods.Edge(raw_edge))
                for t in np.linspace(curve.FirstParameter(),curve.LastParameter(),9,endpoint=False):points.append(curve.Value(float(t)).Coord())
            if len(points)<3:replacement_wires.append(wire);continue
            points=np.asarray(points);uv=np.column_stack(((points-origin)@x,(points-origin)@y))
            solution=np.linalg.lstsq(np.column_stack((2*uv,np.ones(len(uv)))),np.sum(uv*uv,axis=1),rcond=None)[0]
            center_uv=solution[:2];radius=math.sqrt(max(0.,solution[2]+center_uv@center_uv))
            residual=float(np.max(np.abs(np.linalg.norm(uv-center_uv,axis=1)-radius)))
            candidate=origin+x*center_uv[0]+y*center_uv[1];matches=[]
            if radius>0 and residual<=circle_fit_relative_tolerance*radius:
                for ref in references:
                    axis=np.asarray(ref.normal);denominator=float(axis@normal)
                    if abs(denominator)<1-1e-6:continue
                    c=np.asarray(ref.center);projected=c+axis*float((origin-c)@normal)/denominator
                    if np.linalg.norm(candidate-projected)<=matching_tolerance and abs(radius-ref.radius)<=max(matching_tolerance,circle_fit_relative_tolerance*ref.radius):matches.append((ref.radius,projected,ref))
            if not matches:
                unresolved.append({'face_index':index,'wire_index':wi,'reason':'No matching exact source bore','fitted_radius':radius,'maximum_fit_residual':residual});replacement_wires.append(wire);continue
            exact_radius,center,reference=min(matches,key=lambda item:item[0])
            descriptor=HoleLoop('',index,wi,tuple(center),tuple(normal),exact_radius,[])
            new_wire=_circle_wire(descriptor,exact_radius);new_wire.Reverse();replacement_wires.append(new_wire);changed=True
            repaired.append({'face_index':index,'wire_index':wi,'radius':exact_radius,'center':list(center),'source_hole_id':reference.id,'radius_from_exact_source':True})
        if changed:
            maker=BRepBuilderAPI_MakeFace(BRep_Tool.Surface(face),outer,True)
            for wire in replacement_wires:maker.Add(wire)
            if not maker.IsDone() or not BRepCheck_Analyzer(maker.Face()).IsValid():raise RuntimeError('Projected hole repair would create invalid or intersecting boundaries')
            output=maker.Face();output.Orientation(face.Orientation());reshape.Replace(face,output)
    result=reshape.Apply(shape)
    if not BRepCheck_Analyzer(result).IsValid():raise RuntimeError('Projected hole repair produced invalid topology')
    return CadOperationResult(result,'repair_projected_holes',{'repaired':repaired,'unresolved':unresolved,'exact_radius_source':'reference CAD bore','topology':topology_report(result)})


def consolidate_holes(shape,linear_tolerance=1e-7,angular_tolerance=1e-7):
    from .operations import consolidate
    before=scan_holes(shape,1e-6,1e9);result=consolidate(shape,linear_tolerance,angular_tolerance);after=scan_holes(result.shape,1e-6,1e9)
    def present(hole,others):return any(math.dist(hole.center,item.center)<=linear_tolerance*10 and abs(hole.radius-item.radius)<=linear_tolerance*10 for item in others)
    if any(not present(hole,after.holes) for hole in before.holes):raise RuntimeError('Consolidation changed a known exact circular hole')
    result.operation='consolidate_holes';result.metadata.update(exact_circular_holes_preserved=True,before_hole_count=len(before.holes),after_hole_count=len(after.holes),unrecognized_before=before.skipped,unrecognized_after=after.skipped)
    return result
