import numpy as np
import pytest

from caelab_prep.reconstruction.cad.adaptive_medial_patches import CubicMedialPatches, monomials


def test_cubic_shape_is_preserved_with_shared_curved_edges():
    def height(u, v):
        return .2*u*u + .1*u*v + .4*v**3
    mesher = CubicMedialPatches(lambda u, v: (np.array((u, v, height(u, v))), 2.),
                                lambda p: abs(p[2]-height(*p[:2])), tolerance=1e-7)
    result = mesher.generate(divisions=2)
    assert result.converged and len(result.triangles) == 8
    owners = {}
    for triangle in result.triangles:
        triangle = tuple(triangle)
        for edge in mesher.edges(triangle):
            owners.setdefault(edge, []).append(triangle)
    for edge, triangles in owners.items():
        if len(triangles) != 2:
            continue
        for t in np.linspace(0., 1., 17):
            positions = []
            for triangle in triangles:
                weight = np.zeros(3)
                weight[triangle.index(edge[0])] = 1-t
                weight[triangle.index(edge[1])] = t
                positions.append(monomials(weight) @ mesher.patch(triangle))
            assert positions[0] == pytest.approx(positions[1], abs=1e-12)


def test_coplanar_curved_boundary_is_refined_even_with_zero_distance_residual():
    mesher = CubicMedialPatches(lambda u, v: (np.array((u, v*(1+.5*np.sin(np.pi*u)), 0.)), 2.),
                                lambda p: abs(p[2]), tolerance=1e-5, boundary_tolerance=1e-5)
    result = mesher.generate(divisions=2)
    assert result.converged and len(result.triangles) > 8
    for triangle in result.triangles:
        for edge in mesher.edges(triangle):
            if edge in mesher.boundary_errors:
                assert mesher.boundary_errors[edge] <= 1e-5


def test_quadratic_surface_without_a_crease_does_not_need_linear_element_density():
    mesher = CubicMedialPatches(lambda u, v: (np.array((u, v, u*u+v*v)), 3.),
                                lambda p: abs(p[2]-p[0]**2-p[1]**2), tolerance=1e-8)
    result = mesher.generate(divisions=1)
    assert result.converged and len(result.triangles) == 2
