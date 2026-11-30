"""Real small CAD jobs release terminal payloads while approvals keep leases."""
import gc
import weakref
import time
import pytest
from PySide6.QtCore import QCoreApplication,QEvent
from PySide6.QtWidgets import QApplication
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.cad.archive import load_document,materialize
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_cad_document import CadDocumentDialog
from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
from test_tooling import cad_runtime,plate,call,wait,ready,refuses


def flush(app):
    app.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    app.processEvents();gc.collect()


@pytest.fixture
def live(tmp_path,qt_widgets):
    app=QApplication.instance();session=PrepSession();session.new_document('Candidate leases',{'mass':'kg','length':'mm','time':'ms'})
    host=MainWindow(session,enable_viewport=False);host._allow_close=True;host.start_live_ipc(tmp_path/'connection.json')
    owner=host._live_control;owner.policy.configure(read_level='full',write_mode='free',working=tmp_path)
    yield app,host,owner
    host.stop_live_ipc();host.close();flush(app)


def open_cad(host,runtime):
    dialog=CadDocumentDialog(host,enable_preview=False,worker=str(runtime));host.reconstruction_cad_document_dialog=dialog
    dialog.finished.connect(lambda:setattr(host,'reconstruction_cad_document_dialog',None));dialog.finished.connect(dialog.deleteLater)
    return dialog


def import_body(app,owner,dialog,source):
    job=call(owner,'cad.import',{'files':[source.name],'brep_unit':'mm'});wait(app,dialog)
    status=call(owner,'cad.status',{'job_id':job['job_id']});assert status['state']=='adopted'
    return load_document(owner.session)['data']['bodies'][-1],job,status


def test_pending_approval_survives_closed_dialog_then_releases_workspace(live,cad_runtime,tmp_path):
    app,host,owner=live;dialog=open_cad(host,cad_runtime);root=dialog.root;reference=weakref.ref(dialog)
    body,import_job,import_status=import_body(app,owner,dialog,plate(cad_runtime,tmp_path/'annulus.brep'))
    _,status=ready(app,owner,dialog,'tooling.prepare_washers',{'body':body['uid']})
    adapter=owner.automation.adapters['cad.make_washers'];plan=adapter.plans[status['plan_id']];folder=plan['folder']
    assert folder.exists() and not tuple(root.glob('tooling-input-*'))
    owner.policy.configure(write_mode='ask')
    with refuses('approval_required'):call(owner,'cad.make_washers',status['apply_arguments'])
    pending=next(iter(owner.policy.pending.values()))
    dialog.close();del dialog;flush(app)
    assert reference() is None and root.exists() and folder.exists()
    assert call(owner,'tooling.status',{'plan_id':status['plan_id']})['state']=='candidate'
    owner.policy.decide(pending.id,True);result=owner._request(pending.action,pending.params)['result'];flush(app)
    assert result['state']=='applied' and result['created']==status['counts'] and not root.exists()
    assert not {'workspace','report','native_plan','assets','folder','job'} & plan.keys()
    historical=call(owner,'cad.status',{'job_id':import_job['job_id']})
    assert historical['state']==import_status['state'] and historical['body_count']==1
    owner.policy.configure(write_mode='free')
    assert not call(owner,'cad.cancel',{'job_id':import_job['job_id'],'cancel_token':import_job['cancel_token']})['cancellation_requested']


def test_repeated_applied_candidates_keep_receipts_without_payload_growth(live,cad_runtime,tmp_path):
    app,host,owner=live;source=plate(cad_runtime,tmp_path/'annulus.brep');receipts=[]
    for _ in range(3):
        dialog=open_cad(host,cad_runtime);root=dialog.root;reference=weakref.ref(dialog)
        body,_,_=import_body(app,owner,dialog,source)
        _,status=ready(app,owner,dialog,'tooling.prepare_washers',{'body':body['uid']})
        call(owner,'cad.make_washers',status['apply_arguments']);receipts.append(status)
        assert not tuple(root.glob('tooling-input-*'))
        dialog.close();del dialog;flush(app)
        assert reference() is None and not root.exists()
    for receipt in receipts:
        status=call(owner,'tooling.status',{'plan_id':receipt['plan_id']})
        assert status['state']=='applied' and status['counts']==receipt['counts']


def test_failed_cancelled_and_stale_jobs_release_files_but_preserve_status(live,cad_runtime,tmp_path):
    app,host,owner=live;dialog=open_cad(host,cad_runtime);root=dialog.root
    body,_,_=import_body(app,owner,dialog,plate(cad_runtime,tmp_path/'annulus.brep'))
    adapter=owner.automation.adapters['cad.make_washers'];statuses=[]
    failed=call(owner,'tooling.prepare_washers',{'body':body['uid'],'pad':9});wait(app,dialog)
    statuses.append((failed['plan_id'],'failed'))
    cancelled=call(owner,'tooling.prepare_washers',{'body':body['uid']})
    active=adapter.plans[cancelled['plan_id']];assert active['workspace'] and active['input_folder'].exists()
    call(owner,'cad.cancel',{'job_id':cancelled['job_id'],'cancel_token':cancelled['cancel_token']});wait(app,dialog)
    statuses.append((cancelled['plan_id'],'cancelled'))
    _,candidate=ready(app,owner,dialog,'tooling.prepare_washers',{'body':body['uid']})
    owner.session.create_material('Revision change',1e-6,1000,.3);statuses.append((candidate['plan_id'],'stale'))
    for identity,state in statuses:
        status=call(owner,'tooling.status',{'plan_id':identity})
        assert status['state']==state and 'apply_arguments' not in status
        assert not {'workspace','report','native_plan','assets','folder','job'} & adapter.plans[identity].keys()
    assert not tuple(root.glob('tooling-input-*'))
    assert not any(path.is_file() for path in root.rglob('*'))
    assert all('dialog' not in job for job in adapter.cad.jobs.values())
    dialog.close();del dialog;flush(app)
    # The existing QProcess cancellation watchdog owns its closure until its
    # queued callback runs; the adapters must not extend that lifetime.
    deadline=time.monotonic()+3
    while root.exists() and time.monotonic()<deadline:app.processEvents();time.sleep(.02);gc.collect()
    assert not root.exists()


def test_shared_mesh_workspace_outlives_source_dialog_and_applied_plan(live,cad_runtime,tmp_path):
    app,host,owner=live;dialog=open_cad(host,cad_runtime);root=dialog.root
    body,_,_=import_body(app,owner,dialog,plate(cad_runtime,tmp_path/'annulus.brep'))
    _,source=materialize(owner.session,root/'mesh-inputs',body['uid'])[0]
    mesh=CadMeshingDialog(host,source=source,enable_preview=False);mesh._cad_source_workspace=dialog.workspace
    host.reconstruction_cad_mesh_dialog=mesh
    mesh.finished.connect(lambda:setattr(host,'reconstruction_cad_mesh_dialog',None));mesh.finished.connect(mesh.deleteLater)
    _,status=ready(app,owner,dialog,'tooling.prepare_washers',{'body':body['uid']})
    dialog.close();del dialog;flush(app)
    call(owner,'cad.make_washers',status['apply_arguments']);flush(app)
    assert root.exists() and source.exists() and mesh._cad_source_workspace.name==str(root)
    mesh.close();del mesh;flush(app);assert not root.exists()


def test_cleanup_failure_does_not_misreport_successful_native_commit(live,cad_runtime,tmp_path,monkeypatch):
    app,host,owner=live;dialog=open_cad(host,cad_runtime)
    body,_,_=import_body(app,owner,dialog,plate(cad_runtime,tmp_path/'annulus.brep'))
    _,status=ready(app,owner,dialog,'tooling.prepare_washers',{'body':body['uid']})
    adapter=owner.automation.adapters['cad.make_washers'];plan=adapter.plans[status['plan_id']];folder=plan['folder']
    import caelab_prep.reconstruction.cad.automation as module
    original=module.shutil.rmtree
    def deny(path,*args,**kwargs):
        if path==folder:raise PermissionError('Own cleanup failure fixture')
        return original(path,*args,**kwargs)
    with monkeypatch.context() as scope:
        scope.setattr(module.shutil,'rmtree',deny)
        applied=call(owner,'cad.make_washers',status['apply_arguments'])
        assert applied['state']=='applied' and load_document(owner.session)['data']['bodies'][0]['topology']['face_count']==2
        assert 'native_plan' not in plan and 'report' not in plan
        assert call(owner,'tooling.status',{'plan_id':status['plan_id']})['cleanup_error']
    assert call(owner,'tooling.status',{'plan_id':status['plan_id']})['state']=='applied'
    assert 'cleanup_error' not in plan and 'workspace' not in plan and not folder.exists()
    dialog.close();del dialog;flush(app)


def test_rejected_preparation_releases_inputs_before_a_worker_exists(live,cad_runtime,tmp_path,monkeypatch):
    app,host,owner=live;dialog=open_cad(host,cad_runtime)
    body,_,_=import_body(app,owner,dialog,plate(cad_runtime,tmp_path/'annulus.brep'))
    before=owner.session.document.tokens()
    with refuses('tooling_failed'):call(owner,'tooling.prepare_rivets',{'discovery':'mesh'})
    assert not tuple(dialog.root.glob('tooling-input-*')) and dialog.process is None
    import caelab_prep.reconstruction.automation.tooling as module
    original=module.materialize
    def fail_after_materialize(*args,**kwargs):
        original(*args,**kwargs)
        raise ValueError('Own preparation failure after writing candidate inputs')
    with monkeypatch.context() as scope:
        scope.setattr(module,'materialize',fail_after_materialize)
        with refuses('tooling_failed'):call(owner,'tooling.prepare_washers',{'body':body['uid']})
    assert not tuple(dialog.root.glob('tooling-input-*')) and dialog.process is None
    assert owner.session.document.tokens()==before
    dialog.close();del dialog;flush(app)
