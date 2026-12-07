"""Constrained smoothing must include every incident Tet and fix the skin."""
from collections import defaultdict
from itertools import combinations
import json

import numpy as np
import pytest

from caelab_prep.reconstruction.tet_seed_smoothing import repair_seed_interior, tet_corner_quality, tet_quality


def _outward_skin(points, cells):
    facets = defaultdict(list)
    for cell in cells:
        for omitted in range(4):
            row = np.array([n for j, n in enumerate(cell) if j != omitted])
            a, b, c = points[row]
            if np.cross(b-a, c-a) @ (points[cell[omitted]]-a) > 0:
                row[[1, 2]] = row[[2, 1]]
            facets[tuple(sorted(row))].append(row)
    assert all(len(rows) <= 2 for rows in facets.values())
    return np.array([rows[0] for rows in facets.values() if len(rows) == 1])


def _quality(points, cells):
    reference = np.array(((1., .5, .5), (0., np.sqrt(3)/2, np.sqrt(3)/6),
                          (0., 0., np.sqrt(2/3))))
    output = []
    for cell in cells:
        p = points[cell]
        delta = (p[1:]-p[0]).T
        determinant = np.linalg.det(delta)
        corner_products = [np.prod([np.linalg.norm(p[i]-p[j]) for j in range(4) if i != j]) for i in range(4)]
        jac = delta @ np.linalg.inv(reference)
        sicn = np.sign(determinant)*3/(np.linalg.norm(jac)*np.linalg.norm(np.linalg.inv(jac)))
        output.append((determinant/max(corner_products), sicn, determinant/6))
    return np.asarray(output)


def _star():
    points = np.array(((0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.), (.24, .24, .001)))
    cells = np.array([(*face, 4) for face in combinations(range(4), 3)])
    determinant = np.linalg.det(points[cells[:, 1:]]-points[cells[:, :1]])
    cells[determinant < 0, :2] = cells[determinant < 0, 1::-1]
    return points, cells, _outward_skin(points, cells)


def _assert_preserved(original, cells, skin, result, report):
    q0, q1 = _quality(original, cells), _quality(result, cells)
    np.testing.assert_array_equal(result[np.unique(skin)], original[np.unique(skin)])
    np.testing.assert_array_equal(_outward_skin(result, cells), skin)
    assert np.all(q1[:, 2] > 0)
    assert q1[:, 2].sum() == pytest.approx(q0[:, 2].sum(), rel=1e-12)
    assert report['minimum_sj_after'] == pytest.approx(q1[:, 0].min(), rel=1e-12)
    assert report['minimum_sicn_after'] == pytest.approx(q1[:, 1].min(), rel=1e-12)
    json.dumps(report, allow_nan=False)


def test_single_star_improves_without_moving_boundary_or_mutating_input():
    points, cells, skin = _star()
    before = points.copy()
    for array in (points, cells, skin):
        array.setflags(write=False)
    result, report = repair_seed_interior(points, cells, skin)
    assert report['below_before'] > 0 and report['below_after'] == 0
    assert report['changed_interior_nodes'] == 1
    assert not report['coupled_trials']
    _assert_preserved(before, cells, skin, result, report)
    np.testing.assert_array_equal(points, before)


def test_expanded_corner_constraints_keep_the_original_quality_feasible_set():
    rng = np.random.default_rng(723)
    points = rng.normal(size=(24, 4, 3))
    reverse = np.linalg.det(points[:, 1:] - points[:, :1]) < 0
    points[reverse] = points[reverse][:, [1, 0, 2, 3]]
    floors = np.array([.025, .08])
    for scale in (.001, 1., 1000.):
        actual = points * scale + np.array([10., -2., 7.]) * scale
        expanded = tet_corner_quality(actual)
        reduced = tet_quality(actual)
        assert expanded.shape == (24, 5)
        np.testing.assert_array_equal(expanded[:, :4].min(axis=1), reduced[:, 0])
        np.testing.assert_array_equal(expanded[:, 4], reduced[:, 1])
        np.testing.assert_array_equal(np.all(expanded >= floors[[0, 0, 0, 0, 1]], axis=1),
                                      np.all(reduced >= floors, axis=1))
        # Independent signed triple products check every corner, not only its
        # minimum; these are the original four inequalities represented directly.
        for row, xyz in enumerate(actual):
            determinant = np.dot(xyz[1] - xyz[0], np.cross(xyz[2] - xyz[0], xyz[3] - xyz[0]))
            expected = [determinant / np.prod([np.linalg.norm(xyz[i] - xyz[j])
                                              for j in range(4) if j != i]) for i in range(4)]
            np.testing.assert_allclose(expanded[row, :4], expected, rtol=2e-12, atol=1e-15)


def test_corner_switch_has_smooth_individual_constraints():
    # Stretching one edge of this symmetric Tet switches the minimum from
    # corner 2/3 to corner 1. Its one-sided minimum slopes differ by .75, while
    # each of the five physical inequalities retains its own smooth derivative.
    points = np.array([[[0., 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]])
    step = 1e-6
    left, right = points.copy(), points.copy()
    left[0, 1, 0] -= step
    right[0, 1, 0] += step
    center = tet_corner_quality(points)[0]
    backward = (center - tet_corner_quality(left)[0]) / step
    forward = (tet_corner_quality(right)[0] - center) / step
    np.testing.assert_allclose(backward, forward, atol=2e-6, rtol=2e-5)
    old_backward = (tet_quality(points)[0, 0] - tet_quality(left)[0, 0]) / step
    old_forward = (tet_quality(right)[0, 0] - tet_quality(points)[0, 0]) / step
    assert old_backward == pytest.approx(.25, abs=1e-6)
    assert old_forward == pytest.approx(-.5, abs=1e-6)


@pytest.mark.parametrize("kind", ["flat", "reversed", "coincident", "nonfinite"])
def test_invalid_trial_cannot_satisfy_expanded_positive_floors(kind):
    points = np.array([[[0., 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]])
    if kind == "flat":
        points[0, 3] = [.2, .2, 0]
    elif kind == "reversed":
        points = points[:, [1, 0, 2, 3]]
    elif kind == "coincident":
        points[0, 3] = points[0, 0]
    else:
        points[0, 3, 0] = np.nan
    values = tet_corner_quality(points)
    assert np.isfinite(values).all()
    assert not np.all(values >= [.025, .025, .025, .025, .08])


def test_optimizer_constraints_do_not_replace_the_final_original_quality_gate(monkeypatch):
    from caelab_prep.reconstruction import tet_seed_smoothing as core

    points, cells, _ = _star()
    patch = points[cells]
    before = patch.copy()
    # An incorrectly optimistic optimizer callback must not turn a deficient
    # physical placement into an accepted repair. The original final audit wins.
    monkeypatch.setattr(core, "tet_corner_quality", lambda p: np.ones((len(p), 5)))
    assert core._star_position(patch, cells == 4, np.array([.025, .08])) is None
    np.testing.assert_array_equal(patch, before)


def test_fixed_bad_tetrahedron_is_reported_without_relocating_cad_nodes():
    points, _, _ = _star()
    points = points[[0, 1, 2, 4]]
    cells = np.array(((0, 1, 2, 3),))
    skin = _outward_skin(points, cells)
    result, report = repair_seed_interior(points, cells, skin)
    np.testing.assert_array_equal(result, points)
    assert report['below_after'] == report['below_before'] == 1
    assert report['changed_interior_nodes'] == 0
    _assert_preserved(points, cells, skin, result, report)


@pytest.mark.parametrize('option', [{'minimum_sj': 0}, {'minimum_sicn': float('nan')},
                                   {'max_coupled_nodes': 5}, {'max_affected_tets': True},
                                   {'max_deficient_seeds': -1}, {'max_deficient_seeds': 33},
                                   {'time_budget_seconds': 0}])
def test_invalid_budgets_and_quality_floors_are_rejected(option):
    with pytest.raises(ValueError):
        repair_seed_interior(*_star(), **option)


def test_invalid_or_inward_input_is_rejected_before_smoothing():
    points, cells, skin = _star()
    with pytest.raises(ValueError, match='outward'):
        repair_seed_interior(points, cells, skin[:, ::-1])
    with pytest.raises(ValueError, match='positive'):
        repair_seed_interior(points, cells[:, (1, 0, 2, 3)], skin)
    points[0, 0] = np.nan
    with pytest.raises(ValueError, match='finite'):
        repair_seed_interior(points, cells, skin)


# A translated/uniformly scaled 49-Tet neighborhood from the public HexMe
# Turbo1 seed. Its four interior control points require coupled constraints;
# all cut-boundary nodes are fixed. No native kernel or large CAD is needed.
_COUPLED_POINTS = [
    [-.6999823298469614, -.1274463194395182, -.7199632787012753],
    [.26901166406929067, -.093419295558272, -.0711434729299837],
    [1., -.1274463194395182, .5550638243264572],
    [.26649032286741736, -.4576449399952193, .10097067828857996],
    [-.21190755993676624, -.3708781311523708, -.333077589715279],
    [.21192954775318776, -.28429111891075104, -.08046439919644403],
    [-.31734498230769287, .07674702157182685, .36824783078982914],
    [-.48688105773817386, .12007713624434085, -.1168671402437192],
    [-.050032597686150634, .49319020389727936, -.23898995814851576],
    [.24126786887596158, .3431806252622174, -.07207731324963546],
    [.07782680397661422, .2958102525193684, .4239881310335066],
    [-.07152010096858802, -.38682835658471815, .23333994560241236],
    [-.1313031980261947, .17770162896297284, -.36526241006261706],
    [-.21733902877468253, .06571575147974823, .14649160736043265],
    [-.17596829955626034, -.08860146299737216, -.10807683117370269],
    [-.02317477523850558, .09344937640727881, .10851430834308441],
    [-.030991853404690697, .2970089740769669, -.03319617515187462],
    [-.29249036059858874, -.28659870808844157, -.19326477425392255],
    [.08451863402685747, .2291614508146681, -.34000807256987625],
    [-.034943943492229824, -.09445402441773146, .17403547148345222],
    [.42737441593557945, .1539427636628227, .4793515744923148],
    [.28628127354642885, -.21089623230824334, .1314678775124669],
    [-.12082044347585458, .18251972399269664, -.04907983383571817],
]
_COUPLED_CELLS = [
    [6,16,7,8], [4,11,5,13], [4,13,5,14], [6,13,7,16], [1,16,12,15],
    [1,18,12,16], [6,19,13,15], [5,15,13,19], [6,15,10,19], [0,15,1,12],
    [0,14,5,15], [0,2,1,15], [0,5,2,15], [6,19,11,13], [8,16,12,18],
    [5,13,11,19], [1,15,2,20], [13,16,15,22], [6,16,8,10], [1,15,10,16],
    [0,12,7,15], [7,12,8,16], [12,22,15,16], [6,15,13,16], [6,16,10,15],
    [1,16,9,18], [8,18,9,16], [1,10,9,16], [8,16,9,10], [3,21,5,15],
    [3,15,10,21], [3,15,5,19], [3,19,10,15], [4,13,7,17], [4,14,7,13],
    [0,15,7,14], [7,15,13,14], [2,20,15,21], [2,15,5,21], [7,16,13,22],
    [7,22,12,16], [7,22,13,15], [5,14,13,15], [4,17,11,13], [6,13,11,17],
    [7,15,12,22], [10,21,15,20], [1,20,10,15], [6,17,7,13],
]


def test_coupled_neighborhood_includes_neighbor_constraints_and_preserves_outer_skin():
    points, cells = np.array(_COUPLED_POINTS), np.array(_COUPLED_CELLS)
    skin = _outward_skin(points, cells)
    before = points.copy()
    for array in (points, cells, skin):
        array.setflags(write=False)
    result, report = repair_seed_interior(points, cells, skin)
    assert report['below_before'] == 1 and report['below_after'] == 0
    assert any(len(trial['nodes']) == 4 and trial['affected_tetrahedra'] == 49
               and trial['minimum_normalized_quality'] > 1 for trial in report['coupled_trials'])
    assert report['changed_interior_nodes'] == 4
    _assert_preserved(before, cells, skin, result, report)
    np.testing.assert_array_equal(points, before)


def test_limited_coupled_budget_retains_honest_partial_result():
    points, cells = np.array(_COUPLED_POINTS), np.array(_COUPLED_CELLS)
    skin = _outward_skin(points, cells)
    result, report = repair_seed_interior(points, cells, skin, max_coupled_nodes=1)
    assert report['below_after'] == 1
    assert all(len(t['nodes']) <= 1 for t in report['coupled_trials'])
    _assert_preserved(points, cells, skin, result, report)


def test_worse_fixed_cell_does_not_consume_the_only_coupled_candidate():
    points, cells = np.array(_COUPLED_POINTS), np.array(_COUPLED_CELLS)
    # A disconnected, immutable sliver is worse than the repairable four-node
    # neighborhood. It must remain reported without starving that neighborhood.
    fixed = np.array(((3., 0., 0.), (4., 0., 0.), (3., 1., 0.), (3.24, .24, .0001)))
    fixed_cell = np.arange(len(points), len(points)+4).reshape(1, 4)
    points = np.vstack((points, fixed))
    cells = np.vstack((cells, fixed_cell))
    skin = _outward_skin(points, cells)
    result, report = repair_seed_interior(points, cells, skin, max_deficient_seeds=1)
    assert report['below_before'] == 2 and report['below_after'] == 1
    assert report['coupled_eligible_seed_count'] == 1
    assert any(len(trial['nodes']) == 4 and trial['minimum_normalized_quality'] > 1
               for trial in report['coupled_trials'])
    assert report['changed_interior_nodes'] == 4
    np.testing.assert_array_equal(result[fixed_cell[0]], points[fixed_cell[0]])
    _assert_preserved(points, cells, skin, result, report)


def test_explicit_extended_candidate_budget_keeps_fixed_geometry_contract():
    points, cells, skin = _star()
    result, report = repair_seed_interior(points, cells, skin, max_deficient_seeds=32)
    assert report['max_deficient_seeds'] == 32
    assert report['below_after'] == 0
    _assert_preserved(points, cells, skin, result, report)
