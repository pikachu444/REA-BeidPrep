import math
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI',reason='pythonocc-core CAD runtime required')
from fixture_geometry import make_fixture
from caelab_prep.reconstruction.cad import extract_midsurface,MidsurfaceConfig
from caelab_prep.reconstruction.cad.midsurface import ExtractionCancelled
from caelab_prep.reconstruction.cad.audit import surface_area,sampled_distance


EXPECTED_AREAS={
    'plate':80*60,
    'perforated_plate':80*60-math.pi*7**2,
    'angle':7200,
    't_rib':80*60+60*21.5,
    'cross_ribs':80*60+(80+60)*21.5,
    'boss':80*60-math.pi*7**2+2*math.pi*8.5*21.5,
    'boss_ribs':80*60-math.pi*7**2+2*math.pi*8.5*21.5+(80+60-4*8.5)*17.5,
    'drafted_rib':80*60+60*21.5,
    'variable_plate':80*60/math.cos(math.atan(2/80)/2),
    'stepped_plate':80*60+60,
    'cylindrical_shell':2*math.pi*21*60,
    'filleted_rib':80*60+60*21.5,
    'spherical_shell':4*math.pi*21**2,
    'toroidal_shell':4*math.pi**2*30*9,
    'conical_shell':math.pi*52*math.hypot(60,10),
    'terraced_plate':80*60+60*.1,
    'annular_flange':math.pi*(36**2-26**2)+2*math.pi*32*31.5,
}


@pytest.mark.parametrize('name,expected',EXPECTED_AREAS.items())
def test_analytic_area_and_explicit_unverified_coverage(name,expected):
    result=extract_midsurface(make_fixture(name))
    assert result.status=='candidate'
    assert result.regions==[]
    assert not result.coverage_verified
    assert surface_area(result.shape)==pytest.approx(expected,rel=1e-9,abs=1e-8)
    assert result.faces and all(f.thickness>0 for f in result.faces)


def test_cross_rib_has_connected_intersections_and_two_thickness_groups():
    result=extract_midsurface(make_fixture('cross_ribs'))
    assert sorted(g['thickness'] for g in result.thickness_groups())==[2.,3.]
    assert len(result.junctions)>=4
    assert len(result.faces)==8


def test_rigid_transform_equivariance_for_drafted_rib():
    from OCC.Core.gp import gp_Ax1,gp_Pnt,gp_Dir,gp_Trsf,gp_Vec
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Transform
    source=make_fixture('drafted_rib');base=extract_midsurface(source)
    transform=gp_Trsf();transform.SetRotation(gp_Ax1(gp_Pnt(0,0,0),gp_Dir(1,2,3)),.57)
    transform.SetTranslationPart(gp_Vec(170,-80,45))
    moved=BRepBuilderAPI_Transform(source,transform,True).Shape()
    result=extract_midsurface(moved)
    expected=BRepBuilderAPI_Transform(base.shape,transform,True).Shape()
    assert surface_area(result.shape)==pytest.approx(surface_area(expected),rel=1e-10)
    assert sampled_distance(expected,result.shape,3)['max_distance']<1e-7
    assert sampled_distance(result.shape,expected,3)['max_distance']<1e-7


def test_cancellation_does_not_mutate_input():
    source=make_fixture('boss_ribs');before=surface_area(source)
    with pytest.raises(ExtractionCancelled):extract_midsurface(source,cancel=lambda:True)
    assert surface_area(source)==before


def test_invalid_settings_fail_before_geometry_work():
    for params in [{'samples_per_direction':2},{'thickness_step':0},{'time_limit_seconds':0},{'angular_opposition':1}]:
        with pytest.raises(ValueError):MidsurfaceConfig(**params)


def test_curved_plate_keeps_freeform_surface_and_positive_thickness():
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    result=extract_midsurface(make_fixture('curved_plate'))
    assert result.status=='candidate' and not result.regions
    assert BRepCheck_Analyzer(result.shape).IsValid()
    assert len(result.faces)==1
    assert 2.4<result.faces[0].thickness<2.5
    assert abs(surface_area(result.shape)-2437.772040214986)<1e-7


def test_constant_normal_offset_wall_preserves_analytic_midpoint_after_brep_roundtrip(tmp_path):
    from fixture_geometry import normal_offset_wall
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from caelab_prep.reconstruction.cad.io import read_shape,write_brep
    source,expected=normal_offset_wall()
    result=extract_midsurface(source,MidsurfaceConfig(time_limit_seconds=None))
    assert result.status=='candidate' and not result.regions
    assert len(result.faces)==1
    assert result.faces[0].thickness==pytest.approx(2.5,abs=1e-8)
    output=tmp_path/'curved-middle.brep'
    write_brep(result.shape,output)
    restored=read_shape(output)
    assert BRepCheck_Analyzer(restored).IsValid()
    assert surface_area(restored)==pytest.approx(surface_area(expected),rel=1e-10)
    assert sampled_distance(expected,restored,7)['max_distance']<1e-6
    assert sampled_distance(restored,expected,7)['max_distance']<1e-6


def test_shared_topology_detects_cross_rib_branch_interfaces():
    from caelab_prep.reconstruction.cad.audit import topology_summary
    result=extract_midsurface(make_fixture('cross_ribs'))
    topology=topology_summary(result.shape)
    assert topology['components_by_shared_edges']==1
    assert topology['edge_counts']['branch_interface']>0


def test_surface_input_is_rejected_instead_of_reported_as_a_solid():
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.gp import gp_Pln,gp_Pnt,gp_Dir
    face=BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(),gp_Dir(0,0,1)),0,20,0,20).Face()
    with pytest.raises(ValueError,match='requires one solid'):extract_midsurface(face)


@pytest.mark.parametrize('params',[{'ray_tolerance':math.nan},{'sewing_tolerance':math.inf},{'samples_per_direction':5.5},{'grouping_relative_tolerance':0}])
def test_nonfinite_and_inconsistent_config_is_rejected(params):
    with pytest.raises(ValueError):MidsurfaceConfig(**params)


def test_file_worker_emits_geometry_and_honest_report(tmp_path):
    from caelab_prep.reconstruction.cad.io import write_brep,read_shape
    from caelab_prep.reconstruction.cad.__main__ import run
    source=tmp_path/'source.brep';write_brep(make_fixture('boss_ribs'),source)
    report=run(source,tmp_path/'output')
    assert report['status']=='candidate' and report['source_solid_count']==1
    assert not report['full_feature_equivalence_verified']
    assert not report['coverage_verified']
    entry=report['solids'][0]
    assert len(entry['source_face_audit'])>len(entry['face_properties'])
    assert entry['thickness_groups']
    written=read_shape(tmp_path/'output'/entry['output_brep'])
    assert surface_area(written)==pytest.approx(EXPECTED_AREAS['boss_ribs'])


def test_angle_junction_is_shared_topology_after_extension():
    from caelab_prep.reconstruction.cad.audit import topology_summary
    result=extract_midsurface(make_fixture('angle'))
    topology=topology_summary(result.shape)
    assert topology['components_by_shared_edges']==1
    assert topology['edge_lengths']['two_face_interface']==pytest.approx(80)


def test_boss_rib_attachment_curves_split_cylinder_into_connected_patches():
    from caelab_prep.reconstruction.cad.audit import topology_summary
    result=extract_midsurface(make_fixture('boss_ribs'));topology=topology_summary(result.shape)
    assert topology['face_count']==13
    assert topology['components_by_shared_edges']==1
    expected_branch_length=2*math.pi*8.5+(80+60-4*8.5)+4*17.5
    assert topology['edge_lengths']['branch_interface']==pytest.approx(expected_branch_length)


def test_preview_keeps_model_coordinates_face_ids_and_thickness(tmp_path):
    import numpy as np
    from caelab_prep.reconstruction.cad.preview import write_preview
    result=extract_midsurface(make_fixture('t_rib'))
    path=tmp_path/'preview.npz';metadata=write_preview(result.shape,path,result.faces)
    with np.load(path) as data:
        assert data['display_only'].item() is True
        positions=data['positions'];triangles=data['triangles'];ids=data['face_ids'];thickness=data['thickness']
        assert positions.shape[1]==3 and triangles.shape[1]==3
        assert np.min(triangles)>=0 and np.max(triangles)<len(positions)
        assert len(ids)==len(triangles)==len(thickness)
        assert np.all(np.isfinite(thickness)) and set(np.round(thickness,6))=={2.,3.}
        assert np.min(positions[:,2])==pytest.approx(1.5)
        assert np.max(positions[:,2])==pytest.approx(23.)
        assert metadata['missing_face_ids']==[]


def test_explicit_no_deadline_keeps_geometry_and_cancellation():
    result=extract_midsurface(make_fixture('plate'),MidsurfaceConfig(time_limit_seconds=None))
    assert surface_area(result.shape)==pytest.approx(4800)
    with pytest.raises(ExtractionCancelled):extract_midsurface(make_fixture('plate'),MidsurfaceConfig(time_limit_seconds=None),cancel=lambda:True)


def test_preview_native_edge_ids_are_not_triangle_edges(tmp_path):
    import numpy as np
    from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox
    from caelab_prep.reconstruction.cad.preview import write_preview
    metadata=write_preview(BRepPrimAPI_MakeBox(10,20,30).Shape(),tmp_path/'box.npz')
    with np.load(tmp_path/'box.npz') as data:
        assert len(set(data['edge_ids']))==12
        assert len(data['edge_segments'])==12
        assert data['edge_positions'].shape[1]==3
        assert metadata['missing_edge_ids']==[]


def test_sparse_annular_flange_has_connected_sheet_and_tube():
    from caelab_prep.reconstruction.cad.audit import topology_summary
    result=extract_midsurface(make_fixture('annular_flange'))
    topology=topology_summary(result.shape)
    assert len(result.faces)==3
    assert sorted(group['thickness'] for group in result.thickness_groups())==[2.,3.]
    assert topology['components_by_shared_edges']==1
    assert topology['edge_lengths']['branch_interface']==pytest.approx(2*math.pi*32)


def test_sampling_grid_above_previous_static_limit_executes_actual_rays():
    result=extract_midsurface(make_fixture('plate'),MidsurfaceConfig(samples_per_direction=53,time_limit_seconds=None))
    assert result.status=='candidate' and len(result.faces)==1
    assert surface_area(result.shape)==pytest.approx(4800)
    assert max(face['normal_ray_samples'] for face in result.source_face_audit)==53*53


def test_sampling_memory_admission_precedes_numpy_grid_allocation(monkeypatch):
    import numpy as np
    from caelab_prep.application import storage
    source=make_fixture('plate')
    monkeypatch.setattr(storage,'available_memory',lambda:1024)
    def unexpected_allocation(*args,**kwargs):
        pytest.fail('grid allocation must follow resource admission')
    monkeypatch.setattr(np,'arange',unexpected_allocation)
    with pytest.raises(storage.ResourceCapacityError) as error:
        extract_midsurface(source,MidsurfaceConfig(samples_per_direction=2**31-1,time_limit_seconds=None))
    assert error.value.details['available_bytes']==1024
    assert error.value.details['required_bytes']>1024


def test_adaptive_sampling_checks_current_additional_memory(monkeypatch):
    from caelab_prep.application import storage
    source=make_fixture('annular_flange')
    original=storage.require_memory
    labels=[]
    def changing_capacity(required_bytes,*,label,**kwargs):
        labels.append(label)
        return original(required_bytes,label=label,available_bytes=0 if 'adaptive' in label else 10**12)
    monkeypatch.setattr(storage,'require_memory',changing_capacity)
    with pytest.raises(storage.ResourceCapacityError,match='adaptive wall sampling'):
        extract_midsurface(source,MidsurfaceConfig(time_limit_seconds=None))
    assert len(labels)>=2 and 'adaptive' in labels[-1]
