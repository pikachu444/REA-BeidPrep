from __future__ import annotations
import numpy as np
import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import adopt_generated_mesh
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_meshing import MeshingDialog, prepare_surface

pytestmark = pytest.mark.usefixtures("qt_widgets")


def session(closed=False, height=1.):
    s = PrepSession()
    s.new_document("Native candidate", {"mass": "Mg", "length": "mm", "time": "s"})
    mat = s.create_material("Steel", 7.8e-9, 210000, 0.3)["card_id"]
    shell = s.create_shell_property("Shell", 1)["card_id"]
    solid = s.create_solid_property("Solid")["card_id"]
    points = (
        np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]])
        if closed
        else np.array([[0.0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]])
    )
    triangles = (
        np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
        if closed
        else np.array([[0, 1, 2], [0, 2, 3]])
    )
    if closed:
        points[3, 2] = height
    adopt_generated_mesh(
        s,
        points,
        {"triangle": triangles},
        length_unit="mm",
        material_id=mat,
        property_id=shell,
        name="Source",
    )
    return s


def test_candidate_preview_adopt_undo_redo_export_reopen(tmp_path, qt_widgets):
    s = session()
    w = MainWindow(s, enable_viewport=False)
    d = MeshingDialog(w, enable_preview=False)
    before = s.document.tokens()
    old_count = len(s.mesh_view()["cells"])
    candidate = d.generate_sync()
    assert len(candidate.blocks["quad"]) == 1 and s.document.tokens() == before
    include = d.export_to(tmp_path / "candidate.inc")
    assert "/SHELL/" in include.read_text()
    result = d.adopt()
    assert result is not None, d.status.text()
    assert len(s.mesh_view()["cells"]) == old_count + 1
    after = s.document.tokens()
    s.undo()
    assert s.document.tokens() == before
    s.redo()
    assert s.document.tokens() == after
    project = tmp_path / "model.caeprep"
    s.save_project(project)
    reopened = PrepSession()
    reopened.open_project(project)
    assert len(reopened.mesh_view()["cells"]) == old_count + 1
    output = tmp_path / "complete_0000.rad"
    s.export_rad(output)
    reread = PrepSession()
    reread.open_rad(output)
    assert len(reread.mesh_view()["cells"]) == old_count + 1
    d.close()


def test_candidate_invalidation_and_stale_model(qt_widgets):
    s = session()
    w = MainWindow(s, enable_viewport=False)
    d = MeshingDialog(w, enable_preview=False)
    d.generate_sync()
    assert d.adopt_button.isEnabled()
    d.target_size.setValue(0.7)
    assert d.candidate is None and not d.adopt_button.isEnabled()
    d.generate_sync()
    s.create_material("Other", 7e-9, 200000, 0.28)
    QApplication.processEvents()
    assert not d.adopt_button.isEnabled() and d.adopt() is None
    d.generate_sync()
    d.discard()
    assert d.candidate is None
    d.close()


def test_tetra_fill_render_orientation_and_native_export(tmp_path, qt_widgets):
    s = session(closed=True)
    w = MainWindow(s, enable_viewport=False)
    d = MeshingDialog(w, enable_preview=True)
    d.show()
    QApplication.processEvents()
    d.mode.setCurrentIndex(d.mode.findData("tetra"))
    candidate = d.generate_sync()
    assert len(candidate.blocks["tetra"]) == 1
    p = candidate.points[candidate.blocks["tetra"][0]]
    assert np.linalg.det(np.array([p[1] - p[0], p[2] - p[0], p[3] - p[0]])) > 0
    assert d.viewport is not None and len(d.viewport._cells) == 1
    d.viewport._widget.GetRenderWindow().Render()
    result = d.adopt()
    assert result is not None, d.status.text()
    output = tmp_path / "tet_0000.rad"
    s.export_rad(output)
    reread = PrepSession()
    reread.open_rad(output)
    view = reread.mesh_view()
    coordinates = dict(zip(view["node_ids"], view["points"]))
    tet = next(c for c in view["cells"] if c["type"] == "tetra")
    p = np.array([coordinates[v] for v in tet["nodes"]])
    assert np.linalg.det(np.array([p[1] - p[0], p[2] - p[0], p[3] - p[0]])) > 0
    d.close()


def test_async_generation_and_discard(qt_widgets):
    s = session()
    w = MainWindow(s, enable_viewport=False)
    d = MeshingDialog(w, enable_preview=False)
    before = s.document.tokens()
    d.generate()
    assert d._task is not None
    d.discard()
    assert QThreadPool.globalInstance().waitForDone(5000)
    QApplication.processEvents()
    assert d.candidate is None and s.document.tokens() == before
    d.generate()
    assert QThreadPool.globalInstance().waitForDone(5000)
    QApplication.processEvents()
    assert d.candidate is not None, d.status.text()
    d.close()


def test_surface_source_rejects_other_elements(qt_widgets):
    s = session()
    view = s.mesh_view()
    view = {
        **view,
        "cells": [{**view["cells"][0], "type": "tetra", "nodes": view["node_ids"][:4]}],
    }
    with pytest.raises(ValueError, match="non-shell"):
        prepare_surface(view)


def test_tetra_standard_ui_preview_adopt_undo_and_export(tmp_path, qt_widgets):
    """Explicit size exercises the real public Netgen backend through Qt."""
    from caelab_prep.reconstruction.netgen_fill import _runtime
    import importlib.util
    from pathlib import Path

    executable, _, prefix = _runtime()
    if not Path(executable).is_file() or (prefix == "installed Python runtime" and importlib.util.find_spec("netgen") is None):
        pytest.skip("Public Netgen runtime is an optional external dependency")
    s = session(closed=True)
    w = MainWindow(s, enable_viewport=False)
    d = MeshingDialog(w, enable_preview=False)
    d.mode.setCurrentIndex(d.mode.findData("tetra"))
    d.target_size.setValue(.4)
    d.tetra_fewer.setChecked(True)
    before = s.document.tokens()
    candidate = d.generate_sync()
    assert "Standard Netgen" in candidate.diagnostic
    assert "explicit interior size" in d.summary.text()
    assert s.document.tokens() == before
    assert d.adopt() is not None, d.status.text()
    after = s.document.tokens()
    s.undo()
    assert s.document.tokens() == before
    s.redo()
    assert s.document.tokens() == after
    output = tmp_path / "standard_0000.rad"
    s.export_rad(output)
    reread = PrepSession()
    reread.open_rad(output)
    assert sum(c["type"] == "tetra" for c in reread.mesh_view()["cells"]) == len(candidate.blocks["tetra"])
    d.close()


def test_meshing_property_selector_matches_adoption_families(qt_widgets, monkeypatch):
    from caelab_prep.reconstruction.adoption import PROPERTY_FAMILIES_BY_DIMENSION
    s = session()
    w = MainWindow(s, enable_viewport=False)
    d = MeshingDialog(w, enable_preview=False)
    families = sorted(set().union(*PROPERTY_FAMILIES_BY_DIMENSION.values()))
    cards = [{"id":family, "keyword":f"/PROP/{family}/{i+100}", "title":family} for i, family in enumerate(families)]
    monkeypatch.setattr(s, "list_cards", lambda: cards)
    for mode, dimension in (("quad", 2), ("tetra", 3)):
        d.mode.setCurrentIndex(d.mode.findData(mode))
        d._fill_references()
        assert {d.property.itemData(i) for i in range(d.property.count())} == PROPERTY_FAMILIES_BY_DIMENSION[dimension]
    d.close()


def test_tetra_ui_fallback_discloses_failed_gate_and_preserves_model(qt_widgets):
    from caelab_prep.reconstruction.netgen_fill import _runtime
    import importlib.util
    from pathlib import Path
    executable, _, prefix = _runtime()
    if not Path(executable).is_file() or (prefix == "installed Python runtime" and importlib.util.find_spec("netgen") is None):
        pytest.skip("Public Netgen runtime is an optional external dependency")
    # Keep the quality-refusal trigger above the original near-coincident-node
    # blocking threshold; the 1e-5 case has its own diagnostic rejection test.
    s = session(closed=True, height=1e-2)
    w = MainWindow(s, enable_viewport=False)
    d = MeshingDialog(w, enable_preview=False)
    d.mode.setCurrentIndex(d.mode.findData("tetra"))
    before = s.document.tokens()
    candidate = d.generate_sync()
    assert d.tetra_gate.isChecked()
    assert "Fast fill refused" in d.summary.text()
    assert "Standard Netgen" in d.summary.text()
    assert min(value for _, _, value in candidate.qualities) < .2
    assert s.document.tokens() == before
    d.discard()
    assert s.document.tokens() == before and d.candidate is None
    d.close()


@pytest.mark.parametrize("action", ["discard", "close"])
def test_mesh_dialog_cancels_owned_volume_worker(tmp_path, qt_widgets, monkeypatch, action):
    """Cancellation exits an actual child and keeps the source document intact."""
    import sys
    import time
    from PySide6.QtTest import QTest
    from caelab_prep.reconstruction.mesh_generation import MeshGenerationService
    from caelab_prep.reconstruction.meshing_process import OwnedMeshingProcess

    marker = tmp_path / "started"
    def blocking_generation(self, request, *, cancel=None):
        code = "import pathlib,time; pathlib.Path(__import__('sys').argv[1]).write_text('started'); time.sleep(30)"
        OwnedMeshingProcess([sys.executable, "-c", code, str(marker)], cancel=cancel).run()
        pytest.fail("Cancelled worker completed as a candidate")
    monkeypatch.setattr(MeshGenerationService, "generate", blocking_generation)
    s = session()
    w = MainWindow(s, enable_viewport=False)
    d = MeshingDialog(w, enable_preview=False)
    d.show()
    before = s.document.tokens()
    d.generate()
    job = d._task
    deadline = time.monotonic() + 5
    while not marker.exists() and time.monotonic() < deadline:
        QTest.qWait(10)
    assert marker.exists()
    assert d.discard_button.text() == "Cancel generation"
    getattr(d, action)()
    assert job.cancelled.is_set()
    while d._task is not None and time.monotonic() < deadline:
        QTest.qWait(10)
    assert job.completed.is_set() and d._task is None
    assert d.candidate is None and s.document.tokens() == before
    if action == "close":
        QTest.qWait(30)
        assert d._native_done_emitted
    else:
        assert d.generate_button.isEnabled()
        assert "cancelled" in d.status.text()
        d.close()
