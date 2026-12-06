"""Fixed-coordinate edge removal, independent boundary/quality checks."""
from collections import defaultdict
import json
import math

import numpy as np
import pytest

from caelab_prep.reconstruction.tet_topology_repair import repair_three_to_two


_OUTWARD = np.array(((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)))


def _positive(points, cells):
    cells = np.asarray(cells, dtype=np.int64).copy()
    p = points[cells]
    negative = np.linalg.det((p[:, 1:]-p[:, :1]).transpose(0, 2, 1)) < 0
    cells[negative, :2] = cells[negative, 1::-1]
    return cells


def _skin(cells):
    owners = defaultdict(list)
    for row in cells[:, _OUTWARD].reshape(-1, 3):
        owners[tuple(sorted(map(int, row)))].append(row)
    return np.asarray([rows[0] for rows in owners.values() if len(rows) == 1], dtype=np.int64)


def _boundary_cycles(cells):
    boundary = _skin(cells)
    return {tuple(np.roll(row, -int(np.argmin(row)))) for row in boundary}


def _scores(points, cells):
    p = points[cells]
    ref = np.array(((1., .5, .5), (0., math.sqrt(3)/2, math.sqrt(3)/6), (0., 0., math.sqrt(2/3))))
    matrix = (p[:, 1:]-p[:, :1]).transpose(0, 2, 1) @ np.linalg.inv(ref)
    sicn = 3/(np.linalg.norm(matrix, axis=(1, 2))*np.linalg.norm(np.linalg.inv(matrix), axis=(1, 2)))
    corners = ((0, 1, 2, 3), (1, 0, 3, 2), (2, 0, 1, 3), (3, 0, 2, 1))
    sj = []
    for c, a, b, d in corners:
        x, y, z = (p[:, i]-p[:, c] for i in (a, b, d))
        sj.append(np.einsum("ij,ij->i", np.cross(x, y), z)/(np.linalg.norm(x, axis=1)*np.linalg.norm(y, axis=1)*np.linalg.norm(z, axis=1)))
    return np.column_stack((np.min(sj, axis=0), sicn))


def _bipyramid():
    # The central edge passes close to one side of the triangular equator.
    # All five nodes are on the boundary; an interior-point mover has no DOF.
    points = np.array(((.4, .001, 1.), (.4, .001, -1.), (0., 0., 0.), (1., 0., 0.), (0., 1., 0.)))
    cells = _positive(points, ((0, 1, 2, 3), (0, 1, 3, 4), (0, 1, 4, 2)))
    return points, cells, _skin(cells)


def test_three_to_two_keeps_read_only_coordinates_and_oriented_skin():
    points, cells, skin = _bipyramid()
    snapshots = [a.copy() for a in (points, cells, skin)]
    for array in (points, cells, skin):
        array.setflags(write=False)
    result, stats = repair_three_to_two(points, cells, skin)
    assert len(result) == 2 and stats["flips_applied"] == 1
    assert stats["below_before"] == 1 and stats["below_after"] == 0
    assert _boundary_cycles(result) == _boundary_cycles(cells)
    assert np.all(_scores(points, result).min(0) > np.maximum((.025, .08), _scores(points, cells).min(0)))
    assert stats["volume_after"] == pytest.approx(stats["volume_before"], rel=1e-13)
    assert all(np.array_equal(a, original) for a, original in zip((points, cells, skin), snapshots))
    json.dumps(stats, allow_nan=False)


def test_relabeling_rotation_and_units_do_not_select_model_specific_nodes():
    points, cells, skin = _bipyramid()
    rotation, _ = np.linalg.qr(np.array(((1., 2., 4.), (-1., 3., 5.), (.5, -2., 1.))))
    rotation[:, 0] *= np.linalg.det(rotation)
    order = np.array((3, 0, 4, 1, 2))
    inverse = np.argsort(order)
    moved = (points[order] @ rotation + (20., -12., 8.))*1000
    result, stats = repair_three_to_two(moved, inverse[cells[::-1]], inverse[skin[::-1]])
    assert len(result) == 2 and stats["below_after"] == 0
    assert _boundary_cycles(result) == _boundary_cycles(inverse[cells])
    assert np.all(_scores(moved, result) > (.025, .08))


@pytest.mark.parametrize("budget,expected_flips", [(0, 0), (1, 1), (2, 2)])
def test_separated_cavities_and_flip_budget(budget, expected_flips):
    points, cells, _ = _bipyramid()
    points = np.vstack((points, points+(4, 0, 0)))
    cells = np.vstack((cells, cells+5))
    skin = _skin(cells)
    result, stats = repair_three_to_two(points, cells, skin, max_flips=budget)
    assert stats["flips_applied"] == expected_flips
    assert len(result) == 6-expected_flips and stats["below_after"] == 2-expected_flips
    assert _boundary_cycles(result) == _boundary_cycles(cells)
    assert stats["edges_checked"] <= stats["edge_check_budget"]
    assert stats["budget_exhausted"] == (budget < 2)


def test_existing_outside_owner_of_new_internal_face_is_not_reused():
    points, cells, _ = _bipyramid()
    points = np.vstack((points, (.3, .3, 2.)))
    # Adversarial existing cell with the proposed equator as one of its faces.
    # The degree-three cavity must not gain a third owner on that face.
    cells = np.vstack((cells, _positive(points, ((2, 3, 4, 5),))))
    result, stats = repair_three_to_two(points, cells, _skin(cells))
    np.testing.assert_array_equal(result, cells)
    assert stats["flips_applied"] == 0
    assert stats["rejected"]["new_internal_face_has_outside_owner"] == 1


def test_overlapping_cavities_use_current_cells_and_report_remaining_failures():
    # Fixed convex-domain triangulation: initial eligible edge cavities (4,7)
    # and (1,6) share cell 8. Later accepted cavities consume earlier new cells.
    # This fixture needs no triangulation package or random search at runtime.
    points = np.array((
        (-.8019314252534474, -1.324358995628145, -.24836162209524854),
        (.4204452380655215, 1.1360465324896427, .10970639932180819),
        (-.5526473205362324, -.7847803553442784, .7487457707345911),
        (1.6347830429585775, .27276877584472176, -1.2333286640307717),
        (-.9582652054360887, 1.6000190889991115, .2028824405086084),
        (-1.7321348424395848, -.08369619281702581, -1.1632259734447485),
        (-.6292880940615545, -.48800582327685743, -.7133133716322436),
        (.5533784703532895, -.06308597192528916, -.5894312580326048),
    ))
    cells = np.array(((1, 4, 3, 5), (7, 1, 3, 5), (1, 7, 4, 5),
                      (7, 1, 2, 3), (6, 7, 3, 5), (6, 2, 4, 5),
                      (7, 6, 4, 5), (1, 6, 2, 4), (6, 1, 7, 4),
                      (1, 6, 7, 2), (0, 6, 3, 5), (6, 0, 2, 5),
                      (0, 7, 2, 3), (0, 6, 7, 3), (6, 0, 7, 2)))
    skin = _skin(cells)
    snapshots = [a.copy() for a in (points, cells, skin)]
    floor = np.array((.14150664263313986, .29280240467708507))
    result, stats = repair_three_to_two(points, cells, skin, minimum_sj=floor[0],
                                        minimum_sicn=floor[1], max_flips=8)
    assert stats["flips_applied"] == 3 and len(result) == 12
    current = {tuple(sorted(row)) for row in cells}
    inserted = set()
    used_inserted_cell = False
    for change in stats["changes"]:
        old = {tuple(sorted(row)) for row in change["old_tetrahedra"]}
        new = {tuple(sorted(row)) for row in change["new_tetrahedra"]}
        assert len(old) == 3 and len(new) == 2 and old <= current
        assert not new.intersection(current-old)
        used_inserted_cell |= bool(old.intersection(inserted))
        current.difference_update(old)
        current.update(new)
        inserted.update(new)
    assert used_inserted_cell
    assert current == {tuple(sorted(row)) for row in result}
    assert _boundary_cycles(result) == _boundary_cycles(cells)
    quality = _scores(points, result)
    assert np.all(quality > 0)
    assert np.all(quality.min(0) >= _scores(points, cells).min(0)-1e-14)
    assert stats["below_after"] == np.count_nonzero(np.any(quality < floor, axis=1)) == 4
    assert not stats["budget_exhausted"]
    assert stats["volume_after"] == pytest.approx(stats["volume_before"], rel=1e-13)
    assert all(np.array_equal(a, original) for a, original in zip((points, cells, skin), snapshots))


def test_boundary_edges_are_not_removed_to_rescue_a_single_bad_tet():
    points = np.array(((0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (.2, .2, .001)))
    cells = np.array(((0, 1, 2, 3),))
    result, stats = repair_three_to_two(points, cells, _skin(cells))
    np.testing.assert_array_equal(result, cells)
    assert stats["below_after"] == 1 and stats["flips_applied"] == 0
    assert stats["rejected"]["boundary_edge"] == 6


@pytest.mark.parametrize("failure", ["duplicate_tet", "repeated_node", "negative_tet", "missing_skin", "inward_skin", "nan_point", "floating_connectivity"])
def test_invalid_input_complex_is_rejected(failure):
    points, cells, skin = _bipyramid()
    if failure == "duplicate_tet":
        cells = np.vstack((cells, cells[0]))
    elif failure == "repeated_node":
        cells[0, 1] = cells[0, 0]
    elif failure == "negative_tet":
        cells[0, :2] = cells[0, 1::-1]
    elif failure == "missing_skin":
        skin = skin[:-1]
    elif failure == "inward_skin":
        skin[0] = skin[0, (0, 2, 1)]
    elif failure == "nan_point":
        points[0, 0] = np.nan
    else:
        cells = cells.astype(float)
    with pytest.raises(ValueError):
        repair_three_to_two(points, cells, skin)


@pytest.mark.parametrize("kwargs", [{"minimum_sicn": np.nan}, {"minimum_sj": np.inf},
                                     {"minimum_sj": 0}, {"minimum_sicn": 1.01},
                                     {"max_flips": -1}, {"max_flips": 1.5}, {"max_flips": True}])
def test_invalid_quality_or_budget_is_rejected(kwargs):
    with pytest.raises(ValueError):
        repair_three_to_two(*_bipyramid(), **kwargs)
