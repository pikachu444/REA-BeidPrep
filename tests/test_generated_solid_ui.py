"""Saved generated candidates can be recovered and adopted from the same dialog."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
import shutil

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from caelab_prep.application import PrepSession
from caelab_prep.ui.mesh_workflow import MeshCandidateDialog, SolverExportDialog
from test_generated_solid_adoption import generated_solid, mixed_candidate
from test_mesh_adoption import _session, _state
from test_mesh_workflow_ui import choose, pump_until

pytestmark = pytest.mark.usefixtures("qt_widgets")


def test_recover_choose_material_property_undo_reopen_and_solver_export(generated_solid, tmp_path):
    _, saved, candidate = generated_solid
    session, material, prop = _session(candidate.native)
    shell = session.create_shell_property("Unrelated shell", .1)["card_id"]
    before = _state(session)
    dialog = MeshCandidateDialog(session, enable_viewport=False)
    dialog.show()
    dialog.open_candidate(saved); pump_until(dialog)
    assert dialog.candidate == candidate, dialog.error.text()
    assert _state(session) == before
    assert dialog.open_button.isVisible() and dialog.adopt_button.isEnabled()
    assert dialog.material.isVisible() and dialog.section.isVisible()
    assert dialog.section.findData(shell) < 0
    assert dialog.length.currentData() == "mm" and not dialog.length.isEnabled()
    assert not dialog.replace.isVisible()
    QTest.mouseClick(dialog.adopt_button, Qt.MouseButton.LeftButton); pump_until(dialog)
    assert dialog.result is None and dialog.error.text() and _state(session) == before
    choose(dialog.material, material); choose(dialog.section, prop)
    QTest.mouseClick(dialog.adopt_button, Qt.MouseButton.LeftButton); pump_until(dialog)
    assert dialog.result is not None, dialog.error.text()
    assert session.describe()["revision"] == before[0] + 1
    assert session.describe()["element_count"] == len(candidate.native.elements)
    session.undo(); assert _state(session)[1] == before[1]
    session.redo()
    project = tmp_path / "recovered.caeprep"
    session.save_project(project)
    reopened = PrepSession(); reopened.open_project(project)
    export = SolverExportDialog(reopened)
    export.path.setText(str(tmp_path / "solver" / "recovered_0000.rad"))
    export.end.setText("1e-4"); export.interval.setText("1e-6")
    assert export.apply(), export.error.text()
    assert (tmp_path / "solver" / "recovered_0001.rad").is_file()


def test_stale_generated_candidate_never_mutates_current_document(generated_solid):
    _, _, candidate = generated_solid
    session, material, prop = _session(candidate.native)
    dialog = MeshCandidateDialog(session, enable_viewport=False)
    dialog.present_candidate(candidate)
    choose(dialog.material, material); choose(dialog.section, prop)
    session.create_material("Concurrent edit", 1e-9, 1000, .2)
    before = _state(session)
    assert dialog.adopt(); pump_until(dialog)
    assert dialog.result is None and dialog.error.text()
    assert _state(session) == before
    dialog.reject()


def test_saved_mixed_candidate_explains_physical_block_without_losing_elements(mixed_candidate):
    session, _, _ = _session(mixed_candidate.native)
    before = _state(session)
    dialog = MeshCandidateDialog(session, enable_viewport=False)
    dialog.show(); choose(dialog.source_kind, "hybrid_hex_core")
    assert dialog.open_button.isVisible()
    dialog.open_candidate(mixed_candidate.report_path); pump_until(dialog)
    assert dialog.candidate == mixed_candidate, dialog.error.text()
    assert not dialog.adopt_button.isEnabled() and not dialog.adopt()
    assert "Pyramid5" in dialog.adopt_button.toolTip()
    assert "physical-output" in dialog.adopt_button.toolTip()
    assert "mass/mean-stress" in dialog.radioss_gate_badge.text()
    assert _state(session) == before
    dialog.reject()


@pytest.mark.parametrize("generated_solid", ["tet_fallback"], indirect=True)
def test_legacy_report_reconnects_selected_original_cad_before_adoption(generated_solid, tmp_path):
    source, report, candidate = generated_solid
    legacy = tmp_path / "legacy"
    shutil.copytree(report.parent, legacy)
    path = legacy / "report.json"
    raw = json.loads(path.read_text()); del raw["source_original_path"]
    path.write_text(json.dumps(raw))
    session, material, prop = _session(candidate.native)
    dialog = MeshCandidateDialog(session, enable_viewport=False)
    dialog.show(); choose(dialog.source_kind, "hybrid_hex_core")
    dialog.source.setText(str(source))
    dialog.open_candidate(path); pump_until(dialog)
    assert dialog.candidate is not None, dialog.error.text()
    assert any(a.kind == "original_source" and a.path == str(source) for a in dialog.candidate.native.assets)
    choose(dialog.material, material); choose(dialog.section, prop)
    assert dialog.adopt(); pump_until(dialog)
    assert dialog.result is not None, dialog.error.text()
    assert str(source) in session._source_paths


def test_open_relocated_candidate_with_external_strategy_label(mixed_candidate, tmp_path):
    candidate = mixed_candidate
    folder = tmp_path / 'host-package'
    shutil.copytree(candidate.report_path.parent, folder)
    path = folder / candidate.report_path.name
    raw = json.loads(path.read_text())
    raw['core_audit']['method_selection'] = {'selected': 'Host optimizer'}
    path.write_text(json.dumps(raw))
    session, _, _ = _session(candidate.native)
    dialog = MeshCandidateDialog(session, enable_viewport=False)
    dialog.show()
    try:
        dialog.open_candidate(path)
        pump_until(dialog)
        assert dialog.candidate is not None, dialog.error.text()
        assert 'Host optimizer' in dialog.summary.text()
    finally:
        dialog.reject()
