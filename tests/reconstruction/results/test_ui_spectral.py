from dataclasses import replace
import csv,os,time,threading
from pathlib import Path
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from caelab_prep.ui.reconstruction_results import ResultsDialog
from caelab_prep.reconstruction.results import ResultField,ResultFrame,Provenance

@pytest.fixture
def app():return QApplication.instance() or QApplication([])

@pytest.fixture
def dialog(app):
    d=ResultsDialog();d.show();app.processEvents();yield d;d.close();app.processEvents()

def wait(app,d):
    deadline=time.monotonic()+15
    while d._loading and time.monotonic()<deadline:app.processEvents();time.sleep(.005)
    assert not d._loading,d.status.text()

def own_frame():
    fields={'U':ResultField('U','node',[[1,2,3],[4,5,6],[7,8,9]],'mm','displacement','nastran-output-coordinate',('x','y','z'))}
    axes=((0.,1,0),(-1.,0,0),(0.,0,1))
    coords={'schema':1,'axis_convention':'rows: local Cartesian axes expressed in basic','node_ids':np.array([20,4,71]),'cd':np.array([1,1,1]),'systems':{1:{'kind':'R','origin':(0,0,0),'axes':axes}},'errors':{}}
    return ResultFrame([[0,0,0],[1,0,0],[0,1,0]],((0,1,2),),np.array([5]),fields,Provenance('own','sha','own','1'),node_ids=np.array([20,4,71]),element_ids=np.array([91]),length_unit='mm',geometry_state='reference',metadata={'nastran_output_coordinates':coords})


def test_native_coordinate_button_preserves_original_ids_and_can_warp_result(dialog,app):
    f=own_frame();dialog.set_frame(f);panel=dialog.spectral_panel;assert panel.coordinate_field.count()==1
    panel.coordinate_button.click();wait(app,dialog)
    result=dialog.frame;field=result.fields['U · basic'];np.testing.assert_allclose(field.values,[[-2,1,3],[-5,4,6],[-8,7,9]])
    assert field.basis=='global' and field.unit=='mm' and result.fields['U'] is f.fields['U']
    np.testing.assert_array_equal(result.node_ids,f.node_ids);np.testing.assert_array_equal(result.element_ids,f.element_ids)
    np.testing.assert_allclose(result.coordinates(field.name,2),f.points+2*field.values)
    dialog.set_frame(f);assert 'U · basic' not in dialog.frame.fields


def test_statistical_or_unknown_basis_fields_are_not_offered_as_physical_vectors(dialog):
    f=own_frame();raw=f.fields['U'];fields={form:replace(raw,name=form,value_form=form) for form in ('rms','power_spectral_density','zero_crossing_rate','autocorrelation','component_magnitude','component_phase')}
    fields['unknown']=replace(raw,name='unknown',basis='unknown');dialog.set_frame(replace(f,fields=fields))
    assert dialog.spectral_panel.coordinate_field.count()==0 and not dialog.spectral_panel.coordinate_button.isEnabled()


def test_coordinate_async_result_cannot_replace_a_later_frame(dialog,app,monkeypatch):
    import caelab_prep.ui.reconstruction_results_spectral as module
    entered=threading.Event();release=threading.Event();original=module.field_to_basic
    def delayed(*a,**k):entered.set();release.wait(5);return original(*a,**k)
    monkeypatch.setattr(module,'field_to_basic',delayed);f=own_frame();dialog.set_frame(f);panel=dialog.spectral_panel
    token=panel.convert_coordinates();assert entered.wait(2);assert dialog.cancel_loading(token)
    later=replace(f,time=9);dialog.set_frame(later);release.set()
    assert dialog._load_jobs[token]['done'].wait(5);dialog._poll();assert dialog.frame is later and panel.last_record is None


def test_actual_public_op2_psd_button_cumulative_curve_csv_and_original_restore(dialog,app,tmp_path):
    root=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not root:pytest.skip('Pinned public corpus not configured')
    root=Path(root)/'nastran/random';dialog.length_unit.setCurrentText('mm');dialog.time_unit.setCurrentText('s')
    dialog.load_frames([root/'random_test_bar_plus_tri.op2'],geometry_path=root/'random_test_bar_plus_tri.bdf');wait(app,dialog)
    source=dialog._series_source;original=dialog.frame;panel=dialog.spectral_panel
    selection=next(i for i in range(panel.table.count()) if panel.table.itemData(i)[0]=='psd.displacements');panel.table.setCurrentIndex(selection)
    panel.calculate_button.click();wait(app,dialog)
    assert panel.last_result is not None,dialog.status.text();result=panel.last_result
    field=dialog.frame.fields['Displacement · integrated RMS'];assert field.coverage.sum()==2 and len(field.values)==7
    assert result.cumulative_rms.shape==(199,2,6) and len(panel.axes.lines)==1 and dialog._render_error is None
    panel.row.setValue(1);panel.component.setCurrentIndex(0);path=tmp_path/'cumulative.csv';panel.export_curve(path)
    rows=list(csv.reader(path.open()));assert len(rows)==200 and rows[1][:2]==['5','1']
    assert float(rows[-1][-2])==result.table.values[1,0]
    np.testing.assert_array_equal(source.frame(0).tables['rms.displacements'].values,original.tables['rms.displacements'].values)
    dialog.select_frame(0);assert 'Displacement · integrated RMS' not in dialog.frame.fields


def test_actual_complex_frf_randps_button_and_missing_load_case_failure(dialog,app,tmp_path):
    from test_spectral_public import own_single_case_random_deck
    root=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not root:pytest.skip('Pinned public corpus not configured')
    root=Path(root)/'nastran/random'
    if not (root/'freq_random_elements.op2').exists():pytest.skip('Pinned harmonic random corpus not configured')
    dialog.load_frames([root/'freq_random_elements.op2'],geometry_path=root/'freq_random_elements.bdf');wait(app,dialog)
    panel=dialog.spectral_panel;panel.frf_table.setCurrentIndex(panel.frf_table.findData('stress.ctetra_stress'))
    before=dialog.frame;panel.frf_button.click();wait(app,dialog)
    assert dialog.frame is before and 'load case 2' in dialog.status.text() and panel.last_result is None
    own=own_single_case_random_deck(root,tmp_path);dialog.load_frames([root/'freq_random_elements.op2'],geometry_path=own);wait(app,dialog)
    panel.frf_table.setCurrentIndex(panel.frf_table.findData('stress.ctetra_stress'));panel.frf_button.click();wait(app,dialog)
    assert panel.last_result is not None,dialog.status.text()
    assert panel.last_result.table.values.shape==(10,7) and panel.last_result.cumulative_rms.shape==(5,10,7)
    assert dialog.frame.fields[dialog.field.currentData()].value_form=='rms' and len(panel.axes.lines)==1
    # Same OP2 with a different paired geometry/source instance invalidates the prior curve.
    dialog.load_frames([root/'freq_random_elements.op2'],geometry_path=root/'freq_random_elements.bdf');wait(app,dialog)
    assert panel.last_result is None and not panel.export_button.isEnabled()
