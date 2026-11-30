import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import adopt_generated_mesh
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_measurement import open_measurement
from caelab_prep.ui.viewport_gestures import register, unregister, conflict

pytestmark = pytest.mark.usefixtures("qt_widgets")


def model(length="mm"):
    session = PrepSession()
    session.new_document("Distance", {"mass": "Mg", "length": length, "time": "s"})
    mat = session.create_material("Steel", 7.85e-9, 210000, .3)["card_id"]
    prop = session.create_shell_property("Shell", 1)["card_id"]
    adopt_generated_mesh(session, [[0, 0, 0], [3, 0, 0], [3, 4, 0], [0, 4, 0]], {"quad": [[0, 1, 2, 3]]}, length_unit=length, material_id=mat, property_id=prop)
    return session, mat


def show_host(session):
    host = MainWindow(session)
    host._allow_close = True
    host.resize(1100, 800)
    host.show()
    host.refresh_document(rebuild_viewport=True)
    host.viewport.standard_view("top")
    QApplication.processEvents()
    return host


def screen(viewport, point):
    viewport._renderer.SetWorldPoint(*point, 1)
    viewport._renderer.WorldToDisplay()
    x, y, _ = viewport._renderer.GetDisplayPoint()
    width, height = viewport._widget.GetRenderWindow().GetSize()
    return QPoint(round(x * viewport._widget.width() / width), round(viewport._widget.height() - 1 - y * viewport._widget.height() / height))


def click(viewport, point):
    QTest.mouseClick(viewport._widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, screen(viewport, point))
    QApplication.processEvents()


@pytest.mark.parametrize("unit, expected", [("mm", 5), ("cm", 50), ("m", 5000)])
def test_actual_mainwindow_point_pick_compute_clear_reopen_readonly(unit, expected, tmp_path):
    session, _ = model(unit)
    host = show_host(session)
    try:
        before = session.document.tokens()
        raw = {r.id: r.render() for r in session._deck_resources()}
        selected = session.selection()
        host.measurement_action.trigger()
        QApplication.processEvents()
        dialog = host.measurement_dialog
        assert host.pick_mode.currentText() == "Point (measure)"
        click(host.viewport, (0, 0, 0))
        click(host.viewport, (3, 4, 0))
        assert len(dialog.points) == 2, dialog.status.text()
        QTest.mouseClick(dialog.compute_button, Qt.MouseButton.LeftButton)
        assert dialog.distance == expected and dialog.result.text() == f"{expected} mm"
        assert host.statusBar().currentMessage() == f"Distance: {expected} mm"
        if unit == "mm":
            assert dialog.grab().save(str(tmp_path / "measurement-panel.png"))
            assert host.grab().save(str(tmp_path / "measurement-model.png"))
        assert not dialog._actor.GetPickable()
        assert session.document.tokens() == before and session.selection() == selected
        assert {r.id: r.render() for r in session._deck_resources()} == raw
        dialog.hide()
        assert host.pick_mode.currentText() != "Point (measure)"
        dialog.show()
        assert host.pick_mode.currentText() == "Point (measure)"
        QTest.mouseClick(dialog.clear_button, Qt.MouseButton.LeftButton)
        assert dialog.points == [] and dialog._actor is None and dialog.distance is None
        assert not dialog.compute_button.isEnabled()
        dialog.close()
        QApplication.processEvents()
        assert host.measurement_dialog is None
        assert host.pick_mode.currentText() != "Point (measure)"
        assert not getattr(host.viewport._widget, "_native_finalized", False)
        host.measurement_action.trigger()
        QApplication.processEvents()
        assert host.measurement_dialog is not dialog and host.measurement_dialog.isEnabled()
    finally:
        host.close()
        QApplication.processEvents()
    assert host.viewport._widget._native_finalized


def test_edit_clears_stale_points_before_compute_and_closes_before_viewport():
    session, mat = model()
    host = show_host(session)
    try:
        dialog = open_measurement(host)
        QApplication.processEvents()
        click(host.viewport, (0, 0, 0))
        click(host.viewport, (3, 4, 0))
        assert dialog.compute() == 5
        session.set_field(mat, "young_modulus", 220000)
        assert dialog.compute() is None
        assert dialog.points == [] and dialog.distance is None and dialog._actor is None
        assert not host.statusBar().currentMessage().startswith("Distance:")
        dialog.add_point((0, 0, 0))
        dialog.add_point((3, 4, 0))
    finally:
        host.close()
        QApplication.processEvents()
    assert dialog._cleaned and host.viewport._widget._native_finalized


def test_undeclared_unit_requires_explicit_choice_and_work_units_are_not_input(tmp_path):
    session, _ = model("cm")
    root = session._model_resource(None)
    raw = root.render()
    # The second BEGIN units row is solver work units; input remains cm.
    lines = raw.decode().splitlines()
    begin = next(i for i, line in enumerate(lines) if line.startswith("/BEGIN"))
    lines[begin + 4] = "".join(f"{value:>20}" for value in ("kg", "m", "ms"))
    path = tmp_path / "units.rad"
    path.write_text("\n".join(lines) + "\n")
    session.open_rad(path)
    host = show_host(session)
    try:
        dialog = open_measurement(host)
        assert dialog.units.currentData() == "cm"
        dialog.add_point((0, 0, 0)); dialog.add_point((3, 4, 0))
        assert dialog.compute() == 50
        dialog.close()
        dialog = open_measurement(host, coordinate_unit=lambda: None)
        assert dialog.units.isEnabled() and dialog.units.currentData() is None
        dialog.add_point((0, 0, 0)); dialog.add_point((3, 4, 0))
        assert dialog.compute() is None and "unit" in dialog.status.text()
        dialog.units.setCurrentIndex(dialog.units.findData("in"))
        assert not dialog.points
        dialog.add_point((0, 0, 0)); dialog.add_point((3, 4, 0))
        assert dialog.compute() == 127
    finally:
        host.close(); QApplication.processEvents()


def test_conflicting_gesture_blocks_and_hidden_tool_releases_claim():
    session, _ = model()
    host = show_host(session)
    other = QDialog(host)
    try:
        other.show()
        register(other, host.viewport, "Test drag", lambda: True)
        dialog = open_measurement(host)
        QApplication.processEvents()
        before = session.selection()
        click(host.viewport, (0, 0, 0))
        assert not dialog.points and "Test drag" in dialog.status.text()
        assert session.selection() == before
        other.hide()
        click(host.viewport, (0, 0, 0))
        assert len(dialog.points) == 1
        assert conflict(other, host.viewport) == "Measure distance"
        dialog.point_mode.setChecked(False)
        assert conflict(other, host.viewport) is None
    finally:
        unregister(other); other.close(); host.close(); QApplication.processEvents()


@pytest.mark.parametrize("tool", ["region", "morph", "equivalence"])
@pytest.mark.parametrize("measure_last", [False, True])
def test_actual_other_tool_conflicts_in_both_event_filter_orders(tool, measure_last):
    from caelab_prep.ui.reconstruction_selection import RegionSelectionDialog
    from caelab_prep.ui.reconstruction_morph import MorphDialog
    from caelab_prep.ui.reconstruction_equivalence import EquivalenceDialog
    session, _ = model()
    host = show_host(session)
    other = None
    try:
        dialog = open_measurement(host)
        if tool == "region":
            other = RegionSelectionDialog(host)
        elif tool == "morph":
            other = MorphDialog(host)
        else:
            other = EquivalenceDialog(host, enable_preview=False)
            other.drag.setChecked(True)
        other.show()
        if measure_last:
            host.viewport._widget.removeEventFilter(dialog)
            host.viewport._widget.installEventFilter(dialog)
        QApplication.processEvents()
        before = session.document.tokens(); selection = session.selection()
        click(host.viewport, (0, 0, 0))
        assert not dialog.points and dialog._pressed is None
        assert not getattr(other, "dragging", False) and not getattr(other, "_dragging", False)
        assert getattr(other, "gesture", None) is None
        assert session.document.tokens() == before and session.selection() == selection
        assert "disable" in (dialog.status.text() + other.status.text()).lower()
        other.hide()
        click(host.viewport, (0, 0, 0))
        assert len(dialog.points) == 1
    finally:
        if other is not None: other.close()
        host.close(); QApplication.processEvents()


def test_actual_cad_view_units_face_pick_is_not_changed_and_body_change_clears(tmp_path):
    from caelab_prep.reconstruction.cad.archive import store_worker_result
    from caelab_prep.ui.reconstruction_cad_document import CadDocumentDialog
    session, _ = model()
    folder = tmp_path / "cad"
    folder.mkdir()
    (folder / "body.brep").write_bytes(b"Preview-only CAD test asset; no geometry worker invoked")
    np.savez(folder / "preview.npz", positions=np.array([[0., 0, 0], [3, 0, 0], [3, 4, 0], [0, 4, 0]]), triangles=np.array([[0, 1, 2], [0, 2, 3]]), face_ids=np.array([0, 0]))
    bodies = [{"uid": f"body-{unit}", "name": f"Body {unit}", "brep": "body.brep", "preview": {"file": "preview.npz"}, "metadata": {"units": unit}, "topology": {"face_count": 1, "solid_count": 0}, "visible": True, "style": "shaded_edges", "color": [.7, .7, .7]} for unit in ("m", "cm")]
    store_worker_result(session, {"status": "completed", "adoptable": True, "operation": "import", "bodies": bodies}, folder)
    host = show_host(session)
    cad = CadDocumentDialog(host)
    try:
        cad.show(); cad.viewport.standard_view("top"); QApplication.processEvents()
        cad.tabs.setCurrentWidget(cad.face_selection)
        QApplication.processEvents()
        assert cad.measure_button.isVisible()
        QTest.mouseClick(cad.measure_button, Qt.MouseButton.LeftButton)
        dialog = cad.measurement_dialog
        QApplication.processEvents()
        before = session.document.tokens(); face = cad.face.value()
        click(cad.viewport, (0, 0, 0)); click(cad.viewport, (3, 4, 0))
        assert len(dialog.points) == 2, dialog.status.text()
        assert dialog.compute() == 5000 and cad.face.value() == face
        assert session.document.tokens() == before
        dialog.point_mode.setChecked(False)
        click(cad.viewport, (1.5, 2, 0))
        assert cad.face.value() == 0 and cad.face_selection.ids == [0]
        dialog.point_mode.setChecked(True)
        cad.table.selectRow(1); QApplication.processEvents(); dialog._sync()
        assert dialog.points == [] and dialog.units.currentData() == "cm"
        dialog.close(); QApplication.processEvents()
        assert not getattr(cad.viewport._widget, "_native_finalized", False)
    finally:
        cad.close(); host.close(); QApplication.processEvents()
