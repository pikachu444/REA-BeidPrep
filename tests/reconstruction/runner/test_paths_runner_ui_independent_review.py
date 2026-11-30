"""Actual Qt path recovery; injected codepage policy is not Windows execution."""
from pathlib import Path
import os
import sys
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from caelab_prep.reconstruction.runner import paths
from caelab_prep.reconstruction.runner.service import TERMINAL
from caelab_prep.ui import reconstruction_runner as runner_ui

pytestmark = pytest.mark.usefixtures('qt_widgets')


def wait_for(predicate, dialog, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate(): return
        QTest.qWait(10)
    assert predicate(), dialog.status.text()


@pytest.fixture
def policy(tmp_path, monkeypatch):
    safe = tmp_path / 'separate-ascii-runs'
    monkeypatch.setattr(paths, 'solver_path_encoding', lambda: 'cp1252')
    monkeypatch.setattr(paths, 'safe_run_root', lambda: str(safe))
    monkeypatch.setattr(runner_ui, 'safe_run_root', lambda: str(safe))
    return safe


def configure(dialog, source, starter='/solver/starter', engine='/solver/engine'):
    dialog.starter.setText(str(source))
    dialog.starter_exe.setText(str(starter)); dialog.engine_exe.setText(str(engine))
    dialog.timeout.setValue(30)
    dialog.refresh()


@pytest.mark.parametrize('inactive_mpi', ['', '/한/previous-installation-mpiexec'])
def test_actual_solver_from_unicode_source_runs_only_after_explicit_safe_folder_click(tmp_path, policy, inactive_mpi):
    solver = os.environ.get('BEIDPREP_SOLVER_ROOT')
    public = os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not solver or not public:
        pytest.skip('Actual public OpenCourant runtime and column fixture required')
    solver, public = Path(solver), Path(public)
    source = tmp_path / '한글 source'; source.mkdir()
    for name in ('column_0000.rad', 'column_0001.rad'):
        (source / name).write_bytes((public / name).read_bytes())
    original = {p.name: p.read_bytes() for p in source.iterdir()}
    bad_root = tmp_path / '한글 runs'
    d = runner_ui.RunnerDialog(run_root=bad_root); d.show()
    try:
        configure(d, source / 'column_0000.rad', solver / 'exec/starter_linux64_gf', solver / 'exec/engine_linux64_gf')
        d.solver_root.setText(str(solver))
        d.mpi.setText(inactive_mpi)
        for key, value in {'mass': 'kg', 'length': 'mm', 'time': 'ms'}.items():
            d.unit_fields[key].setCurrentText(value)
        d.refresh(); QApplication.processEvents()
        assert d._path_problem.fixable and d.safe_run_button.isVisible()
        assert not d.start_button.isEnabled() and d.service.snapshot() is None
        assert not policy.exists()
        with pytest.raises(paths.SolverPathError): d.start_configured_run()
        assert not list(bad_root.glob('*/run.json')) and not policy.exists()
        assert original == {p.name: p.read_bytes() for p in source.iterdir()}
        QTest.mouseClick(d.safe_run_button, Qt.MouseButton.LeftButton)
        assert d.run_id is not None, d.status.text()
        wait_for(lambda: d.service.snapshot() and d.service.snapshot()['state'] in TERMINAL, d)
        record = d.service.snapshot()
        assert record['state'] == 'completed', record['error']
        assert [s['returncode'] for s in record['stages']] == [0, 0]
        assert record['progress']['total_cycles'] == 51
        assert Path(record['workdir']).parent == policy
        assert d.starter.text() == str(source / 'column_0000.rad')
        assert not list(bad_root.glob('*/run.json'))
        assert original == {p.name: p.read_bytes() for p in source.iterdir()}
        for item in record['snapshot']['files']:
            assert item['original_sha256'] == item['execution_sha256']
            assert Path(item['source_path']).parent == source
        assert record['results_file']['state'] == 'ready'
        assert record['results_file']['files'] >= 2
    finally:
        d.close(); QApplication.processEvents()


@pytest.mark.parametrize('field,value', [('starter', '한_run_0000.rad'), ('starter_exe', '/한/starter'),
                                        ('engine_exe', '/한/engine'), ('solver_root', '/한/solver')])
def test_unfixable_name_or_executable_never_starts_or_relocates(tmp_path, policy, field, value):
    d = runner_ui.RunnerDialog(run_root=tmp_path / '한 runs'); d.show()
    try:
        configure(d, tmp_path / '한 source' / 'case_0000.rad')
        getattr(d, field).setText(value); d.refresh(); QApplication.processEvents()
        assert d._path_problem is not None and not d._path_problem.fixable
        assert not d.safe_run_button.isVisible() and not d.start_button.isEnabled()
        initial = d.run_root.text()
        with pytest.raises(paths.SolverPathError): d.start_configured_run()
        assert d.run_in_safe_folder() is None and d.run_root.text() == initial
        assert d.service.snapshot() is None and not policy.exists()
    finally:
        d.close(); QApplication.processEvents()


def test_config_changes_keep_path_reason_until_every_bad_path_is_corrected(tmp_path, policy):
    d = runner_ui.RunnerDialog(run_root=tmp_path / '한 runs'); d.show()
    try:
        configure(d, tmp_path / 'source' / 'case_0000.rad')
        assert d._path_problem.fixable
        d.engine_exe.setText('/한/engine'); d.refresh()
        assert not d._path_problem.fixable and not d.safe_run_button.isVisible()
        d.engine_exe.setText('/solver/engine'); d.refresh()
        assert d._path_problem.fixable and d.safe_run_button.isVisible()
        d.run_root.setText(str(tmp_path / 'normal-runs')); d.refresh()
        assert d._path_problem is None and not d.path_note.isVisible() and d.start_button.isEnabled()
        assert d.service.snapshot() is None and not policy.exists()
    finally:
        d.close(); QApplication.processEvents()


def test_invalid_unrelated_config_does_not_erase_existing_path_diagnostic(tmp_path, policy):
    d = runner_ui.RunnerDialog(run_root=tmp_path / '한 runs'); d.show()
    try:
        configure(d, tmp_path / 'source' / 'case_0000.rad')
        assert d._path_problem.fixable
        # A missing MPI executable is another error, not a repaired path.
        d.processes.setValue(2); d.refresh()
        assert d._path_problem is not None and d.path_note.isVisible()
        assert any(issue.field == 'run folder' for issue in d._path_problem.issues)
        assert not d.start_button.isEnabled()
    finally:
        d.close(); QApplication.processEvents()


def test_empty_execution_folder_does_not_silently_use_process_working_directory(tmp_path, policy, monkeypatch):
    cwd = tmp_path / 'process-cwd'; cwd.mkdir(); monkeypatch.chdir(cwd)
    source = tmp_path / 'source'; source.mkdir()
    (source / 'case_0000.rad').write_text('/BEGIN\n/END\n')
    (source / 'case_0001.rad').write_text('/RUN/case/1\n.1\n/END/ENGINE\n')
    d = runner_ui.RunnerDialog(run_root=tmp_path / 'runs'); d.show()
    try:
        configure(d, source / 'case_0000.rad', sys.executable, sys.executable)
        d.run_root.clear(); d.refresh()
        with pytest.raises(ValueError): d.start_configured_run()
        assert list(cwd.iterdir()) == []
        assert d.service.snapshot() is None
    finally:
        d.close(); QApplication.processEvents()


def test_active_owned_process_refuses_folder_recovery_without_losing_cancel(tmp_path, policy):
    if os.name == 'nt': pytest.skip('Controlled POSIX executable; native Windows process check remains separate')
    source = tmp_path / 'source'; source.mkdir()
    (source / 'case_0000.rad').write_text('/BEGIN\n/END\n')
    (source / 'case_0001.rad').write_text('/RUN/case/1\n.1\n/END/ENGINE\n')
    starter = tmp_path / 'starter'
    starter.write_text(f'#!{sys.executable}\nfrom pathlib import Path\nPath("case_0000.out").write_text("0 ERROR(S)\\nNORMAL TERMINATION\\n")\nPath("case_0000_0001.rst").write_bytes(b"own")\n')
    engine = tmp_path / 'engine'
    engine.write_text(f'#!{sys.executable}\nfrom pathlib import Path\nimport time\nPath("running").write_text("yes")\nwhile True:time.sleep(.05)\n')
    for executable in (starter, engine): executable.chmod(0o755)
    d = runner_ui.RunnerDialog(run_root=tmp_path / 'runs'); d.show()
    try:
        configure(d, source / 'case_0000.rad', starter, engine)
        QTest.mouseClick(d.start_button, Qt.MouseButton.LeftButton)
        wait_for(lambda: d.service.snapshot() and (Path(d.service.snapshot()['workdir']) / 'running').exists(), d)
        owner, identity = d.service, d.service.snapshot()['id']
        d.run_root.setText(str(tmp_path / '한 runs')); d.refresh()
        assert d._path_problem.fixable and not d.safe_run_button.isEnabled() and d.cancel_button.isEnabled()
        assert d.run_in_safe_folder() is None
        assert d.service is owner and d.service.snapshot()['id'] == identity
        assert d.service.snapshot()['state'] == 'running' and not policy.exists()
        QTest.mouseClick(d.cancel_button, Qt.MouseButton.LeftButton)
        wait_for(lambda: owner.snapshot()['state'] in TERMINAL, d)
        assert owner.snapshot()['state'] == 'cancelled'
    finally:
        d.close(); QApplication.processEvents()
