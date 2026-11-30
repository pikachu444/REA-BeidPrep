from dataclasses import replace
from types import SimpleNamespace
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from matplotlib.backend_bases import MouseEvent
from caelab_prep.ui.reconstruction_results import ResultsDialog
from caelab_prep.reconstruction.results import HistoryCurve,HistoryDataset,Provenance,ResultField
from test_strengths import solid_fixture

@pytest.fixture
def app():return QApplication.instance() or QApplication([])
@pytest.fixture
def dialog(app):
    d=ResultsDialog();d.resize(1300,850);d.show();app.processEvents()
    yield d
    d.close();app.processEvents()


def test_actual_vtk_node_cell_picking_pin_style_and_frame_refresh(dialog,app):
    d=dialog;frame,_,_=solid_fixture();frame=replace(frame,fields={'S':replace(frame.fields['S'],values=frame.fields['S'].values.astype(float))});d.set_frame(frame,reset_camera=True);p=d.probe_panel
    p.mode.setCurrentIndex(p.mode.findData('element'));p.native_id.setText('100');p.add_button.click()
    assert p.pins==[('element',100,None)] and len(p._callouts)==1
    d.field.setCurrentIndex(d.field.findData('S'));d.component.setCurrentIndex(0);d.render_frame();assert '100' in p._callouts[0].GetCaption() and '[MPa]' in p._callouts[0].GetCaption()
    p.display.setChecked(True);p.number_format.setText('{:.3e}');p.font_size.setValue(20);p.filled.setChecked(True);p.apply_button.click()
    assert p.style.font_size==20 and p._callouts[0].GetCaptionTextProperty().GetBackgroundOpacity()==1
    assert '1.000e+02' in p._callouts[0].GetCaption()
    previous=p.style;p.number_format.setText('{bad}');p.apply_button.click();assert p.style is previous and 'FORMAT' in d.status.text()
    newer=replace(frame,fields={'S':replace(frame.fields['S'],values=frame.fields['S'].values*2)})
    d.set_frame(newer);assert '2.000e+02' in p._callouts[0].GetCaption();assert p.values_model.rows[0]['value']==200
    p.pin_info.click();assert p._info_actor is not None and '5 nodes' in p._info_actor.GetInput()
    p.unpin_info.click();assert p._info_actor is None
    # Drive VTK's actual point picker at a projected native vertex, with the
    # model actor pick list excluding labels, legends and vector glyphs.
    p.mode.setCurrentIndex(p.mode.findData('node'));d.probe.setChecked(True);d.renderer.SetWorldPoint(*frame.points[0],1);d.renderer.WorldToDisplay();x,y,_=d.renderer.GetDisplayPoint()
    interactor=d.vtk_widget.GetRenderWindow().GetInteractor();interactor.SetEventInformation(round(x),round(y));d._pick(interactor,'LeftButtonPressEvent')
    assert any(kind=='node' for kind,_,_ in p.pins)
    p.hide_button.click();assert not d.probe.isChecked() and p.pins
    p.clear_button.click();assert not p.pins and not p._callouts and not p.values_model.rows


def test_results_part_isolate_toggle_and_material_button_dont_confuse_pid_mid(dialog,app):
    d=dialog;frame,_,_=solid_fixture();frame=replace(frame,metadata={'element_material_ids':{100:(20,),200:(10,)},'material_id_source':'native MID'})
    d.set_frame(frame);d.part_list.setCurrentRow(0);d.isolate_part.click();assert d.visible_element_mask.tolist()==[True,False]
    d.isolate_part.click();assert d.visible_element_mask.all()
    d.part_material.click();assert d.strengths_panel.scope.currentData()=='material:20' and d.tabs.currentWidget() is d.strengths_panel
    assert frame.part_ids.tolist()==[10,20]


def history(d):
    provenance=Provenance('ownT01','hash','test','1');a=HistoryCurve('A',[0,1,2],[0,10,100],(provenance,),unit='N',time_unit='ms');b=HistoryCurve('B',[0,1,2],[20,20,20],(provenance,),unit='N',time_unit='ms')
    d.set_history(HistoryDataset((a,b),provenance));return a,b


def test_typed_ranges_fit_y_invalid_atomic_reset_and_visible_log(dialog,app):
    d=dialog;history(d);c=d.history_controls;c.x_range.setText('0 – 1');c.apply.click();assert d.axes.get_xlim()==(0,1)
    c.fit_y.click();np.testing.assert_allclose(d.axes.get_ylim(),[-1,21]);assert d.axes.get_xlim()==(0,1)
    before=(d.axes.get_xlim(),d.axes.get_ylim());c.x_range.setText('4 – 2');c.apply.click();assert (d.axes.get_xlim(),d.axes.get_ylim())==before and 'RANGE' in d.status.text()
    c.reset.click();assert not c.x_range.text() and not c.y_range.text();assert d.axes.get_xlim()[1]>2
    c.x_range.setText('1 – 2');c.apply.click();d.y_log.setChecked(True);assert d.axes.get_yscale()=='log'
    c.x_range.setText('0 – 2');c.apply.click();assert 'LOG_AXIS' in d.status.text();assert d.axes.get_xlim()==(1,2)
    d.y_log.setChecked(False)


def test_history_nearest_recorded_mouse_event_labels_clear_and_curve_removal(dialog,app):
    d=dialog;a,b=history(d);c=d.history_controls;c.probe.setChecked(True);d.canvas.draw();x,y=d.axes.transData.transform([1,10])
    event=MouseEvent('button_press_event',d.canvas,x+2,y+1,button=1);d.canvas.callbacks.process('button_press_event',event)
    assert len(c.probes)==1 and c.probes[0][0] is a and c.probes[0][1]==1
    assert 'recorded sample 1' in d.status.text() and len(c._annotations)==1
    # A point on the interpolated segment, far from both native samples, does
    # not fabricate a new recorded x/y pair.
    d.canvas.draw();x,y=d.axes.transData.transform([1.5,55]);event=MouseEvent('button_press_event',d.canvas,x,y,button=1);d.canvas.callbacks.process('button_press_event',event)
    assert len(c.probes)==1
    d.curve_list.item(0).setCheckState(Qt.CheckState.Unchecked);assert len(c._annotations)==0 and len(c.probes)==1
    d.curve_list.item(0).setCheckState(Qt.CheckState.Checked);assert len(c._annotations)==1
    c.clear.click();assert not c.probes and not c._annotations
    d.two_cursors.setChecked(True);assert not c.probe.isChecked()


def test_probe_clear_and_fit_y_preserve_navigated_x_window(dialog,app):
    d=dialog;history(d);c=d.history_controls
    d.axes.set_xlim(.5,1.5);d.axes.set_ylim(5,30);d.canvas.draw()
    c.probe.setChecked(True);x,y=d.axes.transData.transform([1,10])
    event=MouseEvent('button_press_event',d.canvas,x,y,button=1)
    d.canvas.callbacks.process('button_press_event',event)
    assert len(c.probes)==1 and d.axes.get_xlim()==(.5,1.5) and d.axes.get_ylim()==(5,30)
    c.clear.click();assert not c.probes and d.axes.get_xlim()==(.5,1.5) and d.axes.get_ylim()==(5,30)
    c.fit_y.click();assert d.axes.get_xlim()==(.5,1.5);np.testing.assert_allclose(d.axes.get_ylim(),[9.5,20.5])
    assert not c.x_range.text()
    c.reset.click();assert d.axes.get_xlim()[1]>2


def test_actual_cell_pick_large_native_ids_phase_coverage_and_missing_identity(dialog,app):
    from caelab_prep.reconstruction.results import ResultFrame
    d=dialog;large=2**63+19
    f=ResultFrame(np.array([[0.,0,0],[1,0,0],[0,1,0]]),((0,1,2),),np.array([5]),{
        'integer':ResultField('integer','node',np.array([large,large+1,large+2],dtype=np.uint64)),
        'phase':ResultField('phase','element',[45.],'deg',value_form='component_phase'),
        'missing':ResultField('missing','element',[np.nan],'N')},Provenance('own','sha','test','1'),
        node_ids=np.array([large,large+1,large+2],dtype=np.uint64),element_ids=np.array([large+3],dtype=np.uint64))
    d.set_frame(f,reset_camera=True);p=d.probe_panel;p.mode.setCurrentIndex(p.mode.findData('element'));d.probe.setChecked(True)
    d.renderer.SetWorldPoint(.25,.25,0,1);d.renderer.WorldToDisplay();x,y,_=d.renderer.GetDisplayPoint()
    interactor=d.vtk_widget.GetRenderWindow().GetInteractor();interactor.SetEventInformation(round(x),round(y));d._pick(interactor,'LeftButtonPressEvent')
    assert p.pins==[('element',large+3,None)]
    assert p.values_model.rows[0]['representation']=='component_phase' and p.values_model.rows[0]['unit']=='deg'
    assert not p.values_model.rows[1]['covered'] and p.values_model.data(p.values_model.index(1,2))=='not covered'
    p.mode.setCurrentIndex(p.mode.findData('node'));p.native_id.setText(str(large));p.add_button.click()
    d.field.setCurrentIndex(d.field.findData('integer'));d.render_frame()
    assert p.values_model.data(p.values_model.index(0,2))==str(large)
    assert str(large) in p._callouts[-1].GetCaption().splitlines()[-1]
    # No identifiers are invented when the source only has mesh row indices.
    noids=replace(f,node_ids=None,element_ids=None);p.reset_source();d.set_frame(noids,reset_camera=True)
    p.mode.setCurrentIndex(p.mode.findData('element'));d.renderer.SetWorldPoint(.25,.25,0,1);d.renderer.WorldToDisplay();x,y,_=d.renderer.GetDisplayPoint();interactor.SetEventInformation(round(x),round(y));d._pick(interactor,'LeftButtonPressEvent')
    assert p.pins==[('element',None,0)] and 'unavailable' in p.pin_list.item(0).text()
    p.native_id.setText('0');p.add_button.click();assert len(p.pins)==1 and 'IDS' in d.status.text()
    d.set_frame(replace(noids,time=1.));assert not p.pins


def test_probe_style_change_keeps_actual_deformed_attachment_coordinates(dialog,app):
    d=dialog;f,_,_=solid_fixture();u=ResultField('U','node',np.tile([0.,0,2.],(5,1)),'mm','displacement','global')
    f=replace(f,fields={**f.fields,'U':u});d.set_frame(f);d.displacement.setCurrentIndex(d.displacement.findData('U'));d.warp.setValue(1)
    p=d.probe_panel;p.add('node',native_id=1);assert p._callouts[0].GetAttachmentPoint()==(0.,0.,2.)
    p.display.setChecked(True);p.apply_button.click();assert '표시 좌표 (0, 0, 2)' in p.readout.text()
    d.set_visibility(hidden_parts=[10,20]);assert not p._callouts and p.pins
    d.set_visibility(hidden_parts=[]);assert len(p._callouts)==1


def test_public_op2_probe_and_actual_t01_recorded_value(dialog,app):
    import os,time
    from pathlib import Path
    folder=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not folder:pytest.skip('pinned public result corpus not configured')
    d=dialog;root=Path(folder);d.length_unit.setCurrentText('mm');d.time_unit.setCurrentText('ms')
    def wait():
        until=time.monotonic()+30
        while d._loading and time.monotonic()<until:app.processEvents();time.sleep(.005)
        assert not d._loading,d.status.text()
    d.load_frames([root/'solid_bending.op2'],geometry_path=root/'solid_bending.bdf');wait();f=d.frame
    row=int(np.nanargmax(f.fields['Displacement'].values[:,0]));native=int(f.node_ids[row]);p=d.probe_panel
    p.native_id.setText(str(native));p.add_button.click();entry=next(v for v in p.values_model.rows if v['field']=='Displacement' and v['component']=='x')
    assert entry['native_value']==f.fields['Displacement'].values[row,0] and entry['unit']=='mm'
    p.pin_info.click();assert '72 nodes' in p._info_actor.GetInput() and '186 elements' in p._info_actor.GetInput()
    d.load_history(root/'columnT01');wait();assert len(d.curves)==49
    index=next(i for i,c in enumerate(d.curves) if c.name=='radioss_th:global:internal_energy')
    d.curve_list.blockSignals(True)
    for i in range(d.curve_list.count()):d.curve_list.item(i).setCheckState(Qt.CheckState.Checked if i==index else Qt.CheckState.Unchecked)
    d.curve_list.blockSignals(False);d.draw_history();d.canvas.draw();c=d.curves[index];sample=4
    control=d.history_controls;control.probe.setChecked(True);x,y=d.axes.transData.transform([c.time[sample],c.values[sample]])
    event=MouseEvent('button_press_event',d.canvas,x,y,button=1);d.canvas.callbacks.process('button_press_event',event)
    assert control.probes==[(c,sample)]
    reference=np.loadtxt(root/'columnT01_th_to_csv.csv',delimiter=',')
    np.testing.assert_allclose([c.time[sample],c.values[sample]],reference[sample,[0,1]],rtol=5.1e-7)
    assert len(control._annotations)==1


def test_xy_recorded_probe_refuses_interpolated_vertex_and_reports_native_indices(dialog,app):
    d=dialog;provenance=Provenance('own','hash','test','1')
    xcurve=HistoryCurve('X',[0,1,2],[0,10,20],(provenance,),unit='mm')
    ycurve=HistoryCurve('Y',[0,2],[0,100],(provenance,),unit='N')
    d.set_history(HistoryDataset((xcurve,ycurve),provenance));d.curve_list.item(0).setCheckState(Qt.CheckState.Unchecked)
    d.x_curve.setCurrentIndex(d.x_curve.findData(0));d.canvas.draw();c=d.history_controls;c.probe.setChecked(True)
    px,py=d.axes.transData.transform([10,50]);d.canvas.callbacks.process('button_press_event',MouseEvent('button_press_event',d.canvas,px,py,button=1))
    assert not c.probes
    px,py=d.axes.transData.transform([20,100]);d.canvas.callbacks.process('button_press_event',MouseEvent('button_press_event',d.canvas,px,py,button=1))
    assert c.probes==[(ycurve,2)] and 'recorded X sample 2, Y sample 1' in d.status.text()
    assert len(c._annotations)==1


def test_failed_frame_render_cannot_pick_old_geometry_against_new_values(dialog,app):
    d=dialog;f,_,_=solid_fixture();d.set_frame(f,reset_camera=True);d.probe.setChecked(True)
    d.renderer.SetWorldPoint(*f.points[0],1);d.renderer.WorldToDisplay();x,y,_=d.renderer.GetDisplayPoint()
    d.threshold_enabled.setChecked(True);d.set_frame(replace(f,points=f.points+[100,0,0]))
    assert d._render_error and not d._pick_actors
    interactor=d.vtk_widget.GetRenderWindow().GetInteractor();interactor.SetEventInformation(round(x),round(y));d._pick(interactor,'LeftButtonPressEvent')
    assert not d.probe_panel.pins
    d.threshold_enabled.setChecked(False);assert d._rendered_frame is d.frame and d._render_error is None


def test_failed_new_history_dataset_invalidates_old_recorded_query_and_keeps_error(dialog,app):
    d=dialog;old=Provenance('old','old','test','1');new=Provenance('new','new','test','1')
    d.set_history(HistoryDataset((HistoryCurve('OLD',[1,2],[10,20],(old,),unit='N'),),old));d.y_log.setChecked(True);d.canvas.draw()
    px,py=d.axes.transData.transform([1,10]);d.history_controls.probe.setChecked(True)
    d.set_history(HistoryDataset((HistoryCurve('NEW',[1,2],[-10,-20],(new,),unit='N'),),new))
    assert 'LOG_AXIS' in d.status.text() and not d._history_plot_data and not d.axes.lines
    d.canvas.callbacks.process('button_press_event',MouseEvent('button_press_event',d.canvas,px,py,button=1))
    assert not d.history_controls.probes and not d.history_controls._annotations
    d.y_log.setChecked(False);assert len(d._history_plot_data)==1 and d._history_plot_data[0][0].name=='NEW'
