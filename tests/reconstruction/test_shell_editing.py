import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.shell_editing import *
from caelab_prep.reconstruction.shell_session import ShellEdit
from caelab_prep.radioss.modeling import material_block, shell_block, solid_block


def opened(tmp_path, *, groups=False, state=False):
    mesh = "/NODE\r\n" + "".join(
        f"{n:10d}{x:20g}{y:20g}{0:20g}\r\n"
        for n, (x, y) in enumerate(
            [
                (0, 0),
                (1, 0),
                (1, 1),
                (0, 1),
                (2, 0),
                (2, 1),
                (4, 0),
                (5, 0),
                (5, 1),
                (4, 1),
            ],
            1,
        )
    )
    mesh += (
        "# preserve mesh note\r\n/SHELL/1\r\n"
        + "".join(f"{n:10d}" for n in (10, 1, 2, 3, 4))
        + "\r\n# after quad\r\n/SH3N/1\r\n"
        + "".join(f"{n:10d}" for n in (11, 2, 5, 3))
        + "\r\n"
        + "".join(f"{n:10d}" for n in (12, 5, 3, 6))
        + "\r\n"
    )
    other = "/SHELL/1\n" + "".join(f"{n:10d}" for n in (40, 7, 8, 9, 10)) + "\n"
    if groups:
        other += (
            "/GRSH3N/SH3N/7\nTriangles\n"
            + "".join(f"{n:10d}" for n in (11, 12))
            + "\n# group comment\n"
        )
    name = "mesh.sta" if state else "mesh.inc"
    (tmp_path / name).write_bytes(mesh.encode())
    (tmp_path / "other.inc").write_text(other)
    text = (
        "/BEGIN\nShell edits\n      2026         0\n"
        + f'{"Mg":>20}{"mm":>20}{"s":>20}\n' * 2
    )
    text += (
        material_block(1, "steel", 7.8e-9, 210000, 0.3)
        + shell_block(1, "shell", 1)
        + "/PART/1\nPanel\n"
        + f"{1:10d}{1:10d}{0:10d}\n"
    )
    (tmp_path / "model.rad").write_text(
        text + f"#include {name}\n#include other.inc\n/END\n"
    )
    s = PrepSession()
    s.open_rad(tmp_path / "model.rad")
    return s


def mesh(s):
    return {c["id"]: tuple(c["nodes"]) for c in s.mesh_view()["cells"]}


def test_numeric_original_quad_cut_reference():
    data = json.loads(
        (Path(__file__).parent / "fixtures/editing-numeric-reference.json").read_text()
    )
    for row in data["quad_cut"]:
        actual = split_quads(row["points"], np.array([[0, 1, 2, 3]]))
        for a, b in zip(actual, row["result"]):
            np.testing.assert_allclose(a, b, rtol=1e-12, atol=1e-12)
    for row in data["connector_counts"]:
        assert connector_node_count(row["length"], row["size"]) == row["n"]
    for row in data["paths"]:
        if row["choose_orientation"].get("error"):
            with pytest.raises(ValueError):
                path_orientation(row["first"], row["second"])
        else:
            assert (
                path_orientation(row["first"], row["second"])
                == row["choose_orientation"]["reverse"]
            )


def test_fill_boundary_and_fan_and_path():
    a = np.array([[0.0, 0, 0], [1, 0, 0], [2, 0, 0]])
    b = np.array([[0.0, 2, 0], [1, 2, 0], [2, 2, 0]])
    xyz, t, info = fill_paths(a, b, size=0.7)
    np.testing.assert_array_equal(xyz[:6], np.vstack((a, b)))
    assert len(t) > 4 and info["flip_second"]
    area = sum(
        np.linalg.norm(np.cross(xyz[c[1]] - xyz[c[0]], xyz[c[2]] - xyz[c[0]])) / 2
        for c in t
    )
    assert area == pytest.approx(4)
    xyz, t, _ = fill_paths([[0, 0, 0]], [[2, -1, 0], [2, 0, 0], [2, 1, 0]], size=1)
    assert len(t) > 0
    with pytest.raises(ValueError):
        fill_paths(a, b, size=1, flip_second=False)
    assert expand_edge_path(
        [1, 3],
        [(1, 2, 3, 4)],
        {1: (0, 0, 0), 2: (1, 0, 0), 3: (2, 0, 0), 4: (0, 10, 0)},
    ) == (1, 2, 3)


def test_native_split_single_undo_save_reopen(tmp_path):
    s = opened(tmp_path)
    before = {r.id: r.render() for r in s._deck_resources()}
    original = mesh(s)
    rev = s.document.revision
    op = ShellEdit(s)
    candidate = op.prepare_split([10], corner=1)
    assert (
        candidate.admissible and candidate.new_ids == (41, 42) and mesh(s) == original
    )
    events = []
    s.subscribe(events.append)
    op.commit(candidate)
    assert len(events) == 1 and s.document.revision == rev + 1
    assert mesh(s)[41] == (1, 2, 3) and mesh(s)[42] == (1, 3, 4) and 10 not in mesh(s)
    assert any(
        b"# preserve mesh note\r\n" in r.render() and b"# after quad\r\n" in r.render()
        for r in s._deck_resources()
    )
    project = tmp_path / "split.caeprep"
    s.save_project(project)
    reopened = PrepSession()
    reopened.open_project(project)
    assert mesh(reopened) == mesh(s)
    out = tmp_path / "export" / "out.rad"
    s.export_rad(out)
    reopened.open_rad(out)
    assert mesh(reopened) == mesh(s)
    s.undo()
    assert (
        mesh(s) == original
        and {r.id: r.render() for r in s._deck_resources()} == before
    )
    s.redo()
    assert 41 in mesh(s)


def test_combine_and_normals_component_scope(tmp_path):
    s = opened(tmp_path)
    op = ShellEdit(s)
    c = op.prepare_combine([11, 12])
    assert c.admissible
    op.commit(c)
    assert len(mesh(s)[41]) == 4
    s.undo()
    original = mesh(s)
    op = ShellEdit(s)
    c = op.prepare_normals([10])
    assert c.cells[40] == original[40]
    op.commit(c)
    assert mesh(s)[12] != (5, 3, 6)
    s.undo()
    assert mesh(s) == original


def test_group_family_migration_and_delete_cleanup(tmp_path):
    s = opened(tmp_path, groups=True)
    before = mesh(s)
    op = ShellEdit(s)
    c = op.prepare_combine([11, 12])
    assert c.admissible, c.blocked
    op.commit(c)
    created = next(
        x for x in s.list_cards() if x["keyword"].startswith("/GRSHEL/SHEL/")
    )
    assert "        41" in s.card_text(created["id"])
    old = next(x for x in s.list_cards() if x["keyword"].startswith("/GRSH3N"))
    assert "# group comment" in s.card_text(
        old["id"]
    ) and "        11" not in s.card_text(old["id"])
    s.undo()
    assert mesh(s) == before
    op = ShellEdit(s)
    c = op.prepare_delete([11, 12], delete_orphans=True)
    assert c.admissible, c.blocked
    op.commit(c)
    assert 11 not in mesh(s) and 12 not in mesh(s)
    assert 5 not in s.mesh_view()["node_ids"] and 6 not in s.mesh_view()["node_ids"]
    group = next(x for x in s.list_cards() if x["keyword"].startswith("/GRSH3N"))
    assert "# group comment" in s.card_text(group["id"])
    s.undo()
    assert mesh(s) == before


def test_state_and_stale_block_without_mutation(tmp_path):
    s = opened(tmp_path, state=True)
    op = ShellEdit(s)
    c = op.prepare_split([10])
    assert not c.admissible
    with pytest.raises(Exception):
        op.commit(c)
    s = opened(tmp_path)
    op = ShellEdit(s)
    c = op.prepare_split([10])
    s.create_curve("other", [(0, 0), (1, 1)])
    with pytest.raises(Exception):
        op.commit(c)


def test_fill_session_shares_existing_boundary_ids(tmp_path):
    s = opened(tmp_path)
    op = ShellEdit(s)
    before = mesh(s)
    c = op.prepare_fill([5, 6], [7, 10], part_id=1, size=0.6)
    assert c.admissible, c.blocked
    originalpoints = dict(zip(s.mesh_view()["node_ids"], s.mesh_view()["points"]))
    op.commit(c)
    assert len(mesh(s)) > len(before)
    current = dict(zip(s.mesh_view()["node_ids"], s.mesh_view()["points"]))
    assert all(current[n] == p for n, p in originalpoints.items())
    s.undo()
    assert mesh(s) == before


def test_numeric_invalid_connectivity_and_normals_branches():
    with pytest.raises(ValueError):
        split_quads([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.array([[0, 1, 2, 2]]))
    cells = {1: (1, 2, 3), 2: (1, 2, 4), 3: (2, 1, 5), 4: (11, 12, 13)}
    result, branches = consistent_normals(cells, seeds=(1,))
    assert branches == [(1, 2)] and result == cells
    with pytest.raises(ValueError):
        combine_triangles(
            (0, 1, 2), (0, 2, 3), [[0, 0, 0], [1, 1, 0], [0, 1, 0], [1, 0, 0]]
        )


def test_long_locked_edges_terminate_and_mixed_gap_keeps_boundary():
    first = np.array([[0.0, 0, 0], [2, 0, 0]])
    second = np.array([[0.0, 2, 0], [2, 2, 0]])
    xyz, blocks, info = mesh_gap(first, second, size=0.1)
    np.testing.assert_array_equal(xyz[:4], np.vstack((first, second)))
    assert len(blocks.get("quad", ())) > 0
    triangles = list(blocks.get("triangle", ()))
    for a, b, c, d in blocks.get("quad", ()):
        triangles.extend(([a, b, c], [a, c, d]))
    area = sum(
        np.linalg.norm(np.cross(xyz[c[1]] - xyz[c[0]], xyz[c[2]] - xyz[c[0]])) / 2
        for c in triangles
    )
    assert area == pytest.approx(4, abs=1e-11)


@pytest.mark.usefixtures("qt_widgets")
def test_qt_real_preview_apply_cancel_and_backface(tmp_path, qt_widgets):
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_shells import ShellEditDialog

    s = opened(tmp_path)
    w = MainWindow(s, enable_viewport=False)
    d = ShellEditDialog(w, enable_preview=True)
    d.show()
    qt_widgets.processEvents()
    before = mesh(s)
    d.mode.setCurrentIndex(d.mode.findData("split"))
    d.elements.setText("10")
    d.corner.setValue(1)
    d.preview_button.click()
    assert d.candidate is not None, d.status.text()
    assert d.viewport._actor.GetMapper() is not None and mesh(s) == before
    d.cancel_button.click()
    assert d.candidate is None and d.elements.text() == "10" and mesh(s) == before
    d.preview_button.click()
    d.apply_button.click()
    assert 41 in mesh(s), d.status.text()
    s.undo()
    assert mesh(s) == before
    d.mode.setCurrentIndex(d.mode.findData("normals"))
    d.elements.setText("10")
    d.preview_button.click()
    assert d.viewport._actor.GetBackfaceProperty() is not None
    color = d.viewport._actor.GetBackfaceProperty().GetColor()
    assert color[0] == 1 and color[1] > 0.8
    d.apply_button.click()
    assert mesh(s)[12] != (5, 3, 6), d.status.text()
    s.undo()
    assert mesh(s) == before
    d.mode.setCurrentIndex(d.mode.findData("fill"))
    d.first.setText("5 6")
    d.second.setText("7 10")
    d.size.setValue(0.7)
    d.preview_button.click()
    assert d.candidate is not None and d.candidate.admissible, d.status.text()
    assert d.viewport._actor.GetBackfaceProperty() is None
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QPoint, Qt

    def connector_midpoint():
        a, b = d._connector_screen_segments()[0]
        return QPoint(round((a[0] + b[0]) / 2), round((a[1] + b[1]) / 2))

    count = d.candidate.geometry_info["connector_counts"][0]
    QTest.mouseClick(d.viewport._widget, Qt.LeftButton, pos=connector_midpoint())
    assert d.candidate.geometry_info["connector_counts"][0] == count + 1
    QTest.mouseClick(d.viewport._widget, Qt.RightButton, pos=connector_midpoint())
    assert d.candidate.geometry_info["connector_counts"][0] == count
    start = connector_midpoint()
    QTest.mousePress(d.viewport._widget, Qt.LeftButton, pos=start)
    QTest.mouseMove(d.viewport._widget, start + QPoint(32, 0))
    QTest.mouseRelease(d.viewport._widget, Qt.LeftButton, pos=start + QPoint(32, 0))
    assert d.candidate.geometry_info["connector_counts"][0] == count + 2
    assert mesh(s) == before
    d.apply_button.click()
    assert len(mesh(s)) > len(before), d.status.text()
    s.undo()
    assert mesh(s) == before
    d.close()
    assert not d.viewport._initialized
    w.close()
    qt_widgets.processEvents()


def test_group_surface_contact_and_node_set_materialization(tmp_path):
    s = opened(tmp_path, groups=True)
    # Both derived entities live in another source resource than the shells.
    from caelab_prep.reconstruction.adoption import append_generated_cards

    append_generated_cards(
        s,
        [
            "/SURF/GRSH3N/19\nContact patch\n" + f"{-7:10d}\n# preserve surface note\n",
            "/GRNOD/GRSH3N/20\nConstrained patch nodes\n" + f"{7:10d}\n",
            "/GRNOD/NODE/21\nContact secondary\n" + f"{1:10d}{4:10d}\n",
        ],
    )
    from caelab_prep.reconstruction.shell_targets import resolve_surface

    old_surface = next(x for x in s.list_cards() if x["keyword"] == "/SURF/GRSH3N/19")
    secondary = next(x for x in s.list_cards() if x["keyword"] == "/GRNOD/NODE/21")
    contact = s.create_contact("Real contact", secondary["id"], old_surface["id"], 0.1)
    original = {r.id: r.render() for r in s._deck_resources()}
    old_target = resolve_surface(s, old_surface["id"])
    assert old_target["segments"] == ((2, 3, 5), (5, 6, 3))
    assert {r.local_id for r in old_target["element_refs"]} == {11, 12}
    op = ShellEdit(s)
    c = op.prepare_combine([11, 12])
    assert c.admissible, c.blocked
    op.commit(c)
    surface = next(x for x in s.list_cards() if x["keyword"] == "/SURF/SEG/19")
    text = s.card_text(surface["id"])
    assert "# preserve surface note" in text
    rows = [
        line
        for line in text.splitlines()[2:]
        if line.strip() and not line.startswith("#")
    ]
    assert tuple(int(rows[0][i : i + 10]) for i in range(10, 50, 10)) == (2, 3, 6, 5)
    target = resolve_surface(s, surface["id"])
    assert target["native_id"] == 19 and target["segments"] == ((2, 3, 6, 5),)
    assert [r.local_id for r in target["refs"]] == [41]
    assert s.condition_values(contact["card_id"])["main_surface_id"] == surface["id"]
    chosen = s.select_condition_target(contact["card_id"], "main_elements")
    assert chosen["surface_segments"] == ((2, 3, 6, 5),) and chosen["ids"] == [41]
    s.set_condition_values(contact["card_id"], {"friction": 0.2})
    s.undo()
    group = next(x for x in s.list_cards() if x["keyword"] == "/GRNOD/NODE/20")
    assert {int(x) for x in s.card_text(group["id"]).splitlines()[-1].split()} == {
        2,
        3,
        5,
        6,
    }
    s.undo()
    assert {r.id: r.render() for r in s._deck_resources()} == original


def test_surface_segments_optional_id_triangle_and_exact_selection(tmp_path):
    from caelab_prep.reconstruction.adoption import append_generated_cards
    from caelab_prep.reconstruction.shell_targets import resolve_surface

    s = opened(tmp_path)
    append_generated_cards(
        s,
        [
            "/SURF/SEG/100\nExplicit triangular subface\n"
            + " " * 10
            + f"{1:10d}{2:10d}{3:10d}\n",
            "/SURF/SEG/101\nPasted quad with angle/thickness\n"
            + "".join(f"{v:10d}" for v in (10, 1, 2, 3, 4))
            + " " * 10
            + f"{15:20g}{.75:20g}\n",
            "/SURF/PART/102\nReversed part\n" + f"{-1:10d}\n",
            "/SURF/SEG/103\n2D boundary\n" + " " * 10 + f"{1:10d}{2:10d}\n",
        ],
    )
    targets = {
        item["keyword"]: resolve_surface(s, item["id"])
        for item in s.list_cards()
        if item["keyword"].startswith("/SURF/")
    }
    partial = targets["/SURF/SEG/100"]
    assert partial["kind"] == "node" and not partial["element_refs"]
    assert partial["segments"] == ((1, 2, 3),)
    assert {r.local_id for r in partial["refs"]} == {1, 2, 3}
    assert targets["/SURF/SEG/101"]["refs"][0].local_id == 10
    assert (1, 4, 3, 2) in targets["/SURF/PART/102"]["segments"]
    assert targets["/SURF/SEG/103"]["segments"] == ((1, 2),)


def test_surface_missing_node_rejected_and_native_refs_unchanged(tmp_path):
    from caelab_prep.reconstruction.adoption import append_generated_cards
    from caelab_prep.reconstruction.shell_targets import resolve_surface
    from caelab_prep.cae_core import PrepError

    s = opened(tmp_path)
    append_generated_cards(
        s, ["/SURF/SEG/100\nMissing node\n" + f"{1:10d}{1:10d}{2:10d}{9999:10d}\n"]
    )
    card = next(item for item in s.list_cards() if item["keyword"] == "/SURF/SEG/100")
    before = {r.id: r.render() for r in s._deck_resources()}
    with pytest.raises(PrepError, match="missing"):
        resolve_surface(s, card["id"])
    assert {r.id: r.render() for r in s._deck_resources()} == before


def test_qt_explicit_contact_surface_highlights_only_its_segments(tmp_path, qt_widgets):
    from caelab_prep.reconstruction.adoption import append_generated_cards
    from caelab_prep.ui.main_window import MainWindow

    s = opened(tmp_path)
    append_generated_cards(
        s, ["/SURF/SEG/100\nPart of a quad\n" + f"{0:10d}{1:10d}{2:10d}{3:10d}\n"]
    )
    s.save_project(tmp_path / "surface.caeprep")
    card = next(item for item in s.list_cards() if item["keyword"] == "/SURF/SEG/100")
    host = MainWindow(session=s, enable_viewport=True)
    host.show()
    qt_widgets.processEvents()

    selected = s.select_condition_target(card["id"], "elements")
    host.viewport.set_selection(selected)
    mapper = host.viewport._highlight.GetMapper()
    actual = mapper.GetInput()
    assert actual.GetNumberOfCells() == 1 and actual.GetCell(0).GetNumberOfPoints() == 3
    assert selected["kind"] == "node" and set(selected["ids"]) == {1, 2, 3}
    assert host.viewport._highlight.GetVisibility()
    host.close()
    qt_widgets.processEvents()


def test_duplicate_numeric_ids_across_shell_families_are_qualified(tmp_path):
    from caelab_prep.reconstruction.adoption import append_generated_cards
    from caelab_prep.cae_core import PrepError
    from caelab_prep.ui.reconstruction_shells import ShellEditDialog

    s = opened(tmp_path)
    append_generated_cards(
        s,
        [
            "/SH3N/1\n" + "".join(f"{n:10d}" for n in (10, 7, 8, 9)) + "\n",
            "/GRSH3N/SH3N/30\nKeep triangle ten\n" + f"{10:10d}\n",
            "/GRSHEL/SHEL/31\nSplit shell ten\n" + f"{10:10d}\n",
            "/SURF/GRSH3N/32\nUntouched triangle surface\n" + f"{30:10d}\n",
        ],
    )
    before = {r.id: r.render() for r in s._deck_resources()}
    service = ShellEdit(s)
    with pytest.raises(PrepError, match="native family"):
        service.prepare_split([10])
    selected = ShellEditDialog.element_ids("SHELL:10")
    c = service.prepare_split(selected, corner=1)
    assert c.admissible, c.blocked
    service.commit(c)
    ten = [cell for cell in s.mesh_view()["cells"] if cell["id"] == 10]
    assert len(ten) == 1 and ten[0]["formulation"] == "SH3N"
    group = next(row for row in s.list_cards() if row["keyword"] == "/GRSH3N/SH3N/30")
    assert int(s.card_text(group["id"]).splitlines()[2]) == 10
    assert any(row["keyword"] == "/SURF/GRSH3N/32" for row in s.list_cards())
    s.undo()
    assert {r.id: r.render() for r in s._deck_resources()} == before
    service = ShellEdit(s)
    c = service.prepare_delete([("SHELL", 10), ("SH3N", 10)], delete_orphans=False)
    assert c.admissible, c.blocked
    service.commit(c)
    assert not any(cell["id"] == 10 for cell in s.mesh_view()["cells"])


def test_partial_combine_group_membership_is_explicit_blocker(tmp_path):
    s = opened(tmp_path, groups=True)
    group = next(x for x in s.list_cards() if x["keyword"].startswith("/GRSH3N"))
    r = s._find_card(group["id"])
    text = s.card_text(group["id"]).replace(f"{11:10d}{12:10d}", f"{11:10d}")
    s.dispatcher.execute(
        r.id, r.replaced_state(group["id"], text), "fixture", kind="structure"
    )
    op = ShellEdit(s)
    c = op.prepare_combine([11, 12])
    assert not c.admissible
    assert any("enlarge" in row["reason"] for row in c.blocked)


def test_malformed_native_reference_does_not_escape_topology_gate(tmp_path):
    s = opened(tmp_path, groups=True)
    group = next(x for x in s.list_cards() if x["keyword"].startswith("/GRSH3N"))
    owner = s._find_card(group["id"])
    text = s.card_text(group["id"]).replace(f"{11:10d}", f"{'11x':>10}")
    s.dispatcher.execute(
        owner.id,
        owner.replaced_state(group["id"], text),
        "Malformed input fixture",
        kind="structure",
    )
    operation = ShellEdit(s)
    before = {r.id: r.render() for r in s._deck_resources()}
    candidate = operation.prepare_combine([11, 12])
    assert not candidate.admissible
    assert any(
        "malformed native reference" in item["reason"] for item in candidate.blocked
    )
    assert {r.id: r.render() for r in s._deck_resources()} == before


def test_shell_angle_and_thickness_columns_survive_family_change(tmp_path):
    s = opened(tmp_path)
    record = ShellEdit(s).records[10]
    resource = s.document.resources[record.resource_id]
    text = s.card_text(record.card_id)
    rows = text.splitlines(keepends=True)
    index = next(i for i, row in enumerate(rows) if row[:10].strip() == "10")
    rows[index] = rows[index].rstrip("\r\n").ljust(60) + f"{32.5:20g}{.75:20g}\r\n"
    s.dispatcher.execute(
        resource.id,
        resource.replaced_state(record.card_id, "".join(rows)),
        "fixture",
        kind="structure",
    )
    operation = ShellEdit(s)
    candidate = operation.prepare_split([10], corner=1)
    operation.commit(candidate)
    for resource in s._deck_resources():
        for row in resource.render().decode().splitlines():
            if row[:10].strip() in ("41", "42"):
                assert float(row[60:80]) == 32.5 and float(row[80:100]) == 0.75


def test_collapsed_shell_native_repeat_and_plane_solid_families(tmp_path):
    s = opened(tmp_path)
    op = ShellEdit(s)
    record = op.records[10]
    r = s.document.resources[record.resource_id]
    text = s.card_text(record.card_id).replace(
        "".join(f"{n:10d}" for n in (10, 1, 2, 3, 4)),
        "".join(f"{n:10d}" for n in (10, 1, 2, 3, 3)),
    )
    s.dispatcher.execute(
        r.id, r.replaced_state(record.card_id, text), "fixture", kind="structure"
    )
    op = ShellEdit(s)
    assert op.records[10].nodes == (1, 2, 3)
    c = op.prepare_normals([10], propagate=False)
    op.commit(c)
    assert mesh(s)[10] == (1, 3, 2, 2)
    s.undo()
    # A separate plane-solid quad must split into plane-solid triangles.
    r = s.document.resources[record.resource_id]
    old = s.card_text(record.card_id)
    state = r.deleted_state(record.card_id)
    r_copy = __import__("copy").copy(r)
    r_copy.restore(state)
    state, _ = r_copy.inserted_state(
        old.replace("/SHELL/1", "/QUAD/1").replace(
            "".join(f"{n:10d}" for n in (10, 1, 2, 3, 3)),
            "".join(f"{n:10d}" for n in (10, 1, 2, 3, 4)),
        )
    )
    s.dispatcher.execute(r.id, state, "fixture", kind="structure")
    from caelab_prep.reconstruction.adoption import append_generated_cards

    append_generated_cards(
        s,
        [
            "/GRQUAD/QUAD/55\nPlane quad group\n"
            + f"{10:10d}\n# keep plane group comment\n"
        ],
    )
    op = ShellEdit(s)
    c = op.prepare_split([10])
    assert c.admissible, c.blocked
    op.commit(c)
    assert any(card["keyword"] == "/TRIA/1" for card in s.list_cards())
    group = next(
        card for card in s.list_cards() if card["keyword"] == "/GRTRIA/TRIA/56"
    )
    assert {int(v) for v in s.card_text(group["id"]).splitlines()[2].split()} == set(
        c.new_ids
    )
    operation = ShellEdit(s)
    combined = operation.prepare_combine(list(c.new_ids))
    assert combined.admissible, combined.blocked
    operation.commit(combined)
    assert any(card["keyword"] == "/GRQUAD/QUAD/57" for card in s.list_cards())


def test_delete_part_cascade_preserves_empty_groups_and_one_undo(tmp_path):
    s = opened(tmp_path, groups=True)
    from caelab_prep.reconstruction.adoption import append_generated_cards

    append_generated_cards(
        s,
        [
            "/GRPART/PART/50\nParts\n" + f"{1:10d}\n",
            "/SURF/PART/51\nPart surface\n" + f"{1:10d}\n",
        ],
    )
    original = {r.id: r.render() for r in s._deck_resources()}
    op = ShellEdit(s)
    c = op.prepare_delete(part_ids=[1])
    assert c.admissible, c.blocked
    op.commit(c)
    assert not mesh(s) and not any(x["keyword"] == "/PART/1" for x in s.list_cards())
    assert any(x["keyword"] == "/GRPART/PART/50" for x in s.list_cards())
    assert not s.mesh_view()["node_ids"]
    s.undo()
    assert {r.id: r.render() for r in s._deck_resources()} == original


@pytest.mark.usefixtures("qt_widgets")
def test_qt_capture_order_and_backside_overlay_restoration(tmp_path, qt_widgets):
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_shells import ShellEditDialog
    from caelab_prep.ui.viewport import pick_candidate

    s = opened(tmp_path)
    w = MainWindow(s, enable_viewport=True)
    w.show()
    qt_widgets.processEvents()
    original_property = w.viewport._actor.GetBackfaceProperty()
    old_pick = w.viewport._pick_mode
    d = ShellEditDialog(w, enable_preview=False)
    d.show()
    d.mode.setCurrentIndex(d.mode.findData("fill"))
    d.pick_target.setCurrentIndex(d.pick_target.findData("first"))
    for identifier in (6, 5):
        owner = s.mesh_view()["node_resources"][identifier][0]
        w.viewport.entityPicked.emit(
            pick_candidate(w.viewport._projection_stamp, "node", identifier, owner)
        )
    assert d.first.text() == "6 5"
    d.mode.setCurrentIndex(d.mode.findData("normals"))
    assert d._backside_actor is not None
    assert d._backside_actor.GetProperty().GetFrontfaceCulling()
    assert w.viewport._actor.GetBackfaceProperty() is original_property
    d.close()
    qt_widgets.processEvents()
    assert d._backside_actor is None and w.viewport._pick_mode == old_pick
    w.close()
    qt_widgets.processEvents()


def test_other_native_element_family_same_number_preserves_node_support(tmp_path):
    s = opened(tmp_path)
    from caelab_prep.reconstruction.adoption import append_generated_cards

    # A native solid may share a number with a shell; it is not being deleted.
    append_generated_cards(
        s,
        [
            solid_block(2, "solid"),
            "/PART/2\nSolid\n" + f"{2:10d}{1:10d}{0:10d}\n",
            "/TETRA4/2\n" + "".join(f"{n:10d}" for n in (11, 2, 5, 6, 7)) + "\n",
            "/GRBRIC/BRIC/61\nSolid selection\n" + f"{11:10d}\n",
        ],
    )
    op = ShellEdit(s)
    c = op.prepare_delete([11, 12])
    assert c.admissible, c.blocked
    op.commit(c)
    assert 5 in s.mesh_view()["node_ids"] and 6 in s.mesh_view()["node_ids"]
    group = next(x for x in s.list_cards() if x["keyword"] == "/GRBRIC/BRIC/61")
    assert f"{11:10d}" in s.card_text(group["id"])
    solids = [c for c in s.mesh_view()["cells"] if c["formulation"] == "TETRA4"]
    assert len(solids) == 1 and solids[0]["nodes"] == (2, 5, 6, 7)
