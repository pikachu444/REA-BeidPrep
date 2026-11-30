"""CAD automation follows native replacement review without adopting geometry."""
from copy import deepcopy
from functools import partial
from pathlib import Path
import threading
import time

import pytest

from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.automation.policy import AutomationPolicy
from caelab_prep.reconstruction.cad.automation import CADAutomation
from caelab_prep.reconstruction.results.contracts import ResultError
from test_cad_meshing import cad_sources, opened_grid
from test_cad_replacement_review_ui import wait_mesh, cleanup
from test_surface_independent_review import dialog_fixture, wait_for_mesh


def controlled(tmp_path, qt_widgets, monkeypatch):
    from caelab_prep.ui import reconstruction_cad_mesh as ui
    session, digest, result, dialog, calls = dialog_fixture(tmp_path, qt_widgets, monkeypatch, subset=False)
    monkeypatch.setattr(ui, 'CadMeshingDialog', lambda *a, **kw:dialog)
    source = Path(dialog.source.text())
    adapter = CADAutomation(dialog.host, AutomationPolicy(working=source.parent))
    params = {'file':source.name, 'size':1.}
    return session, digest, result, dialog, calls, adapter, params


def test_operator_confirm_finishes_same_job_and_receipt_survives_later_actions(tmp_path, qt_widgets, monkeypatch):
    session, digest, result, dialog, calls, adapter, params = controlled(tmp_path, qt_widgets, monkeypatch)
    before = session.document.tokens(); job = adapter.dispatch('cad.mesh', params)
    assert job['state']=='awaiting_review' and job['operator_review_required']
    assert job['review']['source_sha256']==digest
    assert job['review']['parts']==[{'part_id':result['parts'][0]['part_id'],'face_ids':[0,1]}]
    generation = dialog.generation_id
    assert not calls and session.document.tokens()==before
    assert adapter.release_outputs(job['job_id']) is False
    dialog.replace_confirm.click(); wait_for_mesh(dialog, qt_widgets)
    assert dialog.generation_id==generation
    assert 'receipt' in adapter.jobs[job['job_id']] and 'dialog' not in adapter.jobs[job['job_id']]
    receipt = adapter.dispatch('cad.status', {'job_id':job['job_id']})
    assert receipt['state']=='candidate' and receipt['generation_receipt'] and not receipt['adopted']
    assert session.document.tokens()==before
    adopted = dialog.adopt(); assert adopted, dialog.status.text()
    assert adopted['parts'][0]['part_id']==result['parts'][0]['part_id']
    assert adapter.dispatch('cad.status', {'job_id':job['job_id']})==receipt
    session.undo(); assert session.document.tokens()==before
    dialog.start(); dialog.replace_cancel.click()
    assert adapter.dispatch('cad.status', {'job_id':job['job_id']})==receipt
    dialog.close(); dialog.host.close()


@pytest.mark.parametrize('action', ['button','api','close'])
def test_waiting_review_cancel_never_starts_worker_or_changes_model(tmp_path, qt_widgets, monkeypatch, action):
    session, _, _, dialog, calls, adapter, params = controlled(tmp_path, qt_widgets, monkeypatch)
    host=dialog.host
    before=session.document.tokens();job=adapter.dispatch('cad.mesh',params)
    with pytest.raises(ResultError):adapter.dispatch('cad.cancel',{'job_id':job['job_id'],'cancel_token':'wrong'})
    if action=='button':dialog.replace_cancel.click()
    elif action=='close':dialog.close()
    else:assert adapter.dispatch('cad.cancel',{'job_id':job['job_id'],'cancel_token':job['cancel_token']})['cancellation_requested']
    qt_widgets.processEvents()
    status=adapter.dispatch('cad.status',{'job_id':job['job_id']})
    assert status['state']=='cancelled' and not status['adopted']
    assert 'dialog' not in adapter.jobs[job['job_id']] and not calls
    assert session.document.tokens()==before
    assert not adapter.dispatch('cad.cancel',{'job_id':job['job_id'],'cancel_token':job['cancel_token']})['cancellation_requested']
    if action!='close':dialog.close()
    host.close()


def test_closed_review_releases_current_view_and_allows_a_new_job(tmp_path, qt_widgets, monkeypatch):
    from caelab_prep.ui import reconstruction_cad_mesh as ui
    original=ui.CadMeshingDialog
    session, _, _, unused, calls, adapter, params = controlled(tmp_path,qt_widgets,monkeypatch)
    host=unused.host
    monkeypatch.setattr(ui,'CadMeshingDialog',lambda owner,**kw:original(owner,enable_preview=False,**kw))
    first_job=adapter.dispatch('cad.mesh',params);first=host.reconstruction_cad_mesh_dialog
    first.close();qt_widgets.processEvents()
    assert host.reconstruction_cad_mesh_dialog is None
    assert adapter.dispatch('cad.status',{'job_id':first_job['job_id']})['state']=='cancelled'
    second_job=adapter.dispatch('cad.mesh',params);second=host.reconstruction_cad_mesh_dialog
    assert second is not first and second_job['state']=='awaiting_review' and not calls
    second.close();unused.close();host.close()


def test_changed_controls_stale_old_job_and_reject_parallel_review(tmp_path, qt_widgets, monkeypatch):
    session, _, _, dialog, calls, adapter, params = controlled(tmp_path, qt_widgets, monkeypatch)
    job=adapter.dispatch('cad.mesh',params)
    with pytest.raises(ResultError) as caught:adapter.dispatch('cad.mesh',params)
    assert caught.value.code=='BUSY' and not calls
    dialog.size.setValue(2.)
    stale=adapter.dispatch('cad.status',{'job_id':job['job_id']})
    assert stale['state']=='stale' and 'controls changed' in stale['message']
    dialog.start();dialog.replace_confirm.click();wait_for_mesh(dialog,qt_widgets)
    assert adapter.dispatch('cad.status',{'job_id':job['job_id']})==stale
    dialog.close();dialog.host.close()


def test_changed_model_requires_fresh_native_review_under_same_job(tmp_path, qt_widgets, monkeypatch):
    session, _, _, dialog, calls, adapter, params = controlled(tmp_path, qt_widgets, monkeypatch)
    job=adapter.dispatch('cad.mesh',params);generation=dialog.generation_id
    signature=dialog._pending_replacement['signature']
    session.create_material('Independent model change',1e-6,1000,.3)
    before=session.document.tokens();dialog.replace_confirm.click()
    assert dialog._pending_replacement['signature']!=signature and not calls
    assert adapter.dispatch('cad.status',{'job_id':job['job_id']})['state']=='awaiting_review'
    assert dialog.generation_id==generation
    dialog.replace_confirm.click();wait_for_mesh(dialog,qt_widgets)
    assert adapter.dispatch('cad.status',{'job_id':job['job_id']})['state']=='candidate'
    assert session.document.tokens()==before
    dialog.close();dialog.host.close()


def test_completed_receipt_waits_for_worker_tail_and_cancellation(tmp_path, qt_widgets, monkeypatch):
    from caelab_prep.ui import reconstruction_cad_mesh as ui
    session, _, _, dialog, calls, adapter, params = controlled(tmp_path, qt_widgets, monkeypatch)
    tail=threading.Event();release=threading.Event()
    class TailTask(ui._MeshTask):
        def run(self):
            try:
                self.signals.finished.emit(ui.mesh_cad(self.source,**self.options),None)
                tail.set();assert release.wait(5)
            finally:self.completed.set()
    monkeypatch.setattr(ui,'_MeshTask',TailTask)
    before=session.document.tokens();job=adapter.dispatch('cad.mesh',params);dialog.replace_confirm.click()
    try:
        deadline=time.monotonic()+5
        while not tail.is_set() and time.monotonic()<deadline:qt_widgets.processEvents();time.sleep(.001)
        assert tail.is_set();qt_widgets.processEvents()
        assert adapter.dispatch('cad.status',{'job_id':job['job_id']})['state']=='running'
        assert 'dialog' in adapter.jobs[job['job_id']] and 'receipt' not in adapter.jobs[job['job_id']]
        assert adapter.dispatch('cad.cancel',{'job_id':job['job_id'],'cancel_token':job['cancel_token']})['cancellation_requested']
    finally:release.set()
    deadline=time.monotonic()+5
    while 'receipt' not in adapter.jobs[job['job_id']] and time.monotonic()<deadline:qt_widgets.processEvents();time.sleep(.001)
    assert adapter.jobs[job['job_id']]['receipt']['state']=='cancelled'
    assert dialog.task is None and dialog.mesh is None and session.document.tokens()==before
    dialog.close();dialog.host.close()


def test_real_automation_review_respects_policy_and_restores_same_part(cad_sources, qt_widgets, monkeypatch):
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui import reconstruction_cad_mesh as ui
    host=MainWindow(enable_viewport=False);opened_grid(cad_sources/'model')
    host.session.open_rad(cad_sources/'model/model/morph_0000.rad')
    dialog=ui.CadMeshingDialog(host,source=cad_sources/'rectangle.step',enable_preview=False)
    dialog.size.setValue(2);dialog.start();wait_mesh(dialog)
    added=dialog.adopt();assert added,dialog.status.text();pid=added['parts'][0]['part_id'];dialog.close()
    monkeypatch.setattr(ui,'CadMeshingDialog',partial(ui.CadMeshingDialog,enable_preview=False))
    host.start_live_ipc(cad_sources/'connection.json');owner=host._live_control
    owner.policy.configure(read_level='structure',write_mode='readonly',working=cad_sources)
    request={'action':'cad.mesh','arguments':{'file':'rectangle.step','size':1.},'handle':owner._handle()}
    before=host.session.document.tokens()
    with pytest.raises(PrepError) as caught:owner._request('automation.call',deepcopy(request))
    assert caught.value.code=='read_only'
    owner.policy.configure(write_mode='ask')
    with pytest.raises(PrepError) as caught:owner._request('automation.call',deepcopy(request))
    assert caught.value.code=='approval_required' and host.session.document.tokens()==before
    pending=next(iter(owner.policy.pending.values()));owner.policy.decide(pending.id,True)
    job=owner._request(pending.action,pending.params)['result']
    assert job['state']=='awaiting_review' and job['review']['parts']==[{'part_id':pid,'face_ids':[0]}]
    dialog=host.reconstruction_cad_mesh_dialog
    assert dialog.task is None and host.session.document.tokens()==before
    dialog.replace_confirm.click();wait_mesh(dialog)
    status=owner._request('automation.call',{'action':'cad.status','arguments':{'job_id':job['job_id']}})['result']
    assert status['state']=='candidate' and not status['adopted'] and status['triangle_count']>0
    assert host.session.document.tokens()==before
    replaced=dialog.adopt();assert replaced and replaced['parts'][0]['part_id']==pid,dialog.status.text()
    host.session.undo();assert host.session.document.tokens()==before
    host.stop_live_ipc();cleanup(host,dialog)
