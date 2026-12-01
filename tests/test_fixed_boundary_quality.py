"""Fixed-facet impossibility checks, independent of CAD meshing or GUI."""
from hashlib import sha256
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

from caelab_prep.application.fixed_boundary_quality import (
    fixed_triangle_tet_bounds, require_fixed_boundary_quality,
)
from caelab_prep.cae_core.errors import PrepError


def surface(points, triangles, faces):
    return SimpleNamespace(points=np.asarray(points, float), triangles=np.asarray(triangles, np.int64),
                           face_ids=np.asarray(faces, np.int64), quads=np.empty((0, 4), np.int64))


@pytest.mark.parametrize("u,v", [([1., 0, 0], [.5, np.sqrt(3)/2, 0]),
                                      ([3., 0, 0], [.2, .07, 0]), ([.3, .7, .4], [1.1, -.2, .6])])
def test_bounds_dominate_arbitrary_apices_and_sicn_is_attainable(u, v):
    u, v = np.array(u), np.array(v)
    corner, sicn = fixed_triangle_tet_bounds([np.zeros(3), u, v], [[0, 1, 2]])
    reference = np.array([[1, .5, .5], [0, np.sqrt(3)/2, np.sqrt(3)/6], [0, 0, np.sqrt(2/3)]])
    columns = np.column_stack([u, (2*v-u)/np.sqrt(3)])
    a, b = np.linalg.svd(columns, compute_uv=False)
    normal = np.cross(u, v) / np.linalg.norm(np.cross(u, v))
    optimum = (u+v)/3 + np.sqrt(2*a*b/3)*normal
    rng = np.random.default_rng(123)
    apices = [optimum, *(rng.normal(size=(50, 2)) @ np.array([u, v]) +
                         np.exp(rng.normal(size=50))[:, None]*normal)]
    values = []
    for apex in apices:
        actual = np.column_stack([u, v, apex]) @ np.linalg.inv(reference)
        values.append(3 / (np.linalg.norm(actual) * np.linalg.norm(np.linalg.inv(actual))))
        p = np.array([[0, 0, 0], u, v, apex])
        determinants = []
        for o, i, j, k in ((0,1,2,3), (1,0,3,2), (2,0,1,3), (3,0,2,1)):
            edges = p[[i,j,k]] - p[o]
            determinants.append(np.linalg.det(edges)/np.linalg.norm(edges, axis=1).prod())
        assert min(determinants) <= corner[0] + 1e-14
    assert values[0] == pytest.approx(sicn[0], rel=1e-13)
    assert max(values) <= sicn[0] + 1e-14


def test_bounds_are_scale_rotation_permutation_invariant_without_overflow():
    p = np.array([[0., 0, 0], [1.4, 0, 0], [.1, .03, 0]])
    expected = fixed_triangle_tet_bounds(p, [[0, 1, 2]])
    rotation, _ = np.linalg.qr(np.random.default_rng(2).normal(size=(3, 3)))
    for scale in (1e-200, 1, 1e200):
        for row in ([2, 0, 1], [2, 1, 0], [1, 0, 2]):
            observed = fixed_triangle_tet_bounds((p @ rotation) * scale, [row])
            np.testing.assert_allclose(observed, expected, rtol=1e-13)


def test_failure_retains_original_triangle_and_shared_cad_face_ids():
    mesh = surface([[0,0,0], [1,0,0], [0,1,0], [.9, .001, 0]],
                   [[0,1,2], [0,1,3], [1,0,3]], [4, 39, 39])
    with pytest.raises(PrepError, match="triangle 1 on CAD face 39") as caught:
        require_fixed_boundary_quality(mesh, minimum_scaled_jacobian=.025, minimum_tet_sicn=.08)
    detail = caught.value.details
    assert caught.value.code == "fixed_boundary_quality"
    assert detail["insufficient_triangles"] == 2 and detail["insufficient_cad_face_ids"] == [39]
    assert [row["triangle_index"] for row in detail["examples"]] == [1, 2]
    assert detail["examples"][1]["node_ids"] == [1, 0, 3]
    assert detail["requested_minimum_scaled_jacobian"] == .025
    assert detail["requested_minimum_tet_sicn"] == .08 and not detail["boundary_changed"]


def test_borderline_goes_to_full_quality_check_and_floors_are_not_changed():
    mesh = surface([[0,0,0], [1,0,0], [0,1,0]], [[0,1,2]], [12])
    corner, sicn = fixed_triangle_tet_bounds(mesh.points, mesh.triangles)
    floor = float(sicn[0] + 5*np.finfo(float).eps)
    passed = require_fixed_boundary_quality(mesh, minimum_scaled_jacobian=float(corner[0]), minimum_tet_sicn=floor)
    assert passed["requested_minimum_tet_sicn"] == floor and passed["insufficient_triangles"] == 0
    with pytest.raises(PrepError, match="requested floors"):
        require_fixed_boundary_quality(mesh, minimum_scaled_jacobian=0, minimum_tet_sicn=float(sicn[0] + 1e-9))


def test_invalid_and_cancelled_boundary_does_not_produce_a_certificate():
    with pytest.raises(PrepError, match="degenerate"):
        fixed_triangle_tet_bounds([[0,0,0], [1,0,0], [2,0,0]], [[0,1,2]])
    with pytest.raises(PrepError, match="connectivity"):
        fixed_triangle_tet_bounds([[0,0,0]], [[0,1,2]])
    event = Event(); event.set()
    with pytest.raises(InterruptedError):
        fixed_triangle_tet_bounds([], [], cancel=event)


def test_public_api_rejects_before_core_even_with_existing_cache(tmp_path, monkeypatch):
    from caelab_prep.application import netgen_hybrid as api
    from caelab_prep.reconstruction.cad_mesh_archive import CadMeshArchive
    from caelab_prep.reconstruction.cad_meshing import CadMesh
    source = tmp_path / "original.brep"
    source.write_bytes(b"opaque CAD asset: this test exercises array preflight, not CAD import")
    points = np.array([[0.,0,0], [1,0,0], [.9,.001,0], [0,0,1]])
    triangles = np.array([[0,2,1], [0,1,3], [1,2,3], [2,0,3]], np.int64)
    area = np.linalg.norm(np.cross(points[triangles[:,1]]-points[triangles[:,0]],
                                   points[triangles[:,2]]-points[triangles[:,0]]), axis=1)/2
    report = dict(schema_version=1, dimension=3, face_count=4, solid_count=1,
        source_path=str(source), source_sha256=sha256(source.read_bytes()).hexdigest(), coordinate_unit="mm",
        display_only=False, selected_face_ids=list(range(4)), cad_face_areas=area.tolist(), cad_body_volumes=[.001/6],
        cad_bodies={"solid:0": {"face_ids": list(range(4))}}, cad_face_bodies=[["solid:0"]]*4, edge_count=0)
    mesh = CadMesh(points, triangles, np.arange(4, dtype=np.int64), np.array([[0,1,2,3]], np.int64),
                   np.array([0], np.int64), np.empty((0,2), np.int64), report)
    package = CadMeshArchive(mesh, None).save(tmp_path)
    before = {p.name: p.read_bytes() for p in package.iterdir()}
    output = tmp_path / "output"
    cache = output / ".netgen-hybrid-recovery/prepared"; cache.mkdir(parents=True)
    (cache / "retained-checkpoint").write_bytes(b"existing cached data")
    def forbidden(*args, **kwargs):
        pytest.fail("An impossible fixed boundary must be rejected before worker/core execution")
    monkeypatch.setattr(api, "_phase", forbidden)
    with pytest.raises(PrepError) as caught:
        api.generate_hybrid_from_netgen_boundary(package, output, core_size=2., allow_tet_fallback=True)
    assert caught.value.code == "fixed_boundary_quality"
    assert not (output / ".netgen-hybrid-recovery/runs").exists()
    assert (cache / "retained-checkpoint").read_bytes() == b"existing cached data"
    assert {p.name: p.read_bytes() for p in package.iterdir()} == before
