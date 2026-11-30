import threading
import time

import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtTest import QTest

from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_fibre import FibreDialog
from caelab_prep.ui.reconstruction_meshing import MeshingDialog, _GenerateTask
from caelab_prep.ui.reconstruction_results import ResultsDialog
from caelab_prep.ui.reconstruction_shells import ShellEditDialog
from caelab_prep.ui.reconstruction_sph import SPHDialog


def window(tmp_path, *, viewport=False):
    session = PrepSession()
    session.new_document("Native lifetime", {"mass": "Mg", "length": "mm", "time": "s"})
    session.save_project(tmp_path / "lifetime.caeprep")
    host = MainWindow(session, enable_viewport=viewport)
    host.show()
    return host


def until(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(5)
    assert predicate()


def blocking_failure(started, release):
    started.set()
    assert release.wait(4)
    raise RuntimeError("Synthetic worker completed without a model mutation")


def test_host_closes_idle_native_previews_before_main_viewport(tmp_path, qt_widgets):
    host = window(tmp_path, viewport=True)
    shell = ShellEditDialog(host)
    sph = SPHDialog(host)
    fibre = FibreDialog(host, library_directory=tmp_path / "library")
    for dialog in (shell, sph, fibre):
        dialog.show()
    qt_widgets.processEvents()
    assert host.viewport._initialized and shell.viewport._initialized
    assert host.close()
    assert (
        host._closed
        and not host.viewport._initialized
        and not shell.viewport._initialized
    )
    assert (
        sph.preview.widget._native_finalized and fibre.preview.widget._native_finalized
    )


@pytest.mark.parametrize("kind", ["fibre", "mesh"])
def test_host_close_waits_for_native_work_and_queued_delivery(
    tmp_path, qt_widgets, kind
):
    host = window(tmp_path, viewport=True)
    started, release = threading.Event(), threading.Event()
    if kind == "fibre":
        dialog = FibreDialog(
            host, enable_preview=False, library_directory=tmp_path / "library"
        )
        dialog._launch("mapping", lambda: blocking_failure(started, release))
        job = dialog._jobs[0]
    else:
        dialog = MeshingDialog(host, enable_preview=False)
        job = _GenerateTask(dialog._token, lambda: blocking_failure(started, release))
        dialog._task = job
        job.signals.done.connect(dialog._generated)
        QThreadPool.globalInstance().start(job)
    dialog.show()
    until(started.is_set)
    before = host.session.document.tokens()
    assert not host.close()
    assert (
        not host._closed and host.viewport._initialized and not job.completed.is_set()
    )
    release.set()
    until(lambda: host._closed)
    assert job.completed.is_set() and not host.viewport._initialized
    assert host.session.document.tokens() == before


def test_unsaved_close_cancel_does_not_cancel_native_worker(
    tmp_path, qt_widgets, monkeypatch
):
    host = window(tmp_path)
    dialog = FibreDialog(
        host, enable_preview=False, library_directory=tmp_path / "library"
    )
    started, release = threading.Event(), threading.Event()
    dialog._launch("mapping", lambda: blocking_failure(started, release))
    until(started.is_set)
    tag = dialog._tag
    monkeypatch.setattr(host.file_edits, "guard", lambda *_: False)
    assert not host.close()
    assert dialog._tag == tag and not getattr(dialog, "_native_close_requested", False)
    release.set()
    until(lambda: not dialog._jobs)
    host._allow_close = True
    assert host.close()


def test_escape_waits_for_actual_fibre_worker_completion(tmp_path, qt_widgets):
    from PySide6.QtCore import Qt

    host = window(tmp_path)
    dialog = FibreDialog(
        host, enable_preview=False, library_directory=tmp_path / "library"
    )
    started, release = threading.Event(), threading.Event()
    dialog._launch("mapping", lambda: blocking_failure(started, release))
    dialog.show()
    until(started.is_set)
    QTest.keyClick(dialog, Qt.Key_Escape)
    assert dialog.isVisible() and dialog._jobs
    release.set()
    until(lambda: not dialog.isVisible())
    assert not dialog._jobs
    assert host.close()


def test_results_reader_thread_finishes_before_receiver_close(tmp_path, qt_widgets):
    host = window(tmp_path)
    dialog = ResultsDialog(host)
    started, release = threading.Event(), threading.Event()
    generation = dialog._submit("history", lambda: blocking_failure(started, release))
    dialog.show()
    until(started.is_set)
    assert not host.close()
    assert dialog._load_jobs[generation]["cancel_requested"] and not host._closed
    release.set()
    until(lambda: host._closed)
    job = dialog._load_jobs[generation]
    assert job["settled"] and job["done"].is_set() and not job["thread"].is_alive()
    assert dialog.vtk_widget._native_finalized


def test_host_close_signals_sph_cooperative_cancellation(
    tmp_path, qt_widgets, monkeypatch
):
    from caelab_prep.ui import reconstruction_sph as sph

    host = window(tmp_path)
    dialog = SPHDialog(host, enable_preview=False)
    started = threading.Event()

    def generate(parameters):
        started.set()
        while True:
            parameters["check_cancelled"]()
            time.sleep(0.002)

    monkeypatch.setattr(sph, "generate_parameters", generate)
    job = sph._Generate(dialog._tag, {})
    dialog._jobs.append(job)
    job.signals.done.connect(dialog._accept)
    job.signals.failed.connect(dialog._failed)
    QThreadPool.globalInstance().start(job)
    until(started.is_set)
    host.close()
    until(lambda: host._closed)
    assert job.cancelled.is_set() and job.completed.is_set() and not dialog._jobs


def test_host_close_waits_for_owned_qprocess_exit(tmp_path, qt_widgets):
    import sys
    from PySide6.QtCore import QProcess
    from caelab_prep.ui.native_lifecycle import NativeDialog

    class ProcessDialog(NativeDialog):
        def __init__(self, parent):
            super().__init__(parent)
            self.process = QProcess(self)
            self.cancelled = False
            self.exit_code = None
            self.process.finished.connect(self.ended)
            self.process.start(sys.executable, ["-c", "import time; time.sleep(30)"])

        def cancel(self):
            self.cancelled = True
            self.process.terminate()

        def ended(self, code, status):
            self.exit_code = code
            self.process.deleteLater()
            self.process = None

    host = window(tmp_path)
    dialog = ProcessDialog(host)
    until(lambda: dialog.process.state() == QProcess.Running)
    host.close()
    until(lambda: host._closed)
    assert dialog.cancelled and dialog.process is None and dialog.exit_code is not None


def test_frozen_gui_is_not_selected_as_cad_worker(monkeypatch):
    import sys
    from caelab_prep.ui.cad_worker_config import cad_python, require_cad_python

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("CAELAB_CAD_PYTHON", raising=False)
    assert cad_python() == "" and cad_python(saved=sys.executable) == ""
    with pytest.raises(ValueError, match="external CAD Python"):
        require_cad_python("")
    assert cad_python("/configured/runtime/python") == "/configured/runtime/python"


def test_fibre_action_reopens_a_fresh_enabled_preview(tmp_path, qt_widgets):
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from shiboken6 import isValid

    host = window(tmp_path)
    host.reconstruction_fibre_action.trigger()
    first = host._reconstruction_fibre_dialog
    assert first.isVisible() and first.isEnabled()
    QTest.keyClick(first, Qt.Key_Escape)
    assert host._reconstruction_fibre_dialog is None
    assert first.preview.widget._native_finalized
    host.reconstruction_fibre_action.trigger()
    second = host._reconstruction_fibre_dialog
    assert second is not first and second.isVisible() and second.isEnabled()
    assert not getattr(second.preview.widget, "_native_finalized", False)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(first) and isValid(second)
    assert host.close()


def test_fibre_document_change_keeps_old_worker_alive_without_clearing_new_owner(
    tmp_path, qt_widgets
):
    from PySide6.QtCore import QCoreApplication, QEvent
    from shiboken6 import isValid

    host = window(tmp_path)
    host.reconstruction_fibre_action.trigger()
    first = host._reconstruction_fibre_dialog
    started, release = threading.Event(), threading.Event()
    first._launch("mapping", lambda: blocking_failure(started, release))
    job = first._jobs[0]
    until(started.is_set)
    host.session.new_document("Next", {"mass": "Mg", "length": "mm", "time": "s"})
    host.reconstruction_fibre_action.trigger()
    second = host._reconstruction_fibre_dialog
    assert second is not first and second.isEnabled() and first._native_close_requested
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert isValid(first) and not job.completed.is_set()
    release.set()
    until(lambda: not isValid(first) or not first.isVisible())
    assert job.completed.is_set() and host._reconstruction_fibre_dialog is second
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(first) and isValid(second)
    host._allow_close = True
    assert host.close()


def test_vtk_finalization_is_once_across_viewport_dialog_and_qt_close(
    tmp_path, qt_widgets, monkeypatch
):
    from caelab_prep.ui.native_lifecycle import release_previews

    host = window(tmp_path)
    shell = ShellEditDialog(host)
    shell.show()
    qt_widgets.processEvents()
    widget = shell.viewport._widget
    render_window = widget.GetRenderWindow()
    finalize = render_window.Finalize
    calls = []

    def observed_finalize():
        calls.append(True)
        finalize()

    monkeypatch.setattr(render_window, "Finalize", observed_finalize)
    shell.viewport.shutdown()
    release_previews(shell)
    widget.close()
    shell.close()
    assert host.close()
    assert calls == [True]
