"""Thin-wall sizing must measure material rather than the space between parts."""
import numpy as np
import pytest

from caelab_prep.reconstruction.cad_wall_sizing import _SolidBoundary
from caelab_prep.reconstruction.cad_mesh_job import CadMeshRequest


def test_first_hit_stops_at_the_first_surface_even_when_its_normal_is_unsuitable():
    base = np.array([[0, 0, 0], [3, 0, 0], [0, 3, 0.]])
    triangles = np.array([base, base+[0, 0, 1], base+[0, 0, 2]])
    normals = np.repeat(np.array([[0, 0, -1.], [1, 0, 0], [0, 0, 1.]])[:, None, :], 3, axis=1)
    boundary = _SolidBoundary(triangles, normals, [0, 1, 2])
    assert boundary.probe_face(0, 3) == ([], 1)
    normals[1] = [0, 0, 1.]
    boundary = _SolidBoundary(triangles, normals, [0, 1, 2])
    hits, _ = boundary.probe_face(0, 3)
    assert hits[0][1:] == (1., 1)
    assert np.allclose(hits[0][0], [1, 1, .5])


def test_new_size_field_is_explicit_and_legacy_request_settings_survive(tmp_path):
    path = tmp_path/'plate.brep'
    path.write_bytes(b'input')
    def request(**kw):
        return CadMeshRequest.create(path, size=1, **kw).worker_input(path)
    assert 'wall_layers' not in request(dimension=3)
    assert request(dimension=3,wall_layers=2)['wall_layers'] == 2
    with pytest.raises(ValueError,match='Wall layers'):
        request(dimension=2,wall_layers=2)
