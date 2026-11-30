"""Own-input actual Starter/Engine observations; no executable needed to replay numbers."""

import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.quality import (
    quad_length,
    tri_length,
    shell_speed,
    tetra4_metrics,
)

REFERENCE = json.loads(
    (Path(__file__).parent / "fixtures/solver_observations.json").read_text()
)


@pytest.mark.parametrize("case", REFERENCE["formulations"])
def test_observed_starter_quad_formulation_dependence(case):
    points = np.array([[[0.0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]])
    dt = quad_length(points)[0] / shell_speed(case["law"], 7.85e-9, 210000, 0.3)[0]
    if case["ishell"] in (1, 2, 3, 4):
        assert dt == pytest.approx(case["starter_element_dt"], rel=2e-7)
    else:
        # Preserve the reference panel's numerical estimate and disclose the
        # observed limitation; one square is not a universal correction factor.
        assert dt > case["starter_element_dt"] * 1.1


def test_actual_starter_tetra_default_and_distinct_dt1_branch():
    points = np.array([[[0.0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]])
    dt = tetra4_metrics(points)["dt"][0]
    assert dt == pytest.approx(REFERENCE["default_tetra_starter_dt"], rel=1e-13)
    for case in REFERENCE["tetra"]:
        assert dt > case["dt1_starter_dt"] * 1.25


@pytest.mark.parametrize("case", REFERENCE["mass_scaling"])
def test_nodal_mass_scaling_is_not_the_element_based_estimate(case):
    expected = case["initial_mass"] * 3
    assert expected == pytest.approx(case["element_estimate_added_mass"], rel=1e-12)
    if case["kind"] == "tetra":
        assert expected == pytest.approx(case["T01_added_mass"], rel=0.0002)
    else:
        assert case["T01_added_mass"] > expected * 1.1
