"""Independent narrow continuations and real near-tangent angular cuts."""
import math

import numpy as np
import pytest

pytest.importorskip('OCC.Core.gp', reason='pythonocc-core CAD runtime required')
from OCC.Core.gp import gp_Ax1, gp_Ax3, gp_Cylinder, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCC.Core.Geom import Geom_CylindricalSurface
from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Transform
from OCC.Core.BRepTools import breptools
from caelab_prep.reconstruction.cad import midsurface
from caelab_prep.reconstruction.cad.audit import surface_area, topology_summary
from test_narrow_continuations import short_bend


def rigid_transform():
    transform = gp_Trsf()
    transform.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(2, -1, 3)), .83)
    shift = np.array([-11., 29., 37.])
    transform.SetTranslationPart(gp_Vec(*shift))
    rotation = np.array([[transform.Value(i, j) for j in range(1, 4)] for i in range(1, 4)])
    return transform, rotation, shift


@pytest.mark.parametrize('length', [.25, .75])
def test_other_short_flange_lengths_survive_rigid_transform_with_exact_shared_seams(length):
    transform, _, _ = rigid_transform()
    source = BRepBuilderAPI_Transform(short_bend(length), transform, True).Shape()
    result = midsurface.extract_midsurface(source)
    assert result.status == 'candidate' and not result.regions
    assert len(result.faces) == 3
    assert surface_area(result.shape) == pytest.approx((2 * length + 2.5 * math.pi) * 40, abs=1e-6)
    assert all(face.thickness == pytest.approx(2., abs=1e-7) for face in result.faces)
    topology = topology_summary(result.shape)
    assert topology['components_by_shared_edges'] == 1
    assert topology['edge_lengths']['two_face_interface'] == pytest.approx(80., abs=1e-7)


@pytest.mark.parametrize('offset', [-1e-7, 0., 1e-7])
@pytest.mark.parametrize('rotate', [False, True])
def test_true_near_tangent_plane_crossing_is_preserved_but_tangent_noise_is_not(monkeypatch, offset, rotate):
    transform, rotation, shift = rigid_transform()
    skins = []
    for radius in (4., 6.):
        surface = Geom_CylindricalSurface(gp_Cylinder(gp_Ax3(gp_Pnt(), gp_Dir(0, 0, 1)), radius))
        face = BRepBuilderAPI_MakeFace(surface, 0., 2 * math.pi, 0., 10., 1e-7).Face()
        if rotate:
            face = BRepBuilderAPI_Transform(face, transform, True).Shape()
        skins.append(midsurface._measure(face, len(skins)))
    normal = rotation @ np.array([1., 0, 0]) if rotate else np.array([1., 0, 0])
    level = 5. + offset + (float(normal @ shift) if rotate else 0.)
    wall = midsurface._Wall(0, [0, 1], [1], 2., 'cylinder')
    plane = midsurface._Wall(1, [], [], 2., 'plane', normal, level)
    monkeypatch.setattr(midsurface, '_adjacent_walls', lambda *args: [plane])
    faces = midsurface._cylinder_face(wall, skins, [wall, plane], [], [])
    assert len(faces) == (3 if offset < 0 else 1)
    assert sum(surface_area(face) for face in faces) == pytest.approx(100 * math.pi, abs=1e-8)
    if offset < 0:
        angle = math.acos((5. + offset) / 5.)
        widths = sorted(breptools.UVBounds(face)[1] - breptools.UVBounds(face)[0] for face in faces)
        np.testing.assert_allclose(widths, [angle, angle, 2 * math.pi - 2 * angle], atol=1e-8, rtol=0)
