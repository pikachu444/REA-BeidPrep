"""Compare independently implemented fields with captured reference outputs."""
import json
from pathlib import Path

import numpy as np
import pytest

from caelab_prep.reconstruction.morph import NodeIncidence, prepare_morph


DATA = Path(__file__).parent / "fixtures" / "morph-oracle-fixtures.json"
FIXTURES = json.loads(DATA.read_text())["fixtures"]


@pytest.mark.parametrize("case", FIXTURES, ids=lambda case: case["name"])
def test_recovered_morph_reference(case):
    points = {int(key): tuple(value) for key, value in case["points"].items()}
    elements = {int(key): tuple(value) for key, value in case["elements"].items()}
    topology = NodeIncidence(elements)
    if "error" in case:
        with pytest.raises(ValueError):
            prepare_morph(points, topology, case["seeds"], **case["options"])
        return
    actual = prepare_morph(points, topology, case["seeds"], **case["options"])
    expected = case["output"]
    assert set(actual.ids) == set(expected["ids"])
    reference_index = {node: index for index, node in enumerate(expected["ids"])}
    order = [reference_index[node] for node in actual.ids]
    np.testing.assert_array_equal(actual.layers, np.asarray(expected["rings"])[order])
    np.testing.assert_allclose(actual.weights, np.asarray(expected["weights"])[order], rtol=2e-13, atol=2e-14)
    np.testing.assert_allclose(actual.base, np.asarray(expected["base"]).reshape((-1, 3))[order], rtol=0, atol=0)
    np.testing.assert_allclose(actual.positions(case["delta"]), np.asarray(expected["positions"]).reshape((-1, 3))[order], rtol=2e-13, atol=2e-14)
    np.testing.assert_allclose(actual.ring_weights, expected["w_by_ring"], rtol=2e-13, atol=2e-14)
    assert (actual.shape, actual.metric) == (expected["shape"], expected["metric"])


def test_repeated_drag_uses_same_field_and_never_mutates_original_coordinates():
    points = {1: (0, 0, 0), 2: (1, 0, 0), 3: (0, 1, 0)}
    field = prepare_morph(points, NodeIncidence({1: (1, 2, 3)}), [1], rings=2)
    before = dict(points)
    first = field.positions((0, 0, 1))
    second = field.positions((0, 0, 2))
    np.testing.assert_allclose(second[:, 2], 2 * first[:, 2])
    assert points == before
    assert not field.weights.flags.writeable


@pytest.mark.parametrize("case", json.loads((DATA.parent / "morph-oracle-tiny-distance.json").read_text())["fixtures"])
def test_tiny_distance_threshold_and_none_defaults(case):
    points = {int(k): tuple(v) for k,v in case["points"].items()}
    elements = {int(k): tuple(v) for k,v in case["elements"].items()}
    actual = prepare_morph(points,NodeIncidence(elements),case["seeds"],**case["options"])
    expected = case["output"]
    order = [expected["ids"].index(n) for n in actual.ids]
    np.testing.assert_allclose(actual.weights,np.asarray(expected["weights"])[order],rtol=2e-13,atol=2e-14)
    assert (actual.shape,actual.metric) == (expected["shape"],expected["metric"])
