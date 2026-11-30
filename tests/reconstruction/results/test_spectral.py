from pathlib import Path
import json
import numpy as np
import pytest
from caelab_prep.reconstruction.results import ResultError
from caelab_prep.reconstruction.results.spectral import integrate_psd,interpolate_psd,response_psd,diagonal_load_psd,von_mises_quadratic

FIXTURES=json.loads(Path(__file__).with_name('fixtures').joinpath('spectral_oracle.json').read_text())['fixtures']


def complex_array(values):
    def restore(value):
        if isinstance(value,dict):return complex(value['real'],value['imag'])
        return [restore(item) for item in value] if isinstance(value,list) else value
    return np.asarray(restore(values))


@pytest.mark.parametrize('fixture',FIXTURES,ids=lambda f:f.get('name',f['kind']))
def test_original_own_input_random_numerical_contract(fixture):
    f=fixture;kind=f['kind']
    if kind=='quadratic':np.testing.assert_array_equal(von_mises_quadratic(f['headers']),f['expected'])
    elif kind=='input_psd':np.testing.assert_allclose(interpolate_psd(f['x'],f['y'],f['query']),f['expected'],rtol=1e-14)
    elif kind=='cumulative':np.testing.assert_allclose(integrate_psd(f['x'],f['y']).cumulative_rms**2,f['expected'],rtol=1e-14,atol=1e-14)
    elif kind=='stress':
        responses=np.stack([complex_array(v) for v in f['responses']],axis=-1);covariance=diagonal_load_psd(f['load_psd'])
        component=integrate_psd(f['frequencies'],response_psd(responses,covariance))
        vm=integrate_psd(f['frequencies'],response_psd(responses,covariance,quadratic=von_mises_quadratic(f['headers'])))
        ids=np.asarray(f['identities'])[:,0];expected,axis=f['expected'];np.testing.assert_array_equal(vm.frequencies,axis)
        for key,(rms,components,cumulative) in expected.items():
            rows=ids==int(key)
            assert vm.rms[rows].max()==pytest.approx(rms,rel=2e-14)
            np.testing.assert_allclose(component.rms[rows].max(axis=0),components,rtol=2e-14)
            np.testing.assert_allclose(vm.cumulative_rms[:,np.flatnonzero(rows)[np.argmax(vm.rms[rows])]],cumulative,rtol=1e-6)
    else:
        h=complex_array(f['responses'])[:,:,:3,None];density=response_psd(h,diagonal_load_psd(np.asarray(f['load_psd'])[:,None]))
        full=np.full((len(density),4,3),np.nan);full[:,:3]=density
        value=integrate_psd(f['frequencies'],full,allow_partial=True)
        np.testing.assert_allclose(value.rms[:3],np.array(f['expected'])[:3,:3],rtol=1e-6)
        np.testing.assert_allclose(np.linalg.norm(value.rms[:3],axis=1),np.array(f['expected'])[:3,3],rtol=1e-6)
        assert np.isnan(value.rms[3]).all() and not value.complete and not value.coverage[3].any()


def test_nonuniform_frequency_trapezoids_and_streaming_final_agree():
    x=np.array([0.,1.,4.,10.]);y=np.array([[1,4],[2,5],[3,6],[4,7.]])
    full=integrate_psd(x,y);stream=integrate_psd(x,y,cumulative=False)
    np.testing.assert_allclose(full.mean_square,[30.,60.]);np.testing.assert_array_equal(full.rms,stream.rms)
    assert stream.cumulative_rms is None
    with pytest.raises(ValueError):full.rms.setflags(write=True)


@pytest.mark.parametrize('frequencies',[[1.],[1.,1.],[2.,1.],[-1.,1.],[1.,np.nan]])
def test_frequency_axis_is_validated_without_sorting_or_deduplication(frequencies):
    with pytest.raises(ResultError,match='FREQUENCY'):integrate_psd(frequencies,np.ones(len(frequencies)))


@pytest.mark.parametrize('density',[[1.,-1e-30],[1.,np.inf],[1.,np.nan],np.array([1.,2.],complex)])
def test_invalid_auto_psd_is_not_clipped_filled_or_cast_from_complex(density):
    with pytest.raises(ResultError):integrate_psd([1,2],density)


def test_partial_coverage_keeps_frequency_and_row_axes_and_never_recovers_after_a_gap():
    result=integrate_psd([1,2,4],[[1,2],[np.nan,3],[4,5]],allow_partial=True)
    assert result.rms.shape==(2,) and np.isnan(result.rms[0]) and not result.coverage[0]
    assert result.missing_samples.tolist()==[1,0]
    assert np.isnan(result.cumulative_rms[1:,0]).all()
    assert result.cumulative_rms[0,0]==0
    assert result.complete is False


def test_power_law_and_inverse_frequency_exact_loglog_integrals():
    assert integrate_psd([1,2,4],[1,4,16],method='loglog').mean_square==pytest.approx(21.)
    assert integrate_psd([1,3,10],[2,2/3,.2],method='loglog').mean_square==pytest.approx(2*np.log(10))
    with pytest.raises(ResultError):integrate_psd([0,1],[1,2],method='loglog')
    with pytest.raises(ResultError):integrate_psd([1,2],[0,2],method='loglog')


def test_units_include_frequency_scale_and_density_conversion():
    result=integrate_psd([1,2],[1,1],frequency_unit='kHz',density_unit='mm^2/Hz',response_unit='m')
    assert result.rms==pytest.approx(np.sqrt(.001)) and result.response_unit=='m'
    a=integrate_psd([1,2],[4,4],frequency_unit='rad/s',density_unit='(m/s)^2/(rad/s)',response_unit='m/s')
    assert a.rms==pytest.approx(2.)
    with pytest.raises(ResultError,match='UNITS'):integrate_psd([1,2],[1,1],density_unit='m^2/Hz',response_unit='Pa')
    with pytest.raises(ResultError,match='UNITS'):integrate_psd([1,2],[1,1],frequency_unit='unknown',response_unit='m')


def test_source_table_axes_jumps_descending_order_and_extrapolation_are_explicit():
    x=[1,2,2,4];y=[1,2,6,4];q=[1.5,2,3]
    np.testing.assert_allclose(interpolate_psd(x,y,q,xaxis='linear',yaxis='linear'),[1.5,4,5])
    np.testing.assert_allclose(interpolate_psd(x[::-1],y[::-1],q,xaxis='linear',yaxis='linear'),[1.5,4,5])
    with pytest.raises(ResultError,match='outside'):interpolate_psd([1,2],[1,4],[3],extrapolation='error')
    assert interpolate_psd([1,2],[1,4],[3],extrapolation='linear')==pytest.approx([7.])


def test_complex_correlated_loads_preserve_cross_spectral_phase_sign():
    h=np.array([[[[1+1j,1-1j]]]])
    covariance=np.array([[[2,1j],[-1j,3]]])
    assert response_psd(h,covariance)[0,0,0]==pytest.approx(6.)
    independent=diagonal_load_psd([[2.,3.]])
    assert response_psd(h,independent)[0,0,0]==pytest.approx(10.)
    with pytest.raises(ResultError,match='Hermitian'):response_psd(h,np.array([[[2,1j],[1j,3]]]))
    with pytest.raises(ResultError,match='positive semidefinite'):response_psd(h,np.array([[[1,2],[2,1]]]))


def test_vm_quadratic_rejects_unrelated_columns_instead_of_treating_them_as_shear():
    with pytest.raises(ResultError,match='unrelated'):von_mises_quadratic(['fiber_distance','oxx','oyy','txy'])


def test_integral_overflow_and_memory_failure_are_explicit(monkeypatch):
    with pytest.raises(ResultError,match='PRECISION'):integrate_psd([0,1e100],[1e300,1e300])
    from caelab_prep.reconstruction.results import spectral
    from caelab_prep.application.storage import ResourceCapacityError
    def fail(*args,**kwargs):raise ResourceCapacityError('insufficient_memory','own memory failure')
    monkeypatch.setattr(spectral,'require_memory',fail)
    with pytest.raises(ResourceCapacityError):integrate_psd([1,2],[1,2])


def test_correlated_response_native_rows_and_missing_fragments_are_never_dropped():
    from caelab_prep.reconstruction.results.spectral import random_response_rms
    frequencies=[1.,2.,5.];responses=np.ones((3,3,3,2),complex);responses[:,0,0,0]=1j;responses[1,1,2,0]=np.nan
    load=diagonal_load_psd(np.ones((3,2)));ids=np.array([[87,0],[87,12],[3,91]])
    with pytest.raises(ResultError,match='COVERAGE'):random_response_rms(frequencies,responses,load,ids,('xx','yy','xy'))
    result=random_response_rms(frequencies,responses,load,ids,('xx','yy','xy'),allow_partial=True,quadratic=von_mises_quadratic(('xx','yy','xy')))
    np.testing.assert_array_equal(result.identities,ids);assert np.isnan(result.component_integral.rms[1]).all()
    assert result.quadratic_integral.coverage.tolist()==[True,False,True]
    np.testing.assert_allclose(result.component_integral.rms[[0,2]],np.sqrt(8))


def test_randps_complex_correlation_and_tabrnd_axes_are_explicit():
    from caelab_prep.reconstruction.results.spectral import load_spectral_matrix
    records=[{'sid':7,'j':j,'k':k,'x':x,'y':y,'tid':tid} for j,k,x,y,tid in [(2,2,2,0,4),(9,9,3,0,0),(2,9,0,1,0)]]
    matrix=load_spectral_matrix([1.,2.,4.],[2,9],records,{4:{'frequency':[1,4],'value':[1,4],'xaxis':'linear','yaxis':'linear','extrapolation':'constant'}},set_id=7)
    np.testing.assert_array_equal(matrix[:,0,0],[2,4,8]);np.testing.assert_array_equal(matrix[:,0,1],1j);np.testing.assert_array_equal(matrix[:,1,0],-1j)
    with pytest.raises(ResultError,match='unavailable'):load_spectral_matrix([1,2],[2],records,{4:{'frequency':[1,2],'value':[1,1]}},set_id=7)
    with pytest.raises(ResultError,match='undefined'):load_spectral_matrix([1,2],[2,9],records,{},set_id=8)

@pytest.mark.parametrize('kind,p,k',[(1,1/3,1.339),(2,.5,1.)])
def test_public_gust_spectrum_matches_declared_formula_and_finite_range(kind,p,k):
    from caelab_prep.reconstruction.results.spectral import gust_psd
    f=np.array([0.,.1,1.,20.]);lu=.2;wg=6.;a=(k*lu*2*np.pi*f)**2
    expected=2*wg**2*lu*(1+2*(p+1)*a)/(1+a)**(p+1.5)
    np.testing.assert_allclose(gust_psd(f,kind,lu,wg),expected,rtol=3e-15)
    assert np.isfinite(gust_psd([1e300],kind,1e100,1e-200)).all()


def test_logarithmic_jump_uses_geometric_mean_unless_another_policy_is_declared():
    assert interpolate_psd([1,2,2,3],[1,2,8,16],[2])==pytest.approx([4.])
    assert interpolate_psd([1,2,2,3],[1,2,8,16],[2],jump='arithmetic')==pytest.approx([5.])
    assert interpolate_psd([1,2,2,3],[1,2,8,16],[2],jump='last')==pytest.approx([8.])

@pytest.mark.parametrize('fixture',[f for f in FIXTURES if f['kind']=='stress'],ids=lambda f:f['name'])
def test_native_frf_adapter_matches_original_element_envelope_without_collapsing_native_rows(fixture,tmp_path):
    from types import SimpleNamespace
    from caelab_prep.reconstruction.results import ResultFrame,Provenance
    from caelab_prep.reconstruction.results.spectral import native_frf_rms
    from caelab_prep.reconstruction.results.op2 import _step_key
    f=fixture;path=tmp_path/'own-response.txt';path.write_text('own numeric fixture');receipt=Provenance.of(path,'own','1')
    frame=ResultFrame([[0,0,0],[1,0,0],[0,1,0],[1,1,0]],((0,1,2),(1,3,2)),np.array([5,5]),{},receipt,node_ids=np.array([1,2,3,4]),element_ids=np.array([10,20]),length_unit='mm')
    tables=[]
    for i,response in enumerate(f['responses']):
        case=SimpleNamespace(isubcase=i+1,analysis_code=5,_times=np.array(f['frequencies']),data=complex_array(response),element_node=np.array(f['identities']),get_headers=lambda:f['headers'])
        tables.append(('stress.'+f['name'],i+1,case,'element_node'))
    random_input={'randps':[{'sid':11,'j':i+1,'k':i+1,'x':1.,'y':0.,'tid':i+1} for i in range(2)],'tables':{i+1:{'frequency':f['frequencies'],'value':np.array(f['load_psd'])[:,i],'xaxis':'linear','yaxis':'linear','extrapolation':'constant'} for i in range(2)}}
    source=SimpleNamespace(random_input=random_input,tables=tables,provenance=receipt,dependencies=(),units={'time':'s','stress':'MPa'},keys=tuple(_step_key(c,j) for _,_,c,_ in tables for j in range(len(c._times))),frame=lambda index:frame)
    result=native_frf_rms(source,'stress.'+f['name'],set_id=11)
    np.testing.assert_array_equal(result.table.identities,f['identities']);assert result.table.values.shape==(3,len(f['headers'])+1)
    for eid,(expected,components,curve) in f['expected'][0].items():
        index=0 if eid=='10' else 1;name=next(n for n in result.field_names if 'element maximum' in n and n.endswith('von_mises_rms'))
        assert result.frame.fields[name].values[index,0]==pytest.approx(expected,rel=2e-14)
        row=result.frame.metadata['random_rms']['element_envelope']['governing_native_rows'][index,-1]
        np.testing.assert_allclose(result.cumulative_rms[:,row,-1],curve,rtol=1e-6)

@pytest.mark.parametrize('form',['power_spectral_density','zero_crossing_rate','autocorrelation'])
def test_statistical_component_norm_is_not_a_physical_resultant(form):
    from caelab_prep.reconstruction.results import ResultField
    field=ResultField('statistics','node',[[1,2,3]],value_form=form)
    with pytest.raises(ResultError,match='physical Euclidean'):field.scalar('magnitude')
    np.testing.assert_array_equal(field.scalar(1),[2])


def test_adjacent_large_log_frequencies_do_not_collapse_to_zero_bandwidth():
    first=1e300;last=np.nextafter(first,np.inf);density=np.array([1e-300,1e-300])
    expected=(last-first)*1e-300
    assert integrate_psd([first,last],density,method='loglog').mean_square==pytest.approx(expected,rel=1e-12)


def test_rms_rss_display_does_not_overflow_intermediate_component_squares():
    from caelab_prep.reconstruction.results import ResultField
    field=ResultField('rms','node',[[1e154,1e154,1e154]],value_form='rms')
    assert field.scalar('magnitude')[0]==pytest.approx(np.sqrt(3)*1e154)
