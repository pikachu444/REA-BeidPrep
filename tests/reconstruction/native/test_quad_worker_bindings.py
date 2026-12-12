"""CAD face data must survive both public Netgen binding layouts."""

from types import SimpleNamespace as NS

import numpy as np
import pytest

from caelab_prep.reconstruction.cad_mesh_pipeline import generate_native_mesh, read_netgen_mesh
from caelab_prep.reconstruction.structured_surface import native_edge_index


def test_legacy_corner_parameters_and_edge_identity():
    vertices = [NS(nr=i) for i in (1, 2, 3)]
    face = NS(index=1, vertices=vertices, geominfo=[(8, .2, .3), (8, .4, .3), (8, .2, .6)])
    edge = NS(index=3, vertices=vertices[:2], edgenr=2)
    mesh = NS(Points=lambda: [NS(p=p) for p in np.eye(3)], Elements1D=lambda: [edge],
              Elements2D=lambda: [face], Elements3D=lambda: [], FaceDescriptor=lambda _: NS(surfnr=1))
    arrays, uv = read_netgen_mesh(mesh, NS(face_map=[42], edge_map=[6, 7]))
    assert arrays["boundary_edge_ids"].tolist() == [7]
    assert arrays["face_ids"].tolist() == [42]
    np.testing.assert_array_equal(uv, [[(.2, .3), (.4, .3), (.2, .6)]])
    with pytest.raises(ValueError, match="CAD edge number"):
        native_edge_index(mesh, NS(edgenr=0))


def test_face_thread_retry_only_before_meshing():
    calls = []

    def generate(**kwargs):
        calls.append(kwargs)
        if "facethreads" in kwargs:
            raise RuntimeError("Not all kwargs given to GenerateMesh could be parsed:{'facethreads': 2}")
        return "surface"

    parameters = {"facethreads": 2, "maxh": 1.2}
    assert generate_native_mesh(NS(GenerateMesh=generate), parameters) == "surface"
    assert calls == [{"facethreads": 2, "maxh": 1.2}, {"nthreads": 2, "maxh": 1.2}]
    assert parameters == calls[-1]
    parameters = {"facethreads": 1}
    with pytest.raises(RuntimeError, match="GenerateMesh"):
        generate_native_mesh(NS(GenerateMesh=generate), parameters)
    assert len(calls) == 3
