"""A sourced failure state is independent of the elastic specimen fit."""
from dataclasses import replace
import json
import subprocess
import sys

import numpy as np
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.radioss.deck import DeckResource
from caelab_prep.reconstruction.fibre.calibration import calibrate
from caelab_prep.reconstruction.fibre.export import export_fibre_model
from caelab_prep.reconstruction.fibre.storage import (
    MaterialLibrary, load_project_workflow, material_from_record, material_record,
    request_from_record, request_record, store_project_workflow,
)
from test_storage_export import make_session, mapping_for


SOURCE = "Authored independent failure-reference specimen measurement"
SPECTRUM = (.62, .27, .11)


def with_reference(material):
    return calibrate(replace(material.request,
                             failure_reference_spectrum=SPECTRUM,
                             failure_reference_source=SOURCE))


def test_explicit_failure_reference_preserves_elastic_fit_and_element_frames(fibre_material):
    changed = with_reference(fibre_material)
    assert changed.candidate == fibre_material.candidate
    assert changed.candidates == fibre_material.candidates
    assert changed.moduli == fibre_material.moduli
    assert changed.yield_ratios == fibre_material.yield_ratios
    assert changed.alignment_cap == fibre_material.alignment_cap
    assert changed.specimen_anisotropy == fibre_material.specimen_anisotropy
    np.testing.assert_array_equal(changed.ud_stiffness, fibre_material.ud_stiffness)
    np.testing.assert_array_equal(changed.master.plastic_table(), fibre_material.master.plastic_table())
    tensors = np.array([np.diag([.73, .24, .03]),
                        [[.50, .10, 0], [.10, .35, .02], [0, .02, .15]]])
    a = fibre_material.element_properties(tensors)
    b = changed.element_properties(tensors)
    for key in ("eigenvalues", "hardening_scale", "axes", "anisotropy_weights"):
        np.testing.assert_array_equal(a[key], b[key])
    assert a["materials"] == b["materials"] and a["hill"] == b["hill"]
    assert a["capped_indices"] == b["capped_indices"]
    assert b["failure_reference_spectrum"] == list(SPECTRUM)
    assert b["failure_reference_source"] == SOURCE
    assert b["failure_reference_basis"] == "explicit_principal_spectrum"
    assert not np.allclose(a["break_strains"], b["break_strains"])
    assert np.isfinite(b["break_strains"]).all() and (b["break_strains"] > 0).all()


def test_separate_failure_reference_does_not_replace_a_fitted_skin_core_model():
    from test_calibration import request

    inputs = replace(request(), profile=(), profile_source="")
    baseline = calibrate(inputs)
    changed = with_reference(baseline)
    assert changed.candidate == baseline.candidate
    assert changed.alignment_cap == baseline.alignment_cap
    assert changed.specimen_anisotropy == baseline.specimen_anisotropy
    assert changed.request.profile == ()
    tensors = np.array([np.diag([.7, .2, .1])])
    expected = baseline.element_properties(tensors)
    actual = changed.element_properties(tensors)
    assert expected["failure_reference_basis"] == "fitted_skin_core_mean_tensor"
    assert actual["failure_reference_basis"] == "explicit_principal_spectrum"
    assert expected["materials"] == actual["materials"]
    assert expected["hill"] == actual["hill"]
    np.testing.assert_array_equal(expected["axes"], actual["axes"])


@pytest.mark.parametrize("explicit_profile", [False, True])
def test_reference_only_update_and_clear_preserve_fitted_objects_and_provenance(explicit_profile):
    from test_calibration import request

    inputs = request()
    if not explicit_profile:
        inputs = replace(inputs, profile=(), profile_source="")
    baseline = calibrate(inputs)
    changed = baseline.with_failure_reference(SPECTRUM, source=SOURCE)
    assert changed.candidate is baseline.candidate
    assert changed.ud_stiffness is baseline.ud_stiffness
    assert changed.master is baseline.master
    assert any("separately supplied" in reason for reason in changed.reasons)
    assert not any("failure-reference orientation use the fitted state" in reason for reason in changed.reasons)
    restored = changed.with_failure_reference()
    assert restored.request == baseline.request
    assert restored.reasons == baseline.reasons
    np.testing.assert_array_equal(
        restored.element_properties(np.array([np.diag([.7, .2, .1])]))["break_strains"],
        baseline.element_properties(np.array([np.diag([.7, .2, .1])]))["break_strains"],
    )


@pytest.mark.parametrize("spectrum,source", [
    ((.62, .27), SOURCE), ((.62, .27, .12), SOURCE),
    ((.62, .11, .27), SOURCE), ((1.01, 0., -.01), SOURCE),
    ((float("nan"), .27, .11), SOURCE), ((float("inf"), .27, .11), SOURCE),
    (SPECTRUM, ""), (SPECTRUM, "  "), (SPECTRUM, None),
    (None, SOURCE),
])
def test_invalid_failure_reference_is_refused_before_calibration(fibre_material, spectrum, source):
    request = replace(fibre_material.request, failure_reference_spectrum=spectrum,
                      failure_reference_source=source)
    with pytest.raises(ValueError, match="[Ff]ailure reference"):
        request.validate()


def test_legacy_material_keeps_the_existing_reference_and_card_values(fibre_material):
    record = material_record(fibre_material)
    record["request"].pop("failure_reference_spectrum")
    record["request"].pop("failure_reference_source")
    legacy = material_from_record(record)
    tensors = np.array([np.diag([.70, .20, .10])])
    a = fibre_material.element_properties(tensors)
    b = legacy.element_properties(tensors)
    np.testing.assert_array_equal(a["break_strains"], b["break_strains"])
    assert b["failure_reference_basis"] == "mean_global_specimen_tensor"
    assert legacy.request.failure_reference_spectrum is None


def _cards(path):
    deck = DeckResource(path.read_bytes(), name=path.name)
    return {card.keyword: "".join(deck.lines[card.start:card.stop]) for card in deck.cards}


def test_failure_reference_library_project_and_native_export_roundtrip(tmp_path, fibre_material):
    changed = with_reference(fibre_material)
    request = request_from_record(request_record(changed.request))
    assert request.failure_reference_spectrum == SPECTRUM
    assert request.failure_reference_source == SOURCE
    library = MaterialLibrary(tmp_path / "library")
    entry = library.save(changed)
    saved, _ = library.load(entry["id"])
    session, part = make_session()
    mapping = mapping_for(session, part)
    tokens = session.document.tokens()
    baseline = tmp_path / "baseline" / "copy_0000.rad"
    export_fibre_model(session, baseline, {part: (fibre_material, mapping)})
    store_project_workflow(session, part_id=part, step=3, material=saved, mapping=mapping,
                           expected_revision=session.document.revision)
    session.undo()
    assert session.document.tokens() == tokens
    session.redo()
    project = tmp_path / "reference.caeprep"
    session.save_project(project)
    reopened = PrepSession(); reopened.open_project(project)
    workflow = load_project_workflow(reopened)
    assert workflow["material"].request.failure_reference_spectrum == SPECTRUM
    assert workflow["material"].request.failure_reference_source == SOURCE
    actual = tmp_path / "explicit" / "copy_0000.rad"
    report = export_fibre_model(reopened, actual,
                               {part: (workflow["material"], workflow["mapping"])})
    assert report["parts"][0]["failure_reference_basis"] == "explicit_principal_spectrum"
    assert report["parts"][0]["failure_reference_source"] == SOURCE
    assert report["parts"][0]["failure_reference_spectrum"] == list(SPECTRUM)
    old_cards, new_cards = _cards(baseline), _cards(actual)
    assert old_cards.keys() == new_cards.keys()
    differences = {key for key in old_cards if old_cards[key] != new_cards[key]}
    assert differences and all(key.startswith("/FAIL/ORTHBIQUAD/") for key in differences)
    native = PrepSession(); native.open_rad(actual)
    assert len(native.mesh_view()["cells"]) == 2
    fresh_path = tmp_path / "fresh" / "copy_0000.rad"
    probe = subprocess.run([sys.executable, "-c", """
import json,sys
from pathlib import Path
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.fibre.storage import load_project_workflow
from caelab_prep.reconstruction.fibre.export import export_fibre_model
session=PrepSession(); session.open_project(Path(sys.argv[1]))
workflow=load_project_workflow(session)
report=export_fibre_model(session,Path(sys.argv[2]),
    {workflow['part_id']:(workflow['material'],workflow['mapping'])})
print(json.dumps(report['parts'][0]))
""", str(project), str(fresh_path)], text=True, capture_output=True, timeout=30, check=True)
    record = json.loads(probe.stdout)
    assert record["failure_reference_spectrum"] == list(SPECTRUM)
    assert record["failure_reference_source"] == SOURCE
    assert fresh_path.read_bytes() == actual.read_bytes()
