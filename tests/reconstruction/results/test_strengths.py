from pathlib import Path
from dataclasses import replace
import json
import numpy as np
import pytest
from caelab_prep.reconstruction.results.strengths import Allowables,in_plane_utilisation,isotropic_safety_factor
from caelab_prep.reconstruction.results import ResultError,ResultField,ResultFrame,Provenance
CASES=json.loads(Path(__file__).with_name('fixtures').joinpath('strength-original.json').read_text())['fixtures']
@pytest.mark.parametrize('case',CASES)
def test_original_allowable_resolution_and_two_dimensional_criteria(case):
    if case['operation']=='resolve':
        parameters=case['parameters'];outside_ui_domain=parameters.get('form')=='isotropic' and any(isinstance(v,(int,float)) and v<0 for v in parameters.values())
        # Direct original helper calls permit negative isotropic strength; its
        # positive-entry UI domain is enforced by this independent public API.
        if 'error_type' in case or outside_ui_domain:
            with pytest.raises(ResultError):Allowables(**parameters).resolve()
        else:
            result=Allowables(**parameters).resolve();expected={k:v for k,v in case['values'].items() if k!='source'}
            assert result.values.keys()==expected.keys()
            for key,value in expected.items():np.testing.assert_allclose(result.values[key],value,rtol=2e-15,atol=0)
            assert result.state==case['state'];assert result.assumed==case['assumed']
    else:
        value,terms=in_plane_utilisation([case['stress11_22_12']],case['allowables'],criterion=case['operation'])
        np.testing.assert_allclose(value,[case['utilisation']],rtol=2e-14,atol=1e-14);np.testing.assert_allclose(terms,[case['terms']],rtol=2e-14,atol=1e-14)


def test_isotropic_unit_guard_cap_modal_refusal_and_native_value_preservation():
    frame=ResultFrame(np.array([[0.,0,0],[1,0,0],[0,1,0]]),((0,1,2),),np.array([5]),{},Provenance('own','own','test','1'))
    stress=ResultField('von Mises','element',[40.],'MPa','stress','invariant',('von_mises',))
    allow=Allowables(form='isotropic',yield_t=200,yield_c=50,unit='MPa')
    result=isotropic_safety_factor(frame,stress,allow);assert result.values[0,0]==5
    np.testing.assert_equal(stress.values,[[40.]])
    assert isotropic_safety_factor(frame,replace(stress,values=[0]),allow).values[0,0]==1000
    with pytest.raises(ResultError,match='UNITS'):isotropic_safety_factor(frame,stress,replace(allow,unit='Pa'))
    with pytest.raises(ResultError,match='MODAL_STRENGTH'):isotropic_safety_factor(replace(frame,metadata={'op2':{'analysis_code':2}}),stress,allow)

from types import SimpleNamespace
from caelab_prep.reconstruction.results.strengths import blended_allowables,orthotropic_fields,orientation_from_mapping
BLEND=json.loads(Path(__file__).with_name('fixtures').joinpath('strength-blend-original.json').read_text())['fixtures']
@pytest.mark.parametrize('case',BLEND)
def test_original_orientation_strength_blending(case):
    result=blended_allowables(case['allowables'],[case['lambda1']],blend=case['blend'],cut=case['cut'])
    for key,expected in case['values'].items():np.testing.assert_allclose(result[key],[expected],rtol=2e-15)


def solid_fixture():
    points=np.array([[0.,0,0],[1,0,0],[0,1,0],[0,0,1],[2,0,0]])
    stress=ResultField('S','element',[[100,0,0,0,0,0],[0,50,0,0,0,0]],'MPa','stress','global',('xx','yy','zz','xy','yz','zx'))
    f=ResultFrame(points,((0,1,2,3),(1,4,2,3)),np.array([10,10]),{'S':stress},Provenance('own','sha','test','1'),node_ids=np.array([1,2,3,4,5]),element_ids=np.array([100,200]),part_ids=np.array([10,20]),length_unit='mm',geometry_state='reference')
    mesh=SimpleNamespace(points=points,node_ids=f.node_ids,element_ids=f.element_ids,connectivity=f.cells,families=('tetra','tetra'),unit='mm')
    mapping=SimpleNamespace(element_ids=np.array([200,100]),tensors=np.array([np.diag([1.,0,0]),np.diag([1.,0,0])]),status=np.array(['accepted','accepted'],dtype='U20'))
    return f,mesh,mapping


def test_fibre_native_join_reordered_mapping_coverage_and_reference_geometry():
    f,mesh,mapping=solid_fixture();axes,lam=orientation_from_mapping(f,mesh,mapping)
    np.testing.assert_equal(axes,[[1,0,0],[1,0,0]]);np.testing.assert_equal(lam,[1,1])
    mapping.status[0]='unmatched';axes,lam=orientation_from_mapping(f,mesh,mapping);assert np.isnan(axes[1]).all()
    with pytest.raises(ResultError,match='UNITS'):orientation_from_mapping(replace(f,length_unit='m'),mesh,mapping)
    with pytest.raises(ResultError,match='GEOMETRY'):orientation_from_mapping(replace(f,points=f.points+1),mesh,mapping)
    with pytest.raises(ResultError,match='CONNECTIVITY'):orientation_from_mapping(replace(f,cells=((0,2,1,3),f.cells[1])),mesh,mapping)
    u=ResultField('U','node',np.tile([0,0,2.],(5,1)),'mm','displacement','global')
    deformed=replace(f,points=f.points+u.values,geometry_state='deformed',fields={**f.fields,'U':u})
    axes2,lam2=orientation_from_mapping(deformed,mesh,mapping,displacement='U');np.testing.assert_equal(axes,axes2)


@pytest.mark.parametrize('criterion',['hill','wu'])
@pytest.mark.parametrize('scale',[1.,1e200,1e-200])
def test_directional_strength_axis_scale_invariance_and_unmatched_nan(criterion,scale):
    f,_,_=solid_fixture();allow=Allowables(unit='MPa',x_t=100,y_t=50,s_12=30)
    fields=orthotropic_fields(f,f.fields['S'],allow,np.array([[scale,0,0],[scale,0,0]]),[1,1],criterion=criterion)
    np.testing.assert_allclose(fields[0].values[:,0],[1,1],rtol=2e-15)
    result=orthotropic_fields(f,f.fields['S'],allow,np.array([[scale,0,0],[np.nan,0,0]]),[1,np.nan],criterion=criterion)
    assert result[0].coverage.tolist()==[True,False];assert np.isnan(result[0].values[1,0])
    with pytest.raises(ResultError,match='BASIS'):orthotropic_fields(f,replace(f.fields['S'],basis='unknown'),allow,[[1,0,0]]*2,[1,1])


@pytest.mark.parametrize('scale',[1e200,1e-200])
@pytest.mark.parametrize('criterion',['hill','wu'])
def test_failure_equation_scale_invariance(scale,criterion):
    a=Allowables(x_t=100*scale,y_t=50*scale,s_12=30*scale,x_c=80*scale,y_c=40*scale,weld=50*scale).resolve()
    value,_=in_plane_utilisation(np.array([[100.,0,0],[-80,0,0],[30,40,10]])*scale,a,criterion=criterion)
    reference,_=in_plane_utilisation([[100.,0,0],[-80,0,0],[30,40,10]],{k:v/scale for k,v in a.values.items()},criterion=criterion)
    np.testing.assert_allclose(value,reference,rtol=3e-15)


def test_arbitrary_scalar_is_not_silently_treated_as_von_mises():
    f,_,_=solid_fixture();allow=Allowables(form='isotropic',yield_t=100,unit='MPa')
    with pytest.raises(ResultError,match='STRESS'):isotropic_safety_factor(f,ResultField('xx','element',[2,3],'MPa','stress'),allow)
    result=isotropic_safety_factor(f,f.fields['S'],allow)
    np.testing.assert_allclose(result.values[:,0],[1,2])

@pytest.mark.parametrize('scale',[1e200,1e-200])
def test_von_mises_and_safety_factor_preserve_extreme_finite_unit_scales(scale):
    f,_,_=solid_fixture();stress=replace(f.fields['S'],values=f.fields['S'].values*scale)
    result=isotropic_safety_factor(f,stress,Allowables(form='isotropic',yield_t=100*scale,unit='MPa'))
    np.testing.assert_allclose(result.values[:,0],[1,2],rtol=2e-15)

from caelab_prep.reconstruction.results.strengths import weld_retention,fibre_frame_stress
WELD_ROTATION=json.loads(Path(__file__).with_name('fixtures').joinpath('strength-weld-rotation-original.json').read_text())['fixtures']
@pytest.mark.parametrize('case',WELD_ROTATION)
def test_original_weld_retention_and_fibre_frame_rotation(case):
    if case['operation']=='weld':np.testing.assert_allclose(weld_retention([np.nan if case['angle'] is None else case['angle']]),[case['retention']],rtol=2e-15)
    else:
        field=ResultField('S','element',np.array(case['matrix']).reshape(1,9),'MPa','stress','global',('xx','xy','xz','yx','yy','yz','zx','zy','zz'))
        local,valid=fibre_frame_stress(field,[case['axis']]);expected=np.array(case['local_matrix'])
        np.testing.assert_allclose(local,[[expected[0,0],expected[1,1],expected[0,1]]],rtol=2e-14,atol=1e-12);assert valid[0]


def test_weld_retention_and_principal_misalignment_pipeline():
    f,_,_=solid_fixture();allow=Allowables(x_t=100,y_t=50,s_12=30,unit='MPa')
    fields=orthotropic_fields(f,f.fields['S'],allow,[[1,0,0],[1,0,0]],[1,1],weld_retention=weld_retention([0,135]))
    np.testing.assert_allclose(fields[0].values[:,0],[2.5,1/.7]);np.testing.assert_allclose(fields[1].values[:,0],[.4,.7]);np.testing.assert_allclose(fields[3].values[:,0],[0,90])

UTILISATION=json.loads(Path(__file__).with_name('fixtures').joinpath('strength-utilisation-original.json').read_text())['fixtures']
@pytest.mark.parametrize('case',UTILISATION)
def test_original_composed_utilisation_rotation_blending_knockdown_and_live_mask(case):
    f,_,_=solid_fixture();matrices=np.asarray(case['matrix']);stress=ResultField('S','element',matrices.reshape(-1,9),'MPa','stress','global',('xx','xy','xz','yx','yy','yz','zx','zy','zz'),coverage=np.array(case['alive']))
    allow=Allowables(unit='MPa',**case['allowables'])
    result=orthotropic_fields(f,stress,allow,case['axis'],case['lambda1'],criterion=case['criterion'],blend=case['blend'],cut=.4,weld_retention=case['retention'])
    expected=np.array([np.nan if value is None else value for value in case['value']],dtype=np.float32)
    np.testing.assert_equal(result[0].values[:,0].astype(np.float32),expected)
    valid=result[0].coverage;np.testing.assert_equal(result[2].values[valid,0],np.asarray(case['mode'])[valid]);assert int((~valid).sum())==case['n_skipped']
