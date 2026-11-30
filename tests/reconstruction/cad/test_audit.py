import math
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI',reason='pythonocc-core CAD runtime required')
from caelab_prep.reconstruction.cad.audit import sampled_distance,surface_sample_report


def _annulus(radius,width,z=0):
    from OCC.Core.gp import gp_Ax2,gp_Dir,gp_Pnt,gp_Circ,gp_Pln
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace
    axis=gp_Ax2(gp_Pnt(0,0,z),gp_Dir(0,0,1))
    outer=BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(axis,radius)).Edge()).Wire()
    inner=BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(axis,radius-width)).Edge()).Wire();inner.Reverse()
    build=BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0,0,z),gp_Dir(0,0,1)),outer,True);build.Add(inner)
    return build.Face()


def test_narrow_trimmed_annulus_uses_exact_surface_points_after_grid_miss():
    face=_annulus(100,.001)
    points,records=surface_sample_report(face,grid=3)
    assert len(points)>0 and records[0]['method']=='boundary_inset_uv'
    assert all(99.999-1e-8<=math.hypot(p.X(),p.Y())<=100+1e-8 for p in points)
    result=sampled_distance(face,face,grid=3)
    assert result['sampled_faces']==1 and result['max_distance']<1e-7


def test_disconnected_thin_face_is_not_silently_absent_from_distance_audit():
    from OCC.Core.BRep import BRep_Builder
    from OCC.Core.TopoDS import TopoDS_Compound
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.gp import gp_Pln,gp_Pnt,gp_Dir
    plane=BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(),gp_Dir(0,0,1)),-120,120,-120,120).Face()
    compound=TopoDS_Compound();builder=BRep_Builder();builder.MakeCompound(compound)
    builder.Add(compound,plane);builder.Add(compound,_annulus(100,.001,z=7))
    report=sampled_distance(compound,plane,grid=3)
    assert report['sampled_faces']==2
    assert all(row['samples']>0 for row in report['per_face_sampling'])
    assert report['max_distance']==pytest.approx(7)


@pytest.mark.parametrize('grid',[0,-1,True,2.5])
def test_invalid_audit_grid_is_rejected(grid):
    with pytest.raises(ValueError,match='positive integer'):surface_sample_report(_annulus(10,1),grid)
