"""Real menu/file selection and transactional saved-boundary review."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.netgen_hybrid_workflow import NetgenBoundaryHybridDialog
from test_mesh_workflow_ui import setup_session, choose
from test_netgen_hybrid_source_recovery import legacy_boundary_result, original_shapes

pytestmark = pytest.mark.usefixtures("qt_widgets")


def settled(dialog):
    limit = time.monotonic() + 20
    while dialog._task is not None and time.monotonic() < limit:
        QApplication.processEvents()
        time.sleep(.005)
    QApplication.processEvents()
    assert dialog._task is None, dialog.error.text()


def select_real_file(path, observations):
    def choose_file():
        chooser = QApplication.activeModalWidget()
        assert isinstance(chooser, QFileDialog)
        observations.append(str(path))
        chooser.selectFile(str(path))
        chooser.accept()
    QTimer.singleShot(0, choose_file)


def test_mesh_menu_real_file_dialog_load_review_adopt_undo_save(legacy_boundary_result, tmp_path):
    source, package, original, legacy = legacy_boundary_result
    session, material, prop = setup_session(3)
    host = MainWindow(session=session, enable_viewport=False)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
    host.show()
    selected, failures = [], []
    before = session.describe()["revision"]
    def interact():
        dialog = host.mesh_workflow.dialog
        try:
            assert isinstance(dialog, NetgenBoundaryHybridDialog)
            dialog.output.setText(str(tmp_path / "recovered"))
            select_real_file(package / "archive.json", selected)
            QTest.mouseClick(dialog._browse_buttons[0], Qt.MouseButton.LeftButton)
            settled(dialog)
            assert dialog.archive is not None and "2 solids" in dialog.boundary_summary.text()
            select_real_file(legacy / "report.json", selected)
            QTest.mouseClick(dialog.open_button, Qt.MouseButton.LeftButton)
            settled(dialog)
            assert dialog.candidate is not None, dialog.error.text()
            assert "Hex8 0" in dialog.summary.text() and dialog.local_entity.count() == 3
            dialog.local_entity.setCurrentIndex(2)
            assert dialog.local_entity.currentData() == dialog.candidate.native.parts[1].uuid
            choose(dialog.material, material)
            choose(dialog.section, prop)
            assert dialog.adopt_button.isEnabled()
            QTest.mouseClick(dialog.adopt_button, Qt.MouseButton.LeftButton)
            settled(dialog)
            assert dialog.result is not None, dialog.error.text()
        except BaseException as error:
            failures.append(error)
            dialog.reject()
    action = host.mesh_workflow.netgen_boundary_action
    containing = [entry for entry in host.menuBar().actions()
                  if entry.menu() is not None and action in entry.menu().actions()]
    assert len(containing) == 1
    menu = containing[0].menu()
    QTest.mouseClick(host.menuBar(), Qt.MouseButton.LeftButton,
                     pos=host.menuBar().actionGeometry(containing[0]).center())
    assert menu.isVisible()
    QTimer.singleShot(0, interact)
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    assert not failures, failures
    assert len(selected) == 2
    assert session.describe()["revision"] == before + 1
    assert session.describe()["element_count"] == len(original.native.elements)
    session.undo()
    assert session.describe()["element_count"] == 0
    session.redo()
    project = tmp_path / "recovered.caeprep"
    session.save_project(str(project))
    assert project.is_file()
    host.close()


def test_failed_boundary_or_result_load_preserves_previous_candidate(legacy_boundary_result, tmp_path):
    _, package, _, legacy = legacy_boundary_result
    session, _, _ = setup_session(3)
    dialog = NetgenBoundaryHybridDialog(session, enable_viewport=False)
    dialog.output.setText(str(tmp_path / "recovered"))
    dialog.browse_source(package / "archive.json")
    settled(dialog)
    dialog.open_candidate(legacy / "report.json")
    settled(dialog)
    candidate, archive, source = dialog.candidate, dialog.archive, dialog.source.text()
    assert candidate is not None, dialog.error.text()
    bad = tmp_path / "bad" / "report.json"
    bad.parent.mkdir()
    bad.write_text("not valid JSON")
    dialog.browse_source(bad)
    settled(dialog)
    assert dialog.candidate is candidate and dialog.archive is archive and dialog.source.text() == source
    dialog.open_candidate(bad)
    settled(dialog)
    assert dialog.candidate is candidate and dialog.adopt_button.isEnabled()
    assert dialog.error.text()
    dialog.reject()


def test_document_change_discards_late_generated_result_and_cancellation_keeps_old_preview(legacy_boundary_result, tmp_path, monkeypatch):
    import caelab_prep.ui.netgen_hybrid_workflow as module
    _, package, _, legacy = legacy_boundary_result
    session, _, _ = setup_session(3)
    dialog = NetgenBoundaryHybridDialog(session, enable_viewport=False)
    dialog.output.setText(str(tmp_path / "recovered"))
    dialog.browse_source(package / "archive.json")
    settled(dialog)
    dialog.open_candidate(legacy / "report.json")
    settled(dialog)
    old = dialog.candidate
    entered = []
    def blocked(*a, cancel_event, **kw):
        entered.append(kw)
        assert cancel_event.wait(5)
        return old
    monkeypatch.setattr(module, "generate_hybrid_from_netgen_boundary", blocked)
    assert dialog.generate()
    dialog._cancel.set()
    settled(dialog)
    assert dialog.candidate is old and dialog.adopt_button.isEnabled()
    assert dialog.generate()
    session.create_material("Concurrent", 1e-9, 1000., .2)
    settled(dialog)
    assert dialog.candidate is old and not dialog.adopt_button.isEnabled()
    assert session.describe()["element_count"] == 0
    assert len(entered) == 2
    dialog.reject()


def test_failed_preview_restores_previous_candidate_and_selected_objects(legacy_boundary_result, tmp_path):
    _, package, _, legacy = legacy_boundary_result
    session, material, prop = setup_session(3)
    dialog = NetgenBoundaryHybridDialog(session, enable_viewport=False)
    dialog.output.setText(str(tmp_path / "recovered"))
    dialog.browse_source(package / "archive.json")
    settled(dialog)
    dialog.open_candidate(legacy / "report.json")
    settled(dialog)
    old, stamp = dialog.candidate, dict(dialog._stamp)
    choose(dialog.material, material)
    choose(dialog.section, prop)
    dialog.local_entity.setCurrentIndex(2)
    class Preview:
        fail = False
        def set_mesh(self, value):
            self.projection = value
            if self.fail:
                self.fail = False
                raise RuntimeError("Preview failed after replacing geometry")
        def set_selection(self, value): self.selection = value
    preview = Preview()
    dialog.viewport = preview
    dialog.refresh_preview()
    expected = preview.projection
    preview.fail = True
    dialog.open_candidate(legacy / "report.json")
    settled(dialog)
    assert dialog.candidate is old and dialog._stamp == stamp
    assert preview.projection == expected
    assert dialog.material.currentData() == material and dialog.section.currentData() == prop
    assert dialog.local_entity.currentData() == old.native.parts[1].uuid
    assert preview.selection["ids"] == list(old.native.parts[1].element_ids)
    assert dialog.adopt_button.isEnabled() and "Preview failed" in dialog.error.text()
    assert session.describe()["element_count"] == 0
    dialog.viewport = None
    dialog.reject()


def test_close_pending_boundary_load_cancels_without_document_change(legacy_boundary_result, tmp_path, monkeypatch):
    import caelab_prep.ui.netgen_hybrid_workflow as module
    _, package, _, _ = legacy_boundary_result
    session, _, _ = setup_session(3)
    dialog = NetgenBoundaryHybridDialog(session, enable_viewport=False)
    dialog.show()
    before = session.describe()
    entered = []
    def wait_for_cancel(path, cancel):
        entered.append(path)
        assert cancel.wait(5)
        raise InterruptedError("cancelled")
    monkeypatch.setattr(module.CadMeshArchive, "load", wait_for_cancel)
    dialog.browse_source(package / "archive.json")
    dialog.reject()
    settled(dialog)
    assert entered and not dialog.isVisible() and session.describe() == before
