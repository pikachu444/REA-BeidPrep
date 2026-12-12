import numpy as np
import pytest

pytest.importorskip('scipy')

from caelab_prep.reconstruction.hex_cavity_optimization import (
    _sample_values_and_derivatives, optimize_hex_cavity,
)
from caelab_prep.reconstruction.tet_hex_optimization import jacobian_lower_bounds
from caelab_prep.reconstruction.tet_hex import _quality


def cube_grid():
    points = np.array([(i, j, k) for k in range(3) for j in range(3) for i in range(3)], dtype=float)
    def node(i, j, k):
        return i + 3*j + 9*k
    cells = np.array([[node(i, j, k), node(i+1, j, k), node(i+1, j+1, k), node(i, j+1, k),
                       node(i, j, k+1), node(i+1, j, k+1), node(i+1, j+1, k+1), node(i, j+1, k+1)]
                      for k in range(2) for j in range(2) for i in range(2)])
    return points, cells


def test_repairs_shared_center_and_preserves_all_outer_coordinates_and_volume():
    points, cells = cube_grid()
    points[13] = (1.65, 1.1, 1.05)
    original = points.copy()
    before = _quality(points, cells, None)
    assert before.minimum_scaled_jacobian.min() < .5
    result = optimize_hex_cavity(points, cells, minimum_sj=.5)
    assert result.accepted
    assert np.array_equal(result.moved_nodes, [13])
    fixed = np.arange(len(points)) != 13
    assert np.array_equal(result.points[fixed], original[fixed])
    assert np.array_equal(points, original)
    quality = _quality(result.points, cells, None)
    assert quality.minimum_scaled_jacobian.min() >= .5
    assert np.all(jacobian_lower_bounds(result.points[cells]) > 0)
    assert quality.volume.sum() == pytest.approx(before.volume.sum(), rel=1e-12)


@pytest.mark.parametrize('method', ['sqp', 'lbfgs'])
def test_locked_center_cannot_be_adopted_by_relaxing_the_floor(method):
    points, cells = cube_grid()
    points[13] = (1.65, 1.1, 1.05)
    result = optimize_hex_cavity(points, cells, minimum_sj=.5,
                                 additional_locked_nodes=[13], method=method)
    assert not result.accepted
    assert len(result.moved_nodes) == 0
    assert np.array_equal(result.points, points)
    assert result.stats['candidate_minimum_sj'] < .5


def test_fixed_acute_hex_is_rejected_without_changing_its_boundary():
    points, cells = cube_grid()
    one = points[cells[0]] @ np.array([[1., 0., 0.], [1., .005, 0.], [0., 0., 1.]])
    result = optimize_hex_cavity(one, np.arange(8)[None], minimum_sj=.025)
    assert not result.accepted
    assert np.array_equal(result.points, one)
    assert result.stats['interior_nodes'] == 0


@pytest.mark.parametrize('scale,offset', [(1e-3, [3., -4., 5.]), (1e3, [1e6, -2e6, 3e6])])
def test_repair_is_independent_of_coordinate_origin_and_uniform_units(scale, offset):
    points, cells = cube_grid()
    points[13] = (1.65, 1.1, 1.05)
    transformed = scale*points + np.asarray(offset)
    result = optimize_hex_cavity(transformed, cells, minimum_sj=.5)
    assert result.accepted
    assert np.array_equal(result.points[np.arange(27) != 13], transformed[np.arange(27) != 13])
    assert result.stats['relative_volume_error'] < 1e-10


def test_analytic_sj_derivatives_match_independent_coordinate_differences():
    points, cells = cube_grid()
    xyz = points[cells[:1]] @ np.array([[1., .2, .1], [.3, .9, 0.], [0., .1, 1.2]])
    xyz[0, 6] += (.07, -.03, .04)
    values, derivatives = _sample_values_and_derivatives(xyz)
    for node in (0, 3, 6):
        for coordinate in range(3):
            positive, negative = xyz.copy(), xyz.copy()
            positive[0, node, coordinate] += 1e-6
            negative[0, node, coordinate] -= 1e-6
            numerical = (_sample_values_and_derivatives(positive)[0]
                         - _sample_values_and_derivatives(negative)[0]) / 2e-6
            assert np.allclose(numerical[0], derivatives[0, :, node, coordinate], rtol=2e-6, atol=2e-8)
    assert np.allclose(derivatives.sum(axis=2), 0, atol=2e-14)
    assert values.min() > 0


def test_duplicate_cells_and_inconsistent_shared_winding_are_not_cavities():
    points, cells = cube_grid()
    with pytest.raises(ValueError, match='duplicate'):
        optimize_hex_cavity(points, np.repeat(cells[:1], 2, axis=0))
    wrong = cells[:2].copy()
    wrong[1] = wrong[1, [0, 3, 2, 1, 4, 7, 6, 5]]
    with pytest.raises(ValueError, match='opposite winding'):
        optimize_hex_cavity(points, wrong)


def test_sibling_repair_includes_neighbours_outside_the_parent():
    from caelab_prep.reconstruction.hex_cavity_optimization import polish_thex_cavities

    points, cells = cube_grid()
    points[13] = (1.65, 1.1, 1.05)
    before = _quality(points, cells, None)
    original = points.copy()
    allowed = np.arange(len(points)) == 13
    repaired, measured = polish_thex_cavities(points, cells, before, allowed, .5)
    assert measured.minimum_scaled_jacobian.min() >= .5
    assert np.array_equal(repaired[~allowed], original[~allowed])
    assert np.array_equal(points, original)
    actual = _quality(repaired, cells, None)
    for key in actual.__dataclass_fields__:
        np.testing.assert_array_equal(getattr(measured, key), getattr(actual, key))
    assert actual.volume.sum() == pytest.approx(before.volume.sum(), rel=1e-12)
    assert np.all(jacobian_lower_bounds(repaired[cells]) > 0)


def test_sibling_repair_respects_interface_locks_and_cancellation():
    from threading import Event
    from caelab_prep.reconstruction.hex_cavity_optimization import polish_thex_cavities

    points, cells = cube_grid()
    points[13] = (1.65, 1.1, 1.05)
    before = _quality(points, cells, None)
    locked = np.zeros(len(points), bool)
    same, quality = polish_thex_cavities(points, cells, before, locked, .5)
    assert same is points and quality is before
    cancel = Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        polish_thex_cavities(points, cells, before, ~locked, .5, cancel)


def test_fixed_corner_bound_distinguishes_locked_edges_and_complete_corner():
    from caelab_prep.reconstruction.hex_cavity_optimization import fixed_corner_sj_bounds

    points, cells = cube_grid()
    points[3] = [1., .05, 0.]
    points[9] = [0., 1., 1.]
    mask = np.zeros(len(points), bool)
    mask[[0, 1, 3]] = True
    angle = .05 / np.sqrt(1.0025)
    assert fixed_corner_sj_bounds(points, cells[:1], mask)[0] == pytest.approx(angle)
    mask[9] = True
    assert fixed_corner_sj_bounds(points, cells[:1], mask)[0] == pytest.approx(angle / np.sqrt(2))
    mask[0] = False
    assert fixed_corner_sj_bounds(points, cells[:1], mask)[0] == 1.
