"""CAD trial evaluations on independent analytic surfaces, without a CAD SDK."""
from collections import Counter
from types import SimpleNamespace
import numpy as np
import pytest

from caelab_prep.reconstruction.native.quad import QuadOptions, quad_face
from caelab_prep.reconstruction.surface_geometry import convert_face_quads


class Vec(tuple):
    @property
    def x(self): return self[0]
    @property
    def y(self): return self[1]
    @property
    def z(self): return self[2]


class Cylinder:
    def Value(self, u, v):
        return Vec((np.cos(u), np.sin(u), v))

    def D1(self, u, v):
        return self.Value(u, v), Vec((-np.sin(u), np.cos(u), 0)), Vec((0, 0, 1))

    def Normal(self, u, v):
        return Vec((np.cos(u), np.sin(u), 0))


def cylinder_patch():
    rng = np.random.default_rng(823)
    nu, nv = 12, 11
    uv = np.array([(u, v) for v in np.linspace(0, 3, nv) for u in np.linspace(-1.2, 1.2, nu)])
    fixed = {j*nu+i for j in range(nv) for i in range(nu) if i in (0,nu-1) or j in (0,nv-1)}
    movable = np.array([i for i in range(len(uv)) if i not in fixed])
    uv[movable] += rng.uniform(-.07, .07, (len(movable), 2))
    triangles = []
    for j in range(nv-1):
        for i in range(nu-1):
            a = j*nu+i
            triangles.extend([(a,a+1,a+nu+1), (a,a+nu+1,a+nu)])
    surface = Cylinder()
    return surface, np.array([surface.Value(*p) for p in uv]), np.array(triangles,np.int32), uv, fixed


def boundary(cells):
    counts = Counter(tuple(sorted((int(row[j]),int(row[(j+1)%len(row)]))))
                     for row in cells for j in range(len(row)))
    assert max(counts.values()) <= 2
    return {edge for edge,count in counts.items() if count == 1}


def test_curved_front_splits_and_smoothing_stay_on_cad():
    surface, points, triangles, uv, fixed = cylinder_patch()
    xyz, tri, quad, _ = convert_face_quads(points,triangles,uv,SimpleNamespace(surf=surface),fixed,
                                          target_size=3.,mode='quad-only')
    assert len(quad) > 0
    assert len(xyz) > len(points), 'Exercise projected QMorph edge splitting as well as smoothing'
    np.testing.assert_allclose(np.linalg.norm(xyz[:,:2],axis=1),1,atol=1e-12,rtol=0)
    np.testing.assert_array_equal(xyz[sorted(fixed)],points[sorted(fixed)])
    assert boundary([*tri,*quad]) == boundary(triangles)
    normals = xyz.copy(); normals[:,2] = 0
    for cells in (tri,quad):
        for j in range(cells.shape[1]):
            a = xyz[cells[:,(j+1)%cells.shape[1]]] - xyz[cells[:,j]]
            b = xyz[cells[:,(j-1)%cells.shape[1]]] - xyz[cells[:,j]]
            signed = np.einsum('ij,ij->i',np.cross(a,b),normals[cells].sum(axis=1))
            assert np.all(signed > 0)


def test_surface_callback_failure_is_explicit():
    x = np.array([[0.,0,0],[1,0,0],[1,1,0],[0,1,0],[.2,.4,0]])
    t = np.array([[0,1,4],[1,2,4],[2,3,4],[3,0,4]],np.int32)
    def failure(point, origin):
        raise RuntimeError('CAD evaluation unavailable')
    with pytest.raises(ValueError, match='CAD surface evaluation failed') as caught:
        quad_face(x,np.tile([0.,0,1],(5,1)),t,options=QuadOptions(make_quads=False),surface_project=failure)
    assert 'CAD evaluation unavailable' in str(caught.value.__cause__)


def test_rejected_surface_trials_restore_positions():
    x = np.array([[0.,0,0],[1,0,0],[1,1,0],[0,1,0],[.2,.4,0]])
    t = np.array([[0,1,4],[1,2,4],[2,3,4],[3,0,4]],np.int32)
    result = quad_face(x,np.tile([0.,0,1],(5,1)),t,
                       options=QuadOptions(make_quads=False),
                       surface_project=lambda point,origin: None)
    np.testing.assert_array_equal(result.xyz,x)
    np.testing.assert_array_equal(result.triangles,t)


@pytest.mark.parametrize('interruption', [KeyboardInterrupt, SystemExit])
def test_surface_callback_interruption_propagates_after_native_return(interruption):
    x = np.array([[0.,0,0],[1,0,0],[1,1,0],[0,1,0],[.2,.4,0]])
    t = np.array([[0,1,4],[1,2,4],[2,3,4],[3,0,4]],np.int32)
    def stop(point,origin):
        raise interruption('CAD evaluation interrupted')
    with pytest.raises(interruption, match='CAD evaluation interrupted'):
        quad_face(x,np.tile([0.,0,1],(5,1)),t,
                  options=QuadOptions(make_quads=False),surface_project=stop)


def test_cad_normal_orientation_alone_does_not_accept_a_folded_shell():
    # Every corner has positive orientation against this surface normal,
    # while one bilinear corner is negative against the element area normal.
    x = np.array([[0.,0,0],[1,0,0],[1,1,1],[.1,.1,0]])
    n = np.tile(np.array([-1.,0,1])/np.sqrt(2),(4,1))
    t = np.array([[0,1,2],[0,2,3]],np.int32)
    result = quad_face(x,n,t,options=QuadOptions(smooth_iters=0,pair_min_angle=0,resplit_deg=0),
                       surface_project=lambda point,origin: (point,n[0]))
    assert len(result.quads) == 0
    np.testing.assert_array_equal(result.triangles,t)


def test_failed_front_attempts_restore_cad_splits_and_recovery():
    surface,x,t,uv,boundary_nodes = cylinder_patch()
    n = np.array([surface.Normal(*p) for p in uv])
    fixed = np.zeros(len(x),np.uint8); fixed[list(boundary_nodes)] = 1
    calls = []
    def project(point,origin):
        calls.append(point)
        u,v = np.arctan2(point[1],point[0]),point[2]
        return surface.Value(u,v),surface.Normal(u,v)
    result = quad_face(x,n,t,fixed,options=QuadOptions(use_qmorph=True,smooth_iters=0,
                       min_angle=180,max_angle=180,pair_min_angle=180,resplit_deg=0),
                       surface_project=project)
    assert calls, 'Exercise speculative front splits'
    assert len(result.quads) == 0
    np.testing.assert_array_equal(result.xyz,x)
    np.testing.assert_array_equal(result.triangles,t)


def test_adaptive_projected_matching_preserves_cylinder_boundary_and_orientation():
    surface, xyz, triangles, uv, fixed = cylinder_patch()
    points, remaining, quads, diagnostic = convert_face_quads(
        xyz, triangles, uv, SimpleNamespace(surf=surface), fixed, target_size=3.,
        mode='quad-only', adaptive_front=True,
    )
    assert 'CAD pairing' in diagnostic
    assert not len(remaining) and len(quads) * 2 == len(triangles)
    assert boundary(quads) == boundary(triangles)
    np.testing.assert_array_equal(points[sorted(fixed)], xyz[sorted(fixed)])
    np.testing.assert_allclose(np.linalg.norm(points[:, :2], axis=1), 1, rtol=0, atol=1e-12)
    normals = points.copy()
    normals[:, 2] = 0
    cells = points[quads]
    corners = np.cross(np.roll(cells, -1, axis=1) - cells, np.roll(cells, 1, axis=1) - cells)
    assert np.all(np.einsum('ijk,ik->ij', corners, normals[quads].sum(axis=1)) > 0)


def test_adaptive_front_preserves_locked_diagonal():
    xyz = np.array([[0., 0, 0], [1., 0, 0], [1., 1, 0], [0., 1, 0]])
    triangles = np.array([[0, 1, 2], [2, 3, 0]], np.int32)
    result = quad_face(
        xyz, np.tile([0., 0, 1], (4, 1)), triangles,
        locked_edges=np.array([[0, 2]], np.int32), options=QuadOptions(use_qmorph=True),
        surface_project=lambda p, origin: (p, (0., 0., 1.)), adaptive_front=True,
    )
    assert not len(result.quads)
    np.testing.assert_array_equal(result.triangles, triangles)
    np.testing.assert_array_equal(result.xyz, xyz)


@pytest.mark.parametrize("locked", [False, True])
def test_projected_contraction_respects_link_boundary_and_edge_lock(locked):
    # A 2 x 2 patch with its central vertex split into an interior edge.
    xyz = np.array([
        [-1., -1, 0], [0., -1, 0], [1., -1, 0], [1., 0, 0],
        [1., 1, 0], [0., 1, 0], [-1., 1, 0], [-1., 0, 0],
        [-.2, 0, 0], [.2, 0, 0],
    ])
    triangles = [[8, 9, 5], [9, 8, 1]]
    for a, b, c, d in [(0, 1, 8, 7), (1, 2, 3, 9), (9, 3, 4, 5), (8, 5, 6, 7)]:
        triangles.extend([[a, b, c], [a, c, d]])
    result = quad_face(
        xyz, np.tile([0., 0, 1], (len(xyz), 1)), np.asarray(triangles, np.int32),
        locked_edges=np.array([[8, 9]], np.int32) if locked else None,
        options=QuadOptions(use_qmorph=True, target_size=1),
        surface_project=lambda p, origin: (p, (0., 0., 1.)), adaptive_front=True,
    )
    cells = [*result.triangles, *result.quads]
    assert boundary(cells) == boundary(triangles)
    np.testing.assert_array_equal(result.xyz[:8], xyz[:8])
    assert len(result.quads) == 4
    if locked:
        assert len(result.triangles) == 2 and all({8, 9} <= set(t) for t in result.triangles)
        np.testing.assert_array_equal(result.xyz[8:10], xyz[8:10])
    else:
        assert 'CAD contraction' in result.diagnostic and not len(result.triangles)
        assert len(np.unique(result.quads)) == 9
    area = 0.
    for cell in cells:
        p = result.xyz[cell]
        corners = np.cross(np.roll(p, -1, axis=0) - p, np.roll(p, 1, axis=0) - p)
        assert np.all(corners[:, 2] > 0)
        area += np.cross(p, np.roll(p, -1, axis=0))[:, 2].sum() / 2
    assert area == pytest.approx(4.)
