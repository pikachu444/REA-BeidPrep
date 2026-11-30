from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import (
    adopt_generated_mesh,
    append_generated_cards,
)
from caelab_prep.reconstruction.fibre.storage import (
    MaterialLibrary,
    save_workflow,
    load_workflow,
    store_project_workflow,
    load_project_workflow,
)
from caelab_prep.reconstruction.fibre.mapping import OrientationMapping
from caelab_prep.reconstruction.fibre.workflow import (
    WorkflowStamp,
    solid_part,
    model_key,
)
from caelab_prep.reconstruction.fibre.export import export_fibre_model


def make_session():
    s = PrepSession()
    s.new_document("Fibre fixture", {"mass": "Mg", "length": "mm", "time": "s"})
    material = s.create_material("Existing material", 1.2e-9, 2800, 0.35)["card_id"]
    prop = s.create_solid_property("Solid")["card_id"]
    result = adopt_generated_mesh(
        s,
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 1]],
        {"tetra": [[0, 1, 2, 3], [1, 2, 3, 4]]},
        length_unit="mm",
        material_id=material,
        property_id=prop,
    )
    return s, result["part_id"]


def mapping_for(s, part, unmatched=False):
    mesh = solid_part(s, part)
    a = np.array([np.diag([0.73, 0.24, 0.03]), np.diag([0.55, 0.4, 0.05])])
    status = np.array(["accepted", "unmatched" if unmatched else "accepted"])
    if unmatched:
        a[1] = np.nan
    return OrientationMapping(
        mesh.element_ids,
        a,
        status,
        np.array([100, 101]),
        np.array(["accepted", "far" if unmatched else "accepted"]),
        1.0,
        30.0,
    )


def test_library_revision_atomic_roundtrip_and_workflow(tmp_path, fibre_material):
    library = MaterialLibrary(tmp_path / "library")
    entry = library.save(fibre_material)
    reread, ref = library.load(entry["id"])
    np.testing.assert_allclose(reread.ud_stiffness, fibre_material.ud_stiffness)
    np.testing.assert_allclose(
        reread.master.plastic_table(), fibre_material.master.plastic_table()
    )
    assert library.entries()[0]["confidence"] == "medium"
    with pytest.raises(ValueError, match="changed"):
        library.save(fibre_material, entry_id=entry["id"], expected_revision=0)
    changed = library.save(fibre_material, entry_id=entry["id"], expected_revision=1)
    assert changed["revision"] == 2
    s, part = make_session()
    mapping = mapping_for(s, part, True)
    path = tmp_path / "workflow.json"
    save_workflow(
        path,
        model_key=model_key(s),
        part_id=part,
        step=3,
        material=fibre_material,
        mapping=mapping,
        material_reference=ref,
    )
    restored = load_workflow(path, model_key=model_key(s))
    assert restored["mapping"].status.tolist() == ["accepted", "unmatched"]
    assert np.isnan(restored["mapping"].tensors[1]).all()
    with pytest.raises(ValueError, match="different model"):
        load_workflow(path, model_key="different")


def test_native_project_archive_roundtrip_undo_and_immutable_deck(
    tmp_path, fibre_material
):
    s, part = make_session()
    mapping = mapping_for(s, part, True)
    before = s.document.tokens()
    raw = [r.render() for r in s._deck_resources()]
    store_project_workflow(
        s,
        part_id=part,
        step=3,
        material=fibre_material,
        mapping=mapping,
        source_files={"source/synthetic.pat": b"synthetic original source"},
        expected_revision=s.document.revision,
    )
    assert [r.render() for r in s._deck_resources()] == raw
    saved = s.document.tokens()
    s.undo()
    assert s.document.tokens() == before
    s.redo()
    assert s.document.tokens() == saved
    path = tmp_path / "fibre.caeprep"
    s.save_project(path)
    reopened = PrepSession()
    reopened.open_project(path)
    restored = load_project_workflow(reopened)
    assert (
        restored["part_id"] == part
        and restored["source_files"]["source/synthetic.pat"]
        == b"synthetic original source"
    )
    np.testing.assert_allclose(restored["mapping"].tensors[0], mapping.tensors[0])
    assert np.isnan(restored["mapping"].tensors[1]).all()


def test_native_export_preserves_input_and_expands_signed_part_lists(
    tmp_path, fibre_material
):
    s, part = make_session()
    append_generated_cards(
        s,
        [
            f"/GRPART/PART/40\nPart set\n{part:10d}{-part:10d}{0:10d}\n",
            f"/TH/PART/41\nPart history\nDEF\n{part:10d}\n",
        ],
    )
    mapping = mapping_for(s, part)
    stamp = WorkflowStamp.capture(s)
    before = s.document.tokens()
    revision = s.document.revision
    output = tmp_path / "out" / "fibre_0000.rad"
    report = export_fibre_model(
        s, output, {part: (fibre_material, mapping)}, expected_stamp=stamp
    )
    assert s.document.tokens() == before and s.document.revision == revision
    assert report["elements"] == 2 and report["parts"][0]["groups"] == 2
    text = output.read_text()
    assert (
        "/MAT/LAW93/" in text
        and "/FAIL/ORTHBIQUAD/" in text
        and "/INIBRI/ORTHO" in text
    )
    assert len(report["expanded_lists"]) == 2
    reopened = PrepSession()
    reopened.open_rad(output)
    cells = reopened.mesh_view()["cells"]
    assert len(cells) == 2
    assert {c["part_id"] for c in cells} == set(report["part_expansion"][part])
    np.testing.assert_allclose(reopened.mesh_view()["points"], s.mesh_view()["points"])
    library_output = tmp_path / "output.caeprep"
    reopened.save_project(library_output)
    third = PrepSession()
    third.open_project(library_output)
    assert len(third.mesh_view()["cells"]) == 2


def test_unmatched_keeps_existing_part_material_and_stale_refused(
    tmp_path, fibre_material
):
    s, part = make_session()
    mapping = mapping_for(s, part, True)
    report = export_fibre_model(
        s, tmp_path / "fibre.rad", {part: (fibre_material, mapping)}
    )
    reread = PrepSession()
    reread.open_rad(tmp_path / "fibre.rad")
    assert {c["part_id"] for c in reread.mesh_view()["cells"]} == {
        part,
        *report["part_expansion"][part],
    }
    stamp = WorkflowStamp.capture(s)
    s.create_material("changed", 1e-9, 1000, 0.3)
    with pytest.raises(ValueError, match="changed"):
        export_fibre_model(
            s,
            tmp_path / "stale.rad",
            {part: (fibre_material, mapping)},
            expected_stamp=stamp,
        )
    assert not (tmp_path / "stale.rad").exists()


@pytest.mark.parametrize("family", ["tetra10", "hexahedron"])
def test_full_solid_connectivity_and_axes_survive_fibre_export(
    tmp_path, fibre_material, family
):
    s = PrepSession()
    s.new_document("Solid families", {"mass": "Mg", "length": "mm", "time": "s"})
    material = s.create_material("Original", 1.2e-9, 2800, 0.35)["card_id"]
    prop = s.create_solid_property("Solid")["card_id"]
    if family == "tetra10":
        corners = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
        points = np.vstack(
            [
                corners,
                [
                    (corners[a] + corners[b]) / 2
                    for a, b in ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
                ],
            ]
        )
    else:
        points = np.array(
            [
                [0, 0, 0],
                [1, 0, 0],
                [1, 1, 0],
                [0, 1, 0],
                [0, 0, 1],
                [1, 0, 1],
                [1, 1, 1],
                [0, 1, 1],
            ],
            float,
        )
    adopted = adopt_generated_mesh(
        s,
        points,
        {family: [list(range(len(points)))]},
        length_unit="mm",
        material_id=material,
        property_id=prop,
    )
    part = adopted["part_id"]
    mesh = solid_part(s, part)
    assert mesh.families == (family,) and len(mesh.connectivity[0]) == len(points)
    from caelab_prep.reconstruction.fibre.mapping import SolidGeometry

    geometry = SolidGeometry(mesh)
    np.testing.assert_allclose(
        geometry.centres[0],
        points[:4].mean(0) if family == "tetra10" else [0.5, 0.5, 0.5],
    )
    mapping = OrientationMapping(
        mesh.element_ids,
        np.array([np.diag([0.73, 0.24, 0.03])]),
        np.array(["accepted"]),
        np.array([100]),
        np.array(["accepted"]),
        1.0,
        30.0,
    )
    path = tmp_path / (family + ".rad")
    export_fibre_model(s, path, {part: (fibre_material, mapping)})
    reopened = PrepSession()
    reopened.open_rad(path)
    before = s.mesh_view()["cells"][0]
    after = reopened.mesh_view()["cells"][0]
    assert after["type"] == family and after["nodes"] == before["nodes"]
    axes = next(
        c
        for r in reopened._deck_resources()
        for c in r.cards
        if c.keyword == "/INIBRI/ORTHO"
    )
    resource = next(r for r in reopened._deck_resources() if axes in r.cards)
    assert int(resource.lines[axes.data[0]][20:30]) == len(points)


def test_fibre_copy_preserves_independent_engine_graph_after_reopen(
    tmp_path, fibre_material
):
    from caelab_prep.reconstruction.files.native import create_engine, graph_roots

    s, part = make_session()
    create_engine(s, "separate", 0.02)
    project = tmp_path / "native.caeprep"
    s.save_project(str(project))
    fresh = PrepSession()
    fresh.open_project(str(project))
    engine = next(r for r in graph_roots(fresh) if r["role"] == "engine")
    expected = fresh.document.resources[engine["resource_id"]].render()
    before = model_key(fresh)
    result = export_fibre_model(
        fresh,
        tmp_path / "out" / "copy_0000.rad",
        {part: (fibre_material, mapping_for(fresh, part))},
    )
    assert (tmp_path / "out" / "copy_0001.rad").read_bytes() == expected
    assert model_key(fresh) == before
    assert str(tmp_path / "out" / "copy_0001.rad") in result["files"]
