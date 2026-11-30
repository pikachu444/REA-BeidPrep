"""Independent derived-result numerical and asynchronous view boundaries."""
from dataclasses import replace
from types import SimpleNamespace
import threading
import time
import numpy as np
import pytest

from caelab_prep.reconstruction.results import ResultFrame,ResultField,ResultError,Provenance
from caelab_prep.reconstruction.results.postprocess import envelope,nodal_average,threshold_cells


def frame(values=(2.,10.),unit='Pa'):
    return ResultFrame(np.array([[0.,0.,0.],[1.,0.,0.],[1.,1.,0.],[0.,1.,0.]]),
        ((0,1,2),(1,2,3)),np.array([5,5]),
        {'stress':ResultField('stress','element',values,unit=unit,quantity='stress',basis='global')},
        Provenance('own numerical input','own','contract','1'),node_ids=np.array([1,2,3,4]),
        element_ids=np.array([10,20]),part_ids=np.array([1,2]),length_unit='mm',geometry_state='reference',
        metadata={'op2':{'analysis_code':1,'subcase':1,'step_kind':'static','step_value':None}})


@pytest.mark.parametrize('changes',[{'length_unit':'m'},{'geometry_state':'deformed'}])
def test_envelope_rejects_identical_numeric_points_with_different_physical_geometry(changes):
    f=frame();field=f.fields['stress']
    with pytest.raises(ResultError,match='MESH'):
        envelope([f,replace(f,**changes)],[field,field])


@pytest.mark.parametrize('absolute',[False,True])
@pytest.mark.parametrize('value',[1e40,-1e40])
def test_float32_envelope_range_failure_is_explicit_and_inputs_stay_finite(absolute,value):
    f=frame((value,value));field=f.fields['stress']
    with pytest.raises(ResultError,match='PRECISION'):
        envelope([f],[field],absolute=absolute)
    assert field.coverage.all() and np.isfinite(field.values).all()


def test_partial_component_nodal_average_does_not_omit_missing_contribution():
    f=frame()
    field=ResultField('tensor','element',[[2.,np.nan],[6.,10.]],components=('a','b'),unit='Pa')
    result=nodal_average(f,field)
    np.testing.assert_equal(result.values,[[2.,np.nan],[4.,np.nan],[4.,np.nan],[6.,10.]])
    assert result.coverage.all()
    np.testing.assert_equal(result.scalar(1),[np.nan,np.nan,np.nan,10.])
    np.testing.assert_equal(field.values,[[2.,np.nan],[6.,10.]])


def test_nodal_threshold_is_cell_any_then_outside_complement():
    f=frame();values=np.array([5.,0.,0.,0.])
    np.testing.assert_equal(threshold_cells(f,values,'node',5.,5.),[True,False])
    np.testing.assert_equal(threshold_cells(f,values,'node',5.,5.,outside=True),[False,True])
    np.testing.assert_equal(threshold_cells(f,values,'node',0.,0.,outside=True),[False,False])


@pytest.fixture
def dialog(qt_app):
    from caelab_prep.ui.reconstruction_results import ResultsDialog
    value=ResultsDialog();value.show();qt_app.processEvents()
    yield value
    value.close();qt_app.processEvents()


def wait(app,d,predicate):
    deadline=time.monotonic()+15
    while not predicate() and time.monotonic()<deadline:
        app.processEvents();time.sleep(.005)
    assert predicate(),d.status.text()


def _series(d,frames,reader=None):
    d._series_source=SimpleNamespace(descriptors=[{'analysis_code':1,'subcase':i+1} for i in range(len(frames))],
                                    frame=reader or (lambda index:frames[index]))
    d.paths=['own numerical input']*len(frames)
    d.set_frame(frames[0]);d.field.setCurrentIndex(d.field.findData('stress'))


def test_envelope_ui_does_not_relabel_different_known_case_units(dialog,qt_app):
    first,second=frame(unit='Pa'),frame(unit='MPa')
    _series(dialog,[first,second])
    assert dialog.field_unit.text()=='Pa'
    dialog.envelope_button.click();wait(qt_app,dialog,lambda:not dialog._loading)
    assert 'derived_envelope' not in dialog.frame.metadata
    assert 'ENVELOPE' in dialog.status.text() or 'UNITS' in dialog.status.text()
    assert first.fields['stress'].unit=='Pa' and second.fields['stress'].unit=='MPa'


def test_explicit_unit_declaration_applies_only_to_unknown_case_values(dialog,qt_app):
    frames=[frame(unit='unknown'),frame((7.,-3.),unit='unknown')]
    _series(dialog,frames)
    dialog.field_unit.setText('MPa');dialog._set_field_unit()
    dialog.envelope_button.click();wait(qt_app,dialog,lambda:not dialog._loading)
    assert 'derived_envelope' in dialog.frame.metadata,dialog.status.text()
    result=dialog.frame.fields[dialog.field.currentData()]
    assert result.unit=='MPa'
    np.testing.assert_array_equal(result.values[:,0],[7.,10.])
    assert all(item.fields['stress'].unit=='unknown' for item in frames)


def test_superseded_envelope_cannot_replace_a_newly_selected_cached_case(dialog,qt_app):
    entered=threading.Event();release=threading.Event()
    frames=[frame(),frame((12.,30.))]
    def read(index):
        if index==0:
            entered.set()
            if not release.wait(5):raise RuntimeError('test synchronisation timed out')
        return frames[index]
    _series(dialog,frames,read)
    dialog._cache[1]=frames[1]
    try:
        dialog.envelope_button.click();wait(qt_app,dialog,entered.is_set)
        job=dialog._load_jobs[dialog._generation]
        dialog.select_frame(1)
        assert dialog.frame is frames[1]
        release.set()
        wait(qt_app,dialog,lambda:job['settled'])
        assert dialog.frame is frames[1] and 'derived_envelope' not in dialog.frame.metadata
    finally:
        release.set()


def test_modal_pose_uses_full_reference_before_masking_axes(dialog,qt_app):
    from vtk.util.numpy_support import vtk_to_numpy
    f=frame()
    displacement=np.array([[1.,2.,3.],[.5,1.,2.],[2.,.25,1.],[1.,1.,1.]])
    fields={**f.fields,'U':ResultField('U','node',displacement,'mm','displacement','global')}
    deformed=replace(f,points=f.points+displacement,fields=fields,geometry_state='deformed',
        metadata={'op2':{'analysis_code':2,'subcase':1,'step_kind':'mode','step_value':1}})
    dialog.set_frame(deformed);dialog.normalize_warp.setChecked(False);dialog.warp.setValue(2)
    dialog.warp_axes[1].setChecked(False);dialog.warp_axes[2].setChecked(False)
    dialog.synthetic_steps.setValue(4);dialog.synthetic_slider.setValue(3)
    assert dialog._render_error is None,dialog.status.text()
    expected=f.points.copy();expected[:,0]-=2*displacement[:,0]
    np.testing.assert_allclose(vtk_to_numpy(dialog._grid.GetPoints().GetData()),expected,atol=1e-14)
    np.testing.assert_equal(deformed.points,f.points+displacement)
    assert deformed.time is None
