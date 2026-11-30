"""Independent adversarial review of native material-strength assignments."""
from dataclasses import replace
import copy
import json
import time
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from caelab_prep.reconstruction.results import ResultError,ResultField,ResultFrame,Provenance
from caelab_prep.reconstruction.results.strengths import strength_scope,geometry_identity
from caelab_prep.ui.reconstruction_results import ResultsDialog


def own_frame():
    points=np.array([[0.,0,0],[1,0,0],[0,1,0],[0,0,1],[1,1,1]])
    stress=np.zeros((4,6));stress[:,0]=[100,200,400,800]
    fields={'Stress':ResultField('Stress','element',stress,'MPa','stress','global',('xx','yy','zz','xy','yz','zx'),coverage=np.array([True,True,False,True])),
            'Known xx':ResultField('Known xx','element',[100,200,400,800],'MPa','stress','global',('xx',)),
            'Unknown scalar':ResultField('Unknown scalar','element',[100,200,400,800]),
            'Known VM':ResultField('Known VM','element',[100,200,400,800],'MPa','stress','invariant',('von_mises',))}
    return ResultFrame(points,((0,1,2,3),(1,2,3,4),(0,1,3,4),(0,2,3,4)),np.array([10]*4),fields,Provenance('own-strength-review','own-hash','independent','1'),
        node_ids=np.array([11,22,33,44,55]),element_ids=np.array([101,202,303,404]),part_ids=np.array([7,9,9,13]),length_unit='mm',geometry_state='reference',
        metadata={'part_id_source':'native PID','material_id_source':'native MID','element_material_ids':{101:(9,),202:(7,),303:(7,),404:(11,)}})


@pytest.fixture
def strengths_dialog(qt_widgets):
    app=QApplication.instance() or QApplication([]);dialog=ResultsDialog();dialog.show();dialog.set_frame(own_frame());app.processEvents()
    yield app,dialog
    dialog.close();app.processEvents()


def wait(app,dialog):
    deadline=time.monotonic()+10
    while dialog._loading and time.monotonic()<deadline:app.processEvents();time.sleep(.005)
    assert not dialog._loading,dialog.status.text()


def configure(panel,scope=None,*,field='Stress',unit='MPa',value='400'):
    panel.form.setCurrentText('isotropic');panel.unit.setCurrentText(unit);panel.values['yield_t'].setText(value)
    panel.stress.setCurrentIndex(panel.stress.findData(field));panel.scope.setCurrentIndex(panel.scope.findData(scope))


def test_property_and_material_id_collision_partial_stress_is_not_a_match(strengths_dialog):
    app,d=strengths_dialog;p=d.strengths_panel;source=d.frame
    np.testing.assert_equal(strength_scope(source,7),[True,False,False,False])
    np.testing.assert_equal(strength_scope(source,'material:7'),[False,True,True,False])
    configure(p,7);p.profile_add.click();configure(p,'material:7');p.profile_add.click();assert len(p.profiles)==2
    p.profile_compute.click();wait(app,d)
    result=d.frame.fields[d.field.currentData()]
    np.testing.assert_equal(result.values[:,0],[4,2,np.nan,np.nan]);np.testing.assert_equal(result.coverage,[True,True,False,False])
    assert d.frame.metadata['strength_calculation']['assigned_elements']==3
    assert d.frame.metadata['strength_calculation']['unassigned_elements']==1
    np.testing.assert_equal(source.fields['Stress'].values[:,0],[100,200,400,800])


def test_cross_kind_overlapping_scope_rejected_before_submit(strengths_dialog):
    app,d=strengths_dialog;p=d.strengths_panel;source=d.frame
    configure(p,7);first=p.draft_record();configure(p,'material:9');second=p.draft_record();p.profiles=[first,second];p.refresh_profiles()
    generation=d._generation;p.profile_compute.click()
    assert not d._loading and d._generation==generation and d.frame is source and 'overlap' in d.status.text()


@pytest.mark.parametrize('change',['membership','property','coordinates','unit','dependency'])
def test_saved_material_scope_invalidated_before_any_draft_change(strengths_dialog,tmp_path,change):
    app,d=strengths_dialog;p=d.strengths_panel;source=d.frame;configure(p,'material:7');p.profile_add.click()
    target=tmp_path/'sidecar.json';p.save(target);old=copy.deepcopy(p.profiles)
    if change=='membership':changed=replace(source,metadata={**source.metadata,'element_material_ids':{101:(7,),202:(9,),303:(9,),404:(11,)}})
    elif change=='property':changed=replace(source,part_ids=[9,7,7,13])
    elif change=='coordinates':changed=replace(source,points=source.points+1)
    elif change=='unit':changed=replace(source,length_unit='m')
    else:changed=replace(source,metadata={**source.metadata,'dependencies':[Provenance('own.bdf','other-bdf-hash','own','1')]})
    assert geometry_identity(source)!=geometry_identity(changed)
    d.set_frame(changed);p.values['yield_t'].setText('123')
    with pytest.raises(ResultError,match='SOURCE_CHANGED'):p.load(target)
    assert p.values['yield_t'].text()=='123' and p.profiles==old and d.frame is changed


def test_late_bad_unit_profile_keeps_previous_frame_cache_and_contour(strengths_dialog):
    app,d=strengths_dialog;p=d.strengths_panel;configure(p,7);p.profile_add.click();p.profile_compute.click();wait(app,d)
    previous=d.frame;field=d.field.currentData();record=copy.deepcopy(p.last_record);cache=dict(d._cache)
    configure(p,'material:7',unit='Pa');p.profile_add.click();p.profile_compute.click();wait(app,d)
    assert 'UNITS' in d.status.text() and d.frame is previous and d.field.currentData()==field
    assert p.last_record==record and dict(d._cache)==cache


def test_late_invalid_loaded_profile_leaves_all_widgets_and_profiles_unchanged(strengths_dialog,tmp_path):
    app,d=strengths_dialog;p=d.strengths_panel;configure(p,7);p.profile_add.click();configure(p,'material:7');p.profile_add.click()
    target=tmp_path/'bad-late-profile.json';p.save(target);data=json.loads(target.read_text());data['profiles'][1]['axis']=[0,0,0];target.write_text(json.dumps(data))
    old=copy.deepcopy(p.profiles);p.values['yield_t'].setText('123');p.source.setText('Uncommitted draft')
    with pytest.raises(ResultError,match='ORIENTATION'):p.load(target)
    assert p.profiles==old and p.values['yield_t'].text()=='123' and p.source.text()=='Uncommitted draft'


def test_blank_unit_cannot_satisfy_unknown_stress_unit_declaration(strengths_dialog):
    app,d=strengths_dialog;p=d.strengths_panel;source=d.frame;configure(p,field='Unknown scalar',unit='')
    p.declare_vm.setChecked(True);p.declare_unit.setChecked(True);p.calculate_button.click();wait(app,d)
    assert d.frame is source and 'UNITS' in d.status.text()


def test_known_normal_stress_cannot_be_relabelled_as_unknown_von_mises(strengths_dialog):
    app,d=strengths_dialog;p=d.strengths_panel;source=d.frame;configure(p,field='Known xx')
    p.declare_vm.setChecked(True);p.calculate_button.click();wait(app,d)
    assert d.frame is source and 'STRESS' in d.status.text()


def test_sidecar_criterion_must_match_the_selected_material_model(strengths_dialog,tmp_path):
    app,d=strengths_dialog;p=d.strengths_panel;configure(p);path=tmp_path/'criterion.json';p.save(path)
    data=json.loads(path.read_text());data['criterion']='hill';path.write_text(json.dumps(data));p.values['yield_t'].setText('123')
    with pytest.raises(ResultError,match='STRENGTH'):p.load(path)
    assert p.values['yield_t'].text()=='123'


@pytest.mark.parametrize('basis',['unknown','material','element'])
def test_orthotropic_uniform_axis_does_not_override_unknown_or_local_stress_basis(strengths_dialog,basis):
    app,d=strengths_dialog;original=d.frame;source=replace(original,fields={'Stress':replace(original.fields['Stress'],basis=basis)})
    d.set_frame(source);p=d.strengths_panel;p.form.setCurrentText('orthotropic');p.unit.setCurrentText('MPa');p.orientation.setCurrentIndex(p.orientation.findData('uniform'))
    for name,value in {'x_t':'400','y_t':'200','s_12':'100'}.items():p.values[name].setText(value)
    p.calculate_button.click();wait(app,d)
    assert d.frame is source and 'BASIS' in d.status.text()


def test_profile_units_are_checked_individually_before_dimensionless_merge(strengths_dialog):
    app,d=strengths_dialog;source=d.frame
    pascals=replace(source.fields['Stress'],name='Stress Pa',values=source.fields['Stress'].values*1e6,unit='Pa')
    d.set_frame(replace(source,fields={**source.fields,'Stress Pa':pascals}));p=d.strengths_panel
    configure(p,7);p.profile_add.click();configure(p,'material:7',field='Stress Pa',unit='Pa',value='400000000');p.profile_add.click()
    p.profile_compute.click();wait(app,d)
    field=d.frame.fields[d.field.currentData()]
    np.testing.assert_equal(field.values[:,0],[4,2,np.nan,np.nan]);assert field.unit=='1'


def test_multi_mid_property_requires_explicit_property_scope(strengths_dialog):
    app,d=strengths_dialog;original=d.frame;source=replace(original,metadata={**original.metadata,'element_material_ids':{101:(7,9),202:(7,),303:(7,),404:(11,)}})
    d.set_frame(source);p=d.strengths_panel;configure(p,'material:7');p.calculate_button.click();wait(app,d)
    assert d.frame is source and 'multi-material' in d.status.text()
    configure(p,7);p.calculate_button.click();wait(app,d)
    np.testing.assert_equal(d.frame.fields[d.field.currentData()].values[:,0],[4,np.nan,np.nan,np.nan])
