"""Actual Qt adapters with the same parent-side access gate contract."""
import base64
import os
from pathlib import Path
import threading
import time
import numpy as np
import pytest
pytest.importorskip("PySide6");pytest.importorskip("vtk")
from PySide6.QtWidgets import QApplication,QMainWindow
from PySide6.QtTest import QTest
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.automation.policy import AutomationPolicy
from caelab_prep.reconstruction.results import ResultError
from caelab_prep.reconstruction.results.automation import ResultsAutomation
from caelab_prep.ui.reconstruction_results import install_results_actions


@pytest.fixture
def context(tmp_path):
    root=os.environ.get("BEIDPREP_PUBLIC_RESULTS")
    if not root:pytest.skip("Public result corpus not configured")
    app=QApplication.instance() or QApplication([]);host=QMainWindow();host.command_menus={"View":host.menuBar().addMenu("View")};install_results_actions(host)
    policy=AutomationPolicy(working=tmp_path,model=root);policy.configure(read_level="full",write_mode="free")
    adapter=ResultsAutomation(host,policy)
    yield app,host,policy,adapter
    if host.reconstruction_results_dialog:host.reconstruction_results_dialog.close()
    host.close();app.processEvents()


def invoke(adapter,policy,action,params):
    metadata=adapter.actions[action];policy.require_read(metadata["read_level"])
    if metadata["write"]:policy.require_write(action,params)
    return adapter.dispatch(action,params)


def wait_job(app,adapter,policy,job):
    end=time.monotonic()+10
    while time.monotonic()<end:
        app.processEvents();time.sleep(.005)
        state=invoke(adapter,policy,"results.series",{"job_id":job["job_id"]})
        if state["state"] not in {"loading","applying"}:return state
    raise AssertionError("result job did not settle")


def test_delivered_cache_can_be_inspected_without_original_animation_files(tmp_path,qt_widgets):
    from test_animation_identity import animation
    from caelab_prep.reconstruction.results.animation_cache import update_animation_cache
    original=tmp_path/'original';delivery=tmp_path/'delivery';original.mkdir();delivery.mkdir()
    paths=[original/'ownA001',original/'ownA002'];frames=[animation(path,index*.1) for index,path in enumerate(paths)]
    target=delivery/'delivered.vtkhdf';update_animation_cache(paths,target,units={'length':'mm','time':'ms'})
    for path in paths:path.unlink()
    app=QApplication.instance();host=QMainWindow();host.command_menus={'View':host.menuBar().addMenu('View')};install_results_actions(host)
    policy=AutomationPolicy(working=delivery);policy.configure(read_level='full',write_mode='free');adapter=ResultsAutomation(host,policy)
    try:
        job=invoke(adapter,policy,'results.open',{'files':[target.name]})
        assert wait_job(app,adapter,policy,job)['state']=='completed'
        fields=invoke(adapter,policy,'results.fields',{})
        assert any(row['name']=='Own scalar' for row in fields['fields'])
        assert invoke(adapter,policy,'results.contour',{'field':'Own scalar'})=={'view_updated':True}
        job=invoke(adapter,policy,'results.frame',{'index':1});assert wait_job(app,adapter,policy,job)['state']=='completed'
        peak=invoke(adapter,policy,'results.peak',{'field':'Own scalar'})
        assert peak['entity_id']==7 and peak['entity_namespace']=='radioss:SPH' and peak['value']==pytest.approx(30.1)
        dialog=host.reconstruction_results_dialog;assert dialog._render_error is None
        np.testing.assert_array_equal(dialog.frame.element_ids,frames[1].element_ids)
        assert all(str(path) not in adapter._allowed for path in paths)
        assert invoke(adapter,policy,'results.parts',{})['available']
        # Container authorization must not cover a substituted unrelated frame.
        from dataclasses import replace
        from caelab_prep.reconstruction.results import Provenance
        selected=dialog.frame;dialog.set_frame(replace(selected,provenance=Provenance('foreign-native-input','different','own','1')))
        with pytest.raises(ResultError,match='SCOPE'):invoke(adapter,policy,'results.fields',{})
        dialog.set_frame(selected)
        policy.working=original
        for action,params in [('results.fields',{}),('results.frame',{'index':0}),('results.series',{})]:
            with pytest.raises(ResultError,match='SCOPE'):invoke(adapter,policy,action,params)
    finally:
        if host.reconstruction_results_dialog:host.reconstruction_results_dialog.close()
        host.close();app.processEvents()


def test_mixed_native_op2_table_gui_clipboard_and_full_access_pagination(context):
    from PySide6.QtCore import Qt
    app,host,p,a=context
    job=invoke(a,p,"results.open",{"files":["nastran/elements/time_elements.op2"],"geometry_file":"nastran/elements/time_elements.bdf","model":True})
    assert wait_job(app,a,p,job)["state"]=="completed"
    d=host.reconstruction_results_dialog
    assert d._render_error is None,d.status.text()
    p.read_level="structure"
    listing=invoke(a,p,"results.table_list",{"limit":500})
    assert listing["total"]==79 and all("values" not in item and "identities" not in item for item in listing["tables"])
    with pytest.raises(PrepError):invoke(a,p,"results.table_values",{"table":"displacements"})
    p.read_level="full"
    result=invoke(a,p,"results.table_values",{"table":"displacements","offset":40,"limit":3})
    assert [row[0] for row in result["identities"]]==[100,101,102]
    np.testing.assert_array_equal(result["values"],d.frame.tables["displacements"].values[40:43])
    assert result["next_offset"] is None
    d.native_table_choice.setCurrentIndex(d.native_table_choice.findData("displacements"));d.tabs.setCurrentIndex(2)
    assert d.native_table_model.rowCount()==43
    d.native_table_view.selectRow(40);d._copy_native_rows()
    text=QApplication.clipboard().text();assert text.splitlines()[1].startswith("100\t2\t")
    job=invoke(a,p,"results.frame",{"index":10});assert wait_job(app,a,p,job)["state"]=="completed"
    assert d.native_table_choice.currentData()=="displacements" and d.native_table_model.rowCount()==43
    np.testing.assert_array_equal(invoke(a,p,"results.table_values",{"table":"displacements","offset":40,"limit":3})["values"],d.frame.tables["displacements"].values[40:43])


def test_real_frame_open_metadata_local_contour_and_full_visible_peak(context):
    app,host,policy,a=context
    listing=invoke(a,policy,"results.list",{"model":True})
    assert any(row["file"]=="columnA001" for row in listing["files"])
    job=invoke(a,policy,"results.open",{"files":["columnA001","columnA002"],"model":True,"units":{"mass":"kg","length":"mm","time":"ms"}})
    assert wait_job(app,a,policy,job)["state"]=="completed"
    d=host.reconstruction_results_dialog
    assert d.frame is not None and d._render_error is None
    policy.read_level="local"
    with pytest.raises(PrepError):invoke(a,policy,"results.fields",{})
    assert invoke(a,policy,"results.contour",{"field":"Von Mises"})=={"view_updated":True}
    with pytest.raises(PrepError):invoke(a,policy,"results.peak",{"field":"Von Mises"})
    policy.read_level="structure"
    fields=invoke(a,policy,"results.fields",{})
    assert all("values" not in row for row in fields["fields"])
    job=invoke(a,policy,"results.frame",{"index":1});assert wait_job(app,a,policy,job)["state"]=="completed"
    policy.read_level="full"
    peak=invoke(a,policy,"results.peak",{"field":"Von Mises","visible_only":True})
    expected=d.frame.fields["Von Mises"].scalar();index=int(np.argmax(expected))
    assert peak["value"]==float(expected[index]) and peak["entity_id"]==int(d.frame.element_ids[index]) and peak["unit"]=="GPa"
    actor=d.renderer.GetActors().GetItemAsObject(0);actor.SetVisibility(False)
    with pytest.raises(ResultError,match="COVERAGE"):invoke(a,policy,"results.peak",{"field":"Von Mises","visible_only":True})
    assert invoke(a,policy,"results.peak",{"field":"Von Mises"})["value"]==peak["value"]
    with pytest.raises(PrepError):invoke(a,policy,"results.open",{"files":["../outsideA001"]})


def test_full_history_values_curve_cap_readonly_plot_and_gated_exports(context,tmp_path):
    app,host,policy,a=context
    job=invoke(a,policy,"results.open",{"files":["columnT01"],"model":True,"units":{"mass":"kg","length":"mm","time":"ms"}})
    assert wait_job(app,a,policy,job)["state"]=="completed"
    policy.read_level="structure"
    listing=invoke(a,policy,"results.history_list",{})
    assert listing["total"]==49 and all("values" not in row for row in listing["curves"])
    ids=[row["curve_id"] for row in listing["curves"][:2]]
    with pytest.raises(PrepError):invoke(a,policy,"results.history_values",{"curve_ids":ids})
    policy.read_level="full";policy.write_mode="readonly"
    values=invoke(a,policy,"results.history_values",{"curve_ids":ids,"limit":3})
    assert len(values["curves"][0]["values"])==3 and values["curves"][0]["next_offset"]==3
    with pytest.raises(ResultError,match="PARAMS"):invoke(a,policy,"results.history_values",{"curve_ids":[row["curve_id"] for row in listing["curves"][:9]]})
    image=invoke(a,policy,"results.history_plot",{"curve_ids":ids})
    assert base64.b64decode(image["data"]).startswith(b"\x89PNG\r\n\x1a\n")
    assert image["capture_id"] in policy.artifacts
    with pytest.raises(ResultError,match="PARAMS"):invoke(a,policy,"results.history_plot",{"curve_ids":ids,"output":"bypass.png"})
    with pytest.raises(PrepError):invoke(a,policy,"results.history_export",{"curve_ids":ids,"output":"blocked.csv"})
    assert not (tmp_path/"blocked.csv").exists() and not (tmp_path/"bypass.png").exists()
    policy.write_mode="free"
    result=invoke(a,policy,"results.history_export",{"curve_ids":ids,"output":"history.csv"})
    assert result["bytes"]>0
    csv=np.loadtxt(tmp_path/"history.csv",delimiter=",",skiprows=1)
    np.testing.assert_equal(csv[:3,1],values["curves"][0]["values"])
    curve=host.reconstruction_results_dialog.curves[0]
    host.reconstruction_results_dialog.curves.pop(0)
    with pytest.raises(ResultError,match="CURVE"):invoke(a,policy,"results.history_values",{"curve_ids":[ids[0]]})


def test_owned_cancel_waits_for_reader_completion_and_never_applies_result(context,monkeypatch):
    app,host,policy,a=context
    import caelab_prep.ui.reconstruction_results as ui
    original=ui.read_frame;entered=threading.Event();release=threading.Event()
    def blocked(*args,**kwargs):
        entered.set();release.wait(10);return original(*args,**kwargs)
    monkeypatch.setattr(ui,"read_frame",blocked)
    job=invoke(a,policy,"results.open",{"files":["columnA001"],"model":True})
    try:
        assert entered.wait(2)
        with pytest.raises(ResultError,match="CAPABILITY"):invoke(a,policy,"results.series",{"job_id":job["job_id"],"cancel":True,"cancel_token":"other-client"})
        result=invoke(a,policy,"results.series",{"job_id":job["job_id"],"cancel":True,"cancel_token":job["cancel_token"]})
        assert result["state"]=="cancelling" and host.reconstruction_results_dialog.frame is None
    finally:release.set()
    assert wait_job(app,a,policy,job)["state"]=="cancelled"
    assert host.reconstruction_results_dialog.frame is None


def test_changed_scope_cannot_reread_cached_sources_and_unspecified_units_reset(context,tmp_path):
    app,host,p,a=context
    job=invoke(a,p,"results.open",{"files":["columnA001"],"model":True,"units":{"mass":"kg","length":"mm","time":"ms"}})
    assert wait_job(app,a,p,job)["state"]=="completed"
    assert host.reconstruction_results_dialog.frame.length_unit=="mm"
    job=invoke(a,p,"results.open",{"files":["columnA001"],"model":True})
    assert wait_job(app,a,p,job)["state"]=="completed"
    assert host.reconstruction_results_dialog.frame.length_unit=="unknown"
    p.model=tmp_path
    for action,params in (("results.fields",{}),("results.frame",{"index":0}),("results.series",{})):
        with pytest.raises(ResultError,match="SCOPE"):invoke(a,p,action,params)


@pytest.mark.parametrize("suffix",["csv","png"])
def test_export_failure_preserves_existing_file_and_cleans_temporary(context,tmp_path,monkeypatch,suffix):
    app,host,p,a=context
    job=invoke(a,p,"results.open",{"files":["columnT01"],"model":True})
    assert wait_job(app,a,p,job)["state"]=="completed"
    ids=[invoke(a,p,"results.history_list",{})["curves"][0]["curve_id"]]
    target=tmp_path/f"existing.{suffix}";target.write_bytes(b"existing user output")
    import caelab_prep.reconstruction.results.automation as module
    def fail_replace(source,destination):
        assert Path(source).exists() and Path(source).stat().st_size>0
        assert Path(destination).read_bytes()==b"existing user output"
        raise OSError("injected publishing failure")
    monkeypatch.setattr(module.os,"replace",fail_replace)
    with pytest.raises(ResultError):invoke(a,p,"results.history_export",{"curve_ids":ids,"output":target.name})
    assert target.read_bytes()==b"existing user output"
    assert sorted(path.name for path in tmp_path.iterdir())==[target.name]


def test_invalid_contour_component_preserves_all_native_controls(context):
    app,host,p,a=context
    job=invoke(a,p,"results.open",{"files":["columnA002"],"model":True})
    assert wait_job(app,a,p,job)["state"]=="completed"
    d=host.reconstruction_results_dialog
    invoke(a,p,"results.contour",{"field":"Von Mises"})
    d.field_unit.setText("custom unit");before=(d.field.currentData(),d.component.currentData(),d.warp.value(),d.field_unit.text(),d.tabs.currentIndex())
    other=next(name for name,field in d.frame.fields.items() if field.values.shape[1]>1)
    with pytest.raises(ResultError,match="COMPONENTS"):invoke(a,p,"results.contour",{"field":other,"component":"absent_component","deformation_scale":2})
    assert (d.field.currentData(),d.component.currentData(),d.warp.value(),d.field_unit.text(),d.tabs.currentIndex())==before


def test_actual_native_part_masks_hidden_and_ghost_erosion_match_visible_peak(context):
    from dataclasses import replace
    from caelab_prep.reconstruction.results import ResultField
    app,host,p,a=context
    job=invoke(a,p,"results.open",{"files":["columnA002"],"model":True})
    assert wait_job(app,a,p,job)["state"]=="completed"
    d=host.reconstruction_results_dialog
    assert invoke(a,p,"results.parts",{})["parts"]==[{"part_id":1,"name":"column","element_count":2,"visible":True}]
    invoke(a,p,"results.visibility",{"hidden_parts":[1]})
    assert not d.visible_element_mask.any() and d._render_error is None
    with pytest.raises(ResultError,match="COVERAGE"):invoke(a,p,"results.peak",{"field":"Von Mises","visible_only":True})
    invoke(a,p,"results.visibility",{"hidden_parts":[]})
    assert d.visible_element_mask.all()
    # Independent eroded-flag variant of the public frame; this is not a solver erosion oracle.
    fields=dict(d.frame.fields);fields["radioss:alive"]=ResultField("radioss:alive","element",[1,0]);d.set_frame(replace(d.frame,fields=fields))
    peak=invoke(a,p,"results.peak",{"field":"Von Mises","visible_only":True})
    assert peak["entity_id"]==int(d.frame.element_ids[0]) and d._render_error is None
    invoke(a,p,"results.visibility",{"erosion":"ghost"})
    assert d.renderer.GetActors().GetNumberOfItems()==2 and d.visible_element_mask.all()
    invoke(a,p,"results.visibility",{"erosion":"show"})
    assert invoke(a,p,"results.peak",{"field":"Von Mises","visible_only":True})["entity_id"]==int(d.frame.element_ids[1])
    with pytest.raises(ResultError,match="PARTS"):invoke(a,p,"results.visibility",{"hidden_parts":[999]})
    assert d.visible_element_mask.all()


def test_real_op2_with_paired_geometry_async_job_and_native_contour(context):
    app,host,p,a=context
    job=invoke(a,p,"results.open",{"files":["solid_bending.op2"],"geometry_file":"solid_bending.bdf","model":True})
    assert wait_job(app,a,p,job)["state"]=="completed"
    d=host.reconstruction_results_dialog;assert len(d.frame.points)==72 and len(d.frame.cells)==186 and d._render_error is None
    result=invoke(a,p,"results.contour",{"field":"stress.ctetra_stress · centroid tensor","component":"von_mises"})
    assert result["view_updated"] and d._render_error is None
    assert invoke(a,p,"results.peak",{"field":"Displacement","component":"magnitude","visible_only":True})["entity_id"] in d.frame.node_ids
