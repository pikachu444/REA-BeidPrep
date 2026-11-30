import pytest
pytest.importorskip('OCC.Core.BRepPrimAPI',reason='pythonocc-core CAD runtime required')
from caelab_prep.reconstruction.cad.rays import RobustShapeIntersector
from caelab_prep.reconstruction.cad.midsurface import _faces
from OCC.Core.gp import gp_Pnt,gp_Dir,gp_Lin


class FailedNativeIntersection:
    def Perform(self,*args):raise RuntimeError('simulated trimmed-face kernel failure')


def _fallback(shape):
    tool=RobustShapeIntersector(shape,_faces(shape),1e-7)
    tool.native=FailedNativeIntersection()
    tool.individual=[FailedNativeIntersection() for face in _faces(shape)]
    return tool


def test_exact_fallback_retains_all_box_crossings_and_face_identity():
    from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox
    shape=BRepPrimAPI_MakeBox(10,5,3).Shape();tool=_fallback(shape)
    tool.Perform(gp_Lin(gp_Pnt(-2,2,1),gp_Dir(1,0,0)),0,20)
    assert [tool.WParameter(i) for i in range(1,tool.NbPnt()+1)]==pytest.approx([2,12])
    assert tool.fallback_count==6
    assert all(any(tool.Face(i).IsSame(face) for face in _faces(shape)) for i in (1,2))


def test_exact_torus_fallback_has_four_ordered_crossings():
    from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeTorus
    shape=BRepPrimAPI_MakeTorus(30,4).Shape();tool=_fallback(shape)
    tool.Perform(gp_Lin(gp_Pnt(-40,0,0),gp_Dir(1,0,0)),0,80)
    assert [tool.WParameter(i) for i in range(1,tool.NbPnt()+1)]==pytest.approx([6,14,66,74])


def test_support_intersection_does_not_fill_a_trimmed_hole():
    from test_audit import _annulus
    face=_annulus(10,1);tool=_fallback(face)
    tool.Perform(gp_Lin(gp_Pnt(0,0,-1),gp_Dir(0,0,1)),0,2)
    assert tool.NbPnt()==0
    tool.Perform(gp_Lin(gp_Pnt(9.5,0,-1),gp_Dir(0,0,1)),0,2)
    assert tool.NbPnt()==1 and tool.WParameter(1)==pytest.approx(1)
