from types import SimpleNamespace
import numpy as np
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI', reason='pythonocc-core CAD runtime required')

from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCC.Core.gp import gp_Pln,gp_Pnt,gp_Dir
from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector,opposing_face_groups


def rectangle(x0,x1,y0,y1,z=0.):
    return BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0,0,z),gp_Dir(0,0,1)),x0,x1,y0,y1).Face()


def test_group_projection_preserves_trimmed_gap_and_resets_native_query(tmp_path):
    from caelab_prep.reconstruction.cad.io import write_brep
    faces=[rectangle(0,1,0,1),rectangle(2,3,0,1)]
    projector=FaceGroupProjector(faces)
    before=tmp_path/'before.brep';after=tmp_path/'after.brep'
    write_brep(projector.shape,before)
    for xyz,expected in [((.2,.5,1),(.2,.5,0)),((1.4,.5,1),(1,.5,0)),((4,2,-2),(3,1,0)),((.2,.5,1),(.2,.5,0))]:
        assert np.allclose(projector(np.array(xyz)),expected,rtol=0,atol=1e-9)
    write_brep(projector.shape,after)
    assert before.read_bytes()==after.read_bytes()


def test_group_projection_keeps_hole_and_midpoint_balances_finite_faces():
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.freeform import _middle
    lower=_faces(BRepAlgoAPI_Cut(rectangle(0,3,0,3),rectangle(1,2,1,2)).Shape())
    opposite=FaceGroupProjector(lower)
    nearest=opposite(np.array([1.4,1.5,1.]))
    assert np.allclose(nearest,[1,1.5,0],rtol=0,atol=1e-9)
    source=FaceGroupProjector([rectangle(0,3,0,3,2.)])
    centre,thickness=_middle(np.array([1.4,1.5,2.]),None,None,None,None,1e-7,projectors=(source,opposite))
    da=np.linalg.norm(centre-source(centre));db=np.linalg.norm(centre-opposite(centre))
    assert abs(da-db)<1e-7 and thickness==pytest.approx(da+db,abs=1e-7)
    assert centre[2]<1  # an untrimmed lower plane would return z=1 incorrectly


@pytest.mark.parametrize('support_kind',['plane','fitted'])
def test_group_thickness_never_replaces_a_trimmed_hole_with_infinite_planes(support_kind):
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
    from caelab_prep.reconstruction.cad.midsurface import _faces,MidsurfaceResult,MidFace
    from caelab_prep.reconstruction.cad.thickness import build_thickness_field
    lower=_faces(BRepAlgoAPI_Cut(rectangle(0,3,0,3),rectangle(1,2,1,2)).Shape())[0]
    upper=rectangle(0,3,0,3,2.)
    middle=rectangle(1.2,1.8,1.2,1.8,1.)
    result=MidsurfaceResult(shape=middle,faces=[MidFace(middle,0,2.,(0,1))],
        thickness_samples=[dict(wall_id=0,position=[1.4,1.5,1.],uv=[1.4,1.5])],
        thickness_field_info=[dict(wall_id=0,source_surfaces=(lower,upper),
             support_groups=((lower,),(upper,)),support_kind=support_kind,sampling_grid=5)])
    # The infinite support planes would accept every point at z=1. Actual
    # trimmed source distances reveal the lower hole and reject this surface.
    with pytest.raises(ValueError,match='distance balance'):
        build_thickness_field(result,'0'*64)


def skin(index,area,width,hits,measure):
    return SimpleNamespace(index=index,area=area,width=width,hits=[(target,distance,[],[]) for target,distance in hits],
                           sample_area_measure=area,hit_area_measure=measure)


def test_group_retains_short_transition_and_excludes_long_cap_ray():
    skins=[skin(0,10,5,[(1,1),(2,1)],{1:9,2:1}),
           skin(1,9,5,[(0,1)],{0:9}),
           skin(2,1,.01,[(0,1)],{0:1}),
           skin(3,1,.1,[(1,40)],{1:1})]
    groups=opposing_face_groups(skins,[{1,2}])
    assert len(groups)==1
    assert groups[0].sides==((0,),(1,2))
    assert groups[0].connected_sides and groups[0].bipartite
    assert groups[0].sampled_area_overlap==pytest.approx((1.,1.))


def test_odd_pair_cycle_and_disconnected_skin_group_remain_unresolved():
    skins=[skin(0,1,5,[(1,1),(2,1)],{1:.5,2:.5}),
           skin(1,1,5,[(2,1)],{2:1}),skin(2,1,5,[],{})]
    assert not opposing_face_groups(skins,[])[0].bipartite
    skins[1]=skin(1,1,5,[(0,1)],{0:1})
    group=opposing_face_groups(skins,[])[0]
    assert group.bipartite and not group.connected_sides


def test_targeted_ray_quadrature_keeps_unsampled_targets_available():
    import math,time
    from fixture_geometry import box
    from caelab_prep.reconstruction.cad.midsurface import _faces,_measure,_sample_walls,MidsurfaceConfig
    solid=box(10,8,1)
    skins=[_measure(face,index) for index,face in enumerate(_faces(solid))]
    selected=max(skins,key=lambda item:item.area)
    _sample_walls(solid,skins,MidsurfaceConfig(),time.monotonic()+5,None,sample_indices={selected.index})
    assert selected.sample_count==25
    assert selected.sample_area_measure==pytest.approx(selected.area,abs=1e-10)
    assert math.fsum(selected.hit_area_measure.values())==pytest.approx(selected.area,abs=1e-10)
    assert len(selected.hit_area_measure)==1
    target=next(iter(selected.hit_area_measure))
    assert target!=selected.index and skins[target].sample_count==0
