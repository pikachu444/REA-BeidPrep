"""Closed ring replacement must preserve the actual oriented cavity and floors."""
from collections import defaultdict
import json
from threading import Event

import numpy as np
import pytest

from caelab_prep.reconstruction.tet_edge_ring_repair import repair_edge_rings


# One translated/uniformly scaled six-node neighborhood from the public
# HexMe tire. All six nodes are on its skin; coordinate smoothing cannot
# repair its original four Tets. The alternative diagonal passes both floors.
_POINTS = np.array([
    [-.005279411780050542, .12038532538630405, -.2982051008209981],
    [-.09163311582498784, .3083652004659304, -.399681581616005],
    [-.09163311582498784, -.3468158780535722, .3849253038492855],
    [.09148352270732202, .1854801385705614, -.2004989948572395],
    [.09148352270732202, -.4537638565295508, .600318418383995],
    [.00557859801537893, .18634907016032717, -.08685804493904013],
])
_CELLS = np.array(((0,4,3,5), (0,5,2,4), (0,5,1,2), (0,3,1,5)))


def _skin(points, cells):
    incidence = defaultdict(list)
    for tet in cells:
        for omitted in range(4):
            tri = np.delete(tet, omitted).copy()
            a, b, c = points[tri]
            if np.cross(b-a, c-a)@(points[tet[omitted]]-a) > 0:
                tri[[1,2]] = tri[[2,1]]
            incidence[tuple(sorted(tri))].append(tri)
    assert all(len(group) <= 2 for group in incidence.values())
    result = []
    for group in incidence.values():
        if len(group) == 1:
            tri = group[0]
            result.append(np.roll(tri, -int(np.argmin(tri))))
    return np.array(sorted(map(tuple, result)), dtype=int)


def _quality_volume(points, cells):
    reference = np.array(((1., .5, .5), (0., np.sqrt(3)/2, np.sqrt(3)/6),
                          (0., 0., np.sqrt(2/3))))
    rows = []
    for tet in cells:
        p = points[tet]
        jac = (p[1:]-p[:1]).T
        determinant = np.linalg.det(jac)
        edges = [np.prod([np.linalg.norm(p[i]-p[j]) for j in range(4) if i != j]) for i in range(4)]
        weighted = jac@np.linalg.inv(reference)
        sicn = 3/(np.linalg.norm(weighted)*np.linalg.norm(np.linalg.inv(weighted)))
        rows.append((determinant/max(edges), sicn*np.sign(determinant), determinant/6))
    return np.array(rows)


@pytest.mark.parametrize('scale', [1e-4, 1., 1e4])
def test_boundary_only_four_to_four_passes_with_identical_oriented_skin(scale):
    points = (_POINTS+np.array((3., -2., 1.)))*scale
    cells = _CELLS.copy()
    skin = _skin(points, cells)
    original_points, original_cells = points.copy(), cells.copy()
    for array in (points, cells, skin):
        array.setflags(write=False)
    before = _quality_volume(points, cells)
    saved_progress = []
    repaired, report = repair_edge_rings(points, cells, skin, progress=lambda value: saved_progress.append(
        json.loads(json.dumps(value, allow_nan=False))))
    after = _quality_volume(points, repaired)
    assert report['accepted'] == 1 and report['below_before'] == 1 and report['below_after'] == 0
    assert len(cells) == len(repaired) == 4
    assert np.all(after[:, :2] > [.025, .08])
    assert np.all(after[:, 2] > 0)
    assert after[:, 2].sum() == pytest.approx(before[:, 2].sum(), rel=1e-12)
    np.testing.assert_array_equal(_skin(points, repaired), skin)
    np.testing.assert_array_equal(points, original_points)
    np.testing.assert_array_equal(cells, original_cells)
    assert report['minimum_sj_after'] == pytest.approx(after[:, 0].min(), rel=1e-12)
    assert report['minimum_sicn_after'] == pytest.approx(after[:, 1].min(), rel=1e-12)
    # SICN can decrease within the passing region while the failing SJ is fixed.
    assert after[:, 1].min() < before[:, 1].min()
    assert saved_progress[-1]['accepted'] == 1
    json.dumps(report, allow_nan=False)


def test_existing_outside_edge_conservatively_blocks_a_new_ring_diagonal():
    points = np.vstack((_POINTS, ((3., 4., 5.), (4., 3., 5.))))
    outside = np.array(((2,3,6,7),))
    determinant = np.linalg.det(points[outside[:,1:]]-points[outside[:,:1]])
    outside[determinant < 0, :2] = outside[determinant < 0, 1::-1]
    cells = np.vstack((_CELLS, outside))
    # This additional incidence conflicts with the prospective diagonal.
    # Even an otherwise face-consistent input must not duplicate its ownership.
    repaired, report = repair_edge_rings(points, cells, _skin(points, cells))
    np.testing.assert_array_equal(repaired, cells)
    assert report['accepted'] == 0
    assert report['rejected']['new_edge_has_outside_owner'] > 0


@pytest.mark.parametrize('options', [{'max_flips':0}, {'time_budget_seconds':np.nextafter(0., 1.)}])
def test_exhausted_budget_reports_the_unchanged_failure(options):
    cells, report = repair_edge_rings(_POINTS, _CELLS, _skin(_POINTS, _CELLS), **options)
    np.testing.assert_array_equal(cells, _CELLS)
    assert report['accepted'] == 0 and report['below_after'] == 1 and report['budget_exhausted']


@pytest.mark.parametrize('options', [
    {'minimum_sj':0}, {'minimum_sicn':float('nan')}, {'max_flips':True}, {'max_flips':129},
    {'maximum_ring_degree':3}, {'maximum_ring_degree':8}, {'maximum_ring_degree':True},
    {'time_budget_seconds':0}, {'time_budget_seconds':181},
])
def test_invalid_floors_and_budgets_are_rejected(options):
    with pytest.raises(ValueError):
        repair_edge_rings(_POINTS, _CELLS, _skin(_POINTS, _CELLS), **options)


def test_inward_or_inverted_input_is_rejected_before_a_replacement():
    skin = _skin(_POINTS, _CELLS)
    with pytest.raises(ValueError, match='outward'):
        repair_edge_rings(_POINTS, _CELLS, skin[:, ::-1])
    with pytest.raises(ValueError, match='positive'):
        repair_edge_rings(_POINTS, _CELLS[:, (1,0,2,3)], skin)
    with pytest.raises(ValueError, match='Duplicate'):
        repair_edge_rings(_POINTS, np.vstack((_CELLS, _CELLS[0])), skin)


@pytest.mark.parametrize('during_progress', [False, True])
def test_cancellation_never_exposes_mutated_input(during_progress):
    points, cells = _POINTS.copy(), _CELLS.copy()
    skin = _skin(points, cells)
    cancel = Event()
    if not during_progress:
        cancel.set()
    with pytest.raises(InterruptedError):
        repair_edge_rings(points, cells, skin, cancel=cancel, progress=lambda _:cancel.set())
    np.testing.assert_array_equal(points, _POINTS)
    np.testing.assert_array_equal(cells, _CELLS)


def test_progress_observer_cannot_modify_the_search_or_its_record():
    def observer(snapshot):
        snapshot['accepted'] = 999
        snapshot['changes'].clear()
        snapshot['rejected'].clear()
    repaired, report = repair_edge_rings(_POINTS, _CELLS, _skin(_POINTS, _CELLS), progress=observer)
    assert report['accepted'] == 1 and len(report['changes']) == 1
    assert report['below_after'] == 0
    assert np.all(_quality_volume(_POINTS, repaired)[:, :2] > [.025, .08])


def test_numerically_degenerate_new_cavity_is_rejected_without_aborting_the_search():
    # An actual seven-node cavity from the original HexMe S9 seed. The first
    # three points are collinear. One five-to-six candidate gets a positive
    # direct determinant from roundoff but fails the normalized quality test.
    points = np.array([
        [.034660882966350996,364.6863574,-52.87911544],
        [.047224913309360766,364.6863574,-52.87911544],
        [.0641056392969126,364.6863574,-52.87911544],
        [-.05379085925159899,364.7228000469863,-52.905960760582275],
        [.01917989778489146,364.6841208846685,-52.907590314117165],
        [.04375137599745204,364.6664057338162,-52.90791975242288],
        [.02586177748144562,364.6775902020696,-52.89618704084743],
    ])
    cells = np.array(((5,4,1,2),(0,3,1,4),(6,4,1,5),(6,4,0,1),(1,4,3,2)))
    skin = _skin(points, cells)
    repaired, report = repair_edge_rings(points, cells, skin)
    # A different BLAS can compute an exact zero determinant and reject the
    # same candidate earlier. The portable contract is safe continuation and
    # a valid, non-worsened output, not a particular floating-point branch.
    assert report['below_after'] <= report['below_before']
    assert report['triangulations_checked'] > 1
    assert np.all(_quality_volume(points, repaired)[:,2] > 0)
    np.testing.assert_array_equal(_skin(points, repaired), skin)
    assert _quality_volume(points,repaired)[:,2].sum() == pytest.approx(
        _quality_volume(points,cells)[:,2].sum(),rel=1e-12)


def _two_disjoint_cavities():
    points = np.vstack((_POINTS, _POINTS+(0.,3.,0.)))
    cells = np.vstack((_CELLS, _CELLS+len(_POINTS)))
    return points, cells, _skin(points, cells)


def test_candidate_quality_exception_does_not_hide_a_later_valid_cavity(monkeypatch):
    import caelab_prep.reconstruction.tet_edge_ring_repair as module
    original = module._quality_and_volume
    injected = []
    def quality(points, cells):
        result = original(points, cells)
        if len(cells) == 4 and np.all(result[0] > [.025,.08]) and not injected:
            injected.append(True)
            raise ValueError('Injected normalized candidate degeneracy')
        return result
    monkeypatch.setattr(module, '_quality_and_volume', quality)
    points, cells, skin = _two_disjoint_cavities()
    original_cells = cells.copy()
    repaired, report = repair_edge_rings(points, cells, skin)
    assert injected and report['rejected']['invalid_candidate_quality'] == 1
    assert report['accepted'] == 1 and report['below_before'] == 2 and report['below_after'] == 1
    np.testing.assert_array_equal(cells, original_cells)
    np.testing.assert_array_equal(_skin(points, repaired), skin)
    assert np.all(_quality_volume(points, repaired)[:,2] > 0)


@pytest.mark.parametrize('failing_global_call', [1,2])
def test_input_and_final_global_quality_exceptions_are_not_swallowed(monkeypatch, failing_global_call):
    import caelab_prep.reconstruction.tet_edge_ring_repair as module
    original = module._quality_and_volume
    calls = []
    def quality(points, cells):
        if len(cells) == 8:
            calls.append(True)
            if len(calls) == failing_global_call:
                raise ValueError('Injected global quality error')
        return original(points, cells)
    monkeypatch.setattr(module, '_quality_and_volume', quality)
    with pytest.raises(ValueError, match='Injected global quality error'):
        repair_edge_rings(*_two_disjoint_cavities())
