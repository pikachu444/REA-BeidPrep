"""Actual CAD dialog entry and candidate lifetime; preview rendering is separate."""
from functools import partial
from threading import Event
from types import SimpleNamespace

import numpy as np
from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog, QLineEdit

from caelab_prep.application.tet_hex_conversion import convert_tet4_archive
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui import reconstruction_cad_mesh as cad_ui
from caelab_prep.ui import reconstruction_tet_hex as ui
from test_tet_hex_conversion import two_tet_archive, session_for_hex


def wait(dialog):
    loop = QEventLoop()
    poll = QTimer()
    poll.setInterval(10)
    poll.timeout.connect(lambda: loop.quit() if dialog.task is None else None)
    limit = QTimer()
    limit.setSingleShot(True)
    limit.timeout.connect(loop.quit)
    poll.start()
    limit.start(15000)
    if dialog.task is not None:
        loop.exec()
    poll.stop()
    limit.stop()
    assert dialog.task is None, dialog.status.text()


def host():
    session, _, _ = session_for_hex()
    return MainWindow(session=session, enable_viewport=False)


def test_saved_cad_tet_button_conversion_preview_and_atomic_adoption(tmp_path, qt_widgets, monkeypatch):
    archive = two_tet_archive(tmp_path)
    source = archive.save(tmp_path)
    monkeypatch.setattr(cad_ui, 'CadMeshingDialog', partial(cad_ui.CadMeshingDialog, enable_preview=False))
    window = host()
    window.show()
    window.reconstruction_cad_meshing_action.trigger()
    dialog = window.reconstruction_cad_mesh_dialog
    dialog.open_saved_mesh(source/'archive.json')
    wait(dialog)
    assert dialog.mesh is not None, dialog.status.text()
    original = dialog.mesh
    assert dialog.tet_hex_button.isEnabled()
    QTest.mouseClick(dialog.tet_hex_button, Qt.LeftButton)
    child = dialog.tet_hex_dialog
    assert child.archive.mesh is original
    child.convert(tmp_path)
    wait(child)
    assert child.candidate is not None and child.candidate.admissible, child.status.text()
    assert '2 Tet4 → 8 Hex8' in child.summary.text()
    assert '4× elements' in child.summary.text()
    assert 'no CAD fitting' in child.summary.text()
    assert child.adopt_button.isEnabled()
    before = window.session.document.tokens()
    QTest.mouseClick(child.adopt_button, Qt.LeftButton)
    wait(child)
    assert window.session.describe()['element_count'] == 8, child.status.text()
    assert not child.adopt_button.isEnabled()
    assert dialog.mesh is original
    np.testing.assert_array_equal(dialog.mesh.tetrahedra, archive.mesh.tetrahedra)
    window.session.undo()
    assert window.session.document.tokens() == before
    window.session.redo()
    assert window.session.describe()['element_count'] == 8


def test_empty_cad_dialog_picker_reopens_arrays_and_poor_quality_blocks_direct_adoption(tmp_path, qt_widgets, monkeypatch):
    candidate = convert_tet4_archive(two_tet_archive(tmp_path, thin=True), tmp_path)
    monkeypatch.setattr(cad_ui, 'CadMeshingDialog', partial(cad_ui.CadMeshingDialog, enable_preview=False))
    window = host()
    window.show()
    window.reconstruction_cad_meshing_action.trigger()
    parent = window.reconstruction_cad_mesh_dialog
    assert parent.mesh is None and parent.tet_hex_button.isEnabled()
    QTest.mouseClick(parent.tet_hex_button, Qt.LeftButton)
    dialog = parent.tet_hex_dialog
    assert dialog.archive is None
    assert not dialog.convert_button.isEnabled() and dialog.open_button.isEnabled()
    previous = qt_widgets.testAttribute(Qt.AA_DontUseNativeDialogs)
    qt_widgets.setAttribute(Qt.AA_DontUseNativeDialogs, True)
    picked = []
    watchdog = QTimer()
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(lambda: qt_widgets.activeModalWidget().reject() if qt_widgets.activeModalWidget() else None)
    def choose():
        picker = qt_widgets.activeModalWidget()
        if not isinstance(picker, QFileDialog):
            QTimer.singleShot(10, choose)
            return
        picker.setDirectory(str(candidate.folder))
        edit = picker.findChild(QLineEdit, 'fileNameEdit')
        assert edit is not None
        edit.selectAll()
        QTest.keyClicks(edit, 'archive.json')
        picker.accept()
        picked.append(True)
    try:
        watchdog.start(5000)
        QTimer.singleShot(10, choose)
        QTest.mouseClick(dialog.open_button, Qt.LeftButton)
        watchdog.stop()
        wait(dialog)
        assert picked and dialog.candidate is not None, dialog.status.text()
        assert not dialog.adopt_button.isEnabled()
        before = window.session.document.tokens()
        dialog.adopt()
        assert 'adoption is blocked' in dialog.status.text()
        assert window.session.document.tokens() == before
    finally:
        qt_widgets.setAttribute(Qt.AA_DontUseNativeDialogs, previous)


def test_failed_cancelled_stale_and_closed_work_keeps_previous_candidate(tmp_path, qt_widgets):
    candidate = convert_tet4_archive(two_tet_archive(tmp_path), tmp_path)
    window = host()
    dialog = ui.TetHexConversionDialog(window, enable_preview=False)
    dialog.open_saved(candidate.folder)
    wait(dialog)
    old = dialog.candidate
    dialog.open_saved(tmp_path/'missing/archive.json')
    wait(dialog)
    assert dialog.candidate is old
    for mode in ('cancel', 'stale', 'close'):
        release = Event()
        def delayed():
            assert release.wait(2)
            return candidate
        dialog._start('load', delayed)
        if mode == 'cancel':
            dialog.cancel_event.set()
        elif mode == 'stale':
            window.session.create_material('Another material', 1., 100., .2)
        else:
            dialog.reject()
        release.set()
        wait(dialog)
        assert dialog.candidate is old
        assert window.session.describe()['element_count'] == 0


def test_array_preview_adapter_retains_all_boundary_faces_without_native_objects(tmp_path):
    candidate = convert_tet4_archive(two_tet_archive(tmp_path), tmp_path)
    rows = ui._BoundaryCells(candidate.arrays['boundary_quads'], candidate.arrays['boundary_tags'])
    assert len(rows) == 18
    assert all(row['type'] == 'quad' and len(row['nodes']) == 4 for row in rows)
    assert isinstance(rows.quads, np.ndarray)


def test_preview_failure_restores_previous_display_or_blocks_all_adoption(tmp_path, qt_widgets, monkeypatch):
    candidate = convert_tet4_archive(two_tet_archive(tmp_path), tmp_path)
    other_folder = tmp_path/'other'
    other_folder.mkdir()
    other_archive = two_tet_archive(other_folder)
    other_archive.mesh.points[:] += [10., 20., 30.]
    newer = convert_tet4_archive(other_archive, tmp_path)
    window = host()
    dialog = ui.TetHexConversionDialog(window, enable_preview=False)
    dialog.candidate = candidate
    dialog._candidate_stamp = dialog._stamp()
    visible = {'candidate': candidate}
    restore_fails = False
    def display():
        visible['candidate'] = dialog.candidate
        if dialog.candidate is newer or restore_fails:
            raise RuntimeError('Injected failure after geometry replacement')
    monkeypatch.setattr(dialog, '_display', display)
    done = Event()
    done.set()
    task = SimpleNamespace(completed=done, stamp=dialog._stamp(), operation='load')
    dialog.task = task
    dialog._finished(newer, None, task)
    assert dialog.candidate is candidate and visible['candidate'] is candidate
    assert dialog._preview_consistent and dialog.adopt_button.isEnabled()
    restore_fails = True
    dialog.task = task
    dialog._finished(newer, None, task)
    assert dialog.candidate is candidate and not dialog._preview_consistent
    assert not dialog.adopt_button.isEnabled()
    before = window.session.document.tokens()
    dialog.adopt()
    assert 'preview could not be restored' in dialog.status.text()
    assert window.session.document.tokens() == before


def test_nonexception_render_failure_is_not_reported_as_a_valid_preview(tmp_path, qt_widgets):
    candidate = convert_tet4_archive(two_tet_archive(tmp_path), tmp_path)
    window = host()
    dialog = ui.TetHexConversionDialog(window, enable_preview=False)
    class FailedViewport:
        _render_failed = True
        def set_mesh(self, projection):
            self.projection = projection
        def render(self):
            pass
    dialog.viewport = FailedViewport()
    done = Event()
    done.set()
    task = SimpleNamespace(completed=done, stamp=dialog._stamp(), operation='load')
    dialog.task = task
    dialog._finished(candidate, None, task)
    assert dialog.candidate is None and not dialog._preview_consistent
    assert not dialog.adopt_button.isEnabled()
    assert 'could not be rendered' in dialog.status.text()


def test_quality_mode_reaches_real_conversion_and_preserves_source(tmp_path, qt_widgets):
    from test_tet_hex_adaptive import interior_star_archive
    window = host()
    archive = interior_star_archive(tmp_path)
    dialog = ui.TetHexConversionDialog(window, archive, enable_preview=False)
    dialog.quality_mode.setCurrentIndex(dialog.quality_mode.findData(True))
    dialog.convert(tmp_path)
    wait(dialog)
    assert dialog.candidate and dialog.candidate.admissible, dialog.status.text()
    assert 'originally below limit' in dialog.summary.text()
    assert dialog.candidate.report['metrics']['moved_interior_nodes'] == 1
    assert np.array_equal(dialog.candidate.source.mesh.points, archive.mesh.points)
    dialog.reject()
    window.hide()
