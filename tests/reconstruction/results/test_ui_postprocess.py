from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import os,time
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from vtk.util.numpy_support import vtk_to_numpy
from caelab_prep.reconstruction.results import ResultFrame,ResultField,Provenance
from caelab_prep.ui.reconstruction_results import ResultsDialog

@pytest.fixture
def app():return QApplication.instance() or QApplication([])

@pytest.fixture
def dialog(app):
    d=ResultsDialog();d.show();app.processEvents()
    yield d
    d.close();app.processEvents()

def frame(values=(2.,10.)):
    return ResultFrame(np.array([[0,0,0],[1,0,0],[1,1,0],[2,1,0.]]),((0,1,2),(1,2,3)),np.array([5,5]),{'stress':ResultField('stress','element',values,unit='MPa')},Provenance('fixture','test','test','1'),element_ids=np.array([10,99]),node_ids=np.array([7,8,9,10]),part_ids=np.array([3,9]),metadata={'op2':{'analysis_code':1,'subcase':1,'step_kind':'static','step_value':None}})

def wait(app,d,predicate):
    deadline=time.monotonic()+15
    while not predicate() and time.monotonic()<deadline:app.processEvents();time.sleep(.01)
    assert predicate(),d.status.text()

def test_threshold_nodal_average_and_source_restoration(dialog,app):
    d=dialog;f=frame();d.set_frame(f);d.field.setCurrentIndex(d.field.findData('stress'))
    d.nodal_average.setChecked(True);d.render_frame()
    assert d._render_error is None
    np.testing.assert_equal(vtk_to_numpy(d._grid.GetPointData().GetScalars()),[2,6,6,10])
    d.threshold_low.setValue(9);d.threshold_high.setValue(11);d.threshold_enabled.setChecked(True);app.processEvents()
    np.testing.assert_equal(d.visible_element_mask,[False,True]);np.testing.assert_equal(d.visible_node_mask,[False,True,True,True])
    d.threshold_outside.setChecked(True);np.testing.assert_equal(d.visible_element_mask,[True,False])
    d.threshold_enabled.setChecked(False);d.nodal_average.setChecked(False);d.render_frame()
    np.testing.assert_equal(vtk_to_numpy(d._grid.GetCellData().GetScalars()),[2,10])
    np.testing.assert_equal(f.fields['stress'].values[:,0],[2,10]);assert d.visible_element_mask.all()
    d.threshold_low.setValue(20);d.threshold_high.setValue(0);d.threshold_enabled.setChecked(True)
    assert 'RANGE' in d._render_error
    d.threshold_auto.click();assert d._render_error is None
    assert (d.threshold_low.value(),d.threshold_high.value())==(2,10)


def test_static_envelope_native_button_background_worker_and_case_restore(dialog,app):
    d=dialog;frames=[frame(),frame((-4,3))];reads=[]
    def read(index):reads.append(index);return frames[index]
    d._series_source=SimpleNamespace(descriptors=[{'analysis_code':1,'subcase':1},{'analysis_code':1,'subcase':2}],frame=read)
    d.paths=['fixture','fixture'];d.set_frame(frames[0]);d.field.setCurrentIndex(d.field.findData('stress'))
    assert d.envelope_cases.count()==2
    d.envelope_button.click();wait(app,d,lambda:not d._loading)
    assert reads==[0,1] and d._render_error is None
    np.testing.assert_equal(d._scalar_field().values[:,0],[4,10]);assert d.frame.metadata['derived_envelope']['cases']==[0,1]
    np.testing.assert_equal(frames[0].fields['stress'].values[:,0],[2,10])
    d.select_frame(1);wait(app,d,lambda:not d._loading)
    assert d.frame is frames[1] and 'derived_envelope' not in d.frame.metadata
    d.field.setCurrentIndex(d.field.findData('stress'));d.envelope_cases.item(0).setCheckState(Qt.CheckState.Unchecked)
    d.envelope_absolute.setChecked(False);d.envelope_button.click();wait(app,d,lambda:not d._loading)
    np.testing.assert_equal(d._scalar_field().values[:,0],[-4,3])


def test_public_static_op2_envelope_uses_actual_results(dialog,app):
    folder=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not folder:pytest.skip('public corpus not configured')
    p=Path(folder);d=dialog;d.load_frames([p/'solid_bending.op2'],geometry_path=p/'solid_bending.bdf')
    wait(app,d,lambda:not d._loading and d.frame is not None)
    name=next(n for n,f in d.frame.fields.items() if f.quantity=='displacement');original=d.frame.fields[name].scalar(0).copy()
    d.field.setCurrentIndex(d.field.findData(name));d.envelope_button.click();wait(app,d,lambda:not d._loading)
    assert d._render_error is None,d.status.text()
    np.testing.assert_allclose(d._scalar_field().values[:,0],np.abs(original).astype(np.float32),rtol=0,atol=0)
    assert 'derived_envelope' in d.frame.metadata


def test_static_modal_actual_display_poses_direction_loop_and_no_fake_time(dialog,app):
    from caelab_prep.reconstruction.results.playback import deformation_auto_scale
    d=dialog;f=frame();vectors=np.array([[0,0,0],[0,0,.5],[0,1,0],[.2,0,0]])
    f=replace(f,fields={**f.fields,'U':ResultField('U','node',vectors,quantity='displacement',basis='global',unit='mm')},geometry_state='reference',length_unit='mm')
    d.set_frame(f);d.paths=['fixture'];d.synthetic_steps.setValue(4);d._auto_warp()
    factor=deformation_auto_scale(f.points,vectors)
    d.synthetic_slider.setValue(1);np.testing.assert_allclose(vtk_to_numpy(d._grid.GetPoints().GetData()),f.points+vectors*factor/3)
    d.synthetic_slider.setValue(3);np.testing.assert_allclose(vtk_to_numpy(d._grid.GetPoints().GetData()),f.points+vectors*factor)
    assert d.frame.time is None and d.fps.value()==10 and not d.loop.isChecked()
    d.play.setChecked(True);d.play_timer.stop();assert d.synthetic_slider.value()==0
    for _ in range(4):d._advance()
    assert d.synthetic_slider.value()==3 and not d.play.isChecked()
    d.reverse.setChecked(True);d.play.setChecked(True);d.play_timer.stop();assert d.synthetic_slider.value()==3
    d._advance();assert d.synthetic_slider.value()==2
    d.play.setChecked(False)
    mode=replace(f,metadata={'op2':{'analysis_code':2,'subcase':1,'step_kind':'mode','step_value':1}});d.set_frame(mode)
    d.synthetic_slider.setValue(1);np.testing.assert_allclose(vtk_to_numpy(d._grid.GetPoints().GetData()),f.points+vectors*factor)
    d.synthetic_slider.setValue(3);np.testing.assert_allclose(vtk_to_numpy(d._grid.GetPoints().GetData()),f.points-vectors*factor)
    d.reverse.setChecked(False);d.loop.setChecked(True);d._advance();assert d.synthetic_slider.value()==0
    np.testing.assert_allclose(vtk_to_numpy(d._grid.GetPoints().GetData()),f.points)
    assert d.frame.time is None
    d.warp_axes[1].setChecked(False);d.warp_axes[2].setChecked(False);d.synthetic_slider.setValue(1)
    shown=vtk_to_numpy(d._grid.GetPoints().GetData());np.testing.assert_equal(shown[:,1:],f.points[:,1:])
    d.undeformed.setChecked(True);d.render_frame();assert d._render_error is None
    np.testing.assert_equal(f.fields['U'].values,vectors)


def test_threshold_small_unit_scale_and_exponent_entry(dialog,app):
    d=dialog;f=frame((2e-120,1e-119));d.set_frame(f);d.field.setCurrentIndex(d.field.findData('stress'))
    d.threshold_auto.click();assert d.threshold_low.value()==2e-120 and d.threshold_high.value()==1e-119
    d.threshold_low.lineEdit().setText('8e-120');d.threshold_low.interpretText();d.threshold_enabled.setChecked(True)
    assert d._render_error is None,d.status.text();np.testing.assert_equal(d.visible_element_mask,[False,True])
    for value in (1e-250,-1e250,2**53+2.):
        d.clim_low.setValue(value);assert d.clim_low.value()==value


def test_actual_vector_glyphs_part_visibility_axis_colors_and_true_labels(dialog,app):
    import vtk
    d=dialog;f=frame();vectors=np.array([[1,2,0],[2,0,0],[0,-4,0],[1,0,3.]])
    f=replace(f,fields={**f.fields,'R':ResultField('R','node',vectors,unit='N',quantity='force',basis='global')})
    d.set_frame(f);d.vector_enabled.setChecked(True);d.vector_labels.setChecked(True);d.vector_label_count.setValue(2);d.render_frame()
    assert d._render_error is None,d.status.text()
    props=list(d.renderer.GetViewProps());glyphs=[p.GetMapper() for p in props if hasattr(p,'GetMapper') and isinstance(p.GetMapper(),vtk.vtkGlyph3DMapper)]
    assert len(glyphs)==1;np.testing.assert_allclose(vtk_to_numpy(glyphs[0].GetInput().GetPointData().GetArray('vector_magnitude')),np.linalg.norm(vectors,axis=1))
    assert len([p for p in props if isinstance(p,vtk.vtkBillboardTextActor3D)])==2
    d.set_visibility(hidden_parts=[3]);np.testing.assert_equal(d._vector_layers[0].rows,[1,2,3])
    d.vector_resultant.setChecked(False);d.vector_axes[2].setChecked(False);d.vector_uniform.setChecked(True);d.vector_context.setChecked(False);d.render_frame()
    assert d._render_error is None;assert len(d._vector_layers)==2 and d._vector_layers[0].color!=(d._vector_layers[1].color)
    for layer in d._vector_layers:np.testing.assert_allclose(np.linalg.norm(layer.directions,axis=1),.03*np.linalg.norm(np.ptp(f.points,axis=0)))
    assert '원래 크기' in d.vector_status.text();np.testing.assert_equal(f.fields['R'].values,vectors)


def test_section_is_fixed_world_after_deformation_and_keeps_crossing_cells(dialog,app):
    import vtk
    d=dialog;points=np.array([[0.,0,0],[1,0,0],[0,1,0],[0,0,1]])
    vectors=np.array([[0.,0,1]]*4)
    f=ResultFrame(points,((0,1,2,3),),np.array([10]),{'U':ResultField('U','node',vectors,unit='mm',quantity='displacement',basis='global'),'stress':ResultField('stress','element',[42.],unit='MPa')},Provenance('fixture','test','test','1'),node_ids=np.array([1,2,3,4]),geometry_state='reference',length_unit='mm')
    d.set_frame(f);d.field.setCurrentIndex(d.field.findData('stress'));d.section_position.setValue(.8);d.section_flip.setChecked(True);d.section_show_plane.setChecked(False);d.section_enabled.setChecked(True)
    assert d._render_error is None,d.status.text();np.testing.assert_equal(d.visible_element_mask,[True]);np.testing.assert_equal(d.visible_node_mask,[False,False,False,True])
    actor=d.renderer.GetActors().GetItemAsObject(0);assert actor.GetMapper().GetNumberOfClippingPlanes()==1
    d.warp.setValue(1);d.render_frame();assert d.section_position.value()==.8;assert d.visible_node_mask.all()
    d.warp.setValue(0);d.section_slab.setChecked(True);d.section_position.setValue(.5);d.section_width.setValue(.2);d.render_frame()
    assert d._render_error is None;assert not d.visible_node_mask.any() and d.visible_element_mask.all()
    assert d.renderer.GetActors().GetItemAsObject(0).GetMapper().GetNumberOfClippingPlanes()==2
    d.section_axis.setCurrentIndex(3)
    for w in d.section_normal:w.setValue(0)
    d.render_frame();assert 'SECTION' in d._render_error
    d.section_enabled.setChecked(False);assert d._render_error is None;np.testing.assert_equal(f.points,points)


def test_reference_outline_has_independent_world_section_and_extreme_center_normal(dialog,app):
    import vtk
    d=dialog;points=np.array([[0.,0,0],[1,0,0],[0,1,0]])
    f=ResultFrame(points,((0,1,2),),np.array([5]),{'U':ResultField('U','node',[[0,0,2]]*3,unit='mm',quantity='displacement',basis='global')},Provenance('fixture','test','test','1'),geometry_state='reference',length_unit='mm')
    d.set_frame(f);d.warp.setValue(1);d.undeformed.setChecked(True);d.section_show_plane.setChecked(False);d.section_position.setValue(1);d.section_enabled.setChecked(True)
    assert d._render_error is None;actors=list(d.renderer.GetActors());outline=next(a for a in actors if a.GetProperty().GetRepresentation()==vtk.VTK_WIREFRAME)
    assert outline.GetMapper().GetInput().GetNumberOfCells()==1 and not d.visible_element_mask.any()
    assert outline.GetMapper().GetNumberOfClippingPlanes()==1
    d.section_axis.setCurrentIndex(3);d.section_normal[2].setValue(1e200);d._section_center();assert d._render_error is None
    assert d.section_position.value()==0


def test_maximum_principal_static_envelope_is_a_scalar(dialog,app):
    d=dialog;base=frame();fields=[]
    for scale in (1.,2.):
        tensor=ResultField('S','element',np.array([[4,2,1,0,0,0],[3,5,2,0,0,0]])*scale,'MPa','stress','global',('xx','yy','zz','xy','yz','zx'))
        fields.append(replace(base,fields={'S':tensor}))
    d._series_source=SimpleNamespace(descriptors=[{'analysis_code':1,'subcase':1},{'analysis_code':1,'subcase':2}],frame=lambda index:fields[index]);d.paths=['fixture','fixture']
    d.set_frame(fields[0]);d.field.setCurrentIndex(d.field.findData('S'));d.component.setCurrentIndex(d.component.findData('principal'))
    d.envelope_button.click();wait(app,d,lambda:not d._loading)
    assert d._render_error is None,d.status.text();np.testing.assert_equal(d._scalar_field().values[:,0],[8,10])
