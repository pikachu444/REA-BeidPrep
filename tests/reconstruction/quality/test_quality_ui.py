from types import SimpleNamespace
from threading import Event
import time
import numpy as np
import pytest
from PySide6.QtCore import Qt, QThreadPool, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QMainWindow
from caelab_prep.ui.reconstruction_quality import (
    QualityDialog,
    LazyRowsModel,
    install_quality_action,
)
from caelab_prep.reconstruction.quality import capture_quality, evaluate_quality
from test_workflow import model

pytestmark = pytest.mark.usefixtures("qt_widgets")


def host(session):
    h = QMainWindow()
    h.session = session
    h.command_menus = {}
    return h


def settle(dialog, seconds=5):
    QApplication.processEvents()
    end = time.monotonic() + seconds
    while dialog._jobs and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.002)
    QApplication.processEvents()
    assert not dialog._jobs


def test_real_vtk_lazy_range_histogram_and_navigation(qt_widgets, tmp_path):
    s, _, _, _ = model()
    h = host(s)
    d = QualityDialog(h, auto_start=False)
    d.show()
    QApplication.processEvents()
    r = d.refresh_sync()
    QApplication.processEvents()
    assert d.model.rowCount() == 1
    assert d.viewport._grid.GetNumberOfCells() == 1
    assert d.histogram.counts.tolist() == [1, 0, 0, 0, 0, 0]
    assert "QI 100" in d.summary.text()
    d.metric_combo.setCurrentIndex(d.metric_combo.findData("min_edge"))
    assert d.histogram.counts.sum() == 0
    d.range_low.setText("2")
    d.range_high.setText("3")
    d.filter_enabled.setChecked(True)
    assert d.model.rowCount() == 0
    assert d.viewport._grid.GetNumberOfCells() == 0
    d.focus_worst()
    assert not d.filter_enabled.isChecked()
    assert d.viewport._grid.GetNumberOfCells() == 1
    assert d.viewport._selection["refs"][0]["resource_id"] == r.cells[0]["resource_id"]
    assert "Focused elements:" in d.status.text()
    d.metric_combo.setCurrentIndex(d.metric_combo.findData("dt"))
    d.focus_top_ten()
    assert "Focused elements:" in d.status.text()
    assert d.grab().save(str(tmp_path / "quality.png"))
    d.reject()
    QApplication.processEvents()
    assert d.viewport._widget._native_finalized


def test_2d_automatic_material_refresh_and_invalid_fallback_atomic(qt_widgets):
    s, mat, _, _ = model()
    h = host(s)
    d = QualityDialog(h, enable_preview=False, auto_start=False)
    d.refresh_sync()
    old = d.result.values["dt"][0]
    tokens = s.document.tokens()
    d.fallback_fields["density"].setText("-1")
    d._fallback_changed()
    assert d._fallback.density == 7850
    assert d.fallback_fields["density"].text() == "7850.0"
    assert s.document.tokens() == tokens
    s.set_field(mat, "young_modulus", 840000)
    QApplication.processEvents()
    d._debounce.stop()
    d.refresh()
    settle(d)
    assert d.result.values["dt"][0] == pytest.approx(old / 2)
    d.reject()


def test_3d_manual_and_target_nan_does_not_replace_display(qt_widgets):
    s, mat, _, _ = model(solid=True)
    h = host(s)
    d = QualityDialog(h, enable_preview=False, auto_start=False)
    d.dimension.blockSignals(True)
    d.dimension.setCurrentIndex(1)
    d.dimension.blockSignals(False)
    d._populate_metrics()
    d.refresh_sync()
    old = d.result
    s.set_field(mat, "young_modulus", 840000)
    QApplication.processEvents()
    assert d.result is old
    assert "out of date" in d.status.text()
    d.target.setText(str(old.values["dt"][0] * 2))
    d._display()
    assert "Below target: 1" in d.mass.text()
    assert "Minimum timestep element:" in d.mass.text()
    mass = d.mass.text()
    d.target.setText("nan")
    d._display()
    assert "positive and finite" in d.status.text()
    assert d.mass.text() == mass
    d.reject()


def test_volume_preview_priority_and_stale_rejection(qt_widgets):
    s, mat, _, _ = model(solid=True)
    state = s.describe()
    h = host(s)
    candidate = SimpleNamespace(
        points=np.array([[0.0, 0, 0], [2, 0, 0], [0, 2, 0], [0, 0, 2]]),
        blocks={"tetra": np.array([[0, 1, 2, 3]])},
        stamp=(state["document_id"], state["revision"], state["document_epoch"]),
    )
    h.native_meshing_dialog = SimpleNamespace(candidate=candidate)
    d = QualityDialog(h, enable_preview=False, auto_start=False)
    settle(d)
    r = d.refresh_sync()
    assert r.snapshot.source == "Volume mesh preview"
    assert r.values["volume"][0] == pytest.approx(8 / 6)
    s.set_field(mat, "young_modulus", 420000)
    with pytest.raises(ValueError, match="stale"):
        d.refresh_sync()
    d.reject()


def test_lazy_table_has_all_rows_and_sorts(qt_widgets):
    rows = [(i, "quad", i / 12000) for i in range(12001)]
    m = LazyRowsModel(["ID", "Family", "Value"], rows)
    assert m.rowCount() == 12001
    m.sort(2, Qt.DescendingOrder)
    assert m.data(m.index(0, 0)) == "12000"
    m.reset_rows([(1, "x", None), (2, "x", 3)])
    m.sort(2)
    assert m.rowCount() == 2


def test_real_action_and_cad_visibility_restored(qt_widgets):
    import vtk

    s, _, _, _ = model()
    h = host(s)
    renderer = vtk.vtkRenderer()
    a = vtk.vtkActor()
    b = vtk.vtkActor()
    b.SetVisibility(False)
    renderer.AddActor(a)
    renderer.AddActor(b)
    h.reconstruction_cad_document_dialog = SimpleNamespace(
        viewport=SimpleNamespace(_renderer=renderer, render=lambda: None)
    )
    action = install_quality_action(h)
    action.trigger()
    d = h.reconstruction_quality_dialog
    settle(d)
    assert not a.GetVisibility() and not b.GetVisibility()
    assert d.result is not None
    d.reject()
    QApplication.processEvents()
    assert a.GetVisibility() and not b.GetVisibility()
    assert h.reconstruction_quality_dialog is None


def test_cancel_after_last_chunk_does_not_publish(qt_widgets, monkeypatch):
    from caelab_prep.ui import reconstruction_quality as ui

    s, _, _, _ = model()
    h = host(s)
    d = QualityDialog(h, enable_preview=False, auto_start=False)
    computed = Event()
    release = Event()
    original = ui.evaluate_quality

    def controlled(*args, **kwargs):
        value = original(*args, **kwargs)
        computed.set()
        assert release.wait(5)
        return value

    monkeypatch.setattr(ui, "evaluate_quality", controlled)
    try:
        d.refresh()
        assert computed.wait(5)
        d.cancel()
        release.set()
        settle(d)
        assert d.result is None
        assert "cancelled" in d.status.text()
    finally:
        release.set()
        d.reject()
        settle(d)


def test_formulation_qualified_navigation_for_same_native_ids(qt_widgets):
    from caelab_prep.reconstruction.adoption import append_generated_cards

    s, _, _, _ = model()
    append_generated_cards(
        s, ["/SH3N/1\n" + "".join(f"{v:10}" for v in (1, 1, 2, 3)) + "\n"]
    )
    h = host(s)
    d = QualityDialog(h, auto_start=False)
    d.refresh_sync()
    for row in range(2):
        d._focus([row])
        indices = d.viewport._selection_cell_indices(d.viewport._selection)
        assert len(indices) == 1
        ref = d.viewport._selection["refs"][0]
        assert ref["formulation"] == d.result.cells[row]["formulation"]
    d.reject()


def test_volume_outer_faces_and_empty_scope(qt_widgets):
    from caelab_prep.reconstruction.adoption import adopt_generated_mesh

    s, mat, prop, _ = model(solid=True)
    # Two adjacent standard-positive tetrahedra share one face: six exterior faces.
    h = host(s)
    d = QualityDialog(h, auto_start=False)
    d.dimension.blockSignals(True)
    d.dimension.setCurrentIndex(1)
    d.dimension.blockSignals(False)
    d._populate_metrics()
    r = d.refresh_sync()
    snap = r.snapshot
    view = snap.view
    coords = np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, -1]])
    snap.view = {
        **view,
        "node_ids": [1, 2, 3, 4, 5],
        "points": coords,
        "cells": [
            dict(id=1, type="tetra", nodes=[1, 2, 3, 4], part_id=1, resource_id="test"),
            dict(id=2, type="tetra", nodes=[1, 3, 2, 5], part_id=1, resource_id="test"),
        ],
        "node_resources": {},
    }
    d._accept(evaluate_quality(snap))
    poly = next(iter(d.viewport._part_data.values()))
    assert poly.GetNumberOfCells() == 6
    d.dimension.blockSignals(True)
    d.dimension.setCurrentIndex(0)
    d.dimension.blockSignals(False)
    d._populate_metrics()
    d.refresh_sync()
    assert d.model.rowCount() == 0
    d.focus_worst()
    assert "No applicable" in d.status.text()
    d.reject()


from caelab_prep.ui.reference_profiles import PROFILES


@pytest.mark.parametrize("profile", [None, *PROFILES])
def test_every_real_host_profile_opens_quality_action(profile, qt_widgets):
    from caelab_prep.ui.main_window import MainWindow

    s, _, _, _ = model()
    window = MainWindow(s, enable_viewport=False, presentation=profile)
    window._allow_close = True
    window.reconstruction_quality_action.trigger()
    dialog = window.reconstruction_quality_dialog
    settle(dialog)
    assert dialog.result is not None
    assert dialog.model.rowCount() == 1
    assert (
        window.reconstruction_quality_action in window.command_menus["Mesh"].actions()
    )
    dialog.reject()
    QApplication.processEvents()
    window.close()
    QApplication.processEvents()
