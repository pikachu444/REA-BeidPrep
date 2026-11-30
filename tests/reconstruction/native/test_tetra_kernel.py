"""Independent native kernel geometry and observed reference-leaf contracts."""
from collections import Counter
from fractions import Fraction
from itertools import permutations
import json
from pathlib import Path

import numpy as np
import pytest

from caelab_prep.reconstruction.native.tetra import insphere, orient3d, quality, quality_values, tetrahedralize

ORACLE = json.loads(Path(__file__).with_name("test_tetra_oracle_cases.json").read_text())
RIGHT = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 0., 1.]])
SKIN = np.array([[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]])


def _determinant(matrix):
    if len(matrix) == 1:
        return matrix[0][0]
    return sum((-1)**j * matrix[0][j] * _determinant([row[:j] + row[j+1:] for row in matrix[1:]]) for j in range(len(matrix)))


def _exact(points, sphere=False):
    points = [[Fraction(float(x)) for x in p] for p in points]
    rows = [[x-y for x, y in zip(p, points[-1])] for p in points[:-1]]
    if sphere:
        rows = [p + [sum(x*x for x in p)] for p in rows]
    value = _determinant(rows)
    return (value > 0) - (value < 0)


def _boundary(tets):
    counts = Counter(tuple(sorted(face)) for t in tets for face in (t[[0,1,2]], t[[0,1,3]], t[[0,2,3]], t[[1,2,3]]))
    assert max(counts.values(), default=0) <= 2
    return {f for f, n in counts.items() if n == 1}


def _volumes(result):
    p = result.points[result.tetrahedra]
    return np.linalg.det(np.stack([p[:,1]-p[:,0], p[:,2]-p[:,0], p[:,3]-p[:,0]], axis=1))/6


@pytest.mark.parametrize("case", ORACLE["cases"], ids=lambda c: c["name"])
def test_tetra_reference_leaf_observations(case):
    kind = case["function"]
    if kind == "quality":
        assert quality(case["points"], angle_penalty=case["dihedral_penalty"]) == pytest.approx(case["observed"], abs=2e-14, rel=2e-13)
    else:
        function = insphere if kind.startswith("insphere") else orient3d
        assert function(case["points"], exact=kind.endswith("_exact")) == case["observed"]


@pytest.mark.parametrize("scale", [2.0**-1000, 2.0**-500, 1., 2.0**500, 2.0**1000])
def test_tetra_exact_sign_extreme_binary_exponents(scale):
    points = RIGHT * scale
    assert orient3d(points) == orient3d(points, exact=True) == _exact(points)
    sphere = np.vstack([points, np.full(3, scale/2)])
    assert insphere(sphere) == insphere(sphere, exact=True) == _exact(sphere, True)


def test_tetra_exact_mixed_exponents_and_subnormal():
    tiny = np.nextafter(0., 1.)
    points = [[0.,0.,0.], [2.**1000,0.,0.], [0.,tiny,0.], [0.,0.,2.**-700]]
    assert orient3d(points) == orient3d(points, exact=True) == _exact(points)
    points.append([1., tiny, 2.**-700])
    assert insphere(points) == insphere(points, exact=True) == _exact(points, True)


def test_tetra_batch_quality_matches_reference_leaf_observations():
    cases = [case for case in ORACLE["cases"] if case["function"] == "quality"]
    points = np.asarray([point for case in cases for point in case["points"]])
    cells = np.arange(len(points), dtype=np.uint32).reshape(-1,4)
    for penalty in (False, True):
        values = quality_values(points, cells, angle_penalty=penalty)
        for value, case in zip(values, cases):
            if case["dihedral_penalty"] == penalty:
                assert value == pytest.approx(case["observed"], abs=2e-14, rel=2e-13)
    with pytest.raises(ValueError, match="in-range"):
        quality_values(RIGHT, [[0,1,2,4]])


def test_tetra_predicates_random_rational_reference():
    rng = np.random.default_rng(913)
    for _ in range(30):
        points = rng.integers(-50, 50, size=(5,3)).astype(float)
        assert orient3d(points[:4]) == _exact(points[:4])
        assert insphere(points) == _exact(points, True)


def test_tetra_delaunay_preserves_input_and_empty_spheres():
    points = np.random.default_rng(7).random((24,3))
    result = tetrahedralize(points).require_success()
    np.testing.assert_array_equal(result.points, points)
    assert set(result.tetrahedra.flat) == set(range(len(points)))
    assert np.all(_volumes(result) > 0)
    _boundary(result.tetrahedra)
    for tet in result.tetrahedra:
        for node in set(range(len(points))) - set(tet):
            assert insphere(np.vstack([points[tet], points[node]])) >= 0


def test_tetra_closed_tetra_surface_and_refinement_preserved():
    result = tetrahedralize(RIGHT, SKIN).require_success()
    assert len(result.tetrahedra) == 1
    assert _boundary(result.tetrahedra) == {tuple(sorted(f)) for f in SKIN}
    assert _volumes(result).sum() == pytest.approx(1/6)
    assert result.diagnostics["minimum_quality"] == pytest.approx(0.5)


def test_tetra_disconnected_bodies():
    points = np.vstack([RIGHT, RIGHT+[3.,0.,0.]])
    triangles = np.vstack([SKIN, SKIN+4])
    result = tetrahedralize(points, triangles, masks=[1]*4+[2]*4).require_success()
    assert sorted(result.body_masks.tolist()) == [1,2]
    assert _volumes(result).sum() == pytest.approx(1/3)
    assert _boundary(result.tetrahedra) == {tuple(sorted(f)) for f in triangles}


def test_tetra_cube_boundary_recovery_and_refinement():
    points = np.array([[0,0,0],[1,0,0],[1,1,0],[0,1,0],[0,0,1],[1,0,1],[1,1,1],[0,1,1]],float)
    triangles = np.array([[0,2,1],[0,3,2],[4,5,6],[4,6,7],[0,1,5],[0,5,4],[1,2,6],[1,6,5],[2,3,7],[2,7,6],[3,0,4],[3,4,7]])
    result = tetrahedralize(points, triangles, refine_h=.35, quality_gate=False).require_success()
    assert _boundary(result.tetrahedra) == {tuple(sorted(f)) for f in triangles}
    assert _volumes(result).sum() == pytest.approx(1.)
    assert np.all(_volumes(result)>0)
    np.testing.assert_array_equal(result.points[:len(points)], points)
    assert len(result.points)>len(points)


def test_tetra_sliver_gate_whole_result_refused():
    points = RIGHT.copy(); points[3,2]=1e-5
    result = tetrahedralize(points, SKIN)
    assert result.status == 4
    assert result.tetrahedra.shape == (0,4)
    assert result.diagnostics["minimum_quality"] < .2
    assert tetrahedralize(points, SKIN, quality_gate=False).success


@pytest.mark.parametrize("kind", ["open", "duplicate_face", "duplicate_point", "coplanar"])
def test_tetra_invalid_and_degenerate_inputs_are_not_success(kind):
    points, faces = RIGHT.copy(), SKIN.copy()
    if kind == "open": faces = faces[:-1]
    elif kind == "duplicate_face": faces = np.vstack([faces, faces[:1]])
    elif kind == "duplicate_point": points[3]=points[2]
    else: points[3]=[.2,.2,0]; faces=None
    result = tetrahedralize(points, faces)
    assert not result.success
    assert not len(result.tetrahedra)


def test_tetra_invalid_python_inputs():
    with pytest.raises(ValueError, match="finite"): orient3d(np.full((4,3),np.nan))
    with pytest.raises(ValueError, match="nonempty"): tetrahedralize(RIGHT, np.empty((0,3),int))
    with pytest.raises(ValueError, match="in-range"): tetrahedralize(RIGHT, [[0,1,9]])
    with pytest.raises(ValueError, match="uint32"): tetrahedralize(RIGHT, seed=-1)


def test_tetra_shared_interface_body_masks():
    points = np.vstack([RIGHT, [0.,0.,-1.]])
    triangles = np.array([[0,1,2], [0,3,1], [0,2,3], [1,3,2], [0,4,1], [0,2,4], [1,4,2]])
    result = tetrahedralize(points, triangles, masks=[3,1,1,1,2,2,2]).require_success()
    assert sorted(result.body_masks.tolist()) == [1,2]
    assert len(result.tetrahedra)==2
    assert _volumes(result).sum()==pytest.approx(1/3)


def test_tetra_concave_star_prism_preserves_every_surface_face():
    polygon=np.array([[0,0],[2,0],[2,1],[1,1],[1,2],[0,2]],float)
    points=np.vstack([np.column_stack([polygon,np.zeros(6)]),np.column_stack([polygon,np.ones(6)])])
    cap=np.array([[0,1,3],[1,2,3],[0,3,5],[3,4,5]])
    triangles=list(cap[:,::-1])+list(cap+6)
    for a in range(6):
        b=(a+1)%6
        triangles.extend([[a,b,b+6],[a,b+6,a+6]])
    triangles=np.array(triangles)
    result=tetrahedralize(points,triangles).require_success()
    assert _boundary(result.tetrahedra)=={tuple(sorted(f)) for f in triangles}
    assert _volumes(result).sum()==pytest.approx(3.)
    assert np.all(_volumes(result)>0)
    assert set(result.tetrahedra.flat).issuperset(range(12))
    assert result.diagnostics["minimum_quality"] > .2


DELAUNAY_ORACLE=json.loads(Path(__file__).with_name("test_tetra_delaunay_oracle.json").read_text())


@pytest.mark.parametrize("case",DELAUNAY_ORACLE["cases"],ids=lambda c:c["name"])
def test_tetra_whole_reference_delaunay_observations(case):
    points=np.asarray(case["points"],float)
    reference=np.asarray(case["tetrahedra"],np.uint32)
    result=tetrahedralize(points).require_success()
    def cells(array):
        return {tuple(sorted(row)) for row in array}
    if case["unique"]:
        assert cells(result.tetrahedra)==cells(reference)
    p=points[reference]
    expected_volume=np.abs(np.linalg.det(np.stack([p[:,1]-p[:,0],p[:,2]-p[:,0],p[:,3]-p[:,0]],axis=1))).sum()/6
    assert _volumes(result).sum()==pytest.approx(expected_volume,rel=2e-11,abs=2e-12)
    assert np.all(_volumes(result)>0)
    assert set(result.tetrahedra.flat)==set(range(len(points)))
    boundary=_boundary(result.tetrahedra)
    if case["unique"]:
        assert boundary==_boundary(reference)
    else:
        # Co-spherical ties permit different diagonals, but every emitted hull
        # face must be a supporting plane of the same input convex hull.
        for face in boundary:
            signs={orient3d(np.vstack([points[list(face)],point])) for point in points}
            assert not {-1,1}.issubset(signs)


def test_tetra_very_flat_nonzero_volume_does_not_lose_hull():
    points=np.array([[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[.2,.3,1e-12]])
    result=tetrahedralize(points).require_success()
    assert len(result.tetrahedra)==1
    assert _volumes(result)[0]==pytest.approx(1e-12/6,rel=1e-12)
