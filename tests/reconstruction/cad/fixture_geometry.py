"""Independently authored analytic CAD fixtures; dimensions are millimetres.

No vendor model or recovered implementation is included here. Complex shapes
are composed through public Open CASCADE operations and are reused by both
the private reference runner and independent implementation tests.
"""
from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
from OCC.Core.BRepCheck import BRepCheck_Analyzer
from OCC.Core.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
from OCC.Core.TopAbs import TopAbs_EDGE
from OCC.Core.TopExp import TopExp_Explorer
from OCC.Core.TopoDS import topods
from OCC.Core.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec


def box(dx, dy, dz, origin=(0,0,0)):
    return BRepPrimAPI_MakeBox(gp_Pnt(*origin), float(dx), float(dy), float(dz)).Shape()


def cylinder(radius,height,origin=(0,0,0)):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*origin),gp_Dir(0,0,1)),radius,height).Shape()


def fuse(a,b):
    op=BRepAlgoAPI_Fuse(a,b)
    op.Build()
    if not op.IsDone():raise RuntimeError('fixture boolean fuse failed')
    return op.Shape()


def cut(a,b):
    op=BRepAlgoAPI_Cut(a,b)
    op.Build()
    if not op.IsDone():raise RuntimeError('fixture boolean cut failed')
    return op.Shape()


def extrude_polygon(points,vector):
    poly=BRepBuilderAPI_MakePolygon()
    for xyz in points:poly.Add(gp_Pnt(*xyz))
    poly.Close()
    face=BRepBuilderAPI_MakeFace(poly.Wire()).Face()
    return BRepPrimAPI_MakePrism(face,gp_Vec(*vector)).Shape()


def normal_offset_wall():
    """Own constant-normal-thickness curved solid and analytic medial sheet."""
    from OCC.Core.Geom import Geom_BezierCurve, Geom_OffsetCurve
    from OCC.Core.TColgp import TColgp_Array1OfPnt
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCC.Core.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
    from OCC.Core.BRepGProp import brepgprop
    from OCC.Core.GProp import GProp_GProps

    control=TColgp_Array1OfPnt(1,4)
    for index,point in enumerate(((0,0,0),(20,0,8),(40,0,-8),(60,0,0)),1):
        control.SetValue(index,gp_Pnt(*point))
    curve=Geom_BezierCurve(control)
    direction=gp_Dir(0,1,0)
    sign=1 if Geom_OffsetCurve(curve,2.5,direction).Value(.5).Z()>curve.Value(.5).Z() else -1
    sheet=BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeEdge(curve,0.,1.).Edge(),gp_Vec(0,40,0)).Shape()
    thickener=BRepOffsetAPI_MakeThickSolid()
    thickener.MakeThickSolidBySimple(sheet,2.5)
    solid=thickener.Shape()
    volume=GProp_GProps()
    brepgprop.VolumeProperties(solid,volume)
    if volume.Mass()<0:solid.Reverse()
    middle=Geom_OffsetCurve(curve,-sign*1.25,direction)
    expected=BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeEdge(middle,0.,1.).Edge(),gp_Vec(0,40,0)).Shape()
    if not BRepCheck_Analyzer(solid).IsValid():raise RuntimeError('invalid normal-offset fixture')
    return solid,expected


def make_fixture(name):
    base=box(80,60,3)
    if name=='plate':shape=base
    elif name=='perforated_plate':shape=cut(base,cylinder(7,5,(40,30,-1)))
    elif name=='angle':shape=fuse(base,box(80,3,30,(0,0,3)))
    elif name=='t_rib':shape=fuse(base,box(2,60,20,(39,0,3)))
    elif name=='cross_ribs':shape=fuse(fuse(base,box(2,60,20,(39,0,3))),box(80,2,20,(0,29,3)))
    elif name=='boss':shape=cut(fuse(base,cylinder(10,20,(40,30,3))),cylinder(7,25,(40,30,-1)))
    elif name=='boss_ribs':
        shape=fuse(fuse(base,cylinder(10,20,(40,30,3))),box(2,60,16,(39,0,3)))
        shape=fuse(shape,box(80,2,16,(0,29,3)))
        shape=cut(shape,cylinder(7,25,(40,30,-1)))
    elif name=='drafted_rib':
        rib=extrude_polygon([(39,0,3),(41,0,3),(40.6,0,23),(39.4,0,23)],(0,60,0))
        shape=fuse(base,rib)
    elif name=='variable_plate':
        shape=extrude_polygon([(0,0,0),(80,0,0),(80,0,4),(0,0,2)],(0,60,0))
    elif name=='terraced_plate':shape=cut(box(80,60,1),box(40,60,.2,(40,0,.8)))
    elif name=='stepped_plate':shape=fuse(box(40,60,2),box(40,60,4,(40,0,0)))
    elif name=='annular_flange':
        flange=cut(cylinder(36,3),cylinder(26,5,(0,0,-1)))
        tube=cut(cylinder(33,30,(0,0,3)),cylinder(31,32,(0,0,2)))
        shape=fuse(flange,tube)
    elif name=='cylindrical_shell':shape=cut(cylinder(22,60),cylinder(20,62,(0,0,-1)))
    elif name=='conical_shell':
        from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeCone
        shape=cut(BRepPrimAPI_MakeCone(22,32,60).Shape(),BRepPrimAPI_MakeCone(20,30,60).Shape())
    elif name=='spherical_shell':
        from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeSphere
        shape=cut(BRepPrimAPI_MakeSphere(22).Shape(),BRepPrimAPI_MakeSphere(20).Shape())
    elif name=='toroidal_shell':
        from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeTorus
        shape=cut(BRepPrimAPI_MakeTorus(30,10).Shape(),BRepPrimAPI_MakeTorus(30,8).Shape())
    elif name in ('curved_plate','variable_curved_plate'):
        from OCC.Core.Geom import Geom_BezierCurve
        from OCC.Core.TColgp import TColgp_Array1OfPnt
        from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire
        control=TColgp_Array1OfPnt(1,4)
        for i,p in enumerate([(0,0,0),(20,0,8),(40,0,-8),(60,0,0)],1):control.SetValue(i,gp_Pnt(*p))
        bottom=Geom_BezierCurve(control);top=Geom_BezierCurve.DownCast(bottom.Translated(gp_Vec(0,0,2.5)))
        start_thickness=end_thickness=2.5
        if name=='variable_curved_plate':
            for i,height in enumerate([2.,2.,4.,6.],1):
                p=control.Value(i);control.SetValue(i,gp_Pnt(p.X(),p.Y(),p.Z()+height))
            top=Geom_BezierCurve(control);start_thickness=2.;end_thickness=6.
        wire=BRepBuilderAPI_MakeWire();wire.Add(BRepBuilderAPI_MakeEdge(bottom).Edge())
        wire.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(60,0,0),gp_Pnt(60,0,end_thickness)).Edge())
        edge=BRepBuilderAPI_MakeEdge(top).Edge();edge.Reverse();wire.Add(edge)
        wire.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(0,0,start_thickness),gp_Pnt(0,0,0)).Edge())
        shape=BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(wire.Wire()).Face(),gp_Vec(0,40,0)).Shape()
    elif name=='filleted_rib':
        shape=fuse(base,box(2,60,20,(39,0,3)))
        fillet=BRepFilletAPI_MakeFillet(shape)
        it=TopExp_Explorer(shape,TopAbs_EDGE)
        count=0
        seen=[]
        while it.More():
            edge=topods.Edge(it.Current())
            if any(edge.IsSame(old) for old in seen):
                it.Next();continue
            seen.append(edge)
            c=BRepAdaptor_Curve(edge)
            p=c.Value((c.FirstParameter()+c.LastParameter())/2)
            if abs(p.Z()-3)<1e-8 and min(abs(p.X()-39),abs(p.X()-41))<1e-8 and abs(p.Y()-30)<1e-8:
                fillet.Add(.75,edge);count+=1
            it.Next()
        if count!=2:raise RuntimeError(f'expected 2 rib root edges, found {count}')
        fillet.Build()
        if not fillet.IsDone():raise RuntimeError('fixture root fillet failed')
        shape=fillet.Shape()
    else:raise KeyError(name)
    if not BRepCheck_Analyzer(shape).IsValid():raise RuntimeError('invalid fixture: '+name)
    return shape


FIXTURE_NAMES=('plate','perforated_plate','angle','t_rib','cross_ribs','boss','boss_ribs',
               'drafted_rib','variable_plate','stepped_plate','cylindrical_shell','filleted_rib','conical_shell','spherical_shell','toroidal_shell','curved_plate','terraced_plate','variable_curved_plate','annular_flange')
