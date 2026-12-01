from types import SimpleNamespace

import numpy as np
import pytest

from caelab_prep.reconstruction.structured_surface import classify_faces


class Line:
    def __init__(self, start, end):
        self.start = np.asarray(start, dtype=float)
        self.end = np.asarray(end, dtype=float)
        self.mass = float(np.linalg.norm(self.end - self.start))
        self.parameter_interval = (0., 1.)

    def Tangent(self, parameter):
        return self.end - self.start


class UnsafeCurve:
    def __init__(self, length):
        self.mass = length

    @property
    def start(self):
        raise AssertionError("A collapsed curve's endpoint must not be evaluated")

    end = start


def square(scale=1.):
    points = scale * np.array([[0., 0., 0.], [1., 0., 0.], [1., 1., 0.], [0., 1., 0.]])
    return [Line(points[i], points[(i + 1) % 4]) for i in range(4)]


def shape_of(*boundaries):
    return SimpleNamespace(
        faces=[SimpleNamespace(wires=[SimpleNamespace(edges=edges)]) for edges in boundaries],
        edges=[edge for edges in boundaries for edge in edges],
    )


@pytest.mark.parametrize("length", [0., -1., 1e-14, float("nan"), float("inf")])
def test_degenerate_edge_is_rejected_before_native_endpoint_getters(length):
    good = square()
    unsafe = square()[:3] + [UnsafeCurve(length)]
    shape = shape_of(good, unsafe)
    candidates, rejected = classify_faces(shape)
    assert [candidate.face_index for candidate in candidates] == [0]
    assert list(rejected) == [1]
    assert "free meshing" in rejected[1]
    assert len(shape.faces) == 2 and len(shape.edges) == 8


@pytest.mark.parametrize("scale", [1e-5, 1., 1e5])
def test_regular_four_sided_face_remains_eligible_at_different_scales(scale):
    candidates, rejected = classify_faces(shape_of(square(scale)))
    assert [candidate.face_index for candidate in candidates] == [0]
    assert len(candidates[0].sides) == 4
    assert rejected == {}


def test_native_sphere_poles_are_excluded_without_endpoint_crash():
    import os
    from pathlib import Path
    import subprocess

    if not os.environ.get("CAELAB_NETGEN_ROOT"):
        pytest.skip("Set CAELAB_NETGEN_ROOT to the public OCCT runtime.")
    from caelab_prep.reconstruction.netgen_fill import _runtime

    python, env, _ = _runtime()
    env["PYTHONPATH"] = os.pathsep.join((str(Path(__file__).parents[2] / "src"), env.get("PYTHONPATH", "")))
    code = """
from netgen.occ import OCCGeometry, Sphere, Pnt
from caelab_prep.reconstruction.structured_surface import classify_faces
shape = OCCGeometry(Sphere(Pnt(0, 0, 0), 1), dim=3)
candidates, rejected = classify_faces(shape)
assert len(shape.faces) == 1
assert candidates == [] and list(rejected) == [0]
assert 'negligible edge' in rejected[0]
"""
    result = subprocess.run([python, "-c", code], env=env, text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
