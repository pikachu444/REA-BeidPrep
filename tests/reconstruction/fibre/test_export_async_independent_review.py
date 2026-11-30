"""Independent fibre export cancellation, ownership and publication checks."""
import threading
import time

import pytest

from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.fibre.export import export_fibre_model
from test_storage_export import make_session, mapping_for


@pytest.mark.parametrize('action', ['cancel', 'stale'])
def test_material_calculation_releases_session_lock_and_refuses_cancelled_or_stale_publish(tmp_path, fibre_material, action):
    session, part = make_session()
    mapping = mapping_for(session, part)
    target = tmp_path / 'existing_0000.rad'
    target.write_bytes(b'Previous output must survive.\r\n')
    entered, release, cancelled = (threading.Event() for _ in range(3))
    errors = []
    reports = []
    def progress(value):
        if value['phase'] == 'materials' and value['completed'] == 0:
            entered.set()
            assert release.wait(5), 'Test did not release material calculation'
    def export():
        try:
            reports.append(export_fibre_model(session, target, {part: (fibre_material, mapping)},
                progress=progress, cancelled=cancelled.is_set))
        except Exception as error:
            errors.append(error)
    worker = threading.Thread(target=export)
    worker.start()
    try:
        assert entered.wait(5), errors
        acquired = session._lock.acquire(timeout=.2)
        assert acquired, 'Material calculation is holding the GUI model lock'
        if acquired:
            session._lock.release()
        if action == 'stale':
            session.create_material('Concurrent edit', 1e-9, 500, .2)
        else:
            cancelled.set()
        expected = session.document.tokens()
    finally:
        release.set()
        worker.join(5)
    assert not worker.is_alive() and not reports
    assert len(errors) == 1
    assert isinstance(errors[0], InterruptedError if action == 'cancel' else ValueError)
    assert target.read_bytes() == b'Previous output must survive.\r\n'
    assert session.document.tokens() == expected
    assert sorted(path.name for path in tmp_path.iterdir()) == ['existing_0000.rad']


def test_cancel_after_file_staging_preserves_existing_and_absent_outputs(tmp_path):
    root = tmp_path / 'root_0000.rad'
    include = tmp_path / 'part.inc'
    root.write_bytes(b'original root')
    checks = []
    def cancel_before_publication():
        checks.append(1)
        if len(checks) == 3:
            raise InterruptedError('cancel after both files were staged')
    with pytest.raises(InterruptedError):
        PrepSession._write_output_batch([(root, b'new root'), (include, b'new include')],
            check_cancelled=cancel_before_publication)
    assert root.read_bytes() == b'original root' and not include.exists()
    assert sorted(path.name for path in tmp_path.iterdir()) == ['root_0000.rad']


def test_second_native_file_failure_rolls_back_first_replacement(tmp_path, monkeypatch):
    import caelab_prep.application.session as module
    root, include = tmp_path / 'root_0000.rad', tmp_path / 'part.inc'
    root.write_bytes(b'original root')
    include.write_bytes(b'original include')
    original = module.os.replace
    def fail_second(source, destination):
        if destination == include:
            raise OSError('independent simulated second-file replacement failure')
        return original(source, destination)
    monkeypatch.setattr(module.os, 'replace', fail_second)
    with pytest.raises(PrepError) as caught:
        PrepSession._write_output_batch([(root, b'new root'), (include, b'new include')])
    assert caught.value.code == 'export_write_error'
    assert root.read_bytes() == b'original root'
    assert include.read_bytes() == b'original include'
    assert sorted(path.name for path in tmp_path.iterdir()) == ['part.inc', 'root_0000.rad']


@pytest.mark.parametrize('action', ['cancel', 'close'])
def test_native_qt_keeps_export_worker_after_done_signal_and_reports_late_cancel_truthfully(tmp_path, fibre_material, qt_widgets, monkeypatch, action):
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui import reconstruction_fibre as ui
    from test_fibre_ui import files, prepare

    session, part = make_session()
    pat, xml = files(tmp_path, session)
    host = MainWindow(session, enable_viewport=False)
    dialog = ui.FibreDialog(host, enable_preview=False, library_directory=tmp_path / 'library')
    prepare(dialog, part, fibre_material, pat, xml)
    dialog.map_sync()
    before = session.document.tokens()
    emitted, release = threading.Event(), threading.Event()
    class TailWork(ui._Work):
        def run(self):
            try:
                result = self.function(self) if self.with_job else self.function()
                self.signals.done.emit(self.tag, self.kind, result)
                emitted.set()
                assert release.wait(5), 'Test did not release export worker tail'
            except Exception as error:
                self.signals.failed.emit(self.tag, str(error))
            finally:
                self.completed.set()
    monkeypatch.setattr(ui, '_Work', TailWork)
    target = tmp_path / 'result' / 'fibre_0000.rad'
    finished = []
    dialog.finished.connect(finished.append)
    job = dialog.export_async(target)
    try:
        deadline = time.monotonic() + 5
        while not emitted.is_set() and time.monotonic() < deadline:
            qt_widgets.processEvents()
            time.sleep(.001)
        assert emitted.is_set(), dialog.status.text()
        qt_widgets.processEvents()
        assert target.exists() and dialog.export_report is None
        assert job in dialog._jobs and not job.completed.is_set()
        assert not dialog.export_button.isEnabled()
        if action == 'cancel':
            dialog.cancel_button.click()
        else:
            dialog.close()
        qt_widgets.processEvents()
        assert job in dialog._jobs and not finished
    finally:
        release.set()
    deadline = time.monotonic() + 5
    while (dialog._jobs or (action == 'close' and not finished)) and time.monotonic() < deadline:
        qt_widgets.processEvents()
        time.sleep(.001)
    assert job.completed.is_set() and not dialog._jobs
    assert session.document.tokens() == before
    opened = PrepSession()
    opened.open_rad(target)
    assert len(opened.mesh_view()['cells']) == 2
    if action == 'cancel':
        assert dialog.export_report['elements'] == 2
        assert dialog.status.text().startswith('Exported 2 fibre elements.')
    else:
        assert len(finished) == 1
