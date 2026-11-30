"""Thin-wall continuations may be shorter than their physical thickness."""
import math
import numpy as np
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI',reason='pythonocc-core CAD runtime required')
from fixture_geometry import box,cylinder,cut,fuse
from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCC.Core.BRepCheck import BRepCheck_Analyzer
from OCC.Core.gp import gp_Ax1,gp_Pnt,gp_Dir,gp_Trsf,gp_Vec
from caelab_prep.reconstruction.cad import extract_midsurface,MidsurfaceConfig
from caelab_prep.reconstruction.cad.audit import surface_area,topology_summary
from caelab_prep.reconstruction.cad.midsurface import _group,_measure,_faces,_sample_walls


def short_bend(length):
    bend=cut(BRepPrimAPI_MakeCylinder(6.,40.,math.pi/2).Shape(),cylinder(4,42,(0,0,-1)))
    return fuse(fuse(bend,box(2,length,40,(4,-length,0))),box(length,2,40,(-length,4,0)))


@pytest.mark.parametrize('length',[.1,.5,1.,3.])
@pytest.mark.parametrize('rotate',[False,True])
def test_short_planar_continuations_retain_geometry_thickness_and_shared_seams(length,rotate):
    source=short_bend(length)
    if rotate:
        transform=gp_Trsf();transform.SetRotation(gp_Ax1(gp_Pnt(),gp_Dir(1,2,3)),.57)
        transform.SetTranslationPart(gp_Vec(170,-80,45))
        source=BRepBuilderAPI_Transform(source,transform,True).Shape()
    result=extract_midsurface(source)
    assert result.status=='candidate' and not result.regions
    assert len(result.faces)==3 and BRepCheck_Analyzer(result.shape).IsValid()
    # Unchanged original callable also returns these analytic areas for the
    # .5 and 1 mm authored cases; no original geometry is needed in this test.
    assert surface_area(result.shape)==pytest.approx((2*length+2.5*math.pi)*40,abs=1e-6)
    assert all(face.thickness==pytest.approx(2.,abs=1e-7) for face in result.faces)
    topology=topology_summary(result.shape)
    assert topology['components_by_shared_edges']==1
    assert topology['edge_lengths']['two_face_interface']==pytest.approx(80.,abs=1e-7)
    assert result.coverage_verified is False
    assert sum(skin['classification']=='paired_wall_skin' for skin in result.source_face_audit)==6


def test_narrow_pair_needs_adjoining_established_wall_and_matching_thickness():
    import time
    source=short_bend(.5);skins=[_measure(face,i) for i,face in enumerate(_faces(source))]
    config=MidsurfaceConfig();_sample_walls(source,skins,config,time.monotonic()+10,None)
    # Valid ray evidence alone cannot turn a disconnected short slab into a
    # continuation; the existing topology must link it to an established wall.
    no_adjacency=_group(skins,config,edge_owners=[])
    assert len(no_adjacency)==1 and no_adjacency[0].kind=='cylinder'
    for skin in skins:
        if skin.kind==1:skin.thickness=1.
    mismatched=_group(skins,config)
    assert not any(wall.kind=='plane' for wall in mismatched)


def test_thick_end_caps_are_not_promoted_by_narrow_continuation_recovery():
    result=extract_midsurface(box(80,60,3))
    assert len(result.faces)==1 and surface_area(result.shape)==pytest.approx(4800.)
    paired=[skin for skin in result.source_face_audit if skin['classification']=='paired_wall_skin']
    assert len(paired)==2 and all(skin['median_thickness']==pytest.approx(3.) for skin in paired)
