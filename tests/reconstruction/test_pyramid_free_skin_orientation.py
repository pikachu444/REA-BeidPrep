"""Distinguish preserved surface winding from actual outward orientation."""

import numpy as np
import pytest

from caelab_prep.adapters.pyramid_free_mesh import face_incidence
from caelab_prep.reconstruction.pyramid_free import PyramidFreeSubdivision


_POINTS = np.array(((0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)))
_OUTWARD_TET = np.array(((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)))


def _skin(triangles=(), quads=()):
    return {2: np.asarray(triangles, dtype=np.int64).reshape(-1, 3),
            3: np.asarray(quads, dtype=np.int64).reshape(-1, 4)}


def test_outward_tet_skin_accepts_cyclic_rotations():
    # Verify the fixture's orientation geometrically, independently of the
    # adapter's face table and canonical-key convention.
    xyz = _POINTS[_OUTWARD_TET]
    normals = np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0])
    assert np.all(np.einsum("ij,ij->i", normals, xyz.mean(1) - _POINTS.mean(0)) > 0)
    stats = face_incidence({4: np.array(((0, 1, 2, 3),))}, _skin(np.roll(_OUTWARD_TET, 1, axis=1)))
    assert stats["exterior_3"] == 4 and stats["interior_3"] == 0


@pytest.mark.parametrize("which", [0, 1, 2, 3, "all"])
def test_inward_source_triangles_are_rejected(which):
    skin = _OUTWARD_TET.copy()
    selected = slice(None) if which == "all" else [which]
    skin[selected] = skin[selected][:, (0, 2, 1)]
    with pytest.raises(ValueError, match="not outward"):
        face_incidence({4: np.array(((0, 1, 2, 3),))}, _skin(skin))


@pytest.mark.parametrize("reverse", [False, True])
def test_quad_skin_uses_cyclic_winding_without_sorting_away_direction(reverse):
    points = np.array(((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
                       (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)))
    quads = np.array(((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                      (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)))
    xyz = points[quads]
    normals = np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0])
    assert np.all(np.einsum("ij,ij->i", normals, xyz.mean(1) - points.mean(0)) > 0)
    quads = np.roll(quads, 2, axis=1)
    if reverse:
        quads[3] = quads[3, (0, 3, 2, 1)]
        with pytest.raises(ValueError, match="not outward"):
            face_incidence({5: np.arange(8).reshape(1, 8)}, _skin(quads=quads))
    else:
        assert face_incidence({5: np.arange(8).reshape(1, 8)}, _skin(quads=quads))["exterior_4"] == 6


def test_internal_shared_face_remains_oppositely_oriented():
    # Two positive tetrahedra on opposite sides of the common base.
    tets = np.array(((0, 1, 2, 3), (0, 2, 1, 4)))
    surfaces = np.concatenate((tets[0][_OUTWARD_TET], tets[1][_OUTWARD_TET]))
    internal = np.all(np.sort(surfaces, axis=1) == (0, 1, 2), axis=1)
    stats = face_incidence({4: tets}, _skin(surfaces[~internal]))
    assert stats["interior_3"] == 1 and stats["exterior_3"] == 6
    with pytest.raises(ValueError, match="Non-manifold|duplicate"):
        face_incidence({4: tets}, _skin(surfaces))


@pytest.mark.parametrize("tet", [((0, 1, 2, 3),), ((0, 2, 1, 3),)])
def test_parent_tet_normalization_keeps_outward_skin_requirement(tet):
    mesh = PyramidFreeSubdivision.from_tetrahedra(_POINTS, np.asarray(tet))
    cells = {4: mesh.tet4, 5: mesh.hex8, 6: mesh.wedge6}
    tri, quad = mesh.refine_triangles(_OUTWARD_TET)
    stats = face_incidence(cells, _skin(tri, quad))
    assert stats["exterior_3"] == stats["exterior_4"] == 12
    # The subdivision correctly preserves the supplied inward winding too;
    # the independent incidence check must reject it instead of legitimizing it.
    tri, quad = mesh.refine_triangles(_OUTWARD_TET[:, (0, 2, 1)])
    with pytest.raises(ValueError, match="not outward"):
        face_incidence(cells, _skin(tri, quad))
