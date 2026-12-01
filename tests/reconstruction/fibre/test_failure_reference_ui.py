"""Actual Qt controls retain a ready mapping when only failure data changes."""
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QScrollArea

from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_fibre import FibreDialog
from test_fibre_ui import fixture_session, files, prepare

pytestmark = pytest.mark.usefixtures("qt_widgets")


def click(dialog, widget):
    dialog.tabs.setCurrentIndex(1)
    page = dialog.tabs.widget(1)
    if isinstance(page, QScrollArea):
        page.ensureWidgetVisible(widget)
    QApplication.processEvents()
    QTest.mouseClick(widget, Qt.LeftButton)
    QApplication.processEvents()


def close(host, dialog):
    dialog.close()
    host._allow_close = True
    host.close()
    QApplication.processEvents()


def test_actual_failure_controls_preserve_mapping_save_library_project_and_export(
        tmp_path, fibre_material, monkeypatch):
    session, part = fixture_session()
    pat, xml = files(tmp_path, session)
    host = MainWindow(session, enable_viewport=False)
    dialog = FibreDialog(host, enable_preview=False, library_directory=tmp_path / "library")
    prepare(dialog, part, fibre_material, pat, xml)
    mapping = dialog.map_sync()
    baseline = dialog.export_to(tmp_path / "baseline" / "copy_0000.rad")
    baseline_bytes = Path(baseline["path"]).read_bytes()
    tokens = session.document.tokens()
    candidate = dialog.material.candidate
    dialog.resize(1100, 800); dialog.show(); QApplication.processEvents()
    assert not dialog.failure_reference_enabled.isChecked()
    assert all(not edit.isEnabled() for edit in dialog.failure_reference_values)
    click(dialog, dialog.failure_reference_enabled)
    for edit, value in zip(dialog.failure_reference_values, (".62", ".27", ".11")):
        QTest.keyClicks(edit, value)
    QTest.keyClicks(dialog.failure_reference_source, "Independent measured reference")
    assert dialog.mapping is mapping and dialog.material.candidate is candidate
    assert not dialog.export_button.isEnabled() and not dialog.save_button.isEnabled()
    assert not dialog.save_library_button.isEnabled()
    with pytest.raises(ValueError, match="Apply the edited failure reference"):
        dialog.export_to(tmp_path / "pending" / "copy_0000.rad")
    assert dialog.save_project_state() is None

    def forbidden(*args, **kwargs):
        pytest.fail("A failure-only edit must not rerun fitting or orientation mapping")

    monkeypatch.setattr("caelab_prep.ui.reconstruction_fibre.calibrate", forbidden)
    monkeypatch.setattr("caelab_prep.ui.reconstruction_fibre.map_part", forbidden)
    click(dialog, dialog.apply_failure_reference_button)
    assert dialog.mapping is mapping and dialog.material.candidate is candidate
    assert session.document.tokens() == tokens
    assert dialog.material.request.failure_reference_spectrum == (.62, .27, .11)
    assert dialog.material.request.failure_reference_source == "Independent measured reference"
    assert dialog.export_button.isEnabled() and dialog.save_library_button.isEnabled()
    assert dialog._source_files["source/mesh.pat"] == pat.read_bytes()
    dialog.save_library_button.click()
    assert dialog.material_reference is not None
    saved, _ = dialog.library.load(dialog.material_reference["id"])
    assert saved.request.failure_reference_spectrum == (.62, .27, .11)
    dialog.save_project_state()
    project = tmp_path / "failure.caeprep"; session.save_project(project)
    output = dialog.export_to(tmp_path / "explicit" / "copy_0000.rad")
    assert output["parts"][0]["failure_reference_basis"] == "explicit_principal_spectrum"
    assert output["parts"][0]["failure_reference_source"] == "Independent measured reference"
    expected_tensors = mapping.tensors.copy()
    expected_ids = mapping.element_ids.copy()
    close(host, dialog)

    reopened = PrepSession(); reopened.open_project(project)
    host2 = MainWindow(reopened, enable_viewport=False)
    restored = FibreDialog(host2, enable_preview=False, library_directory=tmp_path / "library")
    assert restored.failure_reference_enabled.isChecked()
    assert tuple(float(edit.text()) for edit in restored.failure_reference_values) == (.62, .27, .11)
    assert restored.failure_reference_source.text() == "Independent measured reference"
    np.testing.assert_array_equal(restored.mapping.tensors, expected_tensors)
    np.testing.assert_array_equal(restored.mapping.element_ids, expected_ids)
    after = restored.export_to(tmp_path / "reopened" / "copy_0000.rad")
    assert Path(after["path"]).read_bytes() == Path(output["path"]).read_bytes()
    previous_mapping = restored.mapping
    restored.resize(1100, 800); restored.show(); QApplication.processEvents()
    click(restored, restored.failure_reference_enabled)
    click(restored, restored.apply_failure_reference_button)
    assert restored.mapping is previous_mapping
    assert restored.material.request.failure_reference_spectrum is None
    assert not any("separately supplied" in reason for reason in restored.material.reasons)
    cleared = restored.export_to(tmp_path / "cleared" / "copy_0000.rad")
    assert Path(cleared["path"]).read_bytes() == baseline_bytes
    close(host2, restored)


def test_invalid_failure_edit_keeps_the_last_valid_material_and_mapping(tmp_path, fibre_material):
    session, part = fixture_session(); pat, xml = files(tmp_path, session)
    host = MainWindow(session, enable_viewport=False)
    dialog = FibreDialog(host, enable_preview=False, library_directory=tmp_path / "library")
    prepare(dialog, part, fibre_material, pat, xml)
    mapping = dialog.map_sync(); material = dialog.material; tokens = session.document.tokens()
    dialog.failure_reference_enabled.setChecked(True)
    for edit, value in zip(dialog.failure_reference_values, (".6", ".3", ".2")):
        edit.setText(value)
    dialog.failure_reference_source.setText("Independent source")
    assert dialog.apply_failure_reference() is None
    assert "summing to one" in dialog.status.text()
    assert dialog.material is material and dialog.mapping is mapping
    assert session.document.tokens() == tokens
    dialog.failure_reference_values[-1].setText(".1")
    dialog.failure_reference_source.clear()
    assert dialog.apply_failure_reference() is None
    assert "source" in dialog.status.text()
    assert dialog.material is material and dialog.mapping is mapping
    assert not dialog.export_button.isEnabled()
    close(host, dialog)


def test_calibrate_button_reads_the_explicit_failure_reference(tmp_path, fibre_material):
    session, part = fixture_session()
    host = MainWindow(session, enable_viewport=False)
    dialog = FibreDialog(host, enable_preview=False, library_directory=tmp_path / "library")
    dialog.part.setCurrentIndex(dialog.part.findData(part)); dialog.select_part()
    dialog._populate_material(fibre_material.request)
    assert dialog.material is None
    dialog.failure_reference_enabled.setChecked(True)
    for edit, value in zip(dialog.failure_reference_values, (".62", ".27", ".11")):
        edit.setText(value)
    dialog.failure_reference_source.setText("Known separate reference")
    dialog.resize(1100, 800); dialog.show(); QApplication.processEvents()
    click(dialog, dialog.calibrate_button)
    assert QThreadPool.globalInstance().waitForDone(15000)
    QApplication.processEvents()
    assert dialog.material is not None, dialog.status.text()
    assert dialog.material.request.failure_reference_spectrum == (.62, .27, .11)
    assert dialog.material.request.failure_reference_source == "Known separate reference"
    np.testing.assert_array_equal(dialog.material.ud_stiffness, fibre_material.ud_stiffness)
    assert dialog.material.candidate == fibre_material.candidate
    assert not dialog._failure_reference_pending()
    close(host, dialog)
