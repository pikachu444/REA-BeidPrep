"""CAD-free regression cases for the patch optimizer."""
from threading import Event

import numpy as np
import pytest

from caelab_prep.reconstruction.tet_joint_repair import (
    CadChart, _penalty, deficient_components, repair_joint_stars,
)
from caelab_prep.reconstruction.tet_seed_smoothing import tet_quality
from caelab_prep.reconstruction.tet_topology_repair import _FACES


def test_gradient_handles_sign_corner_changes_and_scale():
    rng = np.random.default_rng(836)
    target = np.array([.6] * 4 + [.8])
    points = rng.normal(size=(12, 4, 3))
    for scale in (.001, 1., 1000.):
        x = points * scale
        value, gradient = _penalty(x, target)
        assert np.isfinite(value)
        np.testing.assert_allclose(gradient.sum(axis=1), 0., atol=1e-10 / scale)
        for direction in rng.normal(size=(6, *x.shape)):
            h = 1e-6 * scale
            difference = _penalty(x + h * direction, target)[0] - _penalty(x - h * direction, target)[0]
            assert difference / (2 * h) == pytest.approx(np.sum(gradient * direction), rel=1e-6, abs=1e-7/scale)


def test_shared_vertex_components_exclude_good_connectors_and_scale_linearly():
    count = 20000
    cells = np.arange(count * 4).reshape(count, 4)
    cells[:-2, 0] = 0
    cells[-2, :2] = [0, cells[-1, 0]]
    quality = np.full((count, 2), .01)
    quality[-2] = 1.
    groups = deficient_components(cells, quality, [.025, .08])
    assert list(map(len, groups)) == [count - 2, 1]
    assert groups[1][0] == count - 1


def _patch(interior=False):
    p = np.vstack((np.zeros(3), np.eye(3), [.45, .001, .2 if interior else 0.]))
    cells = np.tile(np.arange(4), (4, 1))
    np.fill_diagonal(cells, 4)
    if not interior:
        cells = cells[:3]
    faces = cells[:, _FACES].reshape(-1, 3)
    _, index, counts = np.unique(np.sort(faces, axis=1), axis=0, return_index=True, return_counts=True)
    return p, cells, faces[index[counts == 1]]


def _chart(inside=True):
    return CadChart(np.array([.45, .001]), np.array([[0., 1.], [0., 1.]]),
                    lambda uv: (np.r_[uv, 0.], np.eye(3)[:2]),
                    lambda uv: inside and sum(uv) < 1.)


@pytest.mark.parametrize('interior', [False, True])
def test_all_incident_elements_improve_without_mutating_input(interior):
    p, cells, skin = _patch(interior)
    original = p.copy()
    p.setflags(write=False)
    moved, params, stats = repair_joint_stars(p, cells, skin, charts={} if interior else {4: _chart()},
        validate_skin=lambda xyz, uv: True, cad_volume=.17)
    assert stats['below_before'] and stats['below_after'] == 0
    np.testing.assert_array_equal(p, original)
    np.testing.assert_array_equal(moved[:4], p[:4])
    assert (tet_quality(moved[cells]) >= [.025, .08]).all()
    if not interior:
        np.testing.assert_array_equal(moved[4], np.r_[params[4], 0.])


@pytest.mark.parametrize('trim,guard', [(False, True), (True, False)])
def test_rejected_geometry_keeps_original(trim, guard):
    p, cells, skin = _patch()
    moved, params, stats = repair_joint_stars(p, cells, skin, charts={4: _chart(trim)},
        validate_skin=lambda xyz, uv: guard, cad_volume=.17)
    assert not params and stats['updates'] == 0
    np.testing.assert_array_equal(p, moved)


def test_fail_closed_for_missing_cad_invalid_skin_lower_floors_and_cancel():
    p, cells, skin = _patch()
    with pytest.raises(ValueError, match='validator'):
        repair_joint_stars(p, cells, skin, charts={4: _chart()})
    with pytest.raises(ValueError, match='outward'):
        repair_joint_stars(p, cells, skin[:, ::-1])
    with pytest.raises(ValueError, match='floors'):
        repair_joint_stars(p, cells, skin, minimum_sj=.01)
    event = Event()
    event.set()
    with pytest.raises(InterruptedError):
        repair_joint_stars(p, cells, skin, cancel=event)
