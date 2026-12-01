"""Independent analytical maps check the sampled Hex8 diagnostics."""

import importlib.util
from itertools import product
import json
from pathlib import Path

import numpy as np
import pytest

_SPEC = importlib.util.spec_from_file_location(
    "complex_mesh_geometry_metrics",
    Path(__file__).resolve().parents[2] / "scripts/reconstruction/complex_mesh_geometry_metrics.py",
)
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
hex_metrics = _MODULE.hex_metrics

CUBE = np.array(
    [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)], dtype=float
)
CELL = np.arange(8).reshape(1, 8)


@pytest.mark.parametrize("orientation", [1, -1])
def test_cube_and_reflection_keep_signed_volume_and_sample_counts(orientation):
    points = CUBE * [orientation, 1, 1]
    result = hex_metrics(points, CELL)
    assert result["min_sampled_signed_jacobian_determinant"] == pytest.approx(orientation / 8)
    assert result["min_sampled_scaled_jacobian"] == pytest.approx(orientation)
    assert result["integrated_signed_volume"] == pytest.approx(orientation)
    assert result["nonpositive_determinant_elements"] == int(orientation < 0)
    assert result["nonpositive_determinant_samples"] == (17 if orientation < 0 else 0)
    assert result["nonpositive_scaled_jacobian_samples"] == (17 if orientation < 0 else 0)
    assert result["nonfinite_determinant_samples"] == 0
    assert result["nonfinite_scaled_jacobian_samples"] == 0
    json.dumps(result, allow_nan=False)


def _warped_position(u, v, w):
    # An explicitly trilinear map, with skew and a warped top surface.
    return [
        10 + 2 * u + 0.3 * v * w + 0.2 * u * v,
        -4 + 3 * v + 0.4 * u * w,
        7 + 4 * w + 0.5 * u * v + 0.1 * u * v * w,
    ]


def _warped_jacobian(u, v, w):
    # Direct symbolic derivatives of the position formula, not shape functions.
    # The factor 1/2 converts [0,1] derivatives to the helper's [-1,1] domain.
    return 0.5 * np.array(
        [
            [2 + 0.2 * v, 0.3 * w + 0.2 * u, 0.3 * v],
            [0.4 * w, 3, 0.4 * u],
            [0.5 * v + 0.1 * v * w, 0.5 * u + 0.1 * u * w, 4 + 0.1 * u * v],
        ]
    )


def test_warped_hex_matches_direct_polynomial_derivatives_and_volume_integral():
    points = np.array([_warped_position(*point) for point in CUBE])
    result = hex_metrics(points, CELL)
    gauss_locations = tuple((1 + sign / np.sqrt(3)) / 2 for sign in (-1, 1))
    samples = [*product((0.0, 1.0), repeat=3), *product(gauss_locations, repeat=3), (0.5, 0.5, 0.5)]
    jacobians = [_warped_jacobian(*point) for point in samples]
    signed = [np.linalg.det(jacobian) for jacobian in jacobians]
    scaled = [np.linalg.det(jacobian) / np.prod(np.linalg.norm(jacobian, axis=0)) for jacobian in jacobians]
    assert result["min_sampled_signed_jacobian_determinant"] == pytest.approx(min(signed), abs=1e-13)
    assert result["min_sampled_scaled_jacobian"] == pytest.approx(min(scaled), abs=1e-13)
    # Use an independent 64-point integration of the analytical derivative.
    locations, weights = np.polynomial.legendre.leggauss(4)
    volume = sum(
        np.linalg.det(_warped_jacobian(*((locations[list(indices)] + 1) / 2)))
        * np.prod(weights[list(indices)])
        for indices in product(range(4), repeat=3)
    )
    assert result["integrated_signed_volume"] == pytest.approx(volume, abs=1e-12)
    assert result["nonpositive_determinant_samples"] == 0


def test_readonly_strided_inputs_and_unused_nonfinite_node_keep_ownership():
    storage = np.column_stack((CUBE + [2**30, -(2**29), 2**28], np.full(8, 93.0)))
    storage = np.vstack((storage, [np.nan, 0.0, 0.0, 93.0]))
    connectivity = np.column_stack((CELL.ravel(), np.full(8, 123)))
    before_points, before_cells = storage.copy(), connectivity.copy()
    points, cells = storage[:, :3], connectivity[:, 0].reshape(1, 8)
    points.setflags(write=False)
    cells.setflags(write=False)
    result = hex_metrics(points, cells)
    assert result["integrated_signed_volume"] == pytest.approx(1)
    assert result["min_sampled_scaled_jacobian"] == pytest.approx(1)
    assert result["input_nonfinite_point_count"] == 1
    assert result["nonfinite_coordinate_elements"] == 0
    assert result["nonfinite_determinant_elements"] == 0
    np.testing.assert_array_equal(storage, before_points)
    np.testing.assert_array_equal(connectivity, before_cells)


def test_mixed_finite_and_nonfinite_cells_do_not_report_partial_volume_as_total():
    points = np.vstack((CUBE, CUBE, CUBE))
    points[16, 0] = np.nan
    result = hex_metrics(points, np.arange(24).reshape(3, 8))
    assert result["element_count"] == 3
    assert result["input_nonfinite_coordinate_count"] == 1
    assert result["nonfinite_coordinate_elements"] == 1
    assert result["nonfinite_determinant_elements"] == 1
    assert result["nonfinite_determinant_samples"] == 17
    assert result["nonfinite_integrated_volume_elements"] == 1
    assert result["min_sampled_scaled_jacobian"] == pytest.approx(1)
    assert result["integrated_signed_volume"] is None
    json.dumps(result, allow_nan=False)


def test_collapsed_hex_reports_zero_determinants_and_undefined_scaled_jacobian():
    result = hex_metrics(np.zeros_like(CUBE), CELL)
    assert result["nonpositive_determinant_elements"] == 1
    assert result["nonpositive_determinant_samples"] == 17
    assert result["min_sampled_signed_jacobian_determinant"] == 0
    assert result["nonfinite_scaled_jacobian_samples"] == 17
    assert result["min_sampled_scaled_jacobian"] is None
    assert result["integrated_signed_volume"] == 0
    json.dumps(result, allow_nan=False)


def test_finite_coordinates_with_overflowing_determinants_remain_json_safe():
    result = hex_metrics(CUBE * 1e110, CELL)
    assert result["input_nonfinite_point_count"] == 0
    assert result["nonfinite_determinant_samples"] == 17
    assert result["min_sampled_signed_jacobian_determinant"] is None
    assert result["min_sampled_scaled_jacobian"] == pytest.approx(1)
    assert result["integrated_signed_volume"] is None
    json.dumps(result, allow_nan=False)


def test_negative_element_after_chunk_boundary_is_included_in_totals():
    points = np.vstack((CUBE, CUBE * [-1, 1, 1]))
    cells = np.tile(CELL, (4097, 1))
    cells[-1] += 8
    result = hex_metrics(points, cells)
    assert result["element_count"] == 4097
    assert result["nonpositive_determinant_elements"] == 1
    assert result["nonpositive_determinant_samples"] == 17
    assert result["min_sampled_scaled_jacobian"] == pytest.approx(-1)
    assert result["integrated_signed_volume"] == pytest.approx(4095)


@pytest.mark.parametrize(
    "points,cells",
    [
        (np.zeros((8, 2)), CELL),
        (CUBE.astype(complex), CELL),
        (CUBE, np.arange(8)),
        (CUBE, CELL.astype(float)),
        (CUBE, CELL - 1),
        (CUBE, CELL + 1),
        (CUBE, np.full((1, 8), np.iinfo(np.uint64).max, dtype=np.uint64)),
    ],
)
def test_invalid_array_contract_is_rejected_before_sampling(points, cells):
    with pytest.raises(ValueError):
        hex_metrics(points, cells)


def test_empty_mesh_has_no_sample_minima():
    result = hex_metrics(np.empty((0, 3)), np.empty((0, 8), dtype=int))
    assert result["element_count"] == 0
    assert result["min_sampled_signed_jacobian_determinant"] is None
    assert result["min_sampled_scaled_jacobian"] is None
    assert result["integrated_signed_volume"] == 0
    json.dumps(result, allow_nan=False)
