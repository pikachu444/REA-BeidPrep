"""Real narrow trims must survive discretization without CAD edits or lost IDs."""
import os
import subprocess

import numpy as np
import pytest

from caelab_prep.reconstruction.cad_meshing import mesh_cad
from caelab_prep.reconstruction.geometry_runtime import load_configuration, netgen_runtime


@pytest.fixture
def narrow_cad(tmp_path):
    if not (os.environ.get("CAELAB_NETGEN_ROOT") or os.environ.get("CAELAB_NETGEN_PYTHON")
            or load_configuration().get("netgen")):
        pytest.skip("Configure the public Netgen OCC runtime for real CAD integration.")
    python, env, _ = netgen_runtime()
    script = '''from netgen.occ import ArcOfCircle,Segment,Wire,Face,Pnt,Vec,WorkPlane
from pathlib import Path
import sys
p=Path(sys.argv[1])
a,b=Pnt(-.16878,0,0),Pnt(.16878,0,0)
sliver=Face(Wire([ArcOfCircle(a,Pnt(0,.00145,0),b),Segment(b,a)]))
sliver.WriteBrep(str(p/'sliver.brep'))
sliver.Extrude(Vec(0,0,.3)).WriteBrep(str(p/'sliver-solid.brep'))
(WorkPlane().Circle(2).Face()-WorkPlane().MoveTo(.99,0).Circle(1).Face()).WriteBrep(str(p/'near-hole.brep'))
'''
    subprocess.run([python, "-c", script, str(tmp_path)], env=env, check=True, capture_output=True, timeout=20)
    return tmp_path


def assert_points_on_original(source, points, folder):
    """Use the source kernel's trimmed-face distance, including hole exclusion."""
    python, env, _ = netgen_runtime()
    np.save(folder / "check-points.npy", points)
    script = '''from netgen.occ import OCCGeometry,Vertex,Pnt
import numpy as np,sys
g=OCCGeometry(sys.argv[1],dim=3)
for p in np.load(sys.argv[2]):
 assert min(f.Distance(Vertex(Pnt(*map(float,p)))) for f in g.faces)<2e-8
'''
    subprocess.run([python, "-c", script, str(source), str(folder / "check-points.npy")],
                   env=env, check=True, capture_output=True, timeout=20)


def test_two_edge_sliver_is_not_collapsed_to_one_chord(narrow_cad):
    source = narrow_cad / "sliver.brep"
    before = source.read_bytes()
    mesh = mesh_cad(source, size=4., structured=False, threads=1, timeout=30)
    assert source.read_bytes() == before
    assert mesh.report["face_count"] == 1 and set(mesh.face_ids) == {0}
    assert mesh.report["edge_count"] == 2
    assert mesh.report["feature_boundary_sizing"]["narrow_faces"] == 1
    assert len(mesh.report["feature_boundary_sizing"]["edge_size_bounds"]) == 1
    assert len(mesh.triangles) > 1
    assert abs(mesh.report["mesh_area"] / mesh.report["cad_face_areas"][0] - 1) < .08
    assert_points_on_original(source, mesh.points, narrow_cad)


def test_exact_disjoint_curve_clearance_preserves_a_close_hole(narrow_cad):
    source = narrow_cad / "near-hole.brep"
    before = source.read_bytes()
    mesh = mesh_cad(source, size=4., structured=False, threads=1, timeout=30)
    policy = mesh.report["feature_boundary_sizing"]
    assert policy["narrow_faces"] == 0  # Average face width cannot detect this local gap.
    assert policy["close_edge_pairs"] == 1
    assert len(policy["edge_size_bounds"]) == 2
    assert set(mesh.face_ids) == {0} and mesh.report["edge_count"] == 2
    assert abs(mesh.report["mesh_area"] / (3 * np.pi) - 1) < .01
    assert source.read_bytes() == before
    assert_points_on_original(source, mesh.points, narrow_cad)


def test_explicit_partitions_are_not_silently_increased(narrow_cad):
    source = narrow_cad / "sliver.brep"
    mesh = mesh_cad(source, size=4., structured=False,
                    edge_seeds={0: {"n_nodes": 3}, 1: {"n_nodes": 3}}, threads=1, timeout=30)
    for edge in (0, 1):
        segments = mesh.boundary_edges[mesh.boundary_edge_ids == edge]
        assert len(segments) == 2 and len(np.unique(segments)) == 3
    assert mesh.report["edge_seeds"] == {"0": {"n_nodes": 3, "bias": 1.}, "1": {"n_nodes": 3, "bias": 1.}}


def test_sliver_solid_keeps_every_face_and_positive_volume(narrow_cad):
    source = narrow_cad / "sliver-solid.brep"
    before = source.read_bytes()
    mesh = mesh_cad(source, size=4., dimension=3, structured=False, threads=1, timeout=30)
    assert source.read_bytes() == before
    assert mesh.report["face_count"] == 4 and set(mesh.face_ids) == set(range(4))
    assert mesh.report["solid_count"] == 1 and set(mesh.body_ids) == {0}
    assert len(mesh.tetrahedra) > 0
    triangles = mesh.points[mesh.triangles]
    closed_surface_volume = abs(np.einsum("ij,ij->i", triangles[:, 0],
                                         np.cross(triangles[:, 1], triangles[:, 2])).sum() / 6)
    assert mesh.report["mesh_volume"] == pytest.approx(closed_surface_volume, rel=1e-10)
    assert 0 < mesh.report["mesh_volume"] < mesh.report["cad_body_volumes"][0]
