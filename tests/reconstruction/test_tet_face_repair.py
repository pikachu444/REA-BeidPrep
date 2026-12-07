"""Physical five-node cavity, immutable boundary and refusal contracts."""
from threading import Event

import numpy as np
import pytest

from caelab_prep.reconstruction.tet_face_repair import repair_two_to_three

# A normalized real five-node cavity. Its two-Tet decomposition misses SJ,
# while the three-Tet decomposition passes both independently measured floors.
POINTS = np.array([
    [.06733238825264568, -.06718069639446919, -.3733763598353708],
    [.06360423394184042, -.1495012555223565, -.33290816068908824],
    [-.2587125822534303, .12497271912477978, .4833840318897751],
    [-.02420805577295383, .162412090604596, .3214603220518297],
    [.1519840158318992, -.07070285781255009, -.09855983341713975],
])
CELLS = np.array([[0, 3, 2, 4], [0, 2, 1, 4]])


def boundary(points, cells):
    from itertools import combinations
    faces = {}
    for cell in cells:
        for row in combinations(cell, 3):
            key = tuple(sorted(row))
            if key in faces:
                del faces[key]
                continue
            row = list(row)
            opposite = next(n for n in cell if n not in row)
            a, b, c = points[row]
            if np.cross(b-a, c-a) @ (points[opposite]-a) > 0:
                row[1], row[2] = row[2], row[1]
            faces[key] = row
    return np.asarray(list(faces.values()))


def volume(points, cells):
    p = points[cells]
    return np.linalg.det(p[:, 1:]-p[:, :1]).sum()/6


@pytest.mark.parametrize('scale', [1e-5, 1., 1e5])
def test_real_face_flip_passes_both_floors_without_moving_the_boundary(scale):
    points, cells = POINTS*scale, CELLS.copy()
    skin = boundary(points, cells)
    before = [a.copy() for a in (points, cells, skin)]
    for a in (points, cells, skin):a.setflags(write=False)
    result, report = repair_two_to_three(points, cells, skin)
    assert report['flips_applied'] == 1
    assert report['below_before'] == 1 and report['below_after'] == 0
    assert len(result) == 3 and all({1, 3}.issubset(row) for row in result)
    assert report['minimum_quality_after'] == pytest.approx([.028782413673, .188326110143], rel=1e-8)
    assert report['minimum_quality_after'][1] < report['minimum_quality_before'][1]
    assert volume(points, result) == pytest.approx(volume(points, cells), rel=1e-12)
    expected = {tuple(sorted(row)) for row in skin}
    assert {tuple(sorted(row)) for row in boundary(points, result)} == expected
    for current, original in zip((points, cells, skin), before):np.testing.assert_array_equal(current, original)


def test_zero_budget_and_too_high_floor_keep_the_complete_original_domain():
    skin = boundary(POINTS, CELLS)
    for options in ({'max_flips': 0}, {'minimum_sj': .1}):
        result, report = repair_two_to_three(POINTS, CELLS, skin, **options)
        np.testing.assert_array_equal(result, CELLS)
        assert report['flips_applied'] == 0 and report['below_after'] > 0


def test_reversed_or_incomplete_skin_and_duplicate_cells_are_rejected():
    skin = boundary(POINTS, CELLS)
    for cells, surface in [(CELLS,skin[:,::-1]), (CELLS,skin[:-1]), (np.vstack((CELLS,CELLS[:1])),skin)]:
        with pytest.raises(ValueError):repair_two_to_three(POINTS,cells,surface)


def test_nonconvex_bipyramid_cannot_be_filled_across_an_exterior_diagonal():
    points=np.array(((0.,0.,0.),(1.,0.,0.),(0.,1.,0.),(2.,2.,.01),(3.,3.,-.01)))
    cells=np.array(((0,1,2,3),(0,2,1,4)))
    skin=boundary(points,cells)
    result,report=repair_two_to_three(points,cells,skin)
    np.testing.assert_array_equal(result,cells)
    assert report['flips_applied']==0 and report['below_after']==2
    assert report['rejected'].get('changed_oriented_cavity_boundary',0)>0


@pytest.mark.parametrize('options', [
    {'max_flips': True}, {'max_flips': -1}, {'max_flips': 65},
    {'minimum_sj': 0}, {'minimum_sicn': float('nan')}, {'time_budget_seconds': 0},
    {'time_budget_seconds': 181},
])
def test_invalid_budgets_and_quality_floors_are_rejected(options):
    with pytest.raises(ValueError):repair_two_to_three(POINTS,CELLS,boundary(POINTS,CELLS),**options)


def test_cancelled_repair_does_not_modify_any_input():
    cancel=Event();cancel.set()
    points,cells=POINTS.copy(),CELLS.copy();skin=boundary(points,cells)
    with pytest.raises(InterruptedError):repair_two_to_three(points,cells,skin,cancel=cancel)
    np.testing.assert_array_equal(points,POINTS);np.testing.assert_array_equal(cells,CELLS)


def test_unstable_candidate_is_refused_and_other_cavities_remain_available(monkeypatch):
    import caelab_prep.reconstruction.tet_face_repair as module
    points = np.vstack((POINTS, POINTS + [10., 0., 0.]))
    cells = np.vstack((CELLS, CELLS + 5))
    skin = boundary(points, cells)
    original_quality = module._quality_and_volume
    refused = []

    def quality_with_unstable_first_candidate(xyz, proposed):
        if len(proposed) == 3 and not refused:
            refused.append(proposed.copy())
            raise ValueError('Normalized near-flat candidate has nonpositive quality')
        return original_quality(xyz, proposed)

    monkeypatch.setattr(module, '_quality_and_volume', quality_with_unstable_first_candidate)
    result, report = repair_two_to_three(points, cells, skin)
    assert len(refused) == 1
    assert report['rejected']['invalid_candidate_quality'] == 1
    assert report['flips_applied'] == 1 and report['below_after'] == 1
    assert len(result) == 5
    assert volume(points, result) == pytest.approx(volume(points, cells), rel=1e-12)
    assert {tuple(sorted(row)) for row in boundary(points, result)} == {tuple(sorted(row)) for row in skin}


def test_invalid_input_quality_is_not_suppressed(monkeypatch):
    import caelab_prep.reconstruction.tet_face_repair as module

    def invalid_input(*args):
        raise ValueError('Invalid input complex')

    monkeypatch.setattr(module, '_quality_and_volume', invalid_input)
    with pytest.raises(ValueError, match='Invalid input complex'):
        repair_two_to_three(POINTS, CELLS, boundary(POINTS, CELLS))
