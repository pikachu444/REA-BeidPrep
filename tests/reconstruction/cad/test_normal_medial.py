import numpy as np
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI',reason='pythonocc-core CAD runtime required')
from fixture_geometry import box
from OCC.Core.BRepTools import breptools
from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
from caelab_prep.reconstruction.cad.midsurface import _faces
from caelab_prep.reconstruction.cad.normal_medial import NormalMedialSolver


def plate_faces(solid):
    faces=_faces(solid)
    planes=sorted(faces,key=lambda face:BRepAdaptor_Surface(face).Value(*breptools.UVBounds(face)[::2]).Z())
    horizontal=[face for face in planes if abs(BRepAdaptor_Surface(face).Plane().Axis().Direction().Z())>.99]
    return horizontal[0],horizontal[-1]


def test_normal_root_stays_inside_original_plate_and_checks_trim():
    solid=box(10,10,2);lower,upper=plate_faces(solid)
    solver=NormalMedialSolver(solid,lower,((lower,),(upper,)))
    u0,u1,v0,v1=breptools.UVBounds(lower)
    point,thickness=solver((u0+u1)/2,(v0+v1)/2)
    assert point==pytest.approx([5,5,1],abs=1e-8)
    assert thickness==pytest.approx(2,abs=1e-8)
    with pytest.raises(ValueError,match='original trimmed'):
        solver(u1+(u1-u0),v1+(v1-v0))


def test_root_entry_point_rejects_a_foreign_group_face():
    solid=box(10,10,2);lower,upper=plate_faces(solid)
    foreign,_=plate_faces(box(10,10,2,(0,0,8)))
    with pytest.raises(ValueError,match='original solid faces'):
        NormalMedialSolver(solid,lower,((lower,),(upper,foreign)))


def test_root_cannot_jump_to_a_face_beyond_the_first_solid_exit():
    from OCC.Core.BRep import BRep_Builder
    from OCC.Core.TopoDS import TopoDS_Compound
    first=box(10,10,2);second=box(10,10,2,(0,0,8))
    solid=TopoDS_Compound();builder=BRep_Builder();builder.MakeCompound(solid)
    builder.Add(solid,first);builder.Add(solid,second)
    lower,_=plate_faces(first);far,_=plate_faces(second)
    solver=NormalMedialSolver(solid,lower,((lower,),(far,)))
    u0,u1,v0,v1=breptools.UVBounds(lower)
    with pytest.raises(ValueError,match='first solid interval'):
        solver((u0+u1)/2,(v0+v1)/2)


def test_tangent_hole_intersection_is_not_mistaken_for_a_solid_exit():
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeSphere
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCC.Core.GeomAbs import GeomAbs_Plane
    from OCC.Core.gp import gp_Pnt
    solid=BRepAlgoAPI_Cut(box(5,5,5),BRepPrimAPI_MakeSphere(gp_Pnt(3,2,2),1.).Shape()).Shape()
    planes=[face for face in _faces(solid) if BRepAdaptor_Surface(face).GetType()==GeomAbs_Plane
            and abs(BRepAdaptor_Surface(face).Plane().Axis().Direction().Z())>.99]
    lower,upper=sorted(planes,key=lambda face:BRepAdaptor_Surface(face).Plane().Location().Z())
    solver=NormalMedialSolver(solid,lower,((lower,),(upper,)))
    uv=GeomAPI_ProjectPointOnSurf(gp_Pnt(2,2,0),BRep_Tool.Surface(lower)).LowerDistanceParameters()
    point,thickness=solver(*uv)
    assert point==pytest.approx([2,2,2.5],abs=1e-7) and thickness==pytest.approx(5.,abs=1e-7)


def test_original_trim_grid_retains_multiple_edges_on_one_side(tmp_path):
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakePolygon,BRepBuilderAPI_MakeFace
    from OCC.Core.gp import gp_Pnt
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from caelab_prep.reconstruction.cad.trimmed_grid import OriginalTrimGrid
    from caelab_prep.reconstruction.cad.io import write_brep
    polygon=BRepBuilderAPI_MakePolygon()
    for point in ((0,0,0),(10,0,0),(9,10,0),(1,10,0),(.5,5,0)):polygon.Add(gp_Pnt(*point))
    polygon.Close();wire=polygon.Wire();face=BRepBuilderAPI_MakeFace(wire).Face()
    before=tmp_path/'before.brep';after=tmp_path/'after.brep';write_brep(face,before)
    grid=OriginalTrimGrid(face);surface=BRep_Tool.Surface(face)
    for value in np.linspace(0,1,21):
        for s,t in ((0.,value),(1.,value),(value,0.),(value,1.)):
            point=surface.Value(*grid(float(s),float(t)))
            distance=BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(point).Vertex(),wire)
            assert distance.IsDone() and distance.Value()<1e-8
    write_brep(face,after)
    assert before.read_bytes()==after.read_bytes()


def test_original_trim_grid_refuses_holes_and_nonquadrilateral_domains():
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace,BRepBuilderAPI_MakePolygon
    from OCC.Core.gp import gp_Pln,gp_Pnt,gp_Dir
    from caelab_prep.reconstruction.cad.trimmed_grid import OriginalTrimGrid
    plane=gp_Pln(gp_Pnt(0,0,0),gp_Dir(0,0,1))
    outer=BRepBuilderAPI_MakeFace(plane,0.,10.,0.,10.).Face()
    hole=BRepBuilderAPI_MakeFace(plane,4.,6.,4.,6.).Face()
    pierced=_faces(BRepAlgoAPI_Cut(outer,hole).Shape())[0]
    with pytest.raises(ValueError,match='without holes'):OriginalTrimGrid(pierced)
    polygon=BRepBuilderAPI_MakePolygon()
    for point in ((0,0,0),(10,0,0),(10,5,0),(5,5,0),(5,10,0),(0,10,0)):polygon.Add(gp_Pnt(*point))
    polygon.Close()
    with pytest.raises(ValueError,match='four unambiguous'):OriginalTrimGrid(BRepBuilderAPI_MakeFace(polygon.Wire()).Face())
