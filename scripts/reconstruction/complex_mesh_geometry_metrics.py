"""Sampled Hex8 diagnostics for actual mesh arrays; no mesh repair or acceptance gate.

``hex_metrics(points, hexahedra)`` accepts finite or nonfinite real coordinates
of shape (N, 3) and zero-based integer connectivity of shape (H, 8). Connectivity
uses the standard Gmsh/VTK Hex8 corner order. Bad shapes and out-of-range node
references raise ValueError. Nonfinite geometry is counted, never repaired.

The 17 Jacobian samples do not establish positivity everywhere in an element.
Eight-point Gauss integration is exact for a trilinear Hex8 signed-volume map
in exact arithmetic. Every reported number is a JSON-safe built-in scalar.
"""

from __future__ import annotations

from itertools import product
import json
import math

import numpy as np

CHUNK_ELEMENTS = 4096
_CORNERS = np.array(
    [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)],
    dtype=np.float64,
)
_GAUSS = np.array(list(product((-1 / math.sqrt(3), 1 / math.sqrt(3)), repeat=3)))
_SAMPLES = np.vstack((_CORNERS, _GAUSS, np.zeros((1, 3))))
_TERMS = 1 + _SAMPLES[:, None, :] * _CORNERS[None, :, :]
_GRADIENTS = np.stack(
    [
        _CORNERS[None, :, axis] * _TERMS[:, :, (axis + 1) % 3] * _TERMS[:, :, (axis + 2) % 3] / 8
        for axis in range(3)
    ],
    axis=-1,
)


def _determinant(matrices):
    """Determinants with physical-coordinate rows and reference-coordinate columns."""
    return np.einsum("...i,...i->...", np.cross(matrices[..., 0], matrices[..., 1]), matrices[..., 2])


def _finite_min(previous, values):
    finite = values[np.isfinite(values)]
    if finite.size:
        current = float(finite.min())
        return current if previous is None else min(previous, current)
    return previous


def _count_samples(report, label, mask):
    report[label + "_samples"] += int(np.count_nonzero(mask))
    report[label + "_elements"] += int(np.count_nonzero(np.any(mask, axis=1)))


def hex_metrics(points, hexahedra):
    """Return sampled Jacobian/volume statistics without changing either input.

    Minima use only finite samples and are None if none exist. A minimum therefore
    must be read together with the nonfinite counters. Nonpositive counters count
    finite values <= 0. A collapsed column has undefined scaled Jacobian and is
    counted as nonfinite; its zero determinant is counted as nonpositive.

    ``integrated_signed_volume`` is None if any element integral is nonfinite or
    the total cannot be represented as a finite float. The empty mesh has volume
    zero and no minima; it is not implicitly considered a successful mesh.
    """
    coordinates = np.asarray(points)
    cells = np.asarray(hexahedra)
    if coordinates.ndim != 2 or coordinates.shape[1] != 3 or coordinates.dtype.kind not in "fiu":
        raise ValueError("points must be a real numeric array of shape (N, 3)")
    if cells.ndim != 2 or cells.shape[1] != 8 or cells.dtype.kind not in "iu":
        raise ValueError("hexahedra must be an integer array of shape (H, 8)")
    if cells.size and (int(cells.min()) < 0 or int(cells.max()) >= len(coordinates)):
        raise ValueError("hexahedra contains a node reference outside points")
    with np.errstate(over="ignore", invalid="ignore"):
        coordinates = coordinates.astype(np.float64, copy=False)
    cells = cells.astype(np.intp, copy=False)
    report = {
        "schema": "hex8_sampled_jacobian_diagnostics_v1",
        "point_count": int(len(coordinates)),
        "element_count": int(len(cells)),
        "samples_per_element": 17,
        "sampling": "8 reference corners, 8 two-point Gauss locations, center; sampling only",
        "reference_domain": "[-1, 1]^3",
        "connectivity_order": "Gmsh/VTK Hex8, zero-based node indices",
        "scaled_jacobian_definition": "determinant of Jacobian with each column normalized",
        "volume_rule": "signed determinant integrated at 8 two-point Gauss locations, unit weights",
        "min_sampled_signed_jacobian_determinant": None,
        "min_sampled_scaled_jacobian": None,
        "input_nonfinite_coordinate_count": int(np.count_nonzero(~np.isfinite(coordinates))),
        "input_nonfinite_point_count": int(np.count_nonzero(~np.isfinite(coordinates).all(axis=1))),
        "nonfinite_coordinate_elements": 0,
        "nonfinite_integrated_volume_elements": 0,
        "integrated_signed_volume": None,
        "volume_sum_nonfinite": False,
    }
    for label in (
        "nonpositive_determinant",
        "nonpositive_scaled_jacobian",
        "nonfinite_determinant",
        "nonfinite_scaled_jacobian",
    ):
        report[label + "_samples"] = 0
        report[label + "_elements"] = 0
    volume_sums = []
    for begin in range(0, len(cells), CHUNK_ELEMENTS):
        # Advanced indexing makes an owned temporary; translating it does not
        # change the inputs and reduces cancellation from a large model origin.
        xyz = coordinates[cells[begin : begin + CHUNK_ELEMENTS]]
        report["nonfinite_coordinate_elements"] += int(np.count_nonzero(~np.isfinite(xyz).all(axis=(1, 2))))
        with np.errstate(over="ignore", divide="ignore", invalid="ignore", under="ignore"):
            xyz -= xyz[:, :1, :].copy()
            jacobian = np.einsum("eni,snj->esij", xyz, _GRADIENTS)
            determinants = _determinant(jacobian)
            # hypot avoids squaring overflow when column components are large.
            lengths = np.hypot.reduce(jacobian, axis=2)
            normalized = np.full_like(jacobian, np.nan)
            np.divide(
                jacobian,
                lengths[:, :, None, :],
                out=normalized,
                where=(np.isfinite(lengths) & (lengths > 0))[:, :, None, :],
            )
            scaled = _determinant(normalized)
            volumes = determinants[:, 8:16].sum(axis=1)
        report["min_sampled_signed_jacobian_determinant"] = _finite_min(
            report["min_sampled_signed_jacobian_determinant"], determinants
        )
        report["min_sampled_scaled_jacobian"] = _finite_min(report["min_sampled_scaled_jacobian"], scaled)
        for label, values in (("determinant", determinants), ("scaled_jacobian", scaled)):
            finite = np.isfinite(values)
            _count_samples(report, "nonpositive_" + label, finite & (values <= 0))
            _count_samples(report, "nonfinite_" + label, ~finite)
        finite_volumes = np.isfinite(volumes)
        report["nonfinite_integrated_volume_elements"] += int(np.count_nonzero(~finite_volumes))
        try:
            volume_sums.append(math.fsum(float(value) for value in volumes[finite_volumes]))
        except OverflowError:
            report["volume_sum_nonfinite"] = True
    if not report["nonfinite_integrated_volume_elements"] and not report["volume_sum_nonfinite"]:
        try:
            total = math.fsum(volume_sums)
            if math.isfinite(total):
                report["integrated_signed_volume"] = total
            else:
                report["volume_sum_nonfinite"] = True
        except OverflowError:
            report["volume_sum_nonfinite"] = True
    return report


def _selftest():
    cube = (_CORNERS + 1) / 2
    cells = np.arange(8, dtype=np.int64).reshape(1, 8)
    untouched = cube.copy()
    unit = hex_metrics(cube, cells)
    assert np.array_equal(cube, untouched)
    assert math.isclose(unit["min_sampled_signed_jacobian_determinant"], 1 / 8, abs_tol=1e-14)
    assert math.isclose(unit["min_sampled_scaled_jacobian"], 1, abs_tol=1e-14)
    assert math.isclose(unit["integrated_signed_volume"], 1, abs_tol=1e-14)
    assert unit["nonpositive_determinant_samples"] == 0
    reflected = cube.copy()
    reflected[:, 0] *= -1
    inverse = hex_metrics(reflected, cells)
    assert math.isclose(inverse["min_sampled_signed_jacobian_determinant"], -1 / 8, abs_tol=1e-14)
    assert math.isclose(inverse["min_sampled_scaled_jacobian"], -1, abs_tol=1e-14)
    assert math.isclose(inverse["integrated_signed_volume"], -1, abs_tol=1e-14)
    assert inverse["nonpositive_determinant_samples"] == 17
    assert inverse["nonpositive_determinant_elements"] == 1
    repeated = hex_metrics(cube, np.tile(cells, (CHUNK_ELEMENTS + 1, 1)))
    assert math.isclose(repeated["integrated_signed_volume"], CHUNK_ELEMENTS + 1, abs_tol=1e-10)
    invalid = cube.copy()
    invalid[0, 0] = np.nan
    nonfinite = hex_metrics(invalid, cells)
    assert nonfinite["input_nonfinite_point_count"] == 1
    assert nonfinite["nonfinite_coordinate_elements"] == 1
    assert nonfinite["nonfinite_determinant_elements"] == 1
    assert nonfinite["integrated_signed_volume"] is None
    json.dumps([unit, inverse, repeated, nonfinite], allow_nan=False)
    return {
        "selftest": "passed",
        "unit_cube": unit,
        "reflected_cube": inverse,
        "chunk_boundary_elements": CHUNK_ELEMENTS + 1,
        "nonfinite_case": "counted",
    }


if __name__ == "__main__":
    print(json.dumps(_selftest(), indent=2, allow_nan=False))
