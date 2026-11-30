"""Wall orientation and junction regressions using authored numeric geometry."""
import json
import math
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI',reason='pythonocc-core CAD runtime required')
from OCC.Core.GeomAbs import GeomAbs_Plane
from OCC.Core.gp import gp_Ax1,gp_Ax3,gp_Cylinder,gp_Dir,gp_Pnt,gp_Trsf,gp_Vec
from caelab_prep.reconstruction.cad.midsurface import _Skin,_group,_linear_cylinder_point,MidsurfaceConfig


ORACLE=json.loads((Path(__file__).parent/'wall_side_oracle.json').read_text())


def wall_skins(areas_a,areas_b):
    skins=[];sides=[areas_a,areas_b]
    for side,areas in enumerate(sides):
        for area in areas:
            i=len(skins);normal=np.array([0.,0.,1. if side==0 else -1.])
            skins.append(_Skin(i,None,None,int(GeomAbs_Plane),area,100.,np.array([0.,0.,float(side)]),normal,thickness=1.))
    split=len(areas_a)
    for skin in skins:
        targets=range(split,len(skins)) if skin.index<split else range(split)
        skin.hits=[(target,1.,[0.,0.,0.],[0.,0.,.5]) for target in targets]
    return skins


@pytest.mark.parametrize('case',ORACLE['cases'])
def test_original_wall_side_selection_is_stable_across_area_roundoff(case):
    walls=_group(wall_skins(case['side_a_areas'],case['side_b_areas']),MidsurfaceConfig())
    assert len(walls)==1
    assert walls[0].sources==case['selected']


def test_whole_skin_area_and_fragment_count_take_precedence_over_single_face_area():
    larger=_group(wall_skins([6.,6.],[10.]),MidsurfaceConfig())[0]
    assert larger.sources==[0,1]
    equal=_group(wall_skins([5.,5.],[10.]),MidsurfaceConfig())[0]
    assert equal.sources==[2]


@pytest.mark.parametrize('angle',[0.,.57,2.31])
@pytest.mark.parametrize('height,start_x,expected_x',[(9.,4.,0.),(8.,5.,math.sqrt(17)),(8.,-5.,-math.sqrt(17))])
def test_exact_cylinder_junction_keeps_tangent_and_nearest_branch_under_rigid_transform(angle,height,start_x,expected_x):
    transform=gp_Trsf();transform.SetRotation(gp_Ax1(gp_Pnt(),gp_Dir(1,2,3)),angle)
    translation=np.array([17.,-23.,41.]);transform.SetTranslationPart(gp_Vec(*translation))
    matrix=np.array([[transform.Value(i,j) for j in range(1,4)] for i in range(1,4)])
    cylinder=gp_Cylinder(gp_Ax3(gp_Pnt(),gp_Dir(0,0,1)),9.);cylinder.Transform(transform)
    a=np.array([[0.,1.,0.],[0.,0.,1.]])@matrix.T
    b=np.array([height,5.])+a@translation
    point=matrix@np.array([start_x,height,5.])+translation
    result=_linear_cylinder_point(point,a,b,cylinder)
    expected=matrix@np.array([expected_x,height,5.])+translation
    assert result==pytest.approx(expected,abs=1e-7)
    assert a@result==pytest.approx(b,abs=1e-9)


def test_inconsistent_and_nonintersecting_cylinder_constraints_are_not_claimed_exact():
    cylinder=gp_Cylinder(gp_Ax3(gp_Pnt(),gp_Dir(0,0,1)),9.)
    point=np.array([1.,10.,5.]);a=np.array([[0.,1.,0.],[0.,0.,1.]])
    assert _linear_cylinder_point(point,a,np.array([10.,5.]),cylinder) is None
    assert _linear_cylinder_point(point,np.vstack([a,a[0]]),np.array([9.,5.,8.]),cylinder) is None
    assert _linear_cylinder_point(point,np.eye(3),point,cylinder) is None


@pytest.mark.parametrize('start',[1e7,1e8,1e10,-1e8])
def test_distant_point_on_same_line_does_not_collapse_two_cylinder_intersections(start):
    cylinder=gp_Cylinder(gp_Ax3(gp_Pnt(),gp_Dir(0,0,1)),9.)
    point=np.array([start,0.,5.]);a=np.array([[0.,1.,0.],[0.,0.,1.]])
    result=_linear_cylinder_point(point,a,np.array([0.,5.]),cylinder)
    assert result==pytest.approx([math.copysign(9.,start),0.,5.],abs=1e-9)


@pytest.mark.parametrize('angle',[0.,.57])
def test_actual_bent_wall_has_shared_tangent_seams_stable_normals_and_thickness(angle):
    from fixture_geometry import cylinder,box,cut,fuse
    from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from caelab_prep.reconstruction.cad import extract_midsurface
    from caelab_prep.reconstruction.cad.midsurface import _measure
    from caelab_prep.reconstruction.cad.audit import surface_area,topology_summary
    bend=cut(BRepPrimAPI_MakeCylinder(6.,40.,math.pi/2).Shape(),cylinder(4,42,(0,0,-1)))
    source=fuse(fuse(bend,box(2,30,40,(4,-30,0))),box(50,2,40,(-50,4,0)))
    transform=gp_Trsf();transform.SetRotation(gp_Ax1(gp_Pnt(),gp_Dir(1,2,3)),angle)
    translation=np.array([17.,-23.,41.]);transform.SetTranslationPart(gp_Vec(*translation))
    matrix=np.array([[transform.Value(i,j) for j in range(1,4)] for i in range(1,4)])
    result=extract_midsurface(BRepBuilderAPI_Transform(source,transform,True).Shape())
    assert result.status=='candidate' and not result.regions and len(result.faces)==3
    assert BRepCheck_Analyzer(result.shape).IsValid()
    assert surface_area(result.shape)==pytest.approx((80+math.pi*2.5)*40,abs=1e-6)
    topology=topology_summary(result.shape)
    assert topology['components_by_shared_edges']==1
    assert topology['edge_lengths']['two_face_interface']==pytest.approx(80.,abs=1e-7)
    expected=[(np.array([-25.,5.,20.]),np.array([0.,-1.,0.])),
              (np.array([10/math.pi,10/math.pi,20.]),np.array([2**-.5,2**-.5,0.])),
              (np.array([5.,-15.,20.]),np.array([-1.,0.,0.]))]
    for face in result.faces:
        measured=_measure(face.shape,0)
        centre,normal=min(expected,key=lambda pair:np.linalg.norm(matrix@pair[0]+translation-measured.centre))
        assert measured.centre==pytest.approx(matrix@centre+translation,abs=1e-7)
        assert measured.normal==pytest.approx(matrix@normal,abs=1e-7)
        assert face.thickness==pytest.approx(2.,abs=1e-7)
