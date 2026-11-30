from __future__ import annotations
from dataclasses import replace
import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.native.quad import (
    QuadOptions,
    element_metrics,
    quad_face,
    smooth_mesh,
)

F = Path(__file__).parent / "fixtures"
QUALITY = json.loads((F / "quality_machine_reference.json").read_text())["cases"]
SMOOTH = json.loads((F / "smoothing_machine_reference.json").read_text())["cases"]


@pytest.mark.parametrize("case", QUALITY, ids=lambda c: c["name"])
def test_metrics_match_original_machine(case):
    actual = element_metrics(**case["input"])
    for key, expected in case["expected"].items():
        if key == "shape_score" and case["expected"]["quality"] < 0:
            continue
        assert actual[key] == pytest.approx(expected, abs=1e-12, rel=1e-12)


@pytest.mark.parametrize("case", SMOOTH, ids=lambda c: c["name"])
def test_whole_smoother_matches_original_machine(case):
    c = case["input"]
    n = len(c["xyz"])
    options = QuadOptions(
        smooth_iters=c.get("iterations", 1),
        target_size=c.get("h", 0),
        sq_weight=c.get("sq_weight", 0),
        relax_floor=c.get("relax_floor", 2),
        maxmin_below=c.get("maxmin_below", 0),
    )
    actual = smooth_mesh(
        c["xyz"],
        c.get("normals", [[0, 0, 1]] * n),
        np.asarray(c.get("triangles", []), np.int32).reshape(-1, 3),
        np.asarray(c.get("quads", []), np.int32).reshape(-1, 4),
        c["fixed"],
        options=options,
    )
    np.testing.assert_allclose(actual, case["expected_xyz"], rtol=1e-12, atol=1e-12)


def square():
    return (
        np.array([[0.0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]),
        np.tile([0.0, 0, 1], (4, 1)),
        np.array([[0, 1, 2], [0, 2, 3]], np.int32),
    )


def test_square_pair_and_exact_angle_gate():
    x, n, t = square()
    o = QuadOptions(smooth_iters=0, resplit_deg=0, pair_min_angle=90)
    result = quad_face(x, n, t, options=o)
    assert result.quads.tolist() == [[2, 3, 0, 1]]
    assert result.triangles.shape == (0, 3)
    np.testing.assert_array_equal(result.xyz, x)
    above = quad_face(x, n, t, options=replace(o, pair_min_angle=90.00001))
    assert above.quads.shape == (0, 4) and len(above.triangles) == 2


def test_constraints_preserve_shared_diagonal():
    x, n, t = square()
    result = quad_face(
        x, n, t, locked_edges=np.array([[0, 2]]), options=QuadOptions(smooth_iters=2)
    )
    np.testing.assert_array_equal(result.triangles, t)
    assert len(result.quads) == 0
    np.testing.assert_array_equal(result.xyz, x)


def test_triangle_mode_preserves_topology():
    x, n, t = square()
    result = quad_face(x, n, t, options=QuadOptions(make_quads=False))
    np.testing.assert_array_equal(result.triangles, t)
    assert not len(result.quads)


def test_invalid_input_does_not_mutate():
    x, n, t = square()
    before = x.copy()
    t[1, 2] = 9
    with pytest.raises(ValueError, match="Connectivity"):
        quad_face(x, n, t)
    np.testing.assert_array_equal(x, before)


@pytest.mark.parametrize("value", [-256, -1, 2, 256, 0.5, float("nan")])
def test_fixed_mask_rejects_lossy_coercion(value):
    x, n, t = square()
    mask = [0, 0, 0, value]
    with pytest.raises(ValueError, match="fixed"):
        quad_face(x, n, t, mask)
    with pytest.raises(ValueError, match="fixed"):
        smooth_mesh(x, n, t, np.empty((0, 4), np.int32), mask)


def test_boolean_fixed_mask_accepted():
    x, n, t = square()
    np.testing.assert_array_equal(
        quad_face(x, n, t, [True] * 4).xyz, x
    )


@pytest.mark.parametrize(
    "kind", ["nonmanifold", "repeated", "missing_constraint", "nan"]
)
def test_invalid_topology_and_geometry(kind):
    x, n, t = square()
    kwargs = {}
    if kind == "nonmanifold":
        t = np.vstack((t, [0, 2, 1]))
    if kind == "repeated":
        t[0, 1] = 0
    if kind == "missing_constraint":
        kwargs["locked_edges"] = np.array([[1, 3]])
    if kind == "nan":
        x[0, 0] = np.nan
    with pytest.raises(ValueError):
        quad_face(x, n, t, **kwargs)


def test_multiple_disconnected_components():
    x, n, t = square()
    xyz = np.vstack((x, x + [4, 0, 0]))
    normals = np.vstack((n, n))
    tris = np.vstack((t, t + 4))
    result = quad_face(xyz, normals, tris, options=QuadOptions(smooth_iters=0))
    assert len(result.quads) == 2 and not len(result.triangles)
    for q in result.quads:
        assert max(q) - min(q) == 3
    np.testing.assert_array_equal(result.xyz, xyz)


def test_result_owns_arrays_after_native_handle_freed():
    x, n, t = square()
    a = quad_face(x, n, t)
    b = quad_face(x * 2, n, t)
    np.testing.assert_array_equal(a.xyz, x)
    assert not np.shares_memory(a.xyz, b.xyz)


@pytest.mark.parametrize("side", [2, 3, 8])
@pytest.mark.parametrize("front", [False, True])
def test_grid_pipeline_preserves_region_and_boundary(side, front):
    xyz = np.array([[float(i), float(j), 0] for j in range(side) for i in range(side)])
    triangles = []
    for j in range(side - 1):
        for i in range(side - 1):
            a = j * side + i
            triangles.extend(([a, a + 1, a + side + 1], [a, a + side + 1, a + side]))
    result = quad_face(
        xyz,
        np.tile([0.0, 0, 1], (len(xyz), 1)),
        np.array(triangles, np.int32),
        options=QuadOptions(use_qmorph=front, smooth_iters=2, target_size=1),
    )
    assert len(result.quads) == (side - 1) ** 2 and len(result.triangles) == 0
    area = 0
    for q in result.quads:
        p = result.xyz[q]
        area += (
            np.linalg.norm(np.cross(p[1] - p[0], p[2] - p[0])) / 2
            + np.linalg.norm(np.cross(p[2] - p[0], p[3] - p[0])) / 2
        )
        assert element_metrics(p, np.tile([0, 0, 1], (4, 1)))["valid"]
    assert area == pytest.approx((side - 1) ** 2)
    boundary = [
        i for i, (x, y, z) in enumerate(xyz) if x in (0, side - 1) or y in (0, side - 1)
    ]
    np.testing.assert_array_equal(result.xyz[boundary], xyz[boundary])


@pytest.mark.parametrize("front", [False, True])
def test_irregular_patch_hole_and_internal_constraint_are_preserved(front):
    side = 9
    rng = np.random.default_rng(833)
    xyz = np.array([[float(i), float(j), 0] for j in range(side) for i in range(side)])
    triangles = []
    for j in range(side - 1):
        for i in range(side - 1):
            if 3 <= i < 5 and 3 <= j < 5:
                continue
            a = j * side + i
            if (i + j) % 2:
                triangles.extend(
                    ([a, a + 1, a + side], [a + 1, a + side + 1, a + side])
                )
            else:
                triangles.extend(
                    ([a, a + 1, a + side + 1], [a, a + side + 1, a + side])
                )
    triangles = np.array(triangles, np.int32)

    def boundary(cells):
        from collections import Counter

        counter = Counter(
            tuple(sorted((int(c[i]), int(c[(i + 1) % len(c)]))))
            for c in cells
            for i in range(len(c))
        )
        return {e for e, count in counter.items() if count == 1}

    original_boundary = boundary(triangles)
    fixed_nodes = {v for e in original_boundary for v in e}
    for v in range(len(xyz)):
        if v not in fixed_nodes:
            xyz[v, :2] += rng.uniform(-0.15, 0.15, 2)
    normals = np.tile([0.0, 0, 1], (len(xyz), 1))
    locked = np.array([[side + 1, side + 2]], np.int32)
    result = quad_face(
        xyz,
        normals,
        triangles,
        locked_edges=locked,
        options=QuadOptions(use_qmorph=front, smooth_iters=3, target_size=1),
    )
    output = [*result.triangles, *result.quads]
    assert boundary(output) == original_boundary
    edges = {
        tuple(sorted((int(c[i]), int(c[(i + 1) % len(c)]))))
        for c in output
        for i in range(len(c))
    }
    assert tuple(locked[0]) in edges
    np.testing.assert_array_equal(
        result.xyz[sorted(fixed_nodes)], xyz[sorted(fixed_nodes)]
    )
    area = 0
    for cell in output:
        p = result.xyz[cell]
        a = np.cross(p[1] - p[0], p[2] - p[0])[2] / 2
        if len(cell) == 4:
            a += np.cross(p[2] - p[0], p[3] - p[0])[2] / 2
        assert a > 0
        area += a
    assert area == pytest.approx((side - 1) ** 2 - 4, rel=1e-12)


def test_local_target_size_field_and_invalid_field():
    x, n, t = square()
    r = quad_face(x, n, t, node_sizes=np.array([0.5, 1, 1.5, 1]))
    assert len(r.quads) == 1
    with pytest.raises(ValueError, match="positive"):
        quad_face(x, n, t, node_sizes=np.array([1, 0, 1, 1]))


PIPELINE = json.loads((F / "pipeline_machine_reference.json").read_text())["cases"]


def canonical(cells):
    return sorted(min(tuple(c[i:] + c[:i]) for i in range(len(c))) for c in cells)


@pytest.mark.parametrize("case", PIPELINE, ids=lambda c: c["id"])
def test_whole_quad_pipeline_machine_comparison(case):
    c = case["input"]
    base = (
        QuadOptions(
            use_qmorph=True,
            sq_weight=0,
            relax_floor=2,
            maxmin_below=0,
            recut_smooth=False,
        )
        if case["native_defaults"]
        else QuadOptions()
    )
    result = quad_face(
        c["xyz"],
        c["normals"],
        np.array(c["tris"], np.int32),
        c["fixed"],
        options=replace(base, **c["options"]),
    )
    points, triangles, quads = case["expected"]
    assert case["comparison"] == "oriented_connectivity_and_coordinates"
    np.testing.assert_allclose(result.xyz, points, rtol=1e-10, atol=1e-10)
    assert canonical(result.triangles.tolist()) == canonical(triangles)
    assert canonical(result.quads.tolist()) == canonical(quads)


FRONT_STAGES = json.loads((F / "front_stages_reference.json").read_text())["cases"]


@pytest.mark.parametrize("case", FRONT_STAGES, ids=lambda c: c["id"])
def test_front_and_recut_stage_numeric_contract(case):
    c = case["input"]
    result = quad_face(
        c["xyz"], c["normals"], np.asarray(c["tris"], dtype=np.int32),
        c["fixed"], options=replace(QuadOptions(), **c["options"]),
    )
    xyz, tris, quads = case["expected"]
    np.testing.assert_allclose(result.xyz, xyz, rtol=1e-10, atol=1e-10)
    assert canonical(result.triangles.tolist()) == canonical(tris)
    assert canonical(result.quads.tolist()) == canonical(quads)
