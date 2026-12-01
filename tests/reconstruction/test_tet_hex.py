"""Independent topology, finite-difference and elasticity checks of Tet4 dicing."""
from collections import defaultdict
import itertools
import threading

import numpy as np
import pytest

from caelab_prep.reconstruction.tet_hex import subdivide_tet4


HEX_FACES = np.array([(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                      (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])


def adjacent_tets():
    p = np.array([(0., 0., 0.), (2., .2, .1), (.3, 1.5, .1),
                  (.2, .3, 1.2), (.1, .2, -.8)])
    return p, np.array([(0, 1, 2, 3), (0, 2, 1, 4)])


def rotated(cycle):
    i = np.argmin(cycle)
    return tuple(np.roll(cycle, -i))


def face_inventory(mesh):
    inventory = defaultdict(list)
    for i, cell in enumerate(mesh.hexahedra):
        for face in cell[HEX_FACES]:
            inventory[tuple(sorted(face))].append((i, face))
    return inventory


def test_two_adjacent_tets_share_three_quads_and_preserve_linear_boundary():
    p, t = adjacent_tets()
    first = subdivide_tet4(p, t)
    # A reordered/reversed input skin keeps its caller's face-tag ordering.
    boundary = first.source_boundary_triangles[::-1, ::-1]
    tags = np.arange(10, 16, dtype=np.int32)
    mesh = subdivide_tet4(p, t, part_ids=np.array([901, 212], dtype=np.int32),
                         boundary_triangles=boundary, boundary_tags=tags)
    assert mesh.points.shape == (23, 3)
    assert mesh.hexahedra.shape == (8, 8)
    assert len(mesh.source_edges) == 9 and len(mesh.source_faces) == 7
    assert np.array_equal(mesh.points[:len(p)], p)
    assert np.array_equal(mesh.parent_tetrahedra, np.repeat([0, 1], 4))
    assert np.array_equal(mesh.part_ids, np.repeat([901, 212], 4))
    assert mesh.part_ids.dtype == np.int32
    assert np.array_equal(mesh.source_boundary_triangles, boundary)
    assert np.array_equal(mesh.boundary_tags, np.repeat(tags, 3))
    assert np.array_equal(mesh.boundary_parent_triangles, np.repeat(np.arange(6), 3))
    inventory = face_inventory(mesh)
    assert sum(len(v) == 1 for v in inventory.values()) == 18
    assert sum(len(v) == 2 for v in inventory.values()) == 15
    crossing_parents = 0
    for occurrences in inventory.values():
        assert len(occurrences) in (1, 2)
        if len(occurrences) == 2:
            (a, fa), (b, fb) = occurrences
            assert rotated(fa) == rotated(fb[::-1])
            crossing_parents += mesh.parent_tetrahedra[a] != mesh.parent_tetrahedra[b]
    assert crossing_parents == 3
    skin = {tuple(sorted(q)) for q in mesh.boundary_quads}
    assert skin == {k for k, v in inventory.items() if len(v) == 1}
    for i, tri in enumerate(boundary):
        xyz = p[tri]
        basis = np.column_stack((xyz[1] - xyz[0], xyz[2] - xyz[0]))
        normal = np.cross(basis[:, 0], basis[:, 1])
        area = 0.
        for q in mesh.points[mesh.boundary_quads[3*i:3*i+3]]:
            bary, _, _, _ = np.linalg.lstsq(basis, (q - xyz[0]).T, rcond=None)
            np.testing.assert_allclose((basis @ bary).T, q - xyz[0], atol=1e-14)
            assert np.all(bary >= -1e-14) and np.all(bary.sum(axis=0) <= 1 + 1e-14)
            area += .5 * np.linalg.norm(np.cross(q[1] - q[0], q[2] - q[0]))
            area += .5 * np.linalg.norm(np.cross(q[2] - q[0], q[3] - q[0]))
        assert area == pytest.approx(np.linalg.norm(normal) / 2, rel=1e-14)
    for name in ('points', 'hexahedra', 'part_ids', 'boundary_tags', 'parent_tetrahedra'):
        assert not getattr(mesh, name).flags.writeable
    assert np.array_equal(p, adjacent_tets()[0])
    assert np.array_equal(t, adjacent_tets()[1])


def interpolate(cell_points, location):
    # Deliberately independent: eight bilinear base-face weights interpolated
    # between bottom and top, rather than the production derivative evaluator.
    x, y, z = (np.asarray(location) + 1) / 2
    base = np.array([(1-x)*(1-y), x*(1-y), x*y, (1-x)*y])
    return ((1-z) * base) @ cell_points[:4] + (z * base) @ cell_points[4:]


def test_all_corner_and_gauss_jacobians_and_integrated_volumes_independently():
    from caelab_prep.reconstruction.fibre.solver import integration_points

    p, t = adjacent_tets()
    mesh = subdivide_tet4(p, t)
    corners = tuple(itertools.product((-1., 1.), repeat=3))
    gauss = tuple(itertools.product((-1/np.sqrt(3), 1/np.sqrt(3)), repeat=3))
    epsilon = 2e-5
    for i, cell in enumerate(mesh.points[mesh.hexahedra]):
        minimum = np.inf
        for offset, locations in enumerate((corners, gauss)):
            determinants = []
            for location in locations:
                jac = np.column_stack([
                    (interpolate(cell, np.asarray(location) + epsilon*np.eye(3)[axis])
                     - interpolate(cell, np.asarray(location) - epsilon*np.eye(3)[axis])) / (2*epsilon)
                    for axis in range(3)])
                det = np.linalg.det(jac)
                assert det > 0
                determinants.append(det)
                minimum = min(minimum, det / np.prod(np.linalg.norm(jac, axis=0)))
            reported = (mesh.quality.corner_minimum_determinant if offset == 0
                        else mesh.quality.gauss_minimum_determinant)[i]
            assert min(determinants) == pytest.approx(reported, rel=2e-9)
        assert minimum == pytest.approx(mesh.quality.minimum_scaled_jacobian[i], rel=2e-9)
        volume = sum(weight for _, weight in integration_points(cell))
        assert volume == pytest.approx(mesh.quality.volume[i], rel=1e-13)
    expected = np.linalg.det(np.swapaxes(p[t[:, 1:]] - p[t[:, :1]], 1, 2)) / 6
    np.testing.assert_allclose(mesh.quality.volume.reshape(-1, 4),
                               np.repeat(expected[:, None] / 4, 4, axis=1), rtol=1e-13)


def test_linear_elastic_patch_recovers_free_nodes_strain_stress_and_energy():
    from caelab_prep.reconstruction.fibre.solver import integration_points

    p, t = adjacent_tets()
    mesh = subdivide_tet4(p, t)
    # Homogeneous isotropic elasticity, independent of the converter's quality.
    young, poisson = 210000., .29
    lam = young * poisson / ((1+poisson)*(1-2*poisson))
    mu = young / (2*(1+poisson))
    stiffness = np.zeros((6, 6))
    stiffness[:3, :3] = lam
    stiffness[np.arange(3), np.arange(3)] += 2*mu
    stiffness[3:, 3:] = mu * np.eye(3)
    affine = np.array([[.012, -.004, .003], [.007, -.008, .006], [-.002, .005, .009]])
    translation = np.array([.11, -.08, .06])
    expected_u = (mesh.points @ affine.T + translation).ravel()
    expected_strain = np.array([affine[0, 0], affine[1, 1], affine[2, 2],
                                affine[0, 1]+affine[1, 0], affine[1, 2]+affine[2, 1],
                                affine[2, 0]+affine[0, 2]])
    dofs = np.arange(3*len(mesh.points)).reshape(-1, 3)
    global_k = np.zeros((expected_u.size, expected_u.size))
    for cell in mesh.hexahedra:
        indices = dofs[cell].ravel()
        for b, dv in integration_points(mesh.points[cell]):
            global_k[np.ix_(indices, indices)] += b.T @ stiffness @ b * dv
    constrained = dofs[np.unique(mesh.boundary_quads)].ravel()
    free = np.setdiff1d(np.arange(expected_u.size), constrained)
    assert len(free) == 9  # Both cell centroids and the common face centroid.
    actual_u = expected_u.copy()
    actual_u[free] = np.linalg.solve(global_k[np.ix_(free, free)],
                                    -global_k[np.ix_(free, constrained)] @ expected_u[constrained])
    np.testing.assert_allclose(actual_u, expected_u, rtol=1e-12, atol=1e-14)
    np.testing.assert_allclose((global_k @ actual_u)[free], 0, atol=1e-10)
    for cell in mesh.hexahedra:
        indices = dofs[cell].ravel()
        for b, _ in integration_points(mesh.points[cell]):
            strain = b @ actual_u[indices]
            np.testing.assert_allclose(strain, expected_strain, rtol=1e-11, atol=1e-14)
            np.testing.assert_allclose(stiffness @ strain, stiffness @ expected_strain,
                                       rtol=1e-11, atol=1e-9)
    source_volume = sum(sum(dv for _, dv in integration_points(p[cell])) for cell in t)
    energy = .5 * expected_strain @ stiffness @ expected_strain * source_volume
    assert .5 * actual_u @ global_k @ actual_u == pytest.approx(energy, rel=1e-12)


def test_coincident_independent_parts_are_not_welded():
    p = np.array([(0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)])
    mesh = subdivide_tet4(np.concatenate((p, p)), np.array([(0, 1, 2, 3), (4, 5, 6, 7)]),
                         part_ids=np.array([17, 44]))
    assert len(mesh.points) == 30
    assert len(mesh.boundary_quads) == 24
    assert not set(mesh.hexahedra[:4].ravel()) & set(mesh.hexahedra[4:].ravel())
    assert mesh.part_ids.tolist() == [17]*4 + [44]*4


@pytest.mark.parametrize('offset', [1e5, 1e6])
def test_translated_valid_tets_use_coordinate_roundoff_bound(offset):
    p = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.],
                  [0., 0., 1.], [0., 0., -1.]]) + [offset, -offset, offset]
    mesh = subdivide_tet4(p, np.array([[0, 1, 2, 3], [0, 2, 1, 4]]))
    assert np.array_equal(mesh.points[:len(p)], p)
    assert mesh.quality.corner_minimum_determinant.min() > 0
    assert mesh.quality.gauss_minimum_determinant.min() > 0
    # An independent conservative surface-volume bound: the area of each parent
    # is below 3, and its centroid error cannot exceed eight source-coordinate
    # ULPs per component. Check observed error against that geometric budget.
    budget = 8*np.spacing(offset+1)*np.sqrt(3)*3
    assert np.max(abs(mesh.quality.volume.reshape(-1, 4).sum(axis=1)-1/6)) < budget


@pytest.mark.parametrize('offset', [1e8, 1e12])
def test_large_coordinate_ulp_cannot_authorize_large_relative_volume_change(offset):
    p = np.eye(4, 3, k=-1) + [offset, -offset, offset]
    with pytest.raises(ValueError, match='coordinate origin'):
        subdivide_tet4(p, np.array([[0, 1, 2, 3]]))


def test_coordinate_collapse_is_still_rejected_at_large_offset():
    p = np.eye(4, 3, k=-1) + [1e15, -1e15, 1e15]
    with pytest.raises(ValueError, match='Jacobian'):
        subdivide_tet4(p, np.array([[0, 1, 2, 3]]))


@pytest.mark.parametrize('kind', ['inverted', 'duplicate', 'same_side', 'nonmanifold',
                                  'repeated_node', 'nonfinite', 'wrong_skin', 'floating_ids'])
def test_invalid_source_is_rejected_without_partial_conversion(kind):
    p, t = adjacent_tets()
    options = {}
    if kind == 'inverted':
        t[0, [0, 1]] = t[0, [1, 0]]
    elif kind == 'duplicate':
        t = np.concatenate((t, t[:1]))
    elif kind == 'same_side':
        p[4] = [.1, .2, .8]
        t[1] = [0, 1, 2, 4]
    elif kind == 'nonmanifold':
        p = np.concatenate((p, [[.4, .5, .6]]))
        t = np.concatenate((t, [[0, 1, 2, 5]]))
    elif kind == 'repeated_node':
        t[0, 3] = 2
    elif kind == 'nonfinite':
        p[0, 0] = np.nan
    elif kind == 'wrong_skin':
        boundary = subdivide_tet4(p, t).source_boundary_triangles.copy()
        boundary[0] = [0, 1, 2]  # Internal face may not be supplied as the exterior.
        options['boundary_triangles'] = boundary
    elif kind == 'floating_ids':
        t = t.astype(float)
    with pytest.raises(ValueError):
        subdivide_tet4(p, t, **options)


def test_cancellation_before_and_during_conversion_never_mutates_input():
    p, t = adjacent_tets()
    event = threading.Event()
    event.set()
    with pytest.raises(InterruptedError):
        subdivide_tet4(p, t, cancel=event)

    class CancelDuringQuality:
        calls = 0

        def is_set(self):
            self.calls += 1
            return self.calls >= 4

    with pytest.raises(InterruptedError):
        subdivide_tet4(p, t, cancel=CancelDuringQuality())
    assert np.array_equal(p, adjacent_tets()[0])
    assert np.array_equal(t, adjacent_tets()[1])
