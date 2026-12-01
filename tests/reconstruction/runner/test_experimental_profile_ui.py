"""Qt selection contracts; fake binary pairs do not count as physical evidence."""
from pathlib import Path
import pytest
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from caelab_prep.application.solver_capabilities import EXPERIMENTAL_PYRAMID_PROFILE_ID
from caelab_prep.ui.reconstruction_runner import RunnerDialog
from test_solver_capabilities import selected_pair


def test_explicit_pair_selection_limits_and_reopen(selected_pair,tmp_path):
    app=QApplication.instance() or QApplication([])
    selection,source=selected_pair
    folder=tmp_path/"ui-runs"
    first=RunnerDialog(run_root=folder)
    try:
        first.starter.setText(str(source/"case_0000.rad"))
        first.starter_exe.setText(selection.starter_executable)
        first.engine_exe.setText(selection.engine_executable)
        assert first._configured_request().solver_selection is None
        first.solver_profile.set_profile_id(EXPERIMENTAL_PYRAMID_PROFILE_ID)
        first.solver_profile.verify_button.click()
        assert "검증된 실험 Starter" in first.solver_profile.note.text()
        assert "열해석" in first.solver_profile.note.text() and "Windows" in first.solver_profile.note.text()
        assert first._configured_request().solver_selection == selection
        first.threads.setValue(2)
        with pytest.raises(Exception,match="1 프로세스"):
            first._configured_request()
        first.threads.setValue(1);first._save_settings()
    finally:
        first.close();app.processEvents()
    second=RunnerDialog(run_root=folder)
    try:
        assert second.solver_profile.profile_id==EXPERIMENTAL_PYRAMID_PROFILE_ID
        assert second._configured_request().solver_selection==selection
        Path(selection.engine_executable).write_text("changed after UI restoration")
        second.start_run()
        assert "바이너리 쌍" in second.status.text()
        assert second.service.snapshot() is None and not second.service.records()
    finally:
        second.close();app.processEvents()
