import numpy as np
import pytest

from caelab_prep.reconstruction.cad.adaptive_medial_patches import CubicMedialPatches
from caelab_prep.reconstruction.cad.adaptive_mesh_checkpoint import AdaptiveMeshCheckpoint
from caelab_prep.reconstruction.cad.support_aligned_patches import SupportAlignedPatches


class PlaneSet:
    """Analytic nearest contacts with parallel vertical planes."""
    def __init__(self, faces):
        self.faces = faces

    def __call__(self, xyz):
        self.last = int(np.argmin(abs(xyz[0]-np.asarray(self.faces))))
        return np.array((self.faces[self.last], xyz[1], xyz[2]))


def make_patches(faces, *, midpoint=False):
    def height(u):
        return min(abs(u-value) for value in faces)

    def point(u, v):
        return np.array((u, v, height(u))), 1+height(u)

    def error(xyz):
        return abs(xyz[2]-height(xyz[0]))

    # All planes lie outside the chart so only the nearest-wall switch
    # introduces a crease in this graph.
    options = dict(tolerance=1e-7, boundary_tolerance=1e-7)
    if midpoint:
        return CubicMedialPatches(point, error, **options)
    return SupportAlignedPatches(point, error, projectors=(PlaneSet(faces),), **options)


@pytest.mark.parametrize('seam', [.17, .41, .83])
def test_support_switch_is_shared_and_interpolated_from_the_source(seam):
    faces = (seam-1., seam+1.)
    assert not make_patches(faces, midpoint=True).generate(divisions=1, max_rounds=1).converged
    result = make_patches(faces).generate(divisions=1, max_rounds=1)
    assert result.converged and len(result.triangles) == 6
    split = np.flatnonzero(np.isclose(result.parameters[:, 0], seam))
    assert sorted(result.parameters[split, 1]) == pytest.approx([0., seam, 1.])
    assert result.thickness[split] == pytest.approx([2., 2., 2.])
    # No inverted or duplicated children or extra node on the shared diagonal.
    xy = result.parameters[result.triangles]
    areas = np.linalg.det(xy[:, 1:]-xy[:, :1])/2
    assert min(areas) > 0 and sum(areas) == pytest.approx(1.)
    assert len(result.parameters) == 7


def test_hidden_transition_and_endpoint_ties_keep_the_midpoint():
    curve = lambda t: np.array((t, 0., 0.))
    # The two winners at the endpoints equidistant at x=.4 are both
    # farther than the third plane there.
    hidden = make_patches((-.1, .9, .41))
    assert hidden._candidate(0, curve) is None
    tie = make_patches((-1., 1.))
    assert tie._candidate(0, curve) is None


def test_support_split_resumes_from_audited_parent(tmp_path):
    faces = (-.72, 1.28)
    model = make_patches(faces)
    model.generate(divisions=1, max_rounds=0)
    path = tmp_path/'mesh.npz'
    assert AdaptiveMeshCheckpoint.save(model, path, dict(support_splits=True))
    continued = make_patches(faces)
    AdaptiveMeshCheckpoint.restore(continued, path, dict(support_splits=True))
    result = continued.generate(divisions=1, max_rounds=1)
    full = make_patches(faces).generate(divisions=1, max_rounds=1)
    for name in ('parameters', 'triangles', 'points', 'thickness', 'errors'):
        np.testing.assert_array_equal(getattr(result, name), getattr(full, name))


def test_near_edge_residual_cannot_hide_between_edge_and_interior_probes():
    def height(u, v):
        return .001*np.exp(-((v-.098)/.015)**2)*u*(1-u-v)

    def point(u, v):
        return np.array((u, v, height(u, v))), 1.

    def error(xyz):
        return abs(xyz[2]-height(*xyz[:2]))

    model = SupportAlignedPatches(point, error, projectors=(PlaneSet((-1.,)),), tolerance=7.5e-5)
    triangle = tuple(model.vertex(uv) for uv in ((0., 0.), (1., 0.), (0., 1.)))
    assert model.audit(triangle) > model.tolerance
    assert max(model.edge_errors.values()) < model.tolerance
