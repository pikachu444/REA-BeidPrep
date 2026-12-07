"""CAD-owned surface exchanges must preserve winding, curves and UV validity."""
from collections import Counter
import json

import numpy as np
import pytest

from caelab_prep.reconstruction.cad_surface_quality import (
    canonical_oriented_triangles, repair_surface_diagonals,
)


def _quad():
    points = np.array(((0., 0., 0.), (1., 0., 0.), (2., .01, 0.), (1., 1., 0.)))
    triangles = np.array(((0, 1, 2), (0, 2, 3)))
    owners = np.array((7, 7))
    curves = np.array(((0, 1), (1, 2), (2, 3), (3, 0)))
    return points, triangles, owners, curves, points[triangles, :2].copy()


def _perimeter(triangles):
    directed = Counter((int(a), int(b)) for t in triangles for a, b in zip(t, np.roll(t, -1)))
    return {e: count-directed[e[::-1]] for e, count in directed.items() if count > directed[e[::-1]]}


def test_same_face_exchange_preserves_oriented_perimeter_and_input_arrays():
    args = _quad()
    saved = [a.copy() for a in args]
    for a in args:
        a.setflags(write=False)
    result, uv, report = repair_surface_diagonals(*args)
    assert report['applied_flips'] == 1
    assert report['deficient_facets_before'] == 1 and report['deficient_facets_after'] == 0
    assert report['affected_cad_faces'] == [7]
    assert _perimeter(result) == _perimeter(args[1])
    assert {tuple(sorted(t)) for t in result} == {(0, 1, 3), (1, 2, 3)}
    np.testing.assert_array_equal(uv, args[0][result, :2])
    for a, old in zip(args, saved):
        np.testing.assert_array_equal(a, old)
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize('obstruction', ['different_face', 'cad_diagonal', 'existing_new_diagonal',
                                        'periodic_uv', 'nonconvex_uv', 'zero_budget'])
def test_exchange_refuses_unsafe_or_unbudgeted_quad(obstruction):
    points, triangles, owners, curves, uv = _quad()
    options = {}
    if obstruction == 'different_face':
        owners[1] = 8
    elif obstruction == 'cad_diagonal':
        curves = np.vstack((curves, (0, 2)))
    elif obstruction == 'existing_new_diagonal':
        points = np.vstack((points, (1., 2., 0.)))
        triangles = np.vstack((triangles, (1, 3, 4)))
        owners = np.r_[owners, 9]
        uv = points[triangles, :2]
    elif obstruction == 'periodic_uv':
        uv[1, 0, 0] += 2*np.pi
    elif obstruction == 'nonconvex_uv':
        uv[1, 2] = (.5, -.1)
    elif obstruction == 'zero_budget':
        options['max_flips'] = 0
    result, _, report = repair_surface_diagonals(points, triangles, owners, curves, uv, **options)
    np.testing.assert_array_equal(result, triangles)
    assert report['applied_flips'] == 0 and report['deficient_facets_after'] >= 1


def test_owned_triangle_comparison_allows_cyclic_starts_but_not_reversal():
    _, tri, owners, _, _ = _quad()
    expected = canonical_oriented_triangles(tri, owners)
    np.testing.assert_array_equal(canonical_oriented_triangles(np.roll(tri[::-1], 1, axis=1), owners[::-1]), expected)
    assert not np.array_equal(canonical_oriented_triangles(tri[:, ::-1], owners), expected)
    assert not np.array_equal(canonical_oriented_triangles(tri, owners+1), expected)


@pytest.mark.parametrize('options', [{'minimum_sicn': float('nan')}, {'minimum_sicn': 0},
                                    {'max_flips': -1}, {'max_flips': True}, {'max_flips': 33}])
def test_surface_invalid_limits_are_rejected(options):
    with pytest.raises(ValueError):
        repair_surface_diagonals(*_quad(), **options)
