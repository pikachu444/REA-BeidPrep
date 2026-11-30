"""Pinned public random-response OP2 corpus: all native arrays and identities."""
import os
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.results import ResultError
from caelab_prep.reconstruction.results.op2 import OP2Source,_native_rows,_step_key
from caelab_prep.reconstruction.results.spectral import integrate_native_psd

@pytest.fixture
def public():
    root=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not root:pytest.skip('Pinned public OP2 corpus not configured')
    return Path(root)/'nastran/random'

@pytest.mark.parametrize('stem,count',[('random_test_bar_plus_tri',200),('rms_tri_oesrmx1',3)])
def test_native_statistical_tables_preserve_every_frequency_row_column_and_identity(public,stem,count):
    source=OP2Source(public/(stem+'.op2'),geometry_path=public/(stem+'.bdf'),units={'length':'mm','time':'ms','mass':'kg'})
    assert len(source)==count and not source.unmapped
    forms={'psd':'power_spectral_density','crm':'rms','rms':'rms','no':'zero_crossing_rate'}
    tables_checked=0
    for i in range(len(source)):
        frame=source.frame(i);step=source.keys[i][2]
        for table in frame.tables.values():
            case=next(case for name,key,case,_ in source.tables if name==table.metadata['native_table'] and str(key)==table.metadata['native_case_key'])
            raw=case.data[step];form=table.metadata['value_form'];expected=raw
            if np.iscomplexobj(raw):expected={'real':raw.real,'imaginary':raw.imag,'component_magnitude':abs(raw),'component_phase':np.angle(raw,deg=True)}[form]
            np.testing.assert_array_equal(table.values,expected)
            np.testing.assert_array_equal(table.identities,_native_rows(case,step)[0]);tables_checked+=1
            statistic=table.metadata['native_table'].partition('.')[0]
            if statistic in forms:assert form==forms[statistic]
        if frame.metadata['op2']['step_kind']=='random summary':
            assert frame.metadata['op2']['step_value'] is None and frame.metadata['op2']['native_step_value']==0
        if 'Displacement · PSD' in frame.fields:
            field=frame.fields['Displacement · PSD'];assert field.unit=='(mm)^2/(1/(ms))' and field.value_form=='power_spectral_density'
            assert field.coverage.sum()==2 and np.isnan(field.values[~field.coverage]).all()
            with pytest.raises(ResultError):frame.coordinates(field.name,1)
        if stem=='rms_tri_oesrmx1':
            for table in frame.tables.values():
                if 'strain_energy' in table.name:
                    assert table.components==('strain_energy_real','strain_energy_imaginary','percent','strain_energy_density')
                    assert table.component_units==('J','J','%','GPa')
    assert tables_checked==(2000 if count==200 else 98)


def test_public_psd_trapezoid_reproduces_solver_rms_and_preserves_partial_node_coverage(public):
    source=OP2Source(public/'random_test_bar_plus_tri.op2',geometry_path=public/'random_test_bar_plus_tri.bdf',units={'length':'mm','time':'s','mass':'kg'})
    for name,key,case,_ in source.tables:
        if not name.startswith('psd.'):continue
        result=integrate_native_psd(source,name,case_key=key)
        reference=next(c for n,k,c,_ in source.tables if n=='rms.'+name[4:] and k==key)
        np.testing.assert_allclose(result.table.values,reference.data[0],rtol=2e-6,atol=0)
        np.testing.assert_array_equal(result.table.identities,_native_rows(case,0)[0])
        np.testing.assert_array_equal(result.frequencies,case._times)
        np.testing.assert_array_equal(result.cumulative_rms[-1],result.table.values)
        assert result.coverage.all() and not result.missing_samples.any()
        if name=='psd.displacements':
            field=result.frame.fields['Displacement · integrated RMS']
            assert field.value_form=='rms' and field.unit=='mm' and field.coverage.sum()==2
            assert np.isnan(field.values[~field.coverage]).all()
            np.testing.assert_array_equal(result.frame.node_ids,source.node_ids)
            np.testing.assert_array_equal(result.frame.element_ids,source.element_ids)
            with pytest.raises(ResultError):result.frame.coordinates(field.name,1)


def test_psd_summary_and_ambiguous_table_selection_are_refused(public):
    source=OP2Source(public/'random_test_bar_plus_tri.op2',geometry_path=public/'random_test_bar_plus_tri.bdf')
    with pytest.raises(ResultError,match='native PSD'):integrate_native_psd(source,'rms.displacements')
    with pytest.raises(ResultError,match='unambiguous'):integrate_native_psd(source,'psd.nonexistent')
    result=integrate_native_psd(source,'psd.displacements',cumulative=False)
    assert result.cumulative_rms is None and result.table.component_units==('unknown',)*6


def own_single_case_random_deck(public,tmp_path):
    import shutil
    text=(public/'freq_random_elements.bdf').read_text()
    lines=[line for line in text.splitlines() if not (line.startswith('RANDPS') and line[16:24].strip()=='2')]
    path=tmp_path/'own_single_case.bdf';path.write_text('\n'.join(lines)+'\n');shutil.copyfile(public/'geom.inc',tmp_path/'geom.inc')
    return path


def test_public_complex_frf_uses_every_native_row_and_refuses_a_missing_excitation(public,tmp_path):
    from caelab_prep.reconstruction.results.spectral import native_frf_rms,gust_psd
    if not (public/'freq_random_elements.op2').exists():pytest.skip('Pinned harmonic random corpus not configured')
    source=OP2Source(public/'freq_random_elements.op2',geometry_path=public/'freq_random_elements.bdf')
    with pytest.raises(ResultError,match='load case 2'):native_frf_rms(source,'stress.ctetra_stress',set_id=10)
    # An explicitly authored one-case excitation; original public decks stay unchanged.
    own=own_single_case_random_deck(public,tmp_path)
    source=OP2Source(public/'freq_random_elements.op2',geometry_path=own,units={'length':'mm','time':'s','mass':'kg'})
    for name in ('stress.ctetra_stress','stress.cquad4_stress','displacements'):
        result=native_frf_rms(source,name,set_id=10)
        case=next(c for n,_,c,_ in source.tables if n==name);load=4*gust_psd(case._times,1,.2,6.)
        expected=np.sqrt(np.trapezoid(abs(case.data.astype(complex))**2*load[:,None,None],case._times,axis=0))
        np.testing.assert_allclose(result.table.values[:,:expected.shape[1]],expected,rtol=3e-14)
        np.testing.assert_array_equal(result.table.identities,_native_rows(case,0)[0]);assert result.coverage.all()
        np.testing.assert_array_equal(result.frame.node_ids,source.node_ids);np.testing.assert_array_equal(result.frame.element_ids,source.element_ids)
