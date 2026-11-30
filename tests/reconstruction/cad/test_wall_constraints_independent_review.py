"""Small analytic corner cases for the exact midsurface junction helper."""
import math

import numpy as np
import pytest

pytest.importorskip('OCC.Core.gp', reason='pythonocc-core CAD runtime required')
from OCC.Core.gp import gp_Ax1, gp_Ax3, gp_Cylinder, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from caelab_prep.reconstruction.cad.midsurface import _linear_cylinder_point, _group, MidsurfaceConfig
from test_wall_constraints import wall_skins


def junction(start, height, angle=0.):
    transform = gp_Trsf()
    transform.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(2, -1, 3)), angle)
    shift = np.array([17., -23., 41.])
    transform.SetTranslationPart(gp_Vec(*shift))
    rotation = np.array([[transform.Value(i, j) for j in range(1, 4)] for i in range(1, 4)])
    cylinder = gp_Cylinder(gp_Ax3(gp_Pnt(), gp_Dir(0, 0, 1)), 9.)
    cylinder.Transform(transform)
    a = np.array([[0., 1., 0.], [0., 0., 1.]]) @ rotation.T
    b = np.array([height, 5.]) + a @ shift
    point = rotation @ np.array([start, height, 5.]) + shift
    actual = _linear_cylinder_point(point, a, b, cylinder)
    return actual, rotation, shift, a, b


@pytest.mark.parametrize('start', [1e8, -1e8])
@pytest.mark.parametrize('angle', [0., .57])
def test_distant_line_anchor_does_not_turn_two_intersections_into_false_tangent(start, angle):
    actual, rotation, shift, a, b = junction(start, 0., angle)
    expected = rotation @ np.array([math.copysign(9., start), 0., 5.]) + shift
    assert actual is not None
    np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-6)
    np.testing.assert_allclose(a @ actual, b, rtol=0, atol=1e-7)
    local = rotation.T @ (actual - shift)
    assert np.linalg.norm(local[:2]) == pytest.approx(9., abs=1e-6)


@pytest.mark.parametrize('offset', [-1e-8, 0., 1e-8])
@pytest.mark.parametrize('angle', [0., .57])
def test_near_tangent_intersection_and_nonintersection_remain_distinct(offset, angle):
    height = 9. + offset
    actual, rotation, shift, a, b = junction(4., height, angle)
    if offset > 0:
        assert actual is None
    else:
        expected = rotation @ np.array([math.sqrt(max(0., 81. - height * height)), height, 5.]) + shift
        np.testing.assert_allclose(actual, expected, rtol=0, atol=1e-7)
        np.testing.assert_allclose(a @ actual, b, rtol=0, atol=1e-9)


def test_fragmented_skin_choice_does_not_change_under_normal_rotation():
    transform = gp_Trsf()
    transform.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(2, -1, 3)), .57)
    rotation = np.array([[transform.Value(i, j) for j in range(1, 4)] for i in range(1, 4)])
    skins = wall_skins([6., 6.], [10.])
    for skin in skins:
        skin.normal = rotation @ skin.normal
        skin.centre = rotation @ skin.centre
    walls = _group(skins, MidsurfaceConfig())
    assert len(walls) == 1 and walls[0].sources == [0, 1]
