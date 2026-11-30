"""Independent real-CAD review of shared curved structured face integration."""
import os
from pathlib import Path
import subprocess

import numpy as np
import pytest

from caelab_prep.reconstruction.cad_meshing import mesh_cad


@pytest.fixture
def curved_review_sources(tmp_path):
    if not os.environ.get("CAELAB_NETGEN_ROOT"):
        pytest.skip("Configure the public Netgen runtime for actual CAD review.")
    from caelab_prep.reconstruction.netgen_fill import _runtime
    python, env, _ = _runtime()
    script = '''from netgen.occ import ArcOfCircle, Pnt, Vec, Sew
from pathlib import Path
import math, sys
p = Path(sys.argv[1])
def arc(a, b):
    return ArcOfCircle(Pnt(5*math.cos(a),5*math.sin(a),0),
                      Pnt(5*math.cos((a+b)/2),5*math.sin((a+b)/2),0),
                      Pnt(5*math.cos(b),5*math.sin(b),0))
a = arc(0,math.pi/2).Extrude(Vec(0,0,10))
b = arc(math.pi/2,math.pi).Extrude(Vec(0,0,10))
Sew([a,b]).WriteStep(str(p/'adjacent.step'))
arc(3*math.pi/4,5*math.pi/4).Extrude(Vec(0,0,10)).WriteStep(str(p/'seam.step'))
'''
    subprocess.run([python, "-c", script, str(tmp_path)], env=env, check=True, capture_output=True)
    return tmp_path


def test_adjacent_curved_faces_reuse_every_shared_native_edge_node(curved_review_sources):
    mesh = mesh_cad(curved_review_sources / "adjacent.step", size=1, surface_mode="quad-dom", structured=True)
    assert all(value["structured"] for value in mesh.report["face_diagnostics"].values())
    assert len(mesh.quads) == 160 and len(mesh.triangles) == 0 and len(mesh.points) == 187
    first = set(mesh.quads[mesh.quad_face_ids == 0].ravel())
    second = set(mesh.quads[mesh.quad_face_ids == 1].ravel())
    shared = sorted(first & second)
    assert len(shared) == 11
    np.testing.assert_allclose(mesh.points[shared, 0], 0., atol=1e-12)
    np.testing.assert_allclose(mesh.points[shared, 1], 5., atol=1e-12)
    np.testing.assert_allclose(sorted(mesh.points[shared, 2]), np.arange(11), atol=1e-12)
    np.testing.assert_allclose(np.linalg.norm(mesh.points[:, :2], axis=1), 5., atol=1e-12)
    assert len(np.unique(mesh.quads)) == len(mesh.points)
    assert abs(mesh.report["mesh_area"] / (50*np.pi) - 1) < .002


def test_curved_patch_across_angular_branch_keeps_surface_and_orientation(curved_review_sources):
    mesh = mesh_cad(curved_review_sources / "seam.step", size=1, surface_mode="quad-dom", structured=True)
    assert mesh.report["face_diagnostics"]["0"]["structured"]
    assert len(mesh.quads) == 80 and len(mesh.triangles) == 0 and len(mesh.points) == 99
    np.testing.assert_allclose(np.linalg.norm(mesh.points[:, :2], axis=1), 5., atol=1e-11)
    xyz = mesh.points[mesh.quads]
    normals = np.cross(xyz[:, 1]-xyz[:, 0], xyz[:, 3]-xyz[:, 0])
    radial = xyz.mean(axis=1)
    radial[:, 2] = 0.
    signs = np.einsum("ij,ij->i", normals, radial)
    assert np.all(signs > 0) or np.all(signs < 0)
    assert len(np.unique(mesh.quads)) == len(mesh.points)
