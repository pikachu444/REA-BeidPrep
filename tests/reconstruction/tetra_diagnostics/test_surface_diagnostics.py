"""Own synthetic geometries; observed original class/count semantics, no code."""
import numpy as np
import pytest
from caelab_prep.reconstruction.tetra_diagnostics import (
    CATEGORIES, DiagnosticCancelled, SurfaceBody, collect_surface_diagnostics,
)

X = np.array([[0., 0, 0], [1., 0, 0], [0., 1, 0], [0., 0, 1]])
T = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])


def scan(x=X, t=T, q=()):
    return collect_surface_diagnostics(x, [SurfaceBody("body", t, q)])


def counts(report):
    return {i.kind: i.count for i in report.issues}


def issue(report, kind):
    return next(i for i in report.issues if i.kind == kind)


def test_all_thirteen_manual_diagnostics_are_catalogued():
    assert {v[0] for v in CATEGORIES.values()} - {None} == {f"TETRA-{i:03}" for i in range(13, 26)}


def test_valid_input_is_ready_and_not_mutated():
    x, t = X.copy(), T.copy()
    r = scan(x, t)
    assert r.ready and not r.issues
    np.testing.assert_array_equal(x, X)
    np.testing.assert_array_equal(t, T)


def test_open_edges_have_distinct_count_and_connected_location():
    r = scan(t=T[:-1])
    assert counts(r) == {"open_edge": 3}
    assert not r.ready
    assert len(issue(r, "open_edge").locations) == 1


def test_repeated_face_collects_both_errors():
    r = scan(t=np.vstack((T, T[0])))
    assert counts(r) == {"duplicate_element": 1, "nonmanifold_edge": 3}
    assert not r.ready


@pytest.mark.parametrize("inward", [False, True])
def test_orientation_is_information_with_face_count_separate_from_edge_count(inward):
    t = T[:, [0, 2, 1]].copy() if inward else T.copy()
    if not inward:
        t[0] = t[0, [0, 2, 1]]
    r = scan(t=t)
    item = issue(r, "inward" if inward else "orientation")
    assert r.ready and item.severity == "info"
    assert item.count == (4 if inward else 3)
    assert item.display_count == (4 if inward else 1)
    assert len(item.locations) == (0 if inward else 1)


def test_coincident_node_is_not_automatically_welded():
    x = np.vstack((X, X[0])); t = T.copy(); t[0, 0] = 4
    r = scan(x, t)
    assert counts(r) == {"duplicate_node": 1, "open_edge": 4}


def test_junction_does_not_become_a_false_crossing_but_all_issues_are_kept():
    x = np.vstack((X, [.5, 0, 0]))
    t = np.vstack((T[1:], [0, 2, 4], [4, 2, 1]))
    r = scan(x, t)
    assert counts(r) == {"t_junction": 1, "open_edge": 3, "poor_surface": 1}


def test_empty_and_volume_block_even_at_zero_kernel_count():
    r = scan(np.empty((0, 3)), np.empty((0, 3), int))
    assert not r.ready and issue(r, "empty").count == 0
    assert issue(r, "empty").display_count == 1
    x = X.copy(); x[3] = [.2, .2, 0]
    r = scan(x)
    assert counts(r) == {"volume": 0, "self_intersection": 3, "poor_surface": 1}
    assert not r.ready and issue(r, "volume").display_count == 1


def test_skinniness_is_nonblocking_information():
    x = X.copy(); x[3, 2] = .01
    r = scan(x)
    assert r.ready and counts(r) == {"poor_surface": 2}


@pytest.mark.parametrize("q", [
    [[0., 0, 0], [6., 0, 0], [6., 1, 0], [0., 1, 0]],
    [[0., 0, 0], [1., 0, 0], [1., 1, .4], [0., 1, 0]],
])
def test_unsuitable_quad_blocks_and_is_not_counted_again_as_poor_surface(q):
    r = scan(q, (), [[0, 1, 2, 3]])
    assert counts(r) == {"poor_quad": 1, "open_edge": 4}


@pytest.mark.parametrize("other,expected,ready", [
    (X + [2, 0, 0], {}, True),
    (X + [.2, .1, .1], {"overlap": 3}, False),
    (X + [1, 0, 0], {"touch_unshared": 1}, True),
    (X * .1 + [.1, .1, .1], {}, True),
    (X.copy(), {"touch_unshared": 4}, True),
])
def test_between_body_contact_and_crossing_semantics(other, expected, ready):
    r = collect_surface_diagnostics(np.vstack((X, other)), [SurfaceBody("A", T), SurfaceBody("B", T + 4)])
    assert counts(r) == expected and r.ready == ready


def test_locations_preserve_source_identity_and_fingerprint_changes():
    a = collect_surface_diagnostics(X, [SurfaceBody("part", T[:-1], element_ids=(9001, 9002, 9003))], node_ids=(101, 103, 105, 107))
    b = collect_surface_diagnostics(X, [SurfaceBody("part", T[:-1], element_ids=(9101, 9002, 9003))], node_ids=(101, 103, 105, 107))
    assert set(issue(a, "open_edge").locations[0].node_ids) <= {101, 103, 105, 107}
    assert a.fingerprint != b.fingerprint


def test_no_five_hundred_marker_data_cap():
    n = 501
    unit = np.array([[0., 0, 0], [1., 0, 0], [.5, .866025403784, 0]])
    x = np.vstack([unit + [3. * i, 0, 0] for i in range(n)])
    t = np.arange(n * 3).reshape(-1, 3)
    r = scan(x, t)
    assert issue(r, "open_edge").count == n * 3
    assert len(issue(r, "open_edge").locations) == n


def test_cancellation_never_returns_a_partial_ready_report():
    with pytest.raises(DiagnosticCancelled):
        collect_surface_diagnostics(X, [SurfaceBody("body", T)], cancel=lambda: True)


def test_missing_nodes_is_an_explicit_input_error():
    with pytest.raises(ValueError, match="absent node"):
        scan(t=[[0, 1, 99]])


def test_degenerate_extra_face_keeps_other_failures():
    x = np.vstack((X, [2, 0, 0], [3, 0, 0], [4, 0, 0]))
    r = scan(x, np.vstack((T, [4, 5, 6])))
    assert counts(r) == {"degenerate": 1, "t_junction": 1, "open_edge": 3}


def test_crossing_position_lies_on_actual_triangle_planes():
    x = np.array([[-1., -1, 0], [1., -1, 0], [0., 1, 0], [0., -.5, -1], [0., -.5, 1], [0., 1, .5]])
    r = scan(x, [[0, 1, 2], [3, 4, 5]])
    assert counts(r) == {"open_edge": 6, "self_intersection": 1}
    p = issue(r, "self_intersection").locations[0].xyz
    assert p[0] == p[2] == 0


def test_no_body_is_invalid_input_instead_of_ready():
    with pytest.raises(ValueError, match="At least one"):
        collect_surface_diagnostics(X, ())


def _quad_threshold_cases():
    import json
    from pathlib import Path
    return json.loads(Path(__file__).with_name("quad_threshold_oracle.json").read_text())["cases"]


@pytest.mark.parametrize("case", _quad_threshold_cases(), ids=lambda c: str(c["nominal_angle_degrees"]))
def test_actual_original_quad_sliver_threshold_neighbors_keep_float64(case):
    r = scan(case["points"], (), [[0, 1, 2, 3]])
    assert ("poor_quad" in counts(r)) == case["poor_quad"]


def _oracle_cases(filename):
    import json
    from pathlib import Path
    return json.loads(Path(__file__).with_name(filename).read_text())["cases"]


@pytest.mark.parametrize("case", _oracle_cases("quad_warp_oracle.json"), ids=lambda c: str(c["angle"]))
def test_actual_original_quad_warp_boundary_neighbors(case):
    r = scan(case["points"], (), [[0, 1, 2, 3]])
    assert ("poor_quad" in counts(r)) == case["poor_quad"]


@pytest.mark.parametrize("case", _oracle_cases("quad_diagonal_oracle.json"), ids=lambda c: str(c["case"]))
def test_actual_original_diagonal_rotation_reversal_and_near_tie(case):
    from caelab_prep.reconstruction.tetra_diagnostics import _quad_split
    q = case["quad"]
    halves, _ = _quad_split(np.asarray(case["points"])[q])
    shared = set(halves[0]) & set(halves[1])
    assert sorted(q[i] for i in shared) == sorted(case["diagonal"])


def test_shared_rotated_quad_keeps_same_fill_diagonal_and_both_body_masks():
    from caelab_prep.reconstruction.tetra_diagnostic_session import SurfaceSnapshot
    x = np.array([[0., 0, 0], [1., 0, 0], [1., 1, 0], [0., 1, 0]])
    bodies = (SurfaceBody("A", (), np.array([[0, 1, 2, 3]])), SurfaceBody("B", (), np.array([[1, 0, 3, 2]])))
    s = SurfaceSnapshot((), x, bodies, (), {}, (), ())
    faces, masks = s.fill_boundary()
    assert len(faces) == 2 and list(masks) == [3, 3]
