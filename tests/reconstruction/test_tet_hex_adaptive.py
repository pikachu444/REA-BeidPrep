"""Adaptive THex public API, persisted geometry and independent validity checks."""
from dataclasses import replace
from itertools import permutations

import numpy as np
import pytest

from caelab_prep.application import tet_hex_conversion as api
from caelab_prep.reconstruction.tet_hex import _FACES, _quality
from caelab_prep.reconstruction.tet_hex_optimization import (child_scores, child_volume_fractions,
                                                              jacobian_lower_bounds, _reference_nodes, _split_candidates)
from test_tet_hex_conversion import shared_interface_archive, two_tet_archive


def interior_star_archive(tmp_path):
    archive = shared_interface_archive(tmp_path)
    mesh = archive.mesh
    p = np.vstack((mesh.points, np.array([.923, .02, .027, .03]) @ mesh.points[mesh.tetrahedra[0]]))
    t = np.repeat(mesh.tetrahedra[:1], 4, axis=0)
    t[np.arange(4), np.arange(4)] = len(p)-1
    return replace(archive, mesh=replace(mesh, points=p, tetrahedra=np.vstack((t, mesh.tetrahedra[1])),
                                         body_ids=np.array([0, 0, 0, 0, 1])))


def thin_box_archive(tmp_path):
    archive = two_tet_archive(tmp_path)
    p = np.array([[x, y, .08*z] for x in (0, 1) for y in (0, 1) for z in (0, 1)])
    t = []
    for axes in permutations((1, 2, 4)):
        nodes = [0, axes[0], sum(axes[:2]), 7]
        if np.linalg.det(p[nodes[1:]]-p[nodes[0]]) < 0:
            nodes[1], nodes[2] = nodes[2], nodes[1]
        t.append(nodes)
    t = np.array(t)
    faces = t[:, _FACES].reshape(-1, 3)
    _, index, counts = np.unique(np.sort(faces, axis=1), axis=0, return_index=True, return_counts=True)
    boundary = faces[index[counts == 1]]
    tags = np.arange(len(boundary))
    area = np.linalg.norm(np.cross(p[boundary[:, 1]]-p[boundary[:, 0]], p[boundary[:, 2]]-p[boundary[:, 0]]), axis=1)/2
    report = dict(archive.mesh.report, face_count=len(tags), selected_face_ids=tags.tolist(),
                  cad_bodies={'solid:0': {'face_ids': tags.tolist()}}, cad_face_bodies=[['solid:0'] for _ in tags],
                  cad_face_areas=area.tolist(), cad_body_volumes=[.08])
    return replace(archive, mesh=replace(archive.mesh, points=p, tetrahedra=t, triangles=boundary,
                                         body_ids=np.zeros(len(t), int), face_ids=tags, report=report))


def test_reference_objective_volume_formula_and_positive_bernstein_envelope():
    frame = np.array([[.5, -.1, .9], [2., .35, .8], [.64, 1.55, .7], [.81, -.4, 2.23]])
    for scale in (1e-60, 1e60):
        np.testing.assert_allclose(child_scores(scale*frame[None]), child_scores(frame[None]), atol=2e-15)
    for choice in _split_candidates():
        weights = np.array(choice)
        local = _reference_nodes(weights)
        physical = local @ (frame[1:]-frame[:1]) + frame[0]
        q = _quality(physical.reshape(-1, 3), np.arange(32).reshape(4, 8), None)
        np.testing.assert_allclose(child_scores(frame[None], choice)[0], q.minimum_scaled_jacobian, atol=2e-15)
        np.testing.assert_allclose(q.volume/q.volume.sum(), child_volume_fractions(weights), atol=2e-15)
        assert min(jacobian_lower_bounds(physical)) > 0
    reversed_hex = local[:, [1, 0, 3, 2, 5, 4, 7, 6]]
    assert np.max(jacobian_lower_bounds(reversed_hex)) < 0


@pytest.mark.parametrize('source', [interior_star_archive, thin_box_archive])
def test_public_conversion_moves_interior_only_and_reopens_original_asset(tmp_path, source):
    archive = source(tmp_path)
    original_points = archive.mesh.points.copy()
    legacy = api.convert_tet4_archive(archive, tmp_path)
    adaptive = api.convert_tet4_archive(archive, tmp_path, adaptive_quality=True)
    result = api.load_tet_hex_candidate(adaptive.folder)
    arrays = result.arrays
    before, after = legacy.arrays['quality_minimum_scaled_jacobian'], arrays['quality_minimum_scaled_jacobian']
    np.testing.assert_array_equal(arrays['baseline_minimum_scaled_jacobian'], before)
    assert result.report['metrics']['below_limit'] < legacy.report['metrics']['below_limit']
    assert after.min() >= before.min()
    for key in ('hexahedra', 'part_ids', 'cad_quads', 'cad_quad_face_ids', 'cad_quad_parent_triangles'):
        np.testing.assert_array_equal(arrays[key], legacy.arrays[key])
    skin = np.unique(arrays['cad_quads'])
    np.testing.assert_array_equal(arrays['points'][skin], legacy.arrays['points'][skin])
    np.testing.assert_array_equal(result.source.mesh.points, original_points)
    np.testing.assert_array_equal(archive.mesh.points, original_points)
    if source is interior_star_archive:
        assert result.report['metrics']['moved_interior_nodes'] == 1 and result.admissible
        assert result.report['metrics']['internal_cad_quads'] == 3
    else:
        assert result.report['metrics']['moved_interior_nodes'] == 0
        assert result.report['metrics']['moved_split_centers'] > 0 and result.report['metrics']['relaxed_shared_nodes'] > 0
        forged = dict(arrays)
        forged['relaxed_shared_node_ids'] = np.sort(np.r_[arrays['relaxed_shared_node_ids'], skin[0]])
        with pytest.raises(ValueError, match='shared interior'):
            api._verify_arrays(result.source.mesh, forged, adaptive_floor=.1)


def test_no_improvement_preserves_canonical_output(tmp_path):
    archive = shared_interface_archive(tmp_path)
    clean = api.convert_tet4_archive(archive, tmp_path)
    candidate = api.convert_tet4_archive(archive, tmp_path, adaptive_quality=True)
    result = api.load_tet_hex_candidate(candidate.folder)
    assert result.report['metrics']['moved_interior_nodes'] == result.report['metrics']['moved_split_centers'] == 0
    assert not len(result.arrays['relaxed_shared_node_ids'])
    for name in clean.arrays:
        np.testing.assert_array_equal(result.arrays[name], clean.arrays[name])


def test_positive_corner_and_gauss_samples_can_hide_an_inverted_edge():
    from caelab_prep.reconstruction.tet_hex_optimization import _gradients
    # A trilinear map with a negative mid-edge determinant at (0,-1,1).
    # All 16 samples used for grading are strictly positive.
    points = np.array([[-.26,-1.75,-1.64], [1.06,.33,-.34], [.04,.22,-1.32], [-.33,1.44,-1.33],
                       [-2.11,-1.63,.52], [-.54,-1.04,-.97], [2.13,1.45,.79], [-1.12,1.69,.11]])
    samples = _quality(points, np.arange(8)[None], None)
    assert min(samples.corner_minimum_determinant[0], samples.gauss_minimum_determinant[0]) > .02
    assert np.linalg.det(points.T @ _gradients([(0,-1,1)])[0]) < -.39
    assert jacobian_lower_bounds(points[None])[0] < 0
