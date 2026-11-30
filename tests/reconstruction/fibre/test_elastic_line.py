"""Original numerical observations use only independently authored input arrays."""

import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.fibre.curves import StressStrain, check_elastic_line

CASES = json.loads(
    (Path(__file__).parent / "fixtures/elastic-line-original.json").read_text()
)["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_preparation_matches_original_numeric_observations(case):
    curve = StressStrain(case["strain"], case["stress"])
    prepared = check_elastic_line(curve, case["modulus"])
    assert prepared.corrected is case["corrected"]
    assert prepared.points_above == case["n_above"]
    assert prepared.first_slope == pytest.approx(case["first_slope"])
    assert prepared.maximum_relative_excess == pytest.approx(case["worst_excess"])
    np.testing.assert_allclose(
        prepared.curve.strain, case["prepared_strain"], rtol=1e-14, atol=1e-15
    )
    np.testing.assert_allclose(
        prepared.curve.stress, case["prepared_stress"], rtol=1e-14, atol=1e-15
    )
    np.testing.assert_array_equal(curve.strain, case["strain"])
    np.testing.assert_array_equal(curve.stress, case["stress"])


@pytest.mark.parametrize(
    "modulus,tolerance",
    [(0, 0.02), (-1, 0.02), (np.nan, 0.02), (1000, -1), (1000, np.inf)],
)
def test_invalid_modulus_or_tolerance_is_explicit(modulus, tolerance):
    with pytest.raises(ValueError):
        check_elastic_line(
            StressStrain([0, 0.01], [0, 1]), modulus, tolerance=tolerance
        )
