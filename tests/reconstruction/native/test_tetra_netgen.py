"""Actual public-Netgen execution and boundary/region acceptance, not mocks."""
from collections import Counter
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from caelab_prep.reconstruction.netgen_fill import (
    _audit, _runtime, fill_with_fallback, standard_fill,
)


CASES = json.loads(Path(__file__).with_name("test_tetra_recovery_observations.json").read_text())["cases"]
BY_NAME = {row["name"]: row for row in CASES}
RIGHT = np.asarray(BY_NAME["right"]["points"])
SKIN = np.asarray(BY_NAME["right"]["triangles"])


@pytest.fixture
def netgen_runtime():
    executable, _, prefix = _runtime()
    if not Path(executable).is_file() or (prefix == "installed Python runtime" and importlib.util.find_spec("netgen") is None):
        pytest.skip("Public Netgen runtime is an optional external dependency")


def boundary(cells):
    counts = Counter(tuple(sorted(f)) for t in cells for f in (t[[0,1,2]], t[[0,1,3]], t[[0,2,3]], t[[1,2,3]]))
    assert max(counts.values()) <= 2
    return {face for face, n in counts.items() if n == 1}


@pytest.mark.parametrize("case", CASES, ids=lambda row: row["name"])
def test_tetra_actual_standard_preserves_reference_surface_and_volume(case, netgen_runtime):
    result = standard_fill(case["points"], case["triangles"], timeout=15).require_success()
    np.testing.assert_array_equal(result.points[:len(case["points"])], case["points"])
    assert boundary(result.tetrahedra) == {tuple(sorted(f)) for f in case["triangles"]}
    p = result.points[result.tetrahedra]
    volume = np.linalg.det(np.stack((p[:,1]-p[:,0], p[:,2]-p[:,0], p[:,3]-p[:,0]), axis=1))/6
    assert np.all(volume > 0)
    assert volume.sum() == pytest.approx(case["volume"], rel=1e-9)
    assert result.diagnostics["engine"] == "netgen"
    assert result.diagnostics["fast_quality_gate_applied"] is False
    assert result.diagnostics["optsteps3d"] == 10


@pytest.mark.parametrize("name,status", [("long_box",4),("concave_l_prism",3),("hollow_cube",3),("sliver",4)])
def test_tetra_actual_refusal_runs_standard_and_retains_fast_reason(name, status, netgen_runtime):
    case = BY_NAME[name]
    # Disable the independent star strategy here to exercise the refusal path
    # on the L shape; its default Fast path is covered by the kernel tests.
    options = {"allow_star_recovery":False} if name == "concave_l_prism" else {}
    result = fill_with_fallback(case["points"], case["triangles"], timeout=15, **options).require_success()
    assert result.diagnostics["fallback"] is True
    assert result.diagnostics["fast_status"] == status
    assert result.diagnostics["fast_message"]
    assert result.diagnostics["volume"] == pytest.approx(case["volume"])
    if name in ("long_box", "sliver"):
        assert result.diagnostics["minimum_quality"] < .2
        assert result.diagnostics["fast_quality_gate_applied"] is False


def test_tetra_fast_success_does_not_require_netgen(monkeypatch):
    monkeypatch.setenv("CAELAB_NETGEN_PYTHON", "/missing/runtime")
    result = fill_with_fallback(RIGHT, SKIN).require_success()
    assert result.diagnostics["engine"] == "independent_fast"
    assert not result.diagnostics.get("fallback")
    assert result.diagnostics["isolated"] is True


def test_tetra_actual_fast_timeout_falls_back_to_standard(netgen_runtime):
    result = fill_with_fallback(RIGHT, SKIN, fast_timeout=1e-6, timeout=15)
    assert result.success and result.diagnostics["fallback"]
    assert result.diagnostics["fast_status"] == 5
    assert result.diagnostics["fast_diagnostics"]["worker_timeout"] is True


def test_tetra_abnormal_worker_exit_runs_real_standard(tmp_path, monkeypatch, netgen_runtime):
    """Supervision fault injection; this is not a claimed native crash oracle."""
    from caelab_prep.reconstruction import netgen_fill
    executable, _, _ = _runtime()
    monkeypatch.setenv("CAELAB_NETGEN_PYTHON", executable)
    worker = tmp_path / "failed-worker"
    worker.write_text("#!/bin/sh\nexit 139\n")
    worker.chmod(0o755)
    monkeypatch.setattr(netgen_fill.sys, "executable", str(worker))
    result = fill_with_fallback(RIGHT, SKIN, timeout=15)
    assert result.success and result.diagnostics["fallback"]
    assert result.diagnostics["fast_status"] == 6
    assert result.diagnostics["fast_diagnostics"]["worker_returncode"] == 139


def test_tetra_isolated_worker_rejects_invalid_input_without_fallback():
    with pytest.raises(ValueError, match="in-range"):
        fill_with_fallback(RIGHT, [[0,1,99]])


def test_tetra_actual_standard_shared_interface_regions(netgen_runtime):
    xyz = np.vstack([RIGHT, [0.,0.,-1.]])
    triangles = np.array([[0,1,2], [0,3,1], [0,2,3], [1,3,2], [0,4,1], [0,2,4], [1,4,2]])
    result = standard_fill(xyz, triangles, masks=[3,1,1,1,2,2,2])
    assert sorted(result.body_masks.tolist()) == [1,2]
    assert result.diagnostics["body_volumes"] == pytest.approx({1:1/6, 2:1/6})


def test_tetra_actual_standard_disconnected_sparse_region_bits(netgen_runtime):
    xyz = np.vstack([RIGHT, RIGHT + [3,0,0]])
    triangles = np.vstack([SKIN, SKIN+4])
    result = standard_fill(xyz, triangles, masks=np.array([1]*4+[1<<63]*4, np.uint64))
    assert sorted(result.body_masks.tolist()) == [1,1<<63]
    assert result.diagnostics["body_volumes"] == pytest.approx({1:1/6, 64:1/6})


@pytest.mark.parametrize("options,steps", [({"improve":False},0), ({"fewer_passes":True},3), ({"extra_passes":1},10)])
def test_tetra_standard_improvement_options_and_explicit_size(options, steps, netgen_runtime):
    result = fill_with_fallback(RIGHT, SKIN, standard_size=.4, **options)
    assert result.diagnostics["engine"] == "netgen"
    assert result.diagnostics["selection_reason"] == "explicit interior size"
    assert result.diagnostics["size"] == .4
    assert result.diagnostics["optsteps3d"] == steps
    assert result.diagnostics["extra_passes"] == options.get("extra_passes", 0)


@pytest.mark.parametrize("options", [{"size":-1},{"size":float('nan')},{"growth":1},{"timeout":0},{"max_points":3},{"threads":True},{"extra_passes":-1}])
def test_tetra_standard_rejects_invalid_options_before_worker(options):
    with pytest.raises(ValueError):
        standard_fill(RIGHT, SKIN, **options)


def test_tetra_standard_rejects_open_and_duplicate_surface():
    with pytest.raises(ValueError, match="closed manifold"):
        standard_fill(RIGHT, SKIN[:-1])
    with pytest.raises(ValueError, match="duplicate"):
        standard_fill(RIGHT, np.vstack([SKIN, SKIN[:1]]))


def test_tetra_standard_timeout_is_failure_not_empty_success(netgen_runtime):
    with pytest.raises(RuntimeError, match="timed out"):
        standard_fill(RIGHT, SKIN, timeout=1e-6)


def test_tetra_standard_failure_keeps_fast_refusal(monkeypatch):
    monkeypatch.setenv("CAELAB_NETGEN_PYTHON", "/missing/runtime")
    case = BY_NAME["sliver"]
    with pytest.raises(RuntimeError, match="Fast fill refused:.*quality gate.*Standard fallback failed"):
        fill_with_fallback(case["points"], case["triangles"])


def test_tetra_standard_audit_rejects_region_and_coordinate_corruption():
    output = {"points":RIGHT.tolist(), "tetrahedra":[[0,1,2,3]], "regions":[1]}
    with pytest.raises(RuntimeError, match="regions adjacent"):
        _audit(RIGHT, SKIN, np.full(4, 3), {1:1/6}, output)
    output["points"][0][0] = .01
    with pytest.raises(RuntimeError, match="original boundary"):
        _audit(RIGHT, SKIN, np.ones(4,int), {1:1/6}, output)
