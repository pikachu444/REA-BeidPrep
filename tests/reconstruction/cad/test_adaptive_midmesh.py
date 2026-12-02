import numpy as np
import pytest

from caelab_prep.reconstruction.cad.adaptive_midmesh import AdaptiveMidmesh


def test_planar_mesh_preserves_domain_and_thickness():
    mesh = AdaptiveMidmesh(lambda u, v: (np.array((u, v, 2.)), 4.), lambda xyz: abs(xyz[2]-2)).generate(divisions=2)
    assert mesh.converged and len(mesh.triangles) == 8
    assert np.all(mesh.thickness == 4.)
    assert mesh.history[-1]['maximum_error'] == 0.


def test_crease_is_refined_without_smoothing_or_internal_cracks():
    def height(u, v):
        return abs(u+.3*v-.43)
    mesh = AdaptiveMidmesh(lambda u, v: (np.array((u, v, height(u, v))), 2.),
                           lambda p: abs(p[2]-height(*p[:2])), tolerance=2e-4).generate(divisions=2)
    assert mesh.converged
    assert np.max(mesh.errors) <= 2e-4
    tri = mesh.triangles
    edges = np.sort(np.concatenate((tri[:, :2], tri[:, 1:], tri[:, (2, 0)])), axis=1)
    edges, counts = np.unique(edges, axis=0, return_counts=True)
    assert counts.max() == 2
    uv = mesh.parameters[edges[counts == 1]]
    assert np.all(np.any(np.all(uv == 0, axis=1) | np.all(uv == 1, axis=1), axis=1))
    uv = mesh.parameters[tri]
    areas = np.cross(uv[:, 1]-uv[:, 0], uv[:, 2]-uv[:, 0])/2
    assert np.all(areas > 0) and areas.sum() == pytest.approx(1.)


def test_budget_does_not_turn_unresolved_error_into_success():
    mesh = AdaptiveMidmesh(lambda u, v: (np.array((u, v, u*u)), 1.),
                           lambda p: abs(p[2]-p[0]**2), tolerance=1e-8).generate(divisions=2, max_triangles=8)
    assert not mesh.converged
    assert mesh.history[-1]['stop_reason'] == 'element_budget'


def test_nan_error_is_not_silently_accepted():
    with pytest.raises(ValueError, match='invalid residual'):
        AdaptiveMidmesh(lambda u, v: (np.array((u, v, 0.)), 1.), lambda p: float('nan')).generate(divisions=1)


def test_zero_residual_does_not_hide_a_clipped_curved_boundary():
    point = lambda u, v: (np.array((u, v*(1+.5*np.sin(np.pi*u)), 0.)), 2.)
    result = AdaptiveMidmesh(point, lambda p: 0., tolerance=1e-4).generate(divisions=4)
    assert result.converged and len(result.triangles) > 32
