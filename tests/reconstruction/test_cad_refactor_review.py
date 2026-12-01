"""Independent checks for CAD identity and reference preservation across stages."""

from types import SimpleNamespace as NS

import numpy as np
import pytest

from caelab_prep.reconstruction.cad_mesh_pipeline import CadSurfaceConverter, read_netgen_mesh


def _cell(nodes, index=1):
    return NS(vertices=[NS(nr=n) for n in nodes], index=index, uv=[[0.0, 0.0]] * len(nodes))


class KernelMesh:
    def __init__(self, surface=None, volume=None, edge=None):
        self.surface = surface or [_cell([1, 2, 3], 2)]
        self.volume = volume or [_cell([1, 3, 2, 4], 2)]
        self.edge = edge or [_cell([1, 2])]

    def Points(self):
        return [NS(p=p) for p in [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]]

    def Elements2D(self):
        return self.surface

    def Elements3D(self):
        return self.volume

    def Elements1D(self):
        return self.edge

    def FaceDescriptor(self, index):
        return NS(surfnr=index)

    def EdgeDescriptor(self, index):
        return NS(edgenr=index)


def test_kernel_translation_preserves_original_ids_and_positive_tetra_orientation():
    topology = NS(face_map=[11, 7], edge_map=[42])
    arrays, uv = read_netgen_mesh(KernelMesh(), topology)
    np.testing.assert_array_equal(arrays["face_ids"], [7])
    np.testing.assert_array_equal(arrays["body_ids"], [1])
    np.testing.assert_array_equal(arrays["boundary_edge_ids"], [42])
    np.testing.assert_array_equal(arrays["tetrahedra"], [[0, 1, 2, 3]])
    tetra = arrays["points"][arrays["tetrahedra"][0]]
    assert np.linalg.det(tetra[1:] - tetra[0]) == pytest.approx(1.0)
    assert len(uv) == 1


@pytest.mark.parametrize(
    "changed, message",
    [
        ({"surface": [_cell([1, 2, 3, 4])]}, "surface element topology"),
        ({"volume": [_cell([1, 2, 3, 4, 1, 2, 3, 4])]}, "volume element topology"),
        ({"edge": [_cell([1, 2, 3])]}, "CAD edge topology"),
    ],
)
def test_unknown_kernel_families_fail_instead_of_disappearing(changed, message):
    with pytest.raises(ValueError, match=message):
        read_netgen_mesh(KernelMesh(**changed), NS(face_map=[11, 7], edge_map=[42]))


@pytest.mark.parametrize("reverse, refuse", [(False, False), (True, False), (False, True)])
def test_mapped_and_free_faces_preserve_shared_boundary_direction_and_reference(monkeypatch, reverse, refuse):
    from caelab_prep.reconstruction import structured_surface, surface_geometry

    points = np.array(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [1.0, 1.0, 0.0], [0.0, 1.0, 0.0], [0.5, 0.5, 0.0], [2.0, 0.5, 0.0]]
    )
    square = np.array([[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4]])
    if reverse:
        square = square[:, [0, 2, 1]]
    triangles = np.vstack((square, [1, 5, 2]))
    arrays = dict(
        points=points,
        triangles=triangles,
        face_ids=np.array([7, 7, 7, 7, 11]),
        tetrahedra=np.empty((0, 4), np.int64),
        body_ids=np.empty(0, np.int64),
        boundary_edges=np.array([[0, 1], [1, 2], [2, 3], [3, 0], [1, 5], [5, 2]]),
        boundary_edge_ids=np.arange(6),
        quads=np.empty((0, 4), np.int64),
        quad_face_ids=np.empty(0, np.int64),
    )
    original = {key: value.copy() for key, value in arrays.items()}
    surface = NS(Normal=lambda u, v: [0.0, 0.0, 1.0])
    topology = NS(
        complete=NS(faces={
            7: NS(surf=surface, edges=[0, 1, 2, 3]),
            11: NS(surf=surface, edges=[1, 4, 5]),
        }),
        original_edges={edge: edge for edge in range(6)},
        chosen=[7, 11],
    )
    plan = NS(
        request={"surface_mode": "quad-dom", "size": 1.0, "face_sizes": {}},
        candidates=[NS(face_index=7, sides=[])],
        structured_reasons={},
    )

    def mapped(*args):
        if refuse:
            raise ValueError("incompatible mapped intervals")
        grid = NS(
            points=points[:4].copy(),
            quads=np.array([[0, 1, 2, 3]]),
            uv=points[:4, :2].copy(),
            shape=(2, 2),
            minimum_scaled_jacobian=1.0,
        )
        return grid, {i: i for i in range(4)}

    def free(xyz, cells, uv, face, boundary, **options):
        # A permitted free-face result retaining its original triangles.
        return xyz.copy(), cells.copy(), np.empty((0, 4), np.int64), {"retained": True}

    monkeypatch.setattr(structured_surface, "mapped_face", mapped)
    monkeypatch.setattr(surface_geometry, "convert_face_quads", free)
    result, diagnostics = CadSurfaceConverter(topology, plan).convert(arrays, points[triangles, :2])

    for key in original:
        np.testing.assert_array_equal(arrays[key], original[key])
    assert set(result["face_ids"]) | set(result["quad_face_ids"]) == {7, 11}
    np.testing.assert_array_equal(
        result["points"][result["boundary_edges"]], points[original["boundary_edges"]]
    )
    if refuse:
        assert not len(result["quads"]) and len(result["triangles"]) == 5
        assert diagnostics["7"]["structured_reason"] == "incompatible mapped intervals"
    else:
        assert len(result["quads"]) == 1 and len(result["triangles"]) == 1
        assert len(result["points"]) == 5  # Disused source interior node removed.
        quad = result["points"][result["quads"][0]]
        normal = np.cross(quad[1] - quad[0], quad[3] - quad[0])
        assert normal[2] == (-1.0 if reverse else 1.0)
        np.testing.assert_array_equal(result["points"][result["triangles"][0]], points[[1, 5, 2]])
        assert diagnostics["7"]["structured"] and not diagnostics["11"]["structured"]


# Reuse only the process-protocol fixture; numerical checks above are independent.
from test_cad_mesh_job import protocol_worker


@pytest.mark.parametrize("cancel_at", ["compression", "publication"])
def test_cancellation_during_output_packaging_does_not_leave_accepted_mesh(
    protocol_worker, tmp_path, monkeypatch, cancel_at
):
    import threading
    from caelab_prep.reconstruction import cad_mesh_job
    from caelab_prep.reconstruction.cad_meshing import mesh_cad

    cancelled = threading.Event()
    destination = tmp_path / "cancelled-output"
    original = cad_mesh_job.np.savez_compressed if cancel_at == "compression" else cad_mesh_job.os.replace

    def request_cancellation(*args, **kwargs):
        value = original(*args, **kwargs)
        cancelled.set()
        return value

    if cancel_at == "compression":
        monkeypatch.setattr(cad_mesh_job.np, "savez_compressed", request_cancellation)
    else:
        monkeypatch.setattr(cad_mesh_job.os, "replace", request_cancellation)
    with pytest.raises(InterruptedError, match="CAD meshing cancelled"):
        mesh_cad(protocol_worker, size=1.0, output=destination, cancel=cancelled)
    assert not destination.exists()
    assert not list(tmp_path.glob(".cad-mesh-result-*"))


def test_cancellation_during_final_source_check_does_not_return_an_accepted_result(
    protocol_worker, monkeypatch
):
    import threading
    from caelab_prep.reconstruction.cad_mesh_job import CadMeshJob, CadMeshRequest
    from caelab_prep.reconstruction.cad_meshing import mesh_cad

    cancelled = threading.Event()
    result_ready = False
    read_result = CadMeshJob._read_result
    check_source = CadMeshRequest.check_source

    def read_and_mark_ready(self, *args):
        nonlocal result_ready
        result = read_result(self, *args)
        result_ready = True
        return result

    def cancel_after_final_hash(self, message):
        check_source(self, message)
        if result_ready:
            cancelled.set()

    monkeypatch.setattr(CadMeshJob, "_read_result", read_and_mark_ready)
    monkeypatch.setattr(CadMeshRequest, "check_source", cancel_after_final_hash)
    with pytest.raises(InterruptedError, match="CAD meshing cancelled"):
        mesh_cad(protocol_worker, size=1.0, cancel=cancelled)
