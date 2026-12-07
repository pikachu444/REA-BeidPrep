from itertools import product
import numpy as np
import pytest
pytest.importorskip('scipy')
from caelab_prep.reconstruction.tet_tolerance_repair import repair_tet_boundary_tolerance
from caelab_prep.reconstruction.tet_seed_smoothing import tet_quality


def acute_star():
    points = np.array([[1., 0., 0.], [-1., 0., 0.], [1., .02, 0.],
                       [0., -1., 0.], [0., 0., 1.], [0., 0., -1.], [0., 0., 0.]])
    tets = np.array([[x, y, z, 6] for x, y, z in product((0, 1), (2, 3), (4, 5))])
    p = points[tets]
    wrong = np.linalg.det(p[:, 1:]-p[:, :1]) < 0
    tets[wrong] = tets[wrong][:, [1, 0, 2, 3]]
    skin = tets[:, [0, 2, 1]]
    return points, tets, skin


def repair(points, tets, skin, **kwargs):
    return repair_tet_boundary_tolerance(points, tets, skin,
        protected_cad_vertices=[0, 1, 3, 4, 5], allowed_boundary_nodes=[2],
        reference_points=kwargs.pop('reference_points', points),
        maximum_displacement=kwargs.pop('maximum_displacement', .1),
        cad_distances=kwargs.pop('cad_distances', lambda nodes, positions:
            np.repeat(np.linalg.norm(positions-points[nodes], axis=1)[:, None], 2, axis=1)), **kwargs)


def test_repairs_all_incident_tets_with_exact_cad_vertices_and_bounded_boundary():
    points, tets, skin = acute_star()
    original = points.copy()
    assert (tet_quality(points[tets]) < [.025, .08]).any()
    result = repair(points, tets, skin)
    assert result.accepted
    assert np.all(tet_quality(result.points[tets]) >= [.025, .08])
    assert np.array_equal(result.points[[0, 1, 3, 4, 5]], original[[0, 1, 3, 4, 5]])
    assert np.array_equal(result.moved_boundary_nodes, [2])
    assert np.linalg.norm(result.points[2]-original[2]) <= .1
    assert np.array_equal(points, original)
    assert result.stats['cad_distance_verified']
    assert not result.stats['exact_original_geometry']


def test_default_zero_tolerance_does_not_change_geometry():
    points, tets, skin = acute_star()
    result = repair(points, tets, skin, maximum_displacement=0., cad_distances=None)
    assert not result.accepted
    assert np.array_equal(result.points, points)
    assert len(result.moved_nodes) == 0
    assert result.stats['exact_original_geometry']


def test_cad_distance_failure_discards_an_otherwise_passing_candidate():
    points, tets, skin = acute_star()
    result = repair(points, tets, skin, cad_distances=lambda nodes, positions: np.full((len(nodes), 2), .2))
    assert result.stats['candidate_below_after'] == 0
    assert not result.accepted
    assert np.array_equal(result.points, points)
    assert len(result.moved_nodes) == 0
    assert result.stats['exact_original_geometry']
    assert result.stats['maximum_boundary_displacement'] == 0
    assert result.stats['relative_volume_change'] == 0
    assert not result.stats['candidate_exact_original_geometry']
    assert result.stats['candidate_maximum_boundary_displacement'] > 0


def test_final_skin_intersection_guard_can_reject_a_quality_passing_proposal(monkeypatch):
    from caelab_prep.reconstruction import linear_skin_guard
    points, tets, skin = acute_star()
    monkeypatch.setattr(linear_skin_guard, 'changed_skin_nonadjacent_clearance',
                        lambda *args, **kwargs: {'accepted': False, 'possible_intersections': [[0, 1]]})
    result = repair(points, tets, skin)
    assert result.stats['candidate_below_after'] == 0
    assert not result.accepted
    assert np.array_equal(result.points, points)
    assert not result.stats['changed_skin_clearance']['accepted']


def test_original_reference_prevents_accumulating_multiple_tolerances():
    points, tets, skin = acute_star()
    changed = points.copy()
    changed[2, 1] += .101
    with pytest.raises(ValueError, match='already exceeds'):
        repair(changed, tets, skin, reference_points=points)
    changed = points.copy()
    changed[0, 1] += .001
    with pytest.raises(ValueError, match='protected CAD'):
        repair(changed, tets, skin, reference_points=points)


def test_positive_tolerance_requires_trimmed_cad_distance_check():
    points, tets, skin = acute_star()
    with pytest.raises(ValueError, match='requires exact trimmed CAD'):
        repair(points, tets, skin, cad_distances=None)


def test_request_cannot_move_a_protected_vertex_or_an_interior_node_as_boundary():
    points, tets, skin = acute_star()
    for permitted in ([0, 2], [2, 6]):
        with pytest.raises(ValueError, match='disjoint skin nodes'):
            repair_tet_boundary_tolerance(points, tets, skin, reference_points=points,
                protected_cad_vertices=[0], allowed_boundary_nodes=permitted)


def test_reported_geometric_bound_scales_with_units():
    points, tets, skin = acute_star()
    points = points*.01 + [30., -40., 50.]
    result = repair(points, tets, skin, maximum_displacement=.001)
    assert result.accepted
    assert result.stats['maximum_boundary_displacement'] <= .001
    assert np.linalg.norm(result.points[2]-points[2]) <= result.stats['linear_skin_additional_hausdorff_bound']
