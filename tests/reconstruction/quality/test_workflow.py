from pathlib import Path
import sys
import numpy as np
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import adopt_generated_mesh
from caelab_prep.reconstruction.quality import *


def model(*, solid=False, length="mm", mass="Mg", time="s"):
    s = PrepSession()
    s.new_document("Quality", {"mass": mass, "length": length, "time": time})
    u = Units(mass, length, time)
    mat = s.create_material("Steel", u.density(7850), u.pressure(210e9), 0.3)["card_id"]
    prop = (
        s.create_solid_property("Solid")["card_id"]
        if solid
        else s.create_shell_property("Shell", u.length(0.001))["card_id"]
    )
    p = (
        np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]) * 0.001 / u.L
        if solid
        else np.array([[0.0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]) * 0.001 / u.L
    )
    result = adopt_generated_mesh(
        s,
        p,
        {"tetra": [[0, 1, 2, 3]]} if solid else {"quad": [[0, 1, 2, 3]]},
        length_unit=length,
        material_id=mat,
        property_id=prop,
    )
    return s, mat, prop, result


def test_document_material_units_save_reopen_and_readonly(tmp_path):
    s, mat, prop, _ = model()
    before = s.document.tokens()
    r = evaluate_quality(capture_quality(s))
    assert summary(r.overall)["quality_index"] == 100
    assert r.material_notes[0].startswith("PART 1 / LAW1")
    assert "Ishell 24" in r.material_notes[0] and "estimate" in r.material_notes[0]
    assert r.values["dt"][0] == pytest.approx(1 / np.sqrt(210000 / 7.85e-9))
    assert s.document.tokens() == before
    path = tmp_path / "inspection.caeprep"
    s.save_project(path)
    s2 = PrepSession()
    s2.open_project(path)
    np.testing.assert_array_equal(
        evaluate_quality(capture_quality(s2)).values["dt"], r.values["dt"]
    )


@pytest.mark.parametrize(
    "length,mass,time", [("m", "kg", "s"), ("mm", "kg", "ms"), ("cm", "g", "ms")]
)
def test_physical_unit_invariance(length, mass, time):
    a = evaluate_quality(capture_quality(model()[0]))
    s, _, _, _ = model(length=length, mass=mass, time=time)
    b = evaluate_quality(capture_quality(s))
    np.testing.assert_allclose(b.values["min_edge"], a.values["min_edge"])
    np.testing.assert_allclose(b.values["dt"] * b.snapshot.units.t, a.values["dt"])


def test_material_edit_affects_dt_but_not_geometry_and_void_is_grey():
    s, mat, prop, _ = model()
    a = evaluate_quality(capture_quality(s))
    s.set_field(mat, "young_modulus", 840000)
    b = evaluate_quality(capture_quality(s))
    assert b.values["dt"][0] == pytest.approx(a.values["dt"][0] / 2)
    np.testing.assert_array_equal(a.overall, b.overall)
    snap = capture_quality(s)
    snap.materials[1]["void"] = True
    r = evaluate_quality(snap)
    assert not r.applicable["dt"][0]
    assert r.metric_band("dt")[0] == 6


def test_target_timestep_mass_and_invalid_target():
    s, _, _, _ = model(solid=True)
    r = evaluate_quality(capture_quality(s, 3))
    dt = r.values["dt"][0]
    assert r.values["volume"][0] == pytest.approx(1 / 6)
    report = r.target_report(dt * 2)
    assert report["count"] == 1
    assert report["extra_mass"] == pytest.approx(7.85e-9 / 6 * 3)
    assert r.metric_band("dt", dt)[0] == 0
    assert r.metric_band("dt", np.nextafter(dt, np.inf))[0] == 5
    assert r.target_report(None)["target"] is None
    for v in (0, -1, float("nan")):
        with pytest.raises(ValueError):
            r.target_report(v)


def test_fallback_unknown_units_cancel_and_source_ambiguity():
    s, _, _, _ = model()
    snap = capture_quality(s)
    snap.materials.pop(1)
    r = evaluate_quality(snap)
    assert r.material_notes[0].startswith("Panel fallback")
    with pytest.raises(InterruptedError):
        evaluate_quality(snap, cancelled=lambda: True)
    snap.view = {**snap.view, "node_resources": {snap.view["node_ids"][0]: ["a", "b"]}}
    with pytest.raises(ValueError, match="duplicate"):
        evaluate_quality(snap)


def test_no_fixed_row_limit_and_information_not_fail():
    s, _, _, _ = model()
    snap = capture_quality(s)
    original = snap.view["cells"][0]
    cells = [{**original, "id": i + 1} for i in range(12001)]
    snap.view = {**snap.view, "cells": cells}
    r = evaluate_quality(snap)
    assert len(r.cells) == 12001
    assert len(r.rows()) == 12001
    assert r.histogram("min_edge").sum() == 0
    assert summary(r.overall)["quality_index"] == 100
    assert r.rows("min_edge", 1, 1).size == 12001


def test_material_unit_override_conversion(tmp_path):
    s, mat, _, _ = model()
    path = tmp_path / "model.rad"
    s.export_rad(path)
    text = path.read_text()
    original = s.card_text(mat)
    lines = original.splitlines()
    lines[0] = "/MAT/LAW1/1/9"
    lines[2] = f"{7850:20g}"
    lines[3] = f"{210e9:20g}{.3:20g}"
    text = text.replace(original, "\n".join(lines) + "\n").replace(
        "/END", "/UNIT/9\nSI\n" + f"{'kg':>20}{'m':>20}{'s':>20}" + "\n/END"
    )
    path.write_text(text)
    s = PrepSession()
    s.open_rad(path)
    r = evaluate_quality(capture_quality(s))
    assert r.snapshot.materials[1]["source"] == "part", r.material_notes
    assert r.values["dt"][0] == pytest.approx(1 / np.sqrt(210000 / 7.85e-9))


@pytest.mark.parametrize(
    "text,match",
    [
        ("/NODE\n" + f"{1:10}{99:20g}{99:20g}{99:20g}\n", "duplicate native node"),
        (
            "/SH3N/1\n" + "".join(f"{v:10}" for v in (2, 1, 2, 999)) + "\n",
            "missing_display_nodes",
        ),
        (
            "/SH3N/1\n" + " " * 10 + "".join(f"{v:10}" for v in (1, 2, 3)) + "\n",
            "element_display_parse",
        ),
    ],
)
def test_incomplete_or_ambiguous_native_geometry_never_gets_perfect_qi(text, match):
    from caelab_prep.reconstruction.adoption import append_generated_cards

    s, _, _, _ = model()
    append_generated_cards(s, [text])
    with pytest.raises(ValueError, match=match):
        capture_quality(s)


def test_native_shell_repeated_last_corner_is_triangle():
    from caelab_prep.reconstruction.adoption import append_generated_cards

    s, _, _, _ = model()
    append_generated_cards(
        s, ["/SHELL/1\n" + "".join(f"{v:10}" for v in (2, 1, 2, 3, 3)) + "\n"]
    )
    r = evaluate_quality(capture_quality(s))
    assert r.cells[1]["type"] == "triangle"
    assert r.cells[1]["formulation"] == "SHELL"
    assert r.values["aspect"][1] == pytest.approx(np.sqrt(2))
    assert r.values["dt"][1] == pytest.approx(
        1 / np.sqrt(2) / np.sqrt(210000 / 7.85e-9)
    )
    assert r.overall[1] != 5


def test_preview_selected_material_and_immutable_snapshot():
    from types import SimpleNamespace

    s, mat, prop, _ = model(solid=True)
    s.set_field(mat, "young_modulus", 840000)
    preview = SimpleNamespace(
        points=np.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]),
        blocks={"tetra": [[0, 1, 2, 3]]},
    )
    snap = capture_quality(
        s, 3, preview=preview, preview_material_id=mat, preview_property_id=prop
    )
    preview.points[:] = 99
    r = evaluate_quality(snap)
    expected = tetra4_metrics(
        np.array([[[0.0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]]), E=840000
    )["dt"][0]
    assert r.values["dt"][0] == pytest.approx(expected)
    assert r.snapshot.materials[None]["source"] == "part"
    assert not snap.view["points"].flags.writeable


def test_inverted_and_singular_geometry_fail_and_are_not_mass_scaled():
    s, _, _, _ = model(solid=True)
    snap = capture_quality(s, 3)
    cell = snap.view["cells"][0]
    nodes = list(cell["nodes"])
    nodes[0], nodes[1] = nodes[1], nodes[0]
    snap.view = {**snap.view, "cells": [{**cell, "nodes": nodes}]}
    r = evaluate_quality(snap)
    assert r.values["volume"][0] < 0
    assert r.overall[0] == 5
    report = r.target_report(r.values["dt"][0] * 2)
    assert report["extra_mass"] == 0
    assert report["excluded_mass_count"] == 1


def test_unknown_units_are_explicit_and_work_units_do_not_rescale_geometry(tmp_path):
    s, _, _, _ = model()
    path = tmp_path / "source.rad"
    s.export_rad(path)
    text = path.read_text()
    rows = text.splitlines()
    begin = rows.index("/BEGIN")
    rows[begin + 4] = f"{'kg':>20}{'m':>20}{'ms':>20}"
    path.write_text("\n".join(rows) + "\n")
    s.open_rad(path)
    actual = evaluate_quality(capture_quality(s))
    assert actual.values["min_edge"][0] == 1
    rows[begin + 3] = ""
    rows[begin + 4] = ""
    path.write_text("\n".join(rows) + "\n")
    s.open_rad(path)
    snap = capture_quality(s)
    assert "Units are not declared" in snap.notes[0]


def test_same_source_same_formulation_duplicate_element_is_ambiguous():
    from caelab_prep.reconstruction.adoption import append_generated_cards

    s, _, _, _ = model()
    append_generated_cards(
        s, ["/SHELL/1\n" + "".join(f"{v:10}" for v in (1, 1, 2, 3, 4)) + "\n"]
    )
    with pytest.raises(ValueError, match="Duplicate element identity"):
        capture_quality(s)


def test_actual_auxetic_material_is_not_replaced_with_panel_steel():
    s, mat, _, _ = model()
    s.set_field(mat, "poisson_ratio", -0.2)
    snap = capture_quality(s)
    assert snap.materials[1]["nu"] == -0.2
    assert snap.materials[1]["source"] == "part"
    with pytest.raises(ValueError):
        FallbackMaterial(poisson=-0.2)
