"""Native CAD automation cancellation must belong to its original generation."""
from pathlib import Path
import threading
import time

from caelab_prep.reconstruction.automation.policy import AutomationPolicy
from caelab_prep.reconstruction.cad.automation import CADAutomation
from test_surface_independent_review import dialog_fixture


def test_old_review_job_cannot_cancel_a_new_model_mesh_generation(tmp_path, qt_widgets, monkeypatch):
    from caelab_prep.ui import reconstruction_cad_mesh as ui

    session, _, _, dialog, calls = dialog_fixture(tmp_path, qt_widgets, monkeypatch, subset=False)
    policy = AutomationPolicy(working=tmp_path)
    policy.configure(read_level='full', write_mode='free')
    adapter = CADAutomation(dialog.host, policy)
    # Exercise the public CAD automation action with the real native dialog;
    # only the tiny numerical mesh producer is controlled by the fixture.
    monkeypatch.setattr(ui, 'CadMeshingDialog', lambda *args, **kwargs: dialog)
    source = str(Path(dialog.source.text()).relative_to(tmp_path))
    job = adapter.dispatch('cad.mesh', {'file': source, 'size': .5})
    assert job['state'] == 'awaiting_review' and not calls
    old_generation = dialog.generation_id

    # Replacing the model removes the old CAD PART. The next native Generate
    # therefore starts immediately, without another replacement prompt.
    session.new_document('New model', {'mass': 'kg', 'length': 'mm', 'time': 's'})
    before = session.document.tokens()
    original = ui.mesh_cad
    entered, release = threading.Event(), threading.Event()

    def held_worker(*args, **kwargs):
        entered.set()
        assert release.wait(5), 'Independent review did not release the worker'
        return original(*args, **kwargs)

    monkeypatch.setattr(ui, 'mesh_cad', held_worker)
    dialog.start()
    try:
        assert entered.wait(2)
        assert dialog.task is not None and dialog.generation_id != old_generation
        cancel = adapter.dispatch('cad.cancel', {'job_id': job['job_id'], 'cancel_token': job['cancel_token']})
        status = adapter.dispatch('cad.status', {'job_id': job['job_id']})
        assert status['state'] == 'stale'
        assert not cancel['cancellation_requested']
        assert not dialog.cancel_event.is_set(), 'Old capability cancelled the newer native generation'
        assert adapter.jobs[job['job_id']]['receipt']['state'] == 'stale'
        assert session.document.tokens() == before
    finally:
        release.set()
        until = time.monotonic() + 5
        while dialog.task is not None and time.monotonic() < until:
            qt_widgets.processEvents(); time.sleep(.001)
        dialog.close(); qt_widgets.processEvents()
    assert adapter.dispatch('cad.status', {'job_id': job['job_id']})['state'] == 'stale'
