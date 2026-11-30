import json
import os
from pathlib import Path
import subprocess

import numpy as np
import pytest

from caelab_prep.reconstruction.structured_surface import Candidate, Side, assign_intervals, grid_ok, tfi


FIXTURE = Path(__file__).with_name("fixtures") / "structured_surface_oracle.json"
REFERENCE = json.loads(FIXTURE.read_text())
QUALITY = json.loads(FIXTURE.with_name("structured_quality_oracle.json").read_text())


@pytest.mark.parametrize("case", REFERENCE["intervals"], ids=lambda case: case["name"])
def test_original_interval_assignment(case):
    candidates = [Candidate(row["face_index"], tuple(Side(tuple((edge, True) for edge in side)) for side in row["sides"]))
                  for row in case["faces"]]
    lengths = {int(key): value for key, value in case["lengths"].items()}
    fixed = {int(key): value for key, value in case["fixed"].items()}
    if "error" in case:
        with pytest.raises(ZeroDivisionError):
            assign_intervals(candidates, lengths, case["h"], fixed)
        return
    counts, kept, rejected = assign_intervals(candidates, lengths, case["h"], fixed)
    assert counts == {int(key): value for key, value in case["result"]["counts"].items()}
    assert [item.face_index for item in kept] == case["result"]["kept_faces"]
    assert sorted(rejected) == sorted(case["result"]["rejected_faces"])


@pytest.mark.parametrize("case", REFERENCE["tfi"], ids=lambda case: case["name"])
def test_original_coons_grid(case):
    actual = tfi(*(case[key] for key in ("bottom", "right", "top", "left")))
    np.testing.assert_allclose(actual, case["grid"], atol=2e-14, rtol=2e-14)
    for actual_boundary, key in ((actual[0], "bottom"), (actual[-1], "top"), (actual[:, 0], "left"), (actual[:, -1], "right")):
        np.testing.assert_array_equal(actual_boundary, case[key])


@pytest.mark.parametrize("case", QUALITY["fixtures"])
def test_original_corner_grid_quality(case):
    result = grid_ok(case["grid"], case["min_angle"], case["min_jac"])
    assert result[0] == case["result"][0]
    np.testing.assert_allclose(result[1:], case["result"][1:], atol=1e-12, rtol=1e-12)


def test_grid_working_memory_is_checked_before_matrix_allocation(monkeypatch):
    from caelab_prep.application import storage
    calls = []
    def refused(size, **kwargs):
        calls.append(size)
        raise MemoryError("capacity probe")
    monkeypatch.setattr(storage, "require_memory", refused)
    with pytest.raises(MemoryError, match="capacity probe"):
        tfi([[0, 0], [1, 0]], [[1, 0], [1, 1]], [[0, 1], [1, 1]], [[0, 0], [0, 1]])
    assert calls == [4 * 8 * 18]


def test_public_occt_edge_binding_matches_27_original_seed_cases():
    if not os.environ.get("CAELAB_NETGEN_ROOT"):
        pytest.skip("Set CAELAB_NETGEN_ROOT to the separately built public OCCT runtime.")
    from caelab_prep.reconstruction.netgen_fill import _runtime
    python, env, _ = _runtime()
    env["PYTHONPATH"] = os.pathsep.join((str(Path(__file__).parents[2] / "src"), env.get("PYTHONPATH", "")))
    code = r'''
import json, math, sys
import numpy as np
from netgen.occ import Segment, BezierCurve, ArcOfCircle, Pnt
from caelab_prep.reconstruction.structured_surface import seed_parameters
cases=json.load(open(sys.argv[1]))['seeds']; maximum=0.
for case in cases:
    geometry=case['geometry']
    if geometry['type']=='line': edge=Segment(*(Pnt(*point) for point in geometry['points']))
    elif geometry['type']=='bezier': edge=BezierCurve([Pnt(*point) for point in geometry['control_points']])
    else:
        radius=geometry['radius']
        edge=ArcOfCircle(Pnt(radius,0,0),Pnt(radius/math.sqrt(2),radius/math.sqrt(2),0),Pnt(0,radius,0))
    actual=seed_parameters(edge,case['n_nodes'],case['bias'])
    if len(actual): maximum=max(maximum,float(np.max(np.abs(actual-case['parameters']))))
    np.testing.assert_allclose(actual,case['parameters'],rtol=2e-12,atol=2e-12)
    first,last=edge.parameter_interval
    positions=[tuple(edge.Value(first+(last-first)*value)) for value in actual]
    np.testing.assert_allclose(positions,case['positions'],rtol=2e-12,atol=2e-12)
print(json.dumps({'cases':len(cases),'maximum_parameter_error':maximum}))
'''
    result = subprocess.run([python, "-c", code, str(FIXTURE)], env=env, text=True, capture_output=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["cases"] == 27


def test_actual_netgen_classification_and_mapped_boundaries():
    if not os.environ.get("CAELAB_NETGEN_ROOT"):
        pytest.skip("Set CAELAB_NETGEN_ROOT to the separately built public OCCT runtime.")
    from caelab_prep.reconstruction.netgen_fill import _runtime
    python, env, _ = _runtime()
    env["PYTHONPATH"] = os.pathsep.join((str(Path(__file__).parents[2] / "src"), env.get("PYTHONPATH", "")))
    script = Path(__file__).with_name("structured_native_checks.py")
    result = subprocess.run([python, str(script)], env=env, text=True, capture_output=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["checks"] >= 9
