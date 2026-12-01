"""An axis-only experiment must preserve every other native input byte."""
import importlib
from pathlib import Path

import numpy as np
import pytest


@pytest.fixture
def driver(monkeypatch):
    scripts = Path(__file__).resolve().parents[3] / "scripts/reconstruction"
    monkeypatch.syspath_prepend(str(scripts))
    return importlib.import_module("prepare_fibre_axis_experiment")


def starter():
    rows = ["/BEGIN", "same physics", "/INIBRI/ORTHO", "# retained comment"]
    for eid in (19, 7):
        rows.extend(("".join(f"{n:10d}" for n in (eid, 1, 8, 6, 24)),
                     "".join(f"{n:20.14g}" for n in (1, 0, 0, 0, 1)), f"{0:20.14g}"))
    rows.extend(("# after axes", "/MAT/LAW93/2", "untouched material title", " 1.2", "/END"))
    return ("\r\n".join(rows) + "\r\n").encode("latin1")


def test_axis_only_patch_preserves_headers_comments_other_cards_and_crlf(driver):
    raw = starter()
    rotation = np.array([[0., -1., 0.], [1., 0., 0.], [0., 0., 1.]])
    actual = driver.replace_axes(raw, [7, 19], [rotation, rotation.T])
    assert actual != raw
    assert driver.without_axis_values(actual) == driver.without_axis_values(raw)
    assert actual.count(b"\r\n") == raw.count(b"\r\n")
    assert actual.replace(b"\r\n", b"").count(b"\n") == 0


@pytest.mark.parametrize("ids", [[7], [7, 7], [7, 999]])
def test_axis_replacement_requires_exact_element_identity(driver, ids):
    with pytest.raises(ValueError, match="exactly the unique"):
        driver.replace_axes(starter(), ids, np.tile(np.eye(3), (len(ids), 1, 1)))


def test_axis_replacement_rejects_left_handed_or_nonorthonormal_frame(driver):
    for frame in (np.diag([1., 1., -1.]), np.diag([1., 1., 2.])):
        with pytest.raises(ValueError, match="orthonormal right-handed"):
            driver.replace_axes(starter(), [19, 7], [np.eye(3), frame])


@pytest.mark.parametrize("changed", [None, "starter", "engine"])
def test_execution_rechecks_axis_only_physics_even_if_input_hash_is_updated(driver, tmp_path, changed):
    runner = importlib.import_module("run_fibre_failure_reference")
    before = tmp_path / "before"; before.mkdir()
    after = tmp_path / "after"; after.mkdir()
    for folder in (before, after):
        (folder / "test_bar_0000.rad").write_bytes(starter())
        (folder / "test_bar_0001.rad").write_bytes(b"/RUN/test_bar/1\n.00304\n/END\n")
    (after / "test_bar_0000.rad").write_bytes(driver.replace_axes(starter(), [19, 7], [np.eye(3), np.eye(3)]))
    if changed == "starter":
        p = after / "test_bar_0000.rad"
        p.write_bytes(p.read_bytes().replace(b" 1.2\r\n", b" 1.3\r\n"))
    elif changed == "engine":
        p = after / "test_bar_0001.rad"
        p.write_bytes(p.read_bytes().replace(b".00304", b".00404"))
    originals = {p.name: driver.receipt(p) for p in before.iterdir()}
    prepared = {"state": "prepared", "experiment_kind": "axis_only_reconstructed_original_mapping",
        "non_axis_starter_bytes_exact": True, "engine_bytes_exact": True,
        "inputs": {"baseline_" + k: v for k, v in originals.items()},
        "experiment_inputs": {p.name: driver.receipt(p) for p in after.iterdir()},
        "parent_prepared": {"state": "prepared", "non_failure_starter_bytes_exact": True,
                            "inputs": {}, "experiment_inputs": originals}}
    if changed:
        with pytest.raises(ValueError, match="non-axis Starter byte|Engine byte"):
            runner.checked_preparation(prepared)
    else:
        context, checked = runner.checked_preparation(prepared)
        assert context["experiment_inputs"] == prepared["experiment_inputs"]
        assert set(checked) == set(prepared["inputs"]) | set(prepared["experiment_inputs"])
