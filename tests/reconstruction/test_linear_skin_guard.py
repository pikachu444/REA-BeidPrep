import numpy as np
import pytest

from caelab_prep.reconstruction.linear_skin_guard import (
    triangle_separating_gap, changed_skin_nonadjacent_clearance,
)


TRIANGLE = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]])


@pytest.mark.parametrize('scale', (1e-6, 1., 1e6))
def test_separates_coplanar_disjoint_triangles_with_unit_invariance(scale):
    first = TRIANGLE * scale
    second = (TRIANGLE + [.75, .75, 0.]) * scale
    # Their AABBs overlap and both triangles lie in the same plane.
    assert triangle_separating_gap(first, second) > .35 * scale


@pytest.mark.parametrize('second', (
    TRIANGLE + [.1, .1, 0.],
    np.array([[.2, .2, -1.], [.2, .2, 1.], [.3, .2, 0.]]),
    TRIANGLE.copy(),
))
def test_nonadjacent_crossing_or_touching_triangles_have_no_separating_axis(second):
    assert triangle_separating_gap(TRIANGLE, second) <= 1e-14


def test_guard_refuses_a_new_crossing_with_a_distant_original_patch():
    original = np.vstack((TRIANGLE, TRIANGLE + [0., 0., 1.]))
    changed = original.copy()
    changed[3:] = np.array([[.2, .2, -.1], [.2, .2, .1], [.3, .2, 0.]])
    triangles = np.array([[0, 1, 2], [3, 4, 5]])
    result = changed_skin_nonadjacent_clearance(original, changed, triangles)
    assert not result['accepted']
    assert result['changed_triangles'] == result['nonadjacent_sat_pairs'] == 1
    assert len(result['possible_intersections']) == 1


def test_guard_distinguishes_topologically_shared_nodes_from_tested_pairs():
    original = np.vstack((TRIANGLE, [[1., 1., 0.]], TRIANGLE + [0., 0., 1.]))
    triangles = np.array([[0, 1, 2], [1, 3, 2], [4, 5, 6]])
    changed = original.copy()
    changed[0, 0] -= .01
    report = changed_skin_nonadjacent_clearance(original, changed, triangles)
    assert report['accepted']
    assert report['shared_node_pairs_excluded'] == 1
    assert report['nonadjacent_sat_pairs'] == 0


def test_skin_guard_obeys_the_callers_shared_budget_before_spatial_search():
    original = np.vstack((TRIANGLE, TRIANGLE + [0., 0., 1.]))
    changed = original.copy()
    changed[0, 0] -= .01
    def expired():
        raise TimeoutError('shared budget')
    with pytest.raises(TimeoutError, match='shared budget'):
        changed_skin_nonadjacent_clearance(original, changed, np.array([[0, 1, 2], [3, 4, 5]]), check_budget=expired)
