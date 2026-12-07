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


def test_expanded_optimizer_values_cannot_override_original_physical_quality(monkeypatch):
    from caelab_prep.reconstruction import tet_tolerance_repair as core

    points, tets, skin = acute_star()
    # Deliberately optimistic optimizer inequalities cannot replace the physical
    # Tet audit. This tiny permitted movement leaves the acute skin unresolved.
    monkeypatch.setattr(core, 'tet_corner_quality', lambda p: np.ones((len(p), 5)))
    result = repair(points, tets, skin, maximum_displacement=.0001)
    assert not result.accepted
    assert result.stats['candidate_below_after'] > 0
    assert np.array_equal(result.points, points)
    assert len(result.moved_nodes) == 0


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


def separated_stars(count=2):
    points, tets, skin = acute_star()
    return (np.vstack([points + [4*i, 0., 0.] for i in range(count)]),
            np.vstack([tets + 7*i for i in range(count)]),
            np.vstack([skin + 7*i for i in range(count)]))


def repair_separated(points, tets, skin, **kwargs):
    count = len(points)//7
    return repair_tet_boundary_tolerance(points, tets, skin,
        protected_cad_vertices=np.concatenate([np.array([0, 1, 3, 4, 5]) + 7*i for i in range(count)]),
        allowed_boundary_nodes=np.arange(count)*7+2,
        reference_points=kwargs.pop('reference_points', points), maximum_displacement=.1,
        cad_distances=kwargs.pop('cad_distances', lambda nodes, xyz:
            np.repeat(np.linalg.norm(xyz-points[nodes], axis=1)[:, None], 2, axis=1)),
        max_deficient_seeds=1, **kwargs)


def test_multiple_rounds_repair_separate_stars_without_exposing_partial_coordinates():
    from caelab_prep.reconstruction.tet_topology_repair import _quality_and_volume
    points, tets, skin = separated_stars()
    before = points.copy()
    stages = []

    def progress(stats):
        assert np.array_equal(points, before)
        if stats['stage'] == 'round_completed':
            stages.append(stats['rounds'][-1]['below_after'])

    result = repair_separated(points, tets, skin, max_rounds=2, progress=progress)
    assert result.accepted and len(result.stats['rounds']) == 2
    assert stages[0] > 0 and stages[-1] == 0
    assert np.all(tet_quality(result.points[tets]) >= [.025, .08])
    assert np.array_equal(result.moved_boundary_nodes, [2, 9])
    original_volume = _quality_and_volume(points, tets)[1].sum()
    final_volume = _quality_and_volume(result.points, tets)[1].sum()
    assert result.stats['reference_volume'] == original_volume
    assert result.stats['relative_volume_change'] == pytest.approx(abs(final_volume/original_volume-1))
    assert np.array_equal(points, before)


def test_round_limit_discards_all_intermediate_changes():
    points, tets, skin = separated_stars()
    result = repair_separated(points, tets, skin, max_rounds=1)
    assert not result.accepted and len(result.stats['changes']) > 0
    assert result.stats['candidate_below_after'] > 0
    assert np.array_equal(result.points, points) and len(result.moved_nodes) == 0
    assert result.stats['relative_volume_change'] == 0


def test_no_global_count_decrease_ends_retry_without_spending_remaining_rounds():
    points, tets, skin = acute_star()
    result = repair(points, tets, skin, maximum_displacement=1e-5)
    assert not result.accepted and len(result.stats['rounds']) == 1
    assert result.stats['rounds'][0]['below_before'] == result.stats['rounds'][0]['below_after']
    assert np.array_equal(result.points, points)


def test_shared_deadline_after_a_completed_round_rolls_back_the_whole_proposal(monkeypatch):
    from caelab_prep.reconstruction import tet_tolerance_repair as core
    points, tets, skin = separated_stars()
    clock = [0.]
    monkeypatch.setattr(core, 'monotonic', lambda: clock[0])

    def progress(stats):
        if stats['stage'] == 'round_completed':
            clock[0] = 11.

    result = repair_separated(points, tets, skin, max_rounds=2, max_seconds=10., progress=progress)
    assert result.stats['budget_exhausted'] and not result.accepted
    assert len(result.stats['rounds']) == 1 and len(result.stats['changes']) > 0
    assert np.array_equal(result.points, points) and len(result.moved_nodes) == 0


def test_cancellation_between_rounds_never_changes_caller_coordinates():
    from threading import Event
    points, tets, skin = separated_stars()
    before = points.copy()
    cancel = Event()

    def progress(stats):
        if stats['stage'] == 'round_completed':
            cancel.set()

    with pytest.raises(InterruptedError, match='cancelled'):
        repair_separated(points, tets, skin, max_rounds=2, cancel=cancel, progress=progress)
    assert np.array_equal(points, before)


def test_resumed_candidate_volume_change_is_measured_from_the_original_reference():
    from caelab_prep.reconstruction.tet_topology_repair import _quality_and_volume
    points, tets, skin = acute_star()
    first = repair(points, tets, skin)
    reference = points.copy()
    result = repair(first.points, tets, skin, reference_points=reference,
        cad_distances=lambda nodes, xyz: np.repeat(np.linalg.norm(xyz-reference[nodes], axis=1)[:, None], 2, axis=1))
    assert result.accepted and len(result.moved_nodes) == 0
    original_volume = _quality_and_volume(reference, tets)[1].sum()
    final_volume = _quality_and_volume(result.points, tets)[1].sum()
    assert result.stats['relative_volume_change'] == pytest.approx(abs(final_volume/original_volume-1))
    assert result.stats['relative_volume_change'] > 0


def test_coordinate_rounding_is_projected_inside_the_actual_reference_ball():
    from caelab_prep.reconstruction.tet_tolerance_repair import _inside_reference_ball
    original = np.array([[40., -40., 50.], [10., 20., 30.]])
    proposed = original + [[.005, 0., 0.], [.001, 0., 0.]]
    assert np.linalg.norm(proposed[0]-original[0]) > .005
    actual = _inside_reference_ball(proposed, original, .005)
    assert np.all(np.linalg.norm(actual-original, axis=1) <= .005)
    assert np.array_equal(actual[1], proposed[1])


@pytest.mark.parametrize('options', ({'max_rounds': 0}, {'max_rounds': 5},
                                    {'max_rounds': True}, {'max_deficient_seeds': 17}))
def test_round_and_seed_budgets_cannot_exceed_the_bounded_contract(options):
    points, tets, skin = acute_star()
    with pytest.raises(ValueError, match='bounded integer'):
        repair(points, tets, skin, **options)


@pytest.mark.parametrize('stop', ('deadline', 'cancel'))
def test_final_quality_audit_checks_shared_limits_even_without_boundary_changes(monkeypatch, stop):
    from threading import Event
    from caelab_prep.reconstruction import tet_tolerance_repair as core
    points = np.array([[0., 0., 0.], [1., 0., 0.], [.5, np.sqrt(3)/2, 0.],
                       [.5, np.sqrt(3)/6, np.sqrt(2/3)]])
    tets = np.array([[0, 1, 2, 3]])
    skin = np.array([[1, 2, 3], [0, 3, 2], [0, 1, 3], [0, 2, 1]])
    original = points.copy()
    clock, calls = [0.], [0]
    cancel = Event()
    quality = core._quality_and_volume

    def audit(*args):
        result = quality(*args)
        calls[0] += 1
        if calls[0] == 2:
            if stop == 'deadline':
                clock[0] = 11.
            else:
                cancel.set()
        return result

    monkeypatch.setattr(core, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(core, '_quality_and_volume', audit)
    options = dict(protected_cad_vertices=np.arange(4), allowed_boundary_nodes=[],
                   reference_points=points, maximum_displacement=0., max_seconds=10., cancel=cancel)
    if stop == 'cancel':
        with pytest.raises(InterruptedError, match='cancelled'):
            core.repair_tet_boundary_tolerance(points, tets, skin, **options)
    else:
        result = core.repair_tet_boundary_tolerance(points, tets, skin, **options)
        assert result.stats['budget_exhausted'] and not result.accepted
        assert len(result.moved_nodes) == 0
    assert np.array_equal(points, original)
