from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import json,os,time
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication,QWidget
from caelab_prep.ui.reconstruction_results import ResultsDialog
from caelab_prep.reconstruction.results import ResultError,ResultField
from test_strengths import solid_fixture

@pytest.fixture
def app():return QApplication.instance() or QApplication([])

@pytest.fixture
def dialog(app):
    d=ResultsDialog();d.show();app.processEvents()
    yield d
    d.close();app.processEvents()

def wait(app,d):
    deadline=time.monotonic()+15
    while d._loading and time.monotonic()<deadline:app.processEvents();time.sleep(.005)
    assert not d._loading,d.status.text()

def iso(panel):
    panel.form.setCurrentText('isotropic');panel.unit.setCurrentText('MPa');panel.values['yield_t'].setText('200');panel.values['yield_c'].setText('50')

def ortho(panel):
    panel.form.setCurrentText('orthotropic');panel.unit.setCurrentText('MPa')
    for name,value in {'x_t':'100','y_t':'50','s_12':'30'}.items():panel.values[name].setText(value)
    panel.orientation.setCurrentIndex(panel.orientation.findData('uniform'))

def test_isotropic_native_button_scope_draft_load_and_source_restoration(dialog,app,tmp_path):
    d=dialog;f,_,_=solid_fixture();d.set_frame(f);p=d.strengths_panel;iso(p)
    p.scope.setCurrentIndex(p.scope.findData(10));p.calculate_button.click();wait(app,d)
    assert d._render_error is None,d.status.text()
    derived=d.frame.fields[d.field.currentData()];np.testing.assert_equal(derived.values[:,0],[2,np.nan]);assert d.frame.provenance is f.provenance
    np.testing.assert_equal(f.fields['S'].values[:,0],[100,0]);assert 'safety_factor'==derived.quantity
    assert 'yield_c' in p.resolved.text();assert p.last_record['allowables']['yield_c']==50
    path=tmp_path/'strength.json';p.save(path);record=json.loads(path.read_text());assert record['source_sha256']=='sha'
    p.values['yield_t'].setText('12');before=d.frame;p.load(path);assert p.values['yield_t'].text()=='200' and d.frame is before
    d.set_frame(f);assert 'Isotropic safety factor (capped at 1000) [scope 10]' not in d.frame.fields
    record['source_sha256']='other';path.write_text(json.dumps(record));p.values['yield_t'].setText('17')
    with pytest.raises(ResultError,match='SOURCE_CHANGED'):p.load(path)
    assert p.values['yield_t'].text()=='17'


def test_uniform_fibre_button_and_modal_unit_basis_refusals(dialog,app):
    d=dialog;f,_,_=solid_fixture();d.set_frame(f);p=d.strengths_panel;ortho(p);p.calculate_button.click();wait(app,d)
    result=d.frame.fields[d.field.currentData()];np.testing.assert_allclose(result.values[:,0],[1,1]);assert 'Hill' in result.name
    assert set(f.fields)=={'S'};assert p.last_record['axis']==[1,0,0]
    for altered,marker in [(replace(f,metadata={'op2':{'analysis_code':2,'subcase':1,'step_kind':'mode','step_value':1}}),'MODAL_STRENGTH'),(replace(f,fields={'S':replace(f.fields['S'],unit='Pa')}),'UNITS'),(replace(f,fields={'S':replace(f.fields['S'],basis='unknown')}),'BASIS')]:
        d.set_frame(altered);p.calculate_button.click();wait(app,d);assert d.frame is altered and marker in d.status.text()


def test_actual_live_fibre_mapping_join_and_stale_guard(app):
    host=QWidget();f,mesh,mapping=solid_fixture();stamp=SimpleNamespace(require_current=lambda session:None)
    host._reconstruction_fibre_dialog=SimpleNamespace(mesh=mesh,mapping=mapping,_stamp=stamp,session=object())
    d=ResultsDialog(host)
    try:
        d.show();d.set_frame(f);p=d.strengths_panel;ortho(p);p.orientation.setCurrentIndex(p.orientation.findData('mapping'))
        p.calculate_button.click();wait(app,d);np.testing.assert_allclose(d.frame.fields[d.field.currentData()].values[:,0],[1,1])
        d.set_frame(f);stamp.require_current=lambda session:(_ for _ in ()).throw(ValueError('model changed'))
        p.calculate_button.click();assert d.frame is f and 'model changed' in d.status.text()
        stamp.require_current=lambda session:None;host._reconstruction_fibre_dialog.mesh=SimpleNamespace(**{**mesh.__dict__,'points':mesh.points+1})
        p.calculate_button.click();wait(app,d);assert d.frame is f and 'GEOMETRY' in d.status.text()
    finally:d.close();host.close();app.processEvents()


def test_strength_save_failure_preserves_file(dialog,tmp_path,monkeypatch):
    f,_,_=solid_fixture();dialog.set_frame(f);p=dialog.strengths_panel;iso(p);path=tmp_path/'existing.json';path.write_text('old')
    import caelab_prep.ui.reconstruction_results_strengths as module
    monkeypatch.setattr(module.os,'replace',lambda *a:(_ for _ in ()).throw(OSError('injected')))
    with pytest.raises(OSError,match='injected'):p.save(path)
    assert path.read_text()=='old';assert list(tmp_path.iterdir())==[path]


def test_unknown_scalar_needs_explicit_vm_declaration_and_known_native_units_are_preserved(dialog,app):
    d=dialog;f,_,_=solid_fixture();scalar=ResultField('raw','element',[40,80],'MPa','unknown')
    f=replace(f,fields={'raw':scalar});d.set_frame(f);p=d.strengths_panel;iso(p);p.calculate_button.click();wait(app,d)
    assert d.frame is f and 'STRESS' in d.status.text()
    p.declare_vm.setChecked(True);p.calculate_button.click();wait(app,d);np.testing.assert_equal(d.frame.fields[d.field.currentData()].values[:,0],[5,2.5])
    d.set_frame(f);d._unit_overrides[('element','raw')]='Pa';p.unit.setCurrentText('Pa');p.calculate_button.click();wait(app,d)
    assert d.frame is f and 'UNITS' in d.status.text()


def test_public_op2_native_von_mises_strength_button(dialog,app):
    folder=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not folder:pytest.skip('public corpus not configured')
    d=dialog;d.stress_unit.setCurrentText('MPa');p=Path(folder)
    d.load_frames([p/'solid_bending.op2'],geometry_path=p/'solid_bending.bdf');wait(app,d)
    base=d.frame;name=next(n for n,f in base.fields.items() if f.components==('von_mises',))
    panel=d.strengths_panel;panel.stress.setCurrentIndex(panel.stress.findData(name));iso(panel);panel.calculate_button.click();wait(app,d)
    assert d._render_error is None,d.status.text();result=d.frame.fields[d.field.currentData()]
    expected=np.minimum(200/base.fields[name].values[:,0],1000);np.testing.assert_allclose(result.values[:,0],expected)
    assert result.coverage.all() and len(result.values)==186
    known=next(n for n,f in base.fields.items() if f.components==('oxx',))
    d.set_frame(base);panel.stress.setCurrentIndex(panel.stress.findData(known));panel.declare_vm.setChecked(True);panel.calculate_button.click();wait(app,d)
    assert d.frame is base and 'STRESS' in d.status.text()


def test_unknown_stress_unit_declaration_and_native_material_scope(dialog,app,tmp_path):
    d=dialog;f,_,_=solid_fixture();f=replace(f,fields={'S':replace(f.fields['S'],unit='unknown')},metadata={'element_material_ids':{100:(7,),200:(9,)},'material_id_source':'own native MID'})
    d.set_frame(f);p=d.strengths_panel;iso(p);p.scope.setCurrentIndex(p.scope.findData('material:9'));p.declare_unit.setChecked(True)
    p.calculate_button.click();wait(app,d);np.testing.assert_equal(d.frame.fields[d.field.currentData()].values[:,0],[np.nan,4])
    assert f.fields['S'].unit=='unknown' and p.last_record['stress_unit']=='MPa'
    path=tmp_path/'strength.json';p.save(path);before=d.frame
    d.set_frame(replace(f,points=f.points+1));p.values['yield_t'].setText('33')
    with pytest.raises(ResultError,match='SOURCE_CHANGED'):p.load(path)
    assert p.values['yield_t'].text()=='33'
    mixed=replace(f,metadata={'element_material_ids':{100:(7,9),200:(9,)}});d.set_frame(mixed)
    p.scope.setCurrentIndex(p.scope.findData('material:9'));p.calculate_button.click();assert d.frame is mixed and 'MATERIAL' in d.status.text()


def test_async_strength_result_cannot_overwrite_a_later_frame(dialog,app,monkeypatch):
    import threading
    import caelab_prep.reconstruction.results.strengths as module
    gate=threading.Event();entered=threading.Event();original=module.isotropic_safety_factor
    def delayed(*args):entered.set();gate.wait(5);return original(*args)
    monkeypatch.setattr(module,'isotropic_safety_factor',delayed)
    d=dialog;f,_,_=solid_fixture();d.set_frame(f);p=d.strengths_panel;iso(p);p.calculate_button.click();assert entered.wait(2)
    token=d._generation;assert d.cancel_loading(token);later=replace(f,time=12);d.set_frame(later);gate.set()
    deadline=time.monotonic()+5
    while not d._load_jobs[token]['done'].is_set() and time.monotonic()<deadline:app.processEvents();time.sleep(.005)
    d._poll();assert d.frame is later and 'strength_calculation' not in d.frame.metadata


def test_native_weld_angle_selection_changes_all_strength_components_and_records_source(dialog,app):
    d=dialog;f,_,_=solid_fixture();angle=ResultField('weld angle','element',[0,135],'deg','angle')
    f=replace(f,fields={**f.fields,'weld angle':angle});d.set_frame(f);p=d.strengths_panel;ortho(p)
    p.weld_angle.setCurrentIndex(p.weld_angle.findData('weld angle'));p.calculate_button.click();wait(app,d)
    np.testing.assert_allclose(d.frame.fields[d.field.currentData()].values[:,0],[.4,.7]);assert p.last_record['weld_angle_field']=='weld angle'
    np.testing.assert_equal(f.fields['weld angle'].values[:,0],[0,135])


def test_multi_material_profile_table_mixed_models_combined_contour_edit_delete_and_reload(dialog,app,tmp_path):
    d=dialog;f,_,_=solid_fixture();f=replace(f,metadata={'element_material_ids':{100:(1,),200:(2,)}});d.set_frame(f);p=d.strengths_panel
    iso(p);p.scope.setCurrentIndex(p.scope.findData('material:1'));p.source.setText('Metal');p.profile_add.click()
    assert d.frame is f and p.profile_table.rowCount()==1
    ortho(p);p.scope.setCurrentIndex(p.scope.findData('material:2'));p.source.setText('Fibre');p.profile_add.click()
    assert d.frame is f and p.profile_table.rowCount()==2
    p.profile_compute.click();wait(app,d);result=d.frame.fields[d.field.currentData()]
    assert result.name=='Material safety factor (capped at 1000)';np.testing.assert_allclose(result.values[:,0],[2,1]);assert result.coverage.all()
    assert d.frame.fields['Material fibre utilisation'].coverage.tolist()==[False,True]
    record=d.frame.metadata['strength_calculation'];assert record['assigned_elements']==2 and record['unassigned_elements']==0
    assert [v['allowables']['source'] for v in record['profiles']]==['Metal','Fibre'];np.testing.assert_equal(f.fields['S'].values[:,0],[100,0])
    path=tmp_path/'materials.json';p.save(path);assert len(json.loads(path.read_text())['profiles'])==2
    p.profile_table.selectRow(0);p.profile_edit.click();assert p.form.currentText()=='isotropic' and p.values['yield_t'].text()=='200'
    p.values['yield_t'].setText('300');p.profile_add.click();assert p.profile_table.rowCount()==2
    p.profile_compute.click();wait(app,d);np.testing.assert_allclose(d.frame.fields[d.field.currentData()].values[:,0],[3,1])
    p.load(path);assert len(p.profiles)==2;before=d.frame;assert d.frame is before
    p.profile_table.selectRow(1);p.profile_remove.click();assert len(p.profiles)==1
    p.profile_compute.click();wait(app,d);np.testing.assert_equal(d.frame.fields[d.field.currentData()].values[:,0],[2,np.nan]);assert 'Material fibre utilisation' not in d.frame.fields


def test_profiles_overlap_invalid_late_material_and_unknown_stay_missing_without_partial_commit(dialog,app,tmp_path):
    d=dialog;f,_,_=solid_fixture();d.set_frame(f);p=d.strengths_panel;iso(p);p.scope.setCurrentIndex(p.scope.findData(10));p.profile_add.click()
    p.scope.setCurrentIndex(0);p.profile_add.click();assert len(p.profiles)==1 and 'MATERIAL' in d.status.text()
    p.scope.setCurrentIndex(p.scope.findData(20));p.unit.setCurrentText('Pa');p.profile_add.click();assert len(p.profiles)==2
    p.profile_compute.click();wait(app,d);assert d.frame is f and 'UNITS' in d.status.text()
    path=tmp_path/'bad.json';p.unit.setCurrentText('MPa');p.profile_add.click();p.save(path);record=json.loads(path.read_text());record['profiles'][1]['scope']=10;path.write_text(json.dumps(record))
    previous=list(p.profiles);p.values['yield_t'].setText('13')
    with pytest.raises(ResultError,match='MATERIAL'):p.load(path)
    assert p.profiles==previous and p.values['yield_t'].text()=='13'
    d.set_frame(replace(f,points=f.points+1));p.profile_compute.click();assert 'SOURCE_CHANGED' in d.status.text() and not d._loading
