import hashlib,json
import numpy as np
import pytest
pytest.importorskip('OCC.Core.BRepPrimAPI',reason='pythonocc-core CAD runtime required')
from fixture_geometry import make_fixture
from caelab_prep.reconstruction.cad import extract_midsurface,MidsurfaceConfig
from caelab_prep.reconstruction.cad.io import write_brep
from caelab_prep.reconstruction.cad.thickness import build_thickness_field,interpolate_field_uv


@pytest.fixture(scope='module')
def fitted(tmp_path_factory):
    folder=tmp_path_factory.mktemp('spatial-thickness')
    result=extract_midsurface(make_fixture('variable_curved_plate'),MidsurfaceConfig(time_limit_seconds=None))
    path=folder/'midsurface.brep';write_brep(result.shape,path)
    return result,build_thickness_field(result,hashlib.sha256(path.read_bytes()).hexdigest())


def test_automatic_fitted_wall_exposes_exact_boundary_samples_and_finite_contract(fitted):
    result,field=fitted
    assert result.status=='candidate' and len(result.faces)==1 and not result.regions
    assert not result.coverage_verified and field['nominal_face_thickness_is_not_field']
    assert field['state']=='current' and field['length_unit']=='mm'
    assert field['faces'][0]['boundary_sample_count']>4
    assert field['faces'][0]['max_sampled_balance_error']<1e-4
    assert all(len(s['uv'])==2 and len(s['position'])==3 for s in field['samples'])
    assert min(s['thickness'] for s in field['samples'])<2
    assert max(s['thickness'] for s in field['samples'])>5
    json.dumps(field,allow_nan=False)


def test_field_interpolation_is_face_local_and_never_extrapolates(fitted):
    _,field=fitted;uv=field['samples'][0]['uv']
    values=interpolate_field_uv(field,0,[uv,[-100,-100]])
    assert values[0]==pytest.approx(field['samples'][0]['thickness']) and np.isnan(values[1])
    assert np.isnan(interpolate_field_uv(field,999,[uv])[0])
    assert np.isnan(interpolate_field_uv({**field,'state':'stale_geometry'},0,[uv])[0])


def test_stale_uv_hints_fall_back_to_projection_on_the_current_surface(fitted):
    import copy
    result,field=fitted
    stale=copy.copy(result)
    stale.thickness_samples=[{**sample,'uv':[0.,0.]} for sample in result.thickness_samples]
    rebuilt=build_thickness_field(stale,field['geometry_sha256'])
    assert len(rebuilt['samples'])==len(field['samples'])
    expected=np.array([[*s['position'],s['thickness']] for s in field['samples']])
    actual=np.array([[*s['position'],s['thickness']] for s in rebuilt['samples']])
    assert np.allclose(actual,expected,rtol=0,atol=1e-6)


def test_field_projection_does_not_hide_an_inaccurate_3d_boundary():
    from OCC.Core.BRep import BRep_Builder,BRep_Tool
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopoDS import topods
    from OCC.Core.Geom import Geom_Curve
    from OCC.Core.gp import gp_Pln,gp_Pnt,gp_Dir,gp_Vec
    from caelab_prep.reconstruction.cad.midsurface import MidsurfaceResult,MidFace
    planes=[BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0,0,z),gp_Dir(0,0,1)),0.,10.,0.,10.).Face() for z in (0.,1.,2.)]
    middle=planes[1]
    edge=topods.Edge(TopExp_Explorer(middle,TopAbs_EDGE).Current())
    curve,_,_=BRep_Tool.Curve(edge)
    curve=Geom_Curve.DownCast(curve.Copy());curve.Translate(gp_Vec(0,0,.001))
    # The face p-curve stays exactly on z=1, as can happen when a Boolean's
    # accepted 3D intersection approximation has a larger edge tolerance.
    BRep_Builder().UpdateEdge(edge,curve,.002)
    result=MidsurfaceResult(shape=middle,faces=[MidFace(middle,0,2.,(0,1))],
        thickness_field_info=[dict(wall_id=0,source_surfaces=(planes[0],planes[2]),
                                   support_kind='plane',sampling_grid=5)])
    with pytest.raises(ValueError,match='3D boundary distance balance'):
        build_thickness_field(result,'0'*64)


def test_display_uses_spatial_values_and_marks_stale_geometry_unknown(fitted,tmp_path):
    from caelab_prep.reconstruction.cad.preview import write_preview
    result,field=fitted
    metadata=write_preview(result.shape,tmp_path/'current.npz',result.faces,linear_deflection=.2,thickness_field=field)
    assert metadata['uncovered_thickness_triangles']==0
    with np.load(tmp_path/'current.npz') as data:
        assert data['display_only'].item()
        assert np.isfinite(data['thickness']).all()
        assert np.min(data['thickness'])<2 and np.max(data['thickness'])>5
    stale=write_preview(result.shape,tmp_path/'stale.npz',result.faces,linear_deflection=.2,thickness_field={**field,'state':'stale_geometry'})
    assert stale['uncovered_thickness_triangles']==stale['triangle_count']
    with np.load(tmp_path/'stale.npz') as data:assert np.isnan(data['thickness']).all()


def test_variable_fitting_can_be_disabled_without_claiming_geometry():
    result=extract_midsurface(make_fixture('variable_curved_plate'),MidsurfaceConfig(fit_variable_walls=False))
    assert result.shape is None and result.status=='failed' and result.regions


@pytest.mark.parametrize('fixture,expected',[
    ('plate',3.),('cylindrical_shell',2.),('conical_shell',2/np.sqrt(1+1/36)),
    ('spherical_shell',2.),('toroidal_shell',2.),
])
def test_constant_field_proof_uses_exact_source_and_middle_supports(fixture,expected):
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.thickness import analytic_constant_thickness
    shape=make_fixture(fixture);sources=_faces(shape)
    result=extract_midsurface(shape,MidsurfaceConfig(time_limit_seconds=None))
    assert result.faces
    for face in result.faces:
        proof=analytic_constant_thickness([sources[i] for i in face.source_faces],face.shape)
        assert proof is not None and proof['thickness']==pytest.approx(expected,abs=1e-8)
        assert proof['value_method'].startswith('exact ')


def test_varying_planar_wall_is_not_promoted_from_nominal_to_constant():
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.thickness import analytic_constant_thickness
    shape=make_fixture('variable_plate');sources=_faces(shape)
    result=extract_midsurface(shape,MidsurfaceConfig(time_limit_seconds=None))
    assert all(analytic_constant_thickness([sources[i] for i in face.source_faces],face.shape) is None for face in result.faces)


def test_mixed_constant_and_variable_faces_cover_display_without_nominal_substitution(tmp_path):
    from fixture_geometry import box,fuse
    from caelab_prep.reconstruction.cad.preview import write_preview
    shape=fuse(make_fixture('variable_curved_plate'),box(20,40,6,(60,0,0)))
    result=extract_midsurface(shape,MidsurfaceConfig(time_limit_seconds=None))
    assert result.status=='candidate' and not result.regions
    path=tmp_path/'mixed.brep';write_brep(result.shape,path)
    field=build_thickness_field(result,hashlib.sha256(path.read_bytes()).hexdigest())
    assert {row['face_id'] for row in field['faces']}==set(range(len(result.faces)))
    constants=[row for row in field['faces'] if row['value_kind']=='constant']
    sampled=[row for row in field['faces'] if row['value_kind']=='samples']
    assert constants and sampled
    for row in constants:
        assert row['thickness']==pytest.approx(6.) and row['sample_count']==0
        lo,hi,bottom,top=row['uv_bounds'];point=[(lo+hi)/2,(bottom+top)/2]
        assert interpolate_field_uv(field,row['face_id'],[point])[0]==pytest.approx(6.)
        assert np.isnan(interpolate_field_uv({**field,'state':'stale_geometry'},row['face_id'],[point])[0])
    preview=write_preview(result.shape,tmp_path/'mixed.npz',result.faces,linear_deflection=.2,thickness_field=field)
    assert preview['uncovered_thickness_triangles']==0
    with np.load(tmp_path/'mixed.npz') as data:
        assert np.isfinite(data['thickness']).all()
        for row in constants:
            assert np.allclose(data['thickness'][data['face_ids']==row['face_id']],6.)
    json.dumps(field,allow_nan=False)


def test_tapered_planar_plate_field_matches_exact_bisector_distance(tmp_path):
    result=extract_midsurface(make_fixture('variable_plate'),MidsurfaceConfig(time_limit_seconds=None))
    path=tmp_path/'tapered.brep';write_brep(result.shape,path)
    field=build_thickness_field(result,hashlib.sha256(path.read_bytes()).hexdigest())
    assert field is not None and len(field['faces'])==1
    assert field['faces'][0]['value_method']=='sum of exact normal distances to paired plane supports'
    assert field['faces'][0]['max_sampled_balance_error']<1e-7
    for sample in field['samples']:
        x,_,z=sample['position']
        expected=2*(2+x/40)/(1+np.sqrt(1+(1/40)**2))
        assert sample['thickness']==pytest.approx(expected,abs=1e-7)
        assert sample['thickness']==pytest.approx(2*z,abs=1e-7)
    assert np.ptp([row['thickness'] for row in field['samples']])>1.9


def test_drafted_rib_preserves_constant_base_and_exact_variable_rib_field(tmp_path):
    result=extract_midsurface(make_fixture('drafted_rib'),MidsurfaceConfig(time_limit_seconds=None))
    path=tmp_path/'drafted.brep';write_brep(result.shape,path)
    field=build_thickness_field(result,hashlib.sha256(path.read_bytes()).hexdigest())
    assert {row['face_id'] for row in field['faces']}==set(range(len(result.faces)))
    assert len([row for row in field['faces'] if row['value_kind']=='constant'])==2
    for row in field['faces']:
        if row['value_kind']=='constant':assert row['thickness']==pytest.approx(3.)
    for sample in field['samples']:
        z=sample['position'][2]
        assert sample['thickness']==pytest.approx((2-.04*(z-3))/np.sqrt(1+.02**2),abs=1e-7)
    assert max(row['max_sampled_balance_error'] for row in field['faces'] if row['value_kind']=='samples')<1e-7


def test_field_evaluation_failure_retains_cad_but_never_promotes_field_to_current(tmp_path,monkeypatch):
    from caelab_prep.reconstruction.cad import thickness
    from caelab_prep.reconstruction.cad.operation_worker import run
    from caelab_prep.reconstruction.cad_thickness import validate_field
    source=tmp_path/'source.brep';write_brep(make_fixture('variable_plate'),source)
    def unavailable(*args,**kwargs):raise ValueError('independent forced field failure')
    monkeypatch.setattr(thickness,'build_thickness_field',unavailable)
    report=run({'operation':'midsurface','input_files':[str(source)],'parameters':{'time_limit_seconds':None}},tmp_path/'output')
    assert report['bodies'] and report['adoptable'] and report['status']=='partial'
    assert 'analysis mesh adoption is blocked' in report['warnings'][0]
    body=report['bodies'][0];field=body['metadata']['thickness_field']
    assert field['state']=='unavailable' and 'forced field failure' in field['reason']
    assert report['metadata']['extractions'][0]['solids'][0]['status']=='partial'
    with pytest.raises(ValueError,match='edited geometry'):
        validate_field(field,source_sha256=field['geometry_sha256'],length_unit='mm')
    with np.load(tmp_path/'output'/body['preview']['file']) as data:
        assert np.isnan(data['thickness']).all()
