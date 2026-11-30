import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
from types import SimpleNamespace
import subprocess,time
import pytest
from PySide6.QtWidgets import QApplication,QMainWindow
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.cad.archive import load_document
from caelab_prep.ui.reconstruction_cad_document import CadDocumentDialog


@pytest.fixture
def cad_runtime():
    candidate=Path(__file__).resolve().parents[4]/'beidprep-reconstruction/cad-oracle-runtime/env/bin/python'
    value=Path(os.environ.get('CAELAB_CAD_PYTHON',candidate))
    if not value.is_file():pytest.skip('separate OCCT runtime is required for integration tests')
    return value


def host():
    app=QApplication.instance() or QApplication([])
    session=PrepSession();session.new_document('CAD GUI',{'mass':'kg','length':'mm','time':'s'});window=QMainWindow();window.session=session
    window.file_edits=SimpleNamespace(has_draft=lambda:False);window.modeling=SimpleNamespace(active=False);window._busy=False;window.refresh_document=lambda **kwargs:None
    return app,window


def fixture_file(runtime,tmp_path):
    target=tmp_path/'plate.brep';source=Path(__file__).resolve().parents[3]/'src'
    subprocess.run([str(runtime),'-c','from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox;from caelab_prep.reconstruction.cad.io import write_brep;import sys;write_brep(BRepPrimAPI_MakeBox(20,10,2).Shape(),sys.argv[1])',str(target)],env={**os.environ,'PYTHONPATH':str(source)},check=True,capture_output=True,timeout=15)
    return target


def wait(app,dialog,timeout=20):
    end=time.monotonic()+timeout
    while dialog.process is not None and time.monotonic()<end:app.processEvents();time.sleep(.01)
    assert dialog.process is None,dialog.status.text()


def test_actual_gui_worker_import_edit_reopen_undo(cad_runtime,tmp_path):
    source=fixture_file(cad_runtime,tmp_path);app,owner=host();dialog=CadDocumentDialog(owner,worker=str(cad_runtime),enable_preview=False)
    try:
        job=dialog.import_files([source],brep_unit='mm');wait(app,dialog)
        assert dialog.job_status(job)['state']=='adopted',dialog.status.text()
        snapshot=load_document(owner.session);assert len(snapshot['data']['bodies'])==1 and snapshot['files']
        dialog.table.selectRow(0);dialog.operation.setCurrentIndex(dialog.operation.findData('midsurface'));dialog.run_selected();wait(app,dialog)
        assert dialog.job_status()['state']=='adopted',dialog.status.text()
        state=load_document(owner.session);assert len(state['data']['bodies'])==2 and len(state['data']['properties'])==1
        owner.session.undo();dialog.refresh();assert len(load_document(owner.session)['data']['bodies'])==1
        project=tmp_path/'portable.caeprep';owner.session.save_project(project);source.unlink();owner.session.open_project(project);dialog.refresh()
        assert dialog.table.rowCount()==1
    finally:dialog.reject();owner.close();app.processEvents()


def test_actual_gui_cancel_and_document_change_do_not_adopt(cad_runtime,tmp_path):
    source=fixture_file(cad_runtime,tmp_path);app,owner=host();dialog=CadDocumentDialog(owner,worker=str(cad_runtime),enable_preview=False)
    try:
        job=dialog.import_files([source]);dialog.cancel();wait(app,dialog)
        assert dialog.job_status(job)['state']=='cancelled' and not load_document(owner.session)['data']['bodies']
        job=dialog.import_files([source]);owner.session.new_document('Different',{'mass':'kg','length':'mm','time':'s'});wait(app,dialog)
        assert dialog.job_status(job)['state']=='stale' and not load_document(owner.session)['data']['bodies']
    finally:dialog.reject();owner.close();app.processEvents()


def test_native_extraction_accepts_more_than_51_samples_and_passes_exact_value(cad_runtime,tmp_path):
    from caelab_prep.ui.reconstruction_cad import CadDialog
    source=fixture_file(cad_runtime,tmp_path);app,owner=host()
    dialog=CadDialog(owner,worker=str(cad_runtime),enable_preview=False)
    try:
        before=owner.session.document.tokens()
        dialog.source.setText(str(source));dialog.output.setText(str(tmp_path/'output'))
        dialog.samples.setValue(53)
        assert dialog.samples.value()==53
        dialog.run_button.click()
        assert dialog.process is not None,dialog.status.text()
        args=dialog.process.arguments();assert args[args.index('--samples')+1]=='53'
        wait(app,dialog,45)
        assert dialog.report['config']['samples_per_direction']==53
        assert dialog.report['solids'][0]['output_face_count']>0,dialog.report
        assert owner.session.document.tokens()==before  # Preview does not adopt.
    finally:dialog.reject();owner.close();app.processEvents()


def test_automation_uses_same_native_import_and_strict_schema(cad_runtime,tmp_path):
    from caelab_prep.reconstruction.cad.automation import CADAutomation
    from caelab_prep.reconstruction.results.contracts import ResultError
    source=fixture_file(cad_runtime,tmp_path);app,owner=host();dialog=CadDocumentDialog(owner,worker=str(cad_runtime),enable_preview=False);owner.reconstruction_cad_document_dialog=dialog
    policy=SimpleNamespace(resolve_file=lambda name:tmp_path/name,redact=lambda value:value);automation=CADAutomation(owner,policy)
    try:
        with pytest.raises(ResultError):automation.dispatch('cad.import',{'files':[source.name],'worker':'unapproved-executable'})
        with pytest.raises(ResultError):automation.dispatch('cad.mesh',{'size':True,'file':source.name})
        job=automation.dispatch('cad.import',{'files':[source.name],'brep_unit':'mm'});wait(app,dialog)
        status=automation.dispatch('cad.status',{'job_id':job['job_id']});assert status['state']=='adopted'
        description=automation.dispatch('cad.describe',{});assert description['body_count']==1
        assert 'bounds' not in str(description) and 'source_file' not in str(description)
        with pytest.raises(ResultError):automation.dispatch('cad.cancel',{'job_id':job['job_id'],'cancel_token':'wrong'})
    finally:dialog.reject();owner.close();app.processEvents()


def test_gui_exact_rim_selection_washer_and_single_undo(cad_runtime,tmp_path):
    from PySide6.QtCore import Qt
    import json
    source=tmp_path/'hole.brep';code='from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder;from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut;from OCC.Core.gp import gp_Ax2,gp_Pnt,gp_Dir;from caelab_prep.reconstruction.cad.io import write_brep;import sys;shape=BRepAlgoAPI_Cut(BRepPrimAPI_MakeBox(40,30,3).Shape(),BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(20,15,-1),gp_Dir(0,0,1)),2.5,5).Shape()).Shape();write_brep(shape,sys.argv[1])'
    subprocess.run([str(cad_runtime),'-c',code,str(source)],env={**os.environ,'PYTHONPATH':str(Path(__file__).resolve().parents[3]/'src')},check=True,capture_output=True,timeout=15)
    app,owner=host();dialog=CadDocumentDialog(owner,worker=str(cad_runtime),enable_preview=False)
    try:
        assert dialog.width()==dialog.size().width() and dialog.height()==dialog.size().height()
        assert not dialog.grab().isNull()
        dialog.washer_width.setValue(2.25)
        dialog.import_files([source]);wait(app,dialog);before=load_document(owner.session);dialog.scan_holes();wait(app,dialog)
        hole=dialog.scan['metadata']['holes'][0];assert dialog.select_edge(hole['edge_indices'][0])==hole['id']
        assert sum(dialog.holes.item(row,0).checkState()==Qt.CheckState.Checked for row in range(dialog.holes.rowCount()))==1
        dialog.edit_holes('washers');wait(app,dialog);after=load_document(owner.session)
        assert dialog.job_status()['state']=='adopted',dialog.status.text()
        request=json.loads((dialog.jobs[dialog.latest_job]['folder']/'request.json').read_text())
        assert request['parameters']['width']==2.25
        assert after['data']['bodies'][0]['topology']['face_count']==before['data']['bodies'][0]['topology']['face_count']+1
        owner.session.undo();assert load_document(owner.session)==before
    finally:dialog.reject();owner.close();app.processEvents()


from caelab_prep.ui.reference_profiles import PROFILES

@pytest.mark.parametrize('presentation',[None,*PROFILES])
def test_cad_action_is_installed_for_every_main_window_presentation(presentation):
    from caelab_prep.ui.main_window import MainWindow
    app=QApplication.instance() or QApplication([])
    window=MainWindow(enable_viewport=False,presentation=presentation)
    try:
        action=window.reconstruction_cad_document_action
        assert any(action in menu.actions() for menu in window.command_menus.values())
        assert window.reconstruction_cad_document_dialog is None
    finally:window.close();window.deleteLater();app.processEvents()


@pytest.mark.parametrize('controls',[
    {'face_ids':[0,0]}, {'face_ids':[]}, {'face_ids':[True]}, {'structured':1},
    {'edge_seeds':{'01':{'n_nodes':4}}}, {'edge_seeds':{'0':{'n_nodes':True}}},
    {'edge_seeds':{'0':{'n_nodes':4,'bias':0}}}, {'edge_seeds':{'0':{'n_nodes':4,'bias':True}}},
    {'edge_seeds':{'0':{'n_nodes':4,'extra':1}}}, {'edge_seeds':{'0':{'n_nodes':4,'bias':float('nan')}}},
    {'face_sizes':{'0':0}}, {'face_sizes':{'-1':1}}, {'dimension':3,'surface_mode':'quad-dom'},
])
def test_automation_rejects_invalid_surface_controls_before_start(controls):
    from caelab_prep.reconstruction.cad.automation import CADAutomation
    from caelab_prep.reconstruction.results.contracts import ResultError
    automation=CADAutomation(SimpleNamespace(),SimpleNamespace())
    with pytest.raises(ResultError) as caught:automation.dispatch('cad.mesh',{'file':'source.brep','size':1,**controls})
    assert caught.value.code=='PARAMS'


def test_automation_mesh_uses_real_face_selection_seeds_and_quad_worker(tmp_path,monkeypatch):
    if not os.environ.get('CAELAB_NETGEN_ROOT'):pytest.skip('public Netgen runtime required')
    from functools import partial
    from caelab_prep.reconstruction.netgen_fill import _runtime
    from caelab_prep.reconstruction.cad.automation import CADAutomation
    from caelab_prep.reconstruction.automation.policy import AutomationPolicy
    from caelab_prep.ui import reconstruction_cad_mesh as module
    python,env,_=_runtime();source=tmp_path/'rectangle.step'
    subprocess.run([python,'-c','from netgen.occ import WorkPlane;import sys;WorkPlane().Rectangle(20,10).Face().WriteStep(sys.argv[1])',str(source)],env=env,check=True,capture_output=True)
    app,owner=host();monkeypatch.setattr(module,'CadMeshingDialog',partial(module.CadMeshingDialog,enable_preview=False))
    automation=CADAutomation(owner,AutomationPolicy(working=tmp_path))
    try:
        job=automation.dispatch('cad.mesh',{'file':source.name,'size':2,'face_ids':[0],'surface_mode':'quad-dom','structured':True,
            'edge_seeds':{'0':{'n_nodes':11,'bias':1}},'face_sizes':{'0':2},'curvature_safety':2.5,'segments_per_edge':1.5})
        dialog=owner.reconstruction_cad_mesh_dialog;options=dialog._options()
        assert options['face_ids']==[0] and options['edge_seeds']=={0:{'n_nodes':11,'bias':1.}}
        assert options['face_sizes']=={0:2} and options['surface_mode']=='quad-dom' and options['structured'] is True
        end=time.monotonic()+45
        while dialog.task is not None and time.monotonic()<end:app.processEvents();time.sleep(.01)
        assert dialog.task is None,dialog.status.text()
        status=automation.dispatch('cad.status',{'job_id':job['job_id']})
        assert status['state']=='candidate',dialog.status.text()
        assert status['quad_count']>0 and status['selected_face_ids']==[0]
        assert status['adopted'] is False
        assert dialog.mesh.report['edge_seeds']['0']['n_nodes']==11
    finally:
        dialog=getattr(owner,'reconstruction_cad_mesh_dialog',None)
        if dialog is not None:dialog.reject()
        owner.close();app.processEvents()


def test_variable_thickness_worker_archive_view_and_geometry_invalidation(cad_runtime,tmp_path):
    from hashlib import sha256
    source=tmp_path/'variable.brep';root=Path(__file__).resolve().parents[3]
    subprocess.run([str(cad_runtime),'-c','from fixture_geometry import make_fixture;from caelab_prep.reconstruction.cad.io import write_brep;import sys;write_brep(make_fixture("variable_curved_plate"),sys.argv[1])',str(source)],
        env={**os.environ,'PYTHONPATH':str(root/'src')+os.pathsep+str(Path(__file__).parent)},check=True,capture_output=True)
    app,owner=host();dialog=CadDocumentDialog(owner,worker=str(cad_runtime),enable_preview=True)
    try:
        dialog.import_files([source]);wait(app,dialog)
        dialog.table.selectRow(0);dialog.operation.setCurrentIndex(dialog.operation.findData('midsurface'));dialog.run_selected();wait(app,dialog,40)
        assert dialog.job_status()['state']=='adopted',dialog.status.text()
        snapshot=load_document(owner.session);body=snapshot['data']['bodies'][-1];field=body['metadata']['thickness_field']
        assert field['state']=='current' and field['geometry_sha256']==sha256(snapshot['files'][body['brep']]).hexdigest()
        assert body['metadata']['analysis_requires_spatial_thickness_field']
        assert any(p.get('nominal_only') for p in snapshot['data']['properties'].values())
        dialog.table.clearSelection();dialog.table.selectRow(1);dialog.show_thickness.setChecked(True);app.processEvents()
        assert dialog._thickness_legend is not None
        assert dialog.viewport._grid.GetCellData().GetScalars().GetName()=='CAD thickness'
        low,high=dialog.viewport._grid.GetScalarRange();assert low<2 and high>5
        owner.session.undo();dialog.refresh();assert len(load_document(owner.session)['data']['bodies'])==1
        owner.session.redo();dialog.refresh();assert load_document(owner.session)['data']['bodies'][-1]['metadata']['thickness_field']==field
        project=tmp_path/'spatial.caeprep';owner.session.save_project(project);source.unlink();owner.session.open_project(project);dialog.refresh()
        assert load_document(owner.session)['data']['bodies'][-1]['metadata']['thickness_field']==field
        dialog.table.clearSelection();dialog.table.selectRow(1)
        dialog.operation.setCurrentIndex(dialog.operation.findData('trim'));dialog.mode.setCurrentIndex(dialog.mode.findData('replace'));dialog.origin.setText('30,0,0');dialog.normal.setText('1,0,0');dialog.face.setValue(-1);dialog.keep.setCurrentText('positive');dialog.run_selected();wait(app,dialog)
        assert dialog.job_status()['state']=='adopted',dialog.status.text()
        changed=load_document(owner.session)['data']['bodies'][-1]
        assert changed['metadata']['thickness_field']['state']=='stale_geometry'
        dialog.table.clearSelection();dialog.table.selectRow(1);app.processEvents()
        assert dialog._thickness_legend is None
    finally:dialog.reject();owner.close();app.processEvents()
