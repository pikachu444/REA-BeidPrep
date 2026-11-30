import pytest
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import (
    adopt_generated_mesh,
    append_generated_cards,
)
from caelab_prep.reconstruction.files.append import plan_append, apply_append
from caelab_prep.reconstruction.files.native import declare_units


def make_model(name):
    s = PrepSession()
    s.new_document(name, {"mass": "Mg", "length": "mm", "time": "s"})
    mat = s.create_material("Elastic", 1e-9, 2000, 0.3)["card_id"]
    prop = s.create_solid_property("Solid")["card_id"]
    adopt_generated_mesh(
        s,
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        {"tetra": [[0, 1, 2, 3]]},
        length_unit="mm",
        material_id=mat,
        property_id=prop,
    )
    append_generated_cards(
        s, ["/GRNOD/NODE/20\nNode group\n         1         2         3\n"]
    )
    return s


def test_typed_auto_offset_references_one_undo_project_and_export(tmp_path):
    source = make_model("Incoming")
    path = tmp_path / "incoming.rad"
    source.export_rad(path)
    original_bytes = path.read_bytes()
    host = make_model("Host")
    before = host.document.tokens()
    plan = plan_append(host, path)
    assert plan.offset == 20 and host.document.tokens() == before
    result = apply_append(host, plan)
    assert len(host.mesh_view()["node_ids"]) == 8
    assert set(host.mesh_view()["node_ids"]) == {1, 2, 3, 4, 21, 22, 23, 24}
    assert sorted(list(c["nodes"]) for c in host.mesh_view()["cells"]) == [
        [1, 2, 3, 4],
        [21, 22, 23, 24],
    ]
    changed = host.document.tokens()
    host.undo()
    assert host.document.tokens() == before
    host.redo()
    assert host.document.tokens() == changed
    project = tmp_path / "appended.caeprep"
    host.save_project(project)
    r = PrepSession()
    r.open_project(project)
    output = tmp_path / "out/appended.rad"
    r.export_rad(output)
    text = output.read_text()
    assert "/GRNOD/NODE/40" in text and "/PART/21" in text
    assert len(r.mesh_view()["cells"]) == 2
    assert path.read_bytes() == original_bytes


@pytest.mark.parametrize(
    "offset,message", [(0, "collides"), (-1, "nonnegative"), (9999999999, "overflow")]
)
def test_invalid_offsets_are_atomic(tmp_path, offset, message):
    s = make_model("Source")
    path = tmp_path / "source.rad"
    s.export_rad(path)
    h = make_model("Host")
    before = h.document.tokens()
    with pytest.raises(ValueError, match=message):
        plan_append(h, path, offset=offset)
    assert h.document.tokens() == before


def test_manual_offset_stale_and_unit_mismatch(tmp_path):
    s = make_model("Source")
    path = tmp_path / "source.rad"
    s.export_rad(path)
    h = make_model("Host")
    plan = plan_append(h, path, offset=100)
    h.create_material("Another", 1e-9, 1000, 0.3)
    with pytest.raises(ValueError, match="stale"):
        apply_append(h, plan)
    declare_units(s, "kg", "m", "s")
    s.export_rad(tmp_path / "metres.rad")
    with pytest.raises(ValueError, match="equal explicitly"):
        plan_append(h, tmp_path / "metres.rad")
