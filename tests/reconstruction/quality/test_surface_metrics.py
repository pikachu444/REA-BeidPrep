import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.quality import (
    quad_metrics,
    tri_metrics,
    quad_length,
    tri_length,
    metric_bands,
    SURFACE_LIMITS,
    shell_speed,
    status_of,
    summary,
    FallbackMaterial,
)

REFERENCE = json.loads(
    (Path(__file__).parent / "fixtures/surface_oracle.json").read_text()
)


@pytest.mark.parametrize(
    "name,metric,length",
    [("quad", quad_metrics, quad_length), ("triangle", tri_metrics, tri_length)],
)
def test_unchanged_original_random_and_degenerate_geometry(name, metric, length):
    r = REFERENCE[name]
    p = np.asarray(r["points"])
    actual = metric(p)
    for key, expected in r["metrics"].items():
        np.testing.assert_allclose(
            actual[key], expected, atol=1e-10, rtol=1e-11, equal_nan=True
        )
    np.testing.assert_allclose(length(p), r["length"], atol=1e-13, rtol=1e-13)


@pytest.mark.parametrize("row", REFERENCE["speed"])
def test_original_law_speeds(row):
    value, exact = shell_speed(row["law"], *row["inputs"])
    assert exact == row["result"][1]
    assert value == pytest.approx(row["result"][0], rel=1e-15)


@pytest.mark.parametrize("name", REFERENCE["bands"])
def test_exact_thresholds_and_neighbors(name):
    aliases = {"warp": "warpage", "jac_g": "jac_gauss", "jac_c": "jac_corner"}
    limits = SURFACE_LIMITS[aliases.get(name, name)]
    row = REFERENCE["bands"][name]
    v = np.array(row["values"])
    expected = np.array(row["bands"])
    expected[~np.isfinite(v)] = 5
    np.testing.assert_array_equal(metric_bands(v, *limits), expected)


@pytest.mark.parametrize("qi,fails,status", REFERENCE["status"])
def test_original_status_boundaries(qi, fails, status):
    assert status_of(qi, fails) == status


def test_summary_information_exclusion_and_invalid_fallback():
    r = summary([0, 1, 2, 3, 4, 5])
    assert r["quality_index"] == pytest.approx(320 / 6)
    assert r["pass_rate"] == 50
    assert r["status"] == "Cleanup Required"
    for kwargs in (
        {"density": 0},
        {"modulus": float("nan")},
        {"poisson": 0.5},
        {"thickness": -1},
    ):
        with pytest.raises(ValueError):
            FallbackMaterial(**kwargs)


def test_tet4_signed_metrics_against_fifty_original_numeric_observations():
    from caelab_prep.reconstruction.quality import tetra4_metrics

    reference = json.loads(
        (Path(__file__).parent / "fixtures/tet4_oracle.json").read_text()
    )
    actual = tetra4_metrics(reference["points"])
    for key, value in actual.items():
        np.testing.assert_allclose(
            value, reference["metrics"][key], atol=1e-12, rtol=2e-12
        )
