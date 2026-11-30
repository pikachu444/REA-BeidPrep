from threading import Event
import numpy as np
import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import adopt_generated_mesh
from caelab_prep.reconstruction.tetra_diagnostic_session import capture_surface
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_meshing import MeshingDialog

pytestmark = pytest.mark.usefixtures("qt_widgets")
X = np.array([[0., 0, 0], [1., 0, 0], [0., 1, 0], [0., 0, 1]])
T = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])


def setup(t=T, x=X, preview=False):
    s = PrepSession(); s.new_document("Surface diagnostics", {"mass": "Mg", "length": "mm", "time": "s"})
    mat = s.create_material("Steel", 7.8e-9, 210000., .3)["card_id"]
    prop = s.create_shell_property("Shell", 1.)["card_id"]
    s.create_solid_property("Solid")
    adopt_generated_mesh(s, x, {"triangle": t}, length_unit="mm", material_id=mat, property_id=prop, name="Source")
    w = MainWindow(s, enable_viewport=False); d = MeshingDialog(w, enable_preview=preview)
    d.mode.setCurrentIndex(d.mode.findData("tetra"))
    return s, w, d


def drain():
    assert QThreadPool.globalInstance().waitForDone(5000)
    QApplication.processEvents()


def test_full_issue_list_blocks_generation_and_navigation_preserves_source(qt_widgets):
    s, w, d = setup(t=T[:-1]); before = s.document.tokens()
    report = d.diagnostics.recheck_sync()
    assert not report.ready and not d.generate_button.isEnabled()
    assert d.diagnostics.issue_model.rowCount() == 1
    assert d.diagnostics.issue_model.index(0, 3).data() == "3"
    assert d.diagnostics.location_model.rowCount() == 1
    selection = d.diagnostics.selection()
    assert selection["kind"] == "node" and all(ref["resource_id"] for ref in selection["refs"])
    with pytest.raises(ValueError, match="blocking"):
        d.generate_sync()
    assert s.document.tokens() == before
    d.close()


def test_orientation_repair_is_explicit_one_undo_and_rechecked(qt_widgets):
    t = T.copy(); t[0] = t[0, [0, 2, 1]]
    s, w, d = setup(t=t); before = s.document.tokens()
    report = d.diagnostics.recheck_sync(); item = report.issues[0]
    assert item.count == 3 and item.display_count == 1 and report.ready
    assert d.diagnostics.repair_button.isEnabled()
    assert s.document.tokens() == before
    result = d.diagnostics.repair(); assert result is not None, d.status.text(); drain()
    assert d.diagnostics.current() and d.diagnostics.report.ready
    assert not d.diagnostics.report.issues
    after = s.document.tokens(); assert after != before
    s.undo(); assert s.document.tokens() == before
    QApplication.processEvents(); assert not d.diagnostics.current()
    s.redo(); assert s.document.tokens() == after
    d.close()


def test_inward_whole_body_repair_and_project_roundtrip(tmp_path, qt_widgets):
    s, w, d = setup(t=T[:, [0, 2, 1]])
    d.diagnostics.recheck_sync(); assert d.diagnostics.issue().kind == "inward"
    assert d.diagnostics.location_model.rowCount() == 0
    assert len(d.diagnostics.selection()["refs"]) == 4
    assert d.diagnostics.repair() is not None; drain()
    path = tmp_path / "repaired.caeprep"; s.save_project(path)
    r = PrepSession(); r.open_project(path)
    from caelab_prep.reconstruction.tetra_diagnostics import collect_surface_diagnostics
    snapshot = capture_surface(r)
    assert not collect_surface_diagnostics(snapshot.points, snapshot.bodies, node_ids=snapshot.node_keys).issues
    d.close()


def test_real_tetra_generation_uses_same_preflight_without_modifying_gate(qt_widgets):
    s, w, d = setup(); before = s.document.tokens()
    c = d.generate_sync()
    assert d.diagnostics.current() and d.diagnostics.report.ready
    assert len(c.blocks["tetra"]) == 1
    assert d.tetra_gate.isChecked() and s.document.tokens() == before
    d.close()


def test_async_scan_stale_result_and_close_cancellation(qt_widgets, monkeypatch):
    import caelab_prep.ui.reconstruction_tetra_diagnostics as ui
    s, w, d = setup(); entered = Event(); release = Event()
    original = ui.collect_surface_diagnostics
    def slow(*args, **kwargs):
        entered.set(); release.wait(3)
        return original(*args, **kwargs)
    monkeypatch.setattr(ui, "collect_surface_diagnostics", slow)
    d.diagnostics.recheck(); assert entered.wait(3)
    s.create_material("Changed", 7e-9, 200000, .29); QApplication.processEvents()
    release.set(); drain()
    assert not d.diagnostics.current() and not d._jobs
    entered.clear(); release.clear(); d.diagnostics.recheck(); assert entered.wait(3)
    job = d.diagnostics._job; d.close()
    assert job.cancelled.is_set() and not getattr(d, "_native_done_emitted", False)
    release.set(); drain(); QApplication.processEvents()
    assert job.completed.is_set() and not d._jobs
    d.close()


def test_selected_native_references_and_source_change(qt_widgets):
    s, w, d = setup()
    cells = s.mesh_view()["cells"]
    s.select_references("element", [{"resource_id": c["resource_id"], "entity_kind": "element", "local_id": c["id"], "formulation": c.get("formulation")} for c in cells[:3]])
    d.source.setCurrentIndex(d.source.findData("selection"))
    r = d.diagnostics.recheck_sync(); assert not r.ready
    snapshot = d.diagnostics.snapshot
    assert sum(len(b.element_ids) for b in snapshot.bodies) == 3
    assert all(isinstance(key, tuple) and key[0] for b in snapshot.bodies for key in b.element_ids)
    s.select_references("element", [{"resource_id": c["resource_id"], "entity_kind": "element", "local_id": c["id"]} for c in cells]); QApplication.processEvents()
    assert not d.diagnostics.current()
    assert d.diagnostics.recheck_sync().ready
    d.close()


def test_poor_surface_uses_native_material_timestep_and_remains_nonblocking(qt_widgets):
    x = X.copy(); x[3, 2] = .01
    s, w, d = setup(x=x)
    report = d.diagnostics.recheck_sync(); assert report.ready
    assert d.diagnostics.issue().kind == "poor_surface"
    assert "Estimated smallest surface timestep" in d.diagnostics.details.text()
    assert "panel fallback" not in d.diagnostics.details.text()
    d.close()


def test_actual_vtk_source_highlight_markers_zoom_and_stale_cleanup(qt_widgets):
    s, w, d = setup(t=T[:-1], preview=True)
    d.show(); QApplication.processEvents(); d.diagnostics.recheck_sync()
    panel = d.diagnostics
    assert len(panel._actors) == 2
    assert panel._actors[0].GetMapper().GetInput().GetNumberOfPoints() == 1
    assert d.viewport._selection["refs"] == panel.selection()["refs"]
    panel.zoom_button.click(); d.viewport._widget.GetRenderWindow().Render()
    s.create_material("Changed", 7e-9, 200000, .29); QApplication.processEvents()
    assert not panel.current() and not panel._actors
    assert not panel.repair_button.isEnabled()
    d.close()


def test_all_501_native_locations_are_reachable_by_real_qt_controls(qt_widgets):
    n = 501; unit = np.array([[0., 0, 0], [1., 0, 0], [.5, .866025403784, 0]])
    x = np.vstack([unit + [3. * i, 0, 0] for i in range(n)])
    s, w, d = setup(t=np.arange(n * 3).reshape(-1, 3), x=x)
    panel = d.diagnostics; panel.recheck_sync()
    assert panel.location_model.rowCount() == 501
    panel.place.setText("501"); panel.go_button.click()
    assert panel.location_index() == 500 and not panel.next_button.isEnabled()
    assert panel.selection()["refs"][0]["local_id"] >= 1501
    panel.previous_button.click(); assert panel.location_index() == 499
    panel.next_button.click(); assert panel.location_index() == 500
    assert panel.location_model.index(500, 0).data() == "1500.5"
    d.close()


def test_source_parts_remain_separate_bodies_for_diagnostics_and_fill_masks(qt_widgets):
    s, w, d = setup()
    cards = s.list_cards(); mat = next(c["id"] for c in cards if c["keyword"].startswith("/MAT/")); prop = next(c["id"] for c in cards if c["keyword"].startswith("/PROP/SHELL/"))
    adopt_generated_mesh(s, X + [1, 0, 0], {"triangle": T}, length_unit="mm", material_id=mat, property_id=prop, name="Touching second body")
    QApplication.processEvents(); r = d.diagnostics.recheck_sync()
    assert len(d.diagnostics.snapshot.bodies) == 2
    assert {i.kind: i.count for i in r.issues} == {"touch_unshared": 1}
    assert r.ready
    triangles, masks = d.diagnostics.snapshot.fill_boundary()
    assert len(triangles) == 8 and set(map(int, masks)) == {1, 2}
    d.close()


def test_duplicate_native_node_within_one_resource_is_not_hidden_by_projection(qt_widgets):
    from caelab_prep.reconstruction.adoption import append_generated_cards
    s, w, d = setup()
    append_generated_cards(s, ["/NODE\n" + f"{1:10d}{99:20g}{99:20g}{99:20g}\n"])
    assert s._raw_node_counts()[1] == 2
    before = s.document.tokens()
    with pytest.raises(ValueError, match="exactly one native definition"):
        d.diagnostics.recheck_sync()
    assert s.document.tokens() == before
    d.close()


def test_same_native_id_different_families_selects_only_exact_reference(qt_widgets):
    from caelab_prep.reconstruction.adoption import append_generated_cards
    s, w, d = setup()
    append_generated_cards(s, ["/SHELL/1\n" + "".join(f"{v:10d}" for v in (1, 1, 2, 3, 4)) + "\n"])
    matches = [c for c in s.mesh_view()["cells"] if c["id"] == 1]
    assert {c["formulation"] for c in matches} == {"SH3N", "SHELL"}
    tri = next(c for c in matches if c["formulation"] == "SH3N")
    s.select_references("element", [{"resource_id": tri["resource_id"], "entity_kind": "element", "local_id": 1, "formulation": "SH3N"}])
    d.source.setCurrentIndex(d.source.findData("selection")); d.diagnostics.recheck_sync()
    bodies = d.diagnostics.snapshot.bodies
    assert sum(len(b.triangles) for b in bodies) == 1 and sum(len(b.quads) for b in bodies) == 0
    assert bodies[0].element_ids[0][2] == "SH3N"
    d.close()


def test_unprojectable_source_face_is_explicit_not_dropped(qt_widgets):
    from caelab_prep.reconstruction.adoption import append_generated_cards
    s, w, d = setup()
    append_generated_cards(s, ["/SH3N/1\n" + "".join(f"{v:10d}" for v in (99, 1, 2, 999)) + "\n"])
    with pytest.raises(ValueError, match="missing_display_nodes"):
        d.diagnostics.recheck_sync()
    assert not d.diagnostics.current()
    d.close()


@pytest.mark.parametrize("outer_sign,inner_sign,visible_flips", [(1, -1, 0), (1, 1, 0), (-1, 1, 8), (-1, -1, 0)])
def test_original_cavity_winding_contract_and_safe_explicit_repair(outer_sign, inner_sign, visible_flips, qt_widgets):
    a = T if outer_sign == 1 else T[:, [0, 2, 1]]
    b = T + 4 if inner_sign == 1 else (T + 4)[:, [0, 2, 1]]
    s, w, d = setup(t=np.vstack((a, b)), x=np.vstack((4 * X, .2 * X + [.5, .5, .5])))
    before = s.document.tokens(); report = d.diagnostics.recheck_sync()
    visible = [i for i in report.issues if i.kind in {"inward", "orientation"}]
    assert sum(i.display_count for i in visible) == visible_flips
    if visible_flips:
        index = next(i for i, value in enumerate(report.issues) if value.kind == "inward")
        d.diagnostics.issue_table.selectRow(index)
        assert d.diagnostics.repair() is not None; drain()
        view = s.mesh_view(); coordinates = dict(zip(view["node_ids"], view["points"]))
        volumes = []
        for cells in (view["cells"][:4], view["cells"][4:]):
            p = np.asarray([[coordinates[n] for n in c["nodes"]] for c in cells])
            volumes.append(float(np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum() / 6))
        assert volumes[0] > 0 and volumes[1] < 0
        s.undo(); assert s.document.tokens() == before
    else:
        assert not d.diagnostics.repair_button.isEnabled() and s.document.tokens() == before
    d.close()


def test_signal_delivery_before_worker_completion_cannot_finalize_owner(qt_widgets, monkeypatch):
    from PySide6.QtTest import QTest
    import caelab_prep.ui.reconstruction_tetra_diagnostics as ui
    entered, release = Event(), Event()
    def tail(task):
        try:
            snapshot = task.snapshot
            report = ui.collect_surface_diagnostics(snapshot.points, snapshot.bodies, node_ids=snapshot.node_keys)
            task.signals.done.emit(task, report, {}, None)
            entered.set(); release.wait(5)
        finally:
            task.completed.set()
    monkeypatch.setattr(ui._Scan, "run", tail)
    s, w, d = setup(); d.diagnostics.recheck(); assert entered.wait(3)
    task = d.diagnostics._job; QApplication.processEvents()
    assert task in d._jobs and d.diagnostics.report is None
    d.close(); assert not getattr(d, "_native_done_emitted", False)
    assert not task.completed.is_set()
    release.set(); drain(); QTest.qWait(30)
    assert task.completed.is_set() and not d._jobs
    assert getattr(d, "_native_done_emitted", False)


def test_actual_tetra_generation_result_tail_cannot_release_owner_early(qt_widgets, monkeypatch):
    from PySide6.QtTest import QTest
    import caelab_prep.ui.reconstruction_meshing as ui
    entered, release = Event(), Event()
    def tail(task):
        try:
            result = task.function()  # Real isolated native tetra generation.
            task.signals.done.emit(task.token, result, None)
            entered.set(); release.wait(5)
        finally:
            task.completed.set()
    monkeypatch.setattr(ui._GenerateTask, "run", tail)
    s, w, d = setup(); d.diagnostics.recheck_sync(); d.generate()
    assert entered.wait(3); task = d._task; QApplication.processEvents()
    assert d._task is task and d.candidate is None
    d.close(); assert not getattr(d, "_native_done_emitted", False)
    release.set(); drain(); QTest.qWait(30)
    assert task.completed.is_set() and d._task is None
    assert getattr(d, "_native_done_emitted", False)


def test_original_near_coincident_thin_shell_blocks_before_any_fill(qt_widgets):
    x = X.copy(); x[3, 2] = 1e-5
    s, w, d = setup(x=x); before = s.document.tokens()
    report = d.diagnostics.recheck_sync()
    assert any(i.kind == "duplicate_node" and i.blocking for i in report.issues)
    with pytest.raises(ValueError, match="blocking"):
        d.generate_sync()
    assert s.document.tokens() == before and d.candidate is None
    d.close()
