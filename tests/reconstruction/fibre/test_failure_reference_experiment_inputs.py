"""Completed-run analysis must reject a different physical input before TH read."""
import importlib
from pathlib import Path

import pytest


@pytest.fixture
def experiment(monkeypatch):
    scripts = Path(__file__).resolve().parents[3] / "scripts/reconstruction"
    monkeypatch.syspath_prepend(str(scripts))
    return importlib.import_module("run_fibre_failure_reference")


def records(tmp_path, experiment):
    directory = tmp_path / "실험 입력"; directory.mkdir()
    for name, data in (("test_bar_0000.rad", b"/BEGIN\noriginal physics\n/END\n"),
                       ("test_bar_0001.rad", b"/RUN/test_bar/1\n.00304\n/END\n")):
        (directory / name).write_bytes(data)
    return {"state": "completed", "workdir": str(directory)}, {
        "experiment_inputs": {path.name: experiment.receipt(path) for path in directory.iterdir()}}


def test_completed_run_preserves_prepared_starter_and_engine_identity(tmp_path, experiment):
    run, prepared = records(tmp_path, experiment)
    result = experiment.verify_run_inputs(run, prepared)
    assert {key: item["sha256"] for key, item in result.items()} == {
        key: item["sha256"] for key, item in prepared["experiment_inputs"].items()}


@pytest.mark.parametrize("name", ["test_bar_0000.rad", "test_bar_0001.rad"])
def test_different_completed_input_is_rejected_before_reading_history(tmp_path, experiment, monkeypatch, name):
    run, prepared = records(tmp_path, experiment)
    (Path(run["workdir"]) / name).write_bytes(b"a different run with the same history channel names")
    monkeypatch.setattr(experiment, "read_history", lambda *a, **k: pytest.fail("A different run reached history analysis"))
    with pytest.raises(ValueError, match="differs from the prepared experiment"):
        experiment.analyze(run, prepared, tmp_path, tmp_path)
