"""Small-screen controls stay reachable without changing their text or values."""
from types import SimpleNamespace
from pathlib import Path
import runpy
import time

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QAccessible, QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMainWindow

from caelab_prep.application import PrepSession
from caelab_prep.ui.native_lifecycle import NativeDialog
from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog


def global_rect(widget):
    return QRect(widget.mapToGlobal(QPoint()), widget.rect().size())


def screen_for(area):
    return SimpleNamespace(availableGeometry=lambda: QRect(area))


def host():
    window = QMainWindow()
    window.session = PrepSession()
    window.session.new_document("Screen geometry", {"mass": "kg", "length": "mm", "time": "s"})
    return window


@pytest.mark.parametrize("width,height", [(1024, 728), (1280, 720)])
@pytest.mark.parametrize("font_scale", [1., 1.5])
def test_cad_controls_and_feedback_are_scrollable_within_screen(
    qt_widgets, monkeypatch, request, width, height, font_scale
):
    parent = host()
    dialog = CadMeshingDialog(parent, enable_preview=False)
    request.addfinalizer(parent.close)
    request.addfinalizer(dialog.close)
    # Real widget/layout geometry under explicit screen bounds. The separate
    # platform probe uses real QScreen/DPI configurations; this is not Windows.
    area = QRect(40, 30, width, height)
    monkeypatch.setattr(dialog, "screen", lambda: screen_for(area))
    font = QFont(dialog.font())
    font.setPointSizeF(font.pointSizeF() * font_scale)
    dialog.setFont(font)
    dialog.source.setText("/unchanged/original.step")
    dialog.size.setValue(12.5)
    before = parent.session.document.tokens()
    dialog.show()
    # Native XCB/Windows mapping and activation are asynchronous. setFocus on
    # an inactive window only records its future focus child; it does not make
    # QApplication.focusWidget() belong to this dialog. Wait for the same
    # active/exposed state a user establishes before typing.
    dialog.raise_()
    dialog.activateWindow()
    assert QTest.qWaitForWindowExposed(dialog, 5000), 'The CAD dialog was not exposed.'
    assert QTest.qWaitForWindowActive(dialog, 5000), 'The CAD dialog did not become active.'
    assert area.contains(dialog.frameGeometry())

    # Late result/warning growth must add scroll range, not enlarge the window.
    dialog.quality_warning.setText("QUALITY WARNING — inspect CAD face 17. " * 30)
    dialog.quality_warning.show()
    dialog.status.setText("Preserved result details. " * 45)
    dialog.failure_select.show()
    for button in (dialog.cancel, dialog.adopt_button, dialog.save_button):
        button.setEnabled(True)  # Navigation only; no candidate is fabricated.
    qt_widgets.processEvents()
    assert area.contains(dialog.frameGeometry())
    scroll = dialog.controls_scroll
    assert scroll.verticalScrollBar().maximum() > 0

    # Tab navigation invokes QScrollArea's focus scrolling, including the
    # bottom Adopt/Save controls; this does not call generation or adoption.
    targets = {dialog.source, dialog.faces, dialog.seeds, dialog.local_sizes,
               dialog.generate, dialog.cancel, dialog.adopt_button, dialog.save_button}
    seen = set()
    dialog.source.setFocus(Qt.FocusReason.TabFocusReason)
    deadline = time.monotonic() + 2
    while qt_widgets.focusWidget() is not dialog.source and time.monotonic() < deadline:
        QTest.qWait(10)
    assert qt_widgets.focusWidget() is dialog.source, 'The active dialog did not focus the CAD input.'
    for _ in range(120):
        qt_widgets.processEvents()
        focused = qt_widgets.focusWidget()
        if focused in targets:
            assert global_rect(scroll.viewport()).contains(global_rect(focused))
            assert area.contains(global_rect(focused))
            interface = QAccessible.queryAccessibleInterface(focused)
            assert interface is not None and area.contains(interface.rect())
            seen.add(focused)
        if seen == targets:
            break
        QTest.keyClick(focused or dialog, Qt.Key.Key_Tab)
    assert seen == targets

    # Even feedback taller than the viewport can expose its first and last
    # lines through the same user-scrollable range, without truncating text.
    for label in (dialog.quality_warning, dialog.status):
        for y in (1, label.height() - 2):
            point = label.mapTo(scroll.widget(), QPoint(1, y))
            scroll.ensureVisible(point.x(), point.y(), 2, 2)
            qt_widgets.processEvents()
            visible = label.mapToGlobal(QPoint(1, y))
            assert global_rect(scroll.viewport()).contains(visible)
            assert area.contains(visible)
    assert dialog.source.text() == "/unchanged/original.step"
    assert dialog.size.value() == 12.5
    assert dialog.font().pointSizeF() == font.pointSizeF()
    assert parent.session.document.tokens() == before
    dialog.close()


def test_screen_fitting_is_opt_in_and_preserves_an_already_fitting_window(qt_widgets, monkeypatch):
    dialog = NativeDialog()
    area = QRect(90, 70, 1024, 728)
    monkeypatch.setattr(dialog, "screen", lambda: screen_for(area))
    dialog.resize(1400, 900)
    dialog.move(-200, -100)
    dialog.show()
    qt_widgets.processEvents()
    assert not area.contains(dialog.frameGeometry())  # No global show behavior.
    assert dialog.fit_to_available_screen()
    assert area.contains(dialog.frameGeometry())
    dialog.resize(400, 300)
    dialog.move(200, 200)
    qt_widgets.processEvents()
    previous = QRect(dialog.frameGeometry())
    assert dialog.fit_to_available_screen()
    assert dialog.frameGeometry() == previous
    dialog.close()


def test_real_preview_leaves_controls_visible_and_mouse_adoption_is_one_undo(tmp_path, qt_widgets, monkeypatch):
    from caelab_prep.ui.main_window import MainWindow
    from test_cad_mesh_archive import candidate, legacy_package

    # Existing analytic saved arrays; no CAD import or mesher is invoked.
    package = legacy_package(tmp_path / 'saved', candidate(tmp_path, 3))
    parent = MainWindow(enable_viewport=False)
    parent.session.new_document('Saved geometry check', {'mass': 'kg', 'length': 'mm', 'time': 's'})
    material = parent.session.create_material('Steel', 7.8e-6, 210000, .3)['card_id']
    prop = parent.session.create_solid_property('Solid')['card_id']
    before = parent.session.document.tokens()
    dialog = CadMeshingDialog(parent, enable_preview=True)
    area = QRect(0, 0, 1024, 728)
    monkeypatch.setattr(dialog, 'screen', lambda: screen_for(area))
    dialog.show()
    dialog.open_saved_mesh(package / 'report.json')
    deadline = time.monotonic() + 5
    while dialog.task is not None and time.monotonic() < deadline:
        QTest.qWait(5)
    assert dialog.task is None and dialog.mesh is not None, dialog.status.text()
    for column, value in ((2, material), (3, prop)):
        combo = dialog.regions.cellWidget(0, column)
        combo.setCurrentIndex(combo.findData(value))
    script = Path(__file__).resolve().parents[2] / 'scripts/evaluation/netgen_windows_workflow.py'
    check_access = runpy.run_path(str(script))['check_dialog_access']
    result = check_access(dialog, qt_widgets, ('generate', 'cancel', 'adopt_button', 'save_button'))
    assert result['controls']['adopt_button']['enabled']
    assert dialog.viewport.width() > 100  # The preview is not collapsed to fit controls.
    check_access(dialog, qt_widgets, ('adopt_button',))
    adopted = []
    dialog.adopted.connect(adopted.append)
    QTest.mouseClick(dialog.adopt_button, Qt.MouseButton.LeftButton)
    assert len(adopted) == 1, dialog.status.text()
    check_access(dialog, qt_widgets, feedback=('quality_warning', 'status'))
    assert len(parent.session.mesh_view()['cells']) == 1
    parent.session.undo()
    assert parent.session.document.tokens() == before
    dialog.close()
