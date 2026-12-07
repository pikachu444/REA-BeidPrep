"""A global rank repair preserves shared faces and fixes actual child quality."""
from threading import Event
import time

import numpy as np
import pytest

from caelab_prep.adapters import pyramid_free_mesh as adapter
from caelab_prep.adapters.gmsh_quality import FAMILIES, _corner_jacobians
from caelab_prep.reconstruction.meshing_process import meshing_cancellation_scope
from caelab_prep.reconstruction.pyramid_free import PyramidFreeSubdivision


@pytest.fixture
def skew_parents():
    # Five actual parent cells, including both risky cells touching the repaired
    # ranks. Other witnesses make each existing source/x/y/z order insufficient.
    points = np.array([
        [-275.9583782949156, -261.6930438452378, 312.69969125418737],
        [-276.06939172721354, -258.9428482565432, 311.23738632076464],
        [-275.9583782949166, -259.16993186539753, 311.3581288173682],
        [21.066332474433526, 203.48009869135095, -184.9887819208454],
        [-272.5903806659354, -262.2953041306322, 312.69565879192317],
        [-276.10987639766955, -260.6376729122987, 308.3048239012512],
        [15.555356966651015, 215.77331680286923, -185.02833553424279],
        [16.178854145271433, 212.1694078586276, -190.6504952320594],
        [19.891931538993358, 205.5522177211941, -186.60154549273705],
        [18.540636576184312, 203.4798456512412, -191.22380067095972],
        [18.878579606735414, 203.9392035852993, -190.64628332936886],
        [16.431372252193796, 215.60006641375946, -185.5579799214734],
        [-275.90926631869013, -261.070915792331, 310.7032069121327],
        [15.591019301255065, 212.34122275567202, -191.36855867512037],
        [20.28106094431256, 204.7873195672101, -185.9266451551578],
    ])
    cells = np.array([[0, 12, 1, 2], [0, 12, 4, 5], [6, 11, 7, 13],
                      [8, 14, 9, 10], [3, 10, 9, 14]])
    return points, cells


def _subdivision(points, cells, order):
    return PyramidFreeSubdivision.from_tetrahedra(points[order], np.argsort(order)[cells])


def _actual_corners(result):
    return {
        family: _corner_jacobians(result.points[block], FAMILIES[family][1])
        for family, block in ((4, result.tet4), (5, result.hex8), (6, result.wedge6))
    }


def _outward_skin(points, cells):
    cells = cells.copy()
    q = points[cells]
    reverse = np.linalg.det(q[:, 1:] - q[:, :1]) < 0
    cells[reverse] = cells[reverse][:, [1, 0, 2, 3]]
    faces = cells[:, FAMILIES[4][1]].reshape(-1, 3)
    _, first, count = np.unique(np.sort(faces, axis=1), axis=0, return_index=True, return_counts=True)
    return faces[first[count == 1]]


def test_local_ranks_fix_actual_children_without_changing_the_seed(skew_parents):
    points, cells = skew_parents
    original_points, original_cells = points.copy(), cells.copy()
    old_name, old_order = adapter._vertex_order(points, cells, .025, repair_seconds=0)
    assert old_name == "z"
    assert min(v.min() for v in _actual_corners(_subdivision(points, cells, old_order)).values()) < .025

    name, order = adapter._vertex_order(points, cells, .025)
    assert name == "z+local-ranks"
    assert np.array_equal(np.sort(order), np.arange(len(points)))
    assert np.array_equal(points, original_points)
    assert np.array_equal(cells, original_cells)
    changed = np.flatnonzero(np.argsort(order) != np.argsort(old_order))
    assert 0 < len(changed) <= 4
    assert set(changed).issubset(cells[0])
    assert all(np.all(values >= .025) for values in _actual_corners(_subdivision(points, cells, order)).values())
    repeat_name, repeat_order = adapter._vertex_order(points, cells, .025)
    assert repeat_name == name and np.array_equal(repeat_order, order)


def test_incident_risky_neighbor_is_protected(skew_parents):
    points, cells = skew_parents
    _, old_order = adapter._vertex_order(points, cells, .025, repair_seconds=0)
    # This permutation fixes the first parent while breaking its edge neighbor.
    unsafe_rank = np.argsort(old_order)
    unsafe_rank[cells[0]] = [12, 14, 11, 10]
    unsafe = _subdivision(points, cells[:2], np.argsort(unsafe_rank))
    by_parent = _actual_corners(unsafe)[6].reshape(2, 6).min(axis=1)
    assert by_parent[0] >= .025 and by_parent[1] < .025
    _, order = adapter._vertex_order(points, cells, .025)
    assert min(v.min() for v in _actual_corners(_subdivision(points, cells[:2], order)).values()) >= .025


def test_repaired_order_keeps_oriented_shared_faces_and_volume(skew_parents):
    from scipy.spatial import ConvexHull

    points, cells = skew_parents
    _, order = adapter._vertex_order(points, cells, .025)
    result = _subdivision(points, cells, order)
    tri, quad = result.refine_triangles(np.argsort(order)[_outward_skin(points, cells)])
    blocks = {4: result.tet4, 5: result.hex8, 6: result.wedge6}
    topology = adapter.face_incidence(blocks, {2: tri, 3: quad})
    assert topology["hex8_wedge6"] > 0 and topology["wedge6_tet4"] > 0
    q = points[cells]
    parent_volume = np.abs(np.linalg.det(q[:, 1:] - q[:, :1])).sum() / 6
    child_volume = sum(ConvexHull(result.points[row]).volume for block in blocks.values() for row in block)
    assert child_volume == pytest.approx(parent_volume, rel=1e-11)


def test_compact_seed_reuses_global_lookup_without_changing_boundary_geometry(skew_parents):
    from caelab_prep.reconstruction.tet_hex import _rows

    points, cells = skew_parents
    compact = PyramidFreeSubdivision.from_tetrahedra(points, cells.astype(np.int32))
    ordinary = PyramidFreeSubdivision.from_tetrahedra(points, cells.astype(np.int64))
    for name in ("points", "node_keys", "tet4", "hex8", "wedge6"):
        assert np.array_equal(getattr(compact, name), getattr(ordinary, name))
    # Each curve/face lookup must view the prepared global table, not allocate
    # another full copy. This catches the many-CAD-entity performance regression
    # without using a platform-dependent elapsed-time threshold.
    assert compact.node_keys.flags.c_contiguous
    assert np.shares_memory(_rows(compact.node_keys), compact.node_keys)
    skin = _outward_skin(points, cells)
    for actual, expected in zip(compact.refine_triangles(skin.astype(np.int32)),
                                ordinary.refine_triangles(skin.astype(np.int64))):
        assert np.array_equal(actual, expected)
    edges = np.unique(np.sort(skin[:, :2], axis=1), axis=0)
    assert np.array_equal(compact.refine_lines(edges.astype(np.int32)),
                          ordinary.refine_lines(edges.astype(np.int64)))
    vertices = np.arange(len(points))
    assert np.array_equal(compact.source_vertices(vertices.astype(np.int32)),
                          ordinary.source_vertices(vertices.astype(np.int64)))


def test_final_inventory_rejects_a_repair_with_an_unchecked_bad_parent(skew_parents):
    points, cells = skew_parents
    _, order = adapter._vertex_order(points, cells, .025, repair_seconds=0)
    xyz = np.vstack((points, points + [1000, 0, 0]))
    all_cells = np.vstack((cells, cells + len(points)))
    global_order = np.r_[order, order + len(points)]
    initial = adapter._child_corner_scores(xyz, cells, np.argsort(global_order))
    # Deliberately omit the second disconnected copy from the risky shortlist.
    # The final whole-inventory check must still catch its unchanged bad child.
    result = adapter._repair_vertex_order(
        xyz, all_cells, cells, global_order, initial, .025,
        deadline=time.monotonic() + 5, cancel=None,
    )
    assert result is None


def test_time_limit_discards_the_private_order(skew_parents):
    points, cells = skew_parents
    _, order = adapter._vertex_order(points, cells, .025, repair_seconds=0)
    original = order.copy()
    values = adapter._child_corner_scores(points, cells, np.argsort(order))
    assert adapter._repair_vertex_order(
        points, cells, cells, order, values, .025, deadline=0, cancel=None,
    ) is None
    assert np.array_equal(order, original)


def test_cancellation_inside_permutations_propagates_without_mutation(skew_parents, monkeypatch):
    points, cells = skew_parents
    _, order = adapter._vertex_order(points, cells, .025, repair_seconds=0)
    initial = adapter._child_corner_scores(points, cells, np.argsort(order))
    originals = points.copy(), cells.copy(), order.copy(), initial.copy()
    cancel = Event()
    original_score = adapter._child_corner_scores
    calls = 0

    def interrupted_score(*args):
        nonlocal calls
        calls += 1
        values = original_score(*args)
        if calls == 3:
            cancel.set()
        return values

    monkeypatch.setattr(adapter, "_child_corner_scores", interrupted_score)
    with pytest.raises(InterruptedError, match="cancelled"):
        adapter._repair_vertex_order(
            points, cells, cells, order, initial, .025,
            deadline=time.monotonic() + 5, cancel=cancel,
        )
    assert calls == 3
    for actual, expected in zip((points, cells, order, initial), originals):
        assert np.array_equal(actual, expected)


def test_context_cancellation_is_used(skew_parents):
    cancel = Event()
    cancel.set()
    with meshing_cancellation_scope(cancel), pytest.raises(InterruptedError, match="cancelled"):
        adapter._vertex_order(*skew_parents, .025)


def test_impossible_local_order_returns_the_unchanged_axis_choice():
    points = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [.3, .3, .001]])
    cells = np.array([[0, 1, 2, 3]])
    old_name, old_order = adapter._vertex_order(points, cells, .025, repair_seconds=0)
    name, order = adapter._vertex_order(points, cells, .025)
    assert name == old_name and np.array_equal(order, old_order)
    assert min(v.min() for v in _actual_corners(_subdivision(points, cells, order)).values()) < .025


@pytest.mark.parametrize("seconds", [-1, float("nan"), float("inf")])
def test_invalid_time_budget_is_rejected(skew_parents, seconds):
    with pytest.raises(ValueError, match="time budget"):
        adapter._vertex_order(*skew_parents, .025, repair_seconds=seconds)


def test_native_children_pass_without_threshold_changes(skew_parents):
    gmsh = pytest.importorskip("gmsh")
    points, cells = skew_parents
    _, order = adapter._vertex_order(points, cells, .025)
    result = _subdivision(points, cells, order)
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("rank-repair-regression")
        tag = gmsh.model.addDiscreteEntity(3)
        gmsh.model.mesh.addNodes(3, tag, np.arange(1, len(result.points) + 1), result.points.ravel())
        for family, block in ((4, result.tet4), (5, result.hex8), (6, result.wedge6)):
            gmsh.model.mesh.addElementsByType(tag, family, [], (block + 1).ravel())
        for family in (4, 5, 6):
            ids = gmsh.model.mesh.getElementsByType(family)[0]
            assert np.all(gmsh.model.mesh.getElementQualities(ids, "minDetJac") > 0)
            if family == 4:
                assert np.all(gmsh.model.mesh.getElementQualities(ids, "minSICN") >= .08)
    finally:
        gmsh.finalize()
