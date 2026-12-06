"""Fixed-facet obstruction and original-CAD tangent retry contracts."""

import math
import sys

import numpy as np
import pytest

from caelab_prep.reconstruction.tet_seed_repair import (
    apply_edge_retry_plan,
    diagnose_seed_boundary,
    fixed_facet_sicn_bounds,
    plan_tangent_edge_retry,
)


@pytest.mark.parametrize("kind", ["tangent", "cavity"])
def test_worker_refuses_retry_from_different_or_unbound_original_cad(tmp_path, kind):
    pytest.importorskip("netgen")
    from caelab_prep.adapters.pyramid_free_netgen import write_seed

    source = tmp_path / "original.step"
    # Invalid CAD deliberately proves refusal happens before any native reader.
    source.write_bytes(b"different input")
    seed = tmp_path / "old-seed.npz"
    destination = tmp_path / "new-seed.npz"
    for data in ({"source_sha256": np.asarray("0" * 64)}, {}):
        np.savez(seed, **data)
        with pytest.raises(ValueError, match="exact original CAD bytes"):
            write_seed(source, destination, 2, repair_seed=seed, repair_kind=kind)
        assert not destination.exists()


def _sicn(vertices):
    # Independent definition via inverse(J), not the implementation's formula.
    reference = np.array(((1., .5, .5), (0., math.sqrt(3)/2, math.sqrt(3)/6),
                          (0., 0., math.sqrt(2/3))))
    jac = (vertices[1:] - vertices[0]).T @ np.linalg.inv(reference)
    return 3 / (np.linalg.norm(jac)*np.linalg.norm(np.linalg.inv(jac)))


@pytest.mark.parametrize("a,b", [(1., 1.), (3., .025), (.4, 1.7)])
def test_facet_bound_is_attained_and_limits_other_apex_positions(a, b):
    base = np.array(((0., 0., 0.), (a, 0., 0.), (.5*a, math.sqrt(3)/2*b, 0.)))
    bound = fixed_facet_sicn_bounds(base, np.array(((0, 1, 2),)))[0]
    optimum = np.array((a/2, math.sqrt(3)/6*b, math.sqrt(2*a*b/3)))
    assert _sicn(np.vstack((base, optimum))) == pytest.approx(bound, rel=1e-13)
    for shear in ((.2, 0., 0.), (0., -.1, 0.), (.4, .3, .1)):
        assert _sicn(np.vstack((base, optimum + shear))) < bound
    for height in (.1, .5, 2., 10.):
        apex = optimum.copy()
        apex[2] *= height
        assert _sicn(np.vstack((base, apex))) < bound


def test_bound_respects_similarity_and_node_permutations():
    p = np.array(((1., 2., 3.), (5., 2., 3.), (1.01, 2.07, 3.03)))
    triangles = np.array(((0, 1, 2), (1, 0, 2), (2, 1, 0)))
    expected = fixed_facet_sicn_bounds(p, triangles)
    np.testing.assert_allclose(expected, expected[0], rtol=1e-14)
    rotation, _ = np.linalg.qr(np.array(((1., 2., 4.), (-1., 3., 5.), (.5, -2., 1.))))
    for scale in (1e-9, 1., 1e9):
        np.testing.assert_allclose(fixed_facet_sicn_bounds((p @ rotation + 100)*scale, triangles),
                                   expected, rtol=2e-11)


def test_boundary_ancestry_does_not_include_curves_that_only_touch_a_bad_node():
    arrays = dict(points=np.array(((0., 0., 0.), (1., 0., 0.), (0., .01, 0.), (0., 0., 1.))),
                  triangles=np.array(((0, 1, 2),)), face_ids=np.array((13,)),
                  boundary_edges=np.array(((0, 1), (0, 2), (0, 3))),
                  boundary_edge_ids=np.array((7, 9, 55)))
    diagnosis = diagnose_seed_boundary(arrays)
    assert diagnosis["deficient_facets"] == 1
    assert diagnosis["face_ids"] == [13] and diagnosis["edge_ids"] == [7, 9]


@pytest.mark.parametrize("triangles", [np.array(((0., 1., 2.),)), np.array(((0, 1, 4),))])
def test_invalid_boundary_connectivity_is_rejected(triangles):
    with pytest.raises(ValueError):
        fixed_facet_sicn_bounds(np.eye(3), triangles)


@pytest.mark.parametrize("interval", [(-sys.float_info.max, sys.float_info.max),
                                      (0., float("inf")), (1., 1.), (2., 1.)])
def test_missing_native_curve_parameters_are_rejected_before_curve_calls(interval):
    from caelab_prep.reconstruction.tet_seed_repair import _endpoint

    class MissingCurve:
        parameter_interval = interval

        def Value(self, parameter):
            raise AssertionError("A missing native 3D curve must not be evaluated")

        def Tangent(self, parameter):
            raise AssertionError("A missing native 3D curve must not be evaluated")

    assert _endpoint(MissingCurve(), None) is None


def _native_tangent_fixture(tmp_path):
    occ = pytest.importorskip("netgen.occ")
    from caelab_prep.reconstruction.cad_mesh_pipeline import CadTopology

    face = (occ.WorkPlane().MoveTo(0, 0).LineTo(0, 3).LineTo(2, 3).LineTo(2, 2)
            .Direction(-1, 0).Arc(2, 90).Close().Face())
    source = tmp_path / "tangent.brep"
    face.Extrude(occ.Vec(0, 0, 1)).WriteBrep(str(source))
    topology = CadTopology({"path": str(source), "dimension": 3})
    face_id, bottom = next((i, f) for i, f in enumerate(topology.complete.faces)
                           if all(abs(v.p.z) < 1e-10 for v in f.vertices))
    selected = [topology.original_edges[e] for e in bottom.edges
                if math.isclose(float(e.mass), 3.) or math.isclose(float(e.mass), math.pi)]
    assert len(selected) == 2
    points = [(0., 0., 0.)]
    first_nodes, lines, owners = [], [], []
    for edge_id in selected:
        edge = topology.complete.edges[edge_id]
        a, b = map(float, edge.parameter_interval)
        from_start = np.linalg.norm(tuple(edge.Value(a))) < 1e-10
        previous = 0
        for j in range(1, 61):
            f = j/60 if from_start else 1-j/60
            points.append(tuple(edge.Value(a+f*(b-a))))
            current = len(points)-1
            if j == 1:
                first_nodes.append(current)
            lines.append((previous, current))
            owners.append(edge_id)
            previous = current
    arrays = dict(points=np.asarray(points), triangles=np.array(((0, *first_nodes),)),
                  face_ids=np.array((face_id,)), boundary_edges=np.array(lines),
                  boundary_edge_ids=np.array(owners))
    return topology, arrays, selected


def test_native_curve_retry_preserves_geometry_and_respects_size(tmp_path):
    topology, arrays, selected = _native_tangent_fixture(tmp_path)
    shape = topology.complete.shape
    mass, faces, vertices = shape.mass, len(shape.faces), [tuple(v.p) for v in shape.vertices]
    plan = plan_tangent_edge_retry(topology, arrays, .5)
    assert plan["eligible"] and plan["predicted_min_facet_sicn"] >= .16
    assert plan["edge_ids"] == sorted(selected)
    assert max(plan["maximum_chord"].values()) <= .5
    assert len(plan["spacing_search"]) <= 13
    assert plan["source_boundary_changed"] and not plan["cad_geometry_modified"]
    apply_edge_retry_plan(topology, plan)
    assert topology.complete.shape.mass == mass
    assert len(topology.complete.shape.faces) == faces
    assert [tuple(v.p) for v in topology.complete.shape.vertices] == vertices
    for edge_id in selected:
        assert len(topology.complete.edges[edge_id].partition) > 0


def test_locked_curve_is_not_repartitioned(tmp_path):
    topology, arrays, selected = _native_tangent_fixture(tmp_path)
    plan = plan_tangent_edge_retry(topology, arrays, .5, locked_edge_ids=[selected[0]])
    assert not plan["eligible"] and "locked" in plan["reason"]
    assert not plan["source_boundary_changed"]
    with pytest.raises(ValueError, match="No eligible"):
        apply_edge_retry_plan(topology, plan)


def test_too_small_requested_size_does_not_silently_raise_the_limit(tmp_path):
    topology, arrays, _ = _native_tangent_fixture(tmp_path)
    plan = plan_tangent_edge_retry(topology, arrays, .02)
    assert not plan["eligible"] and plan["partitions"] == {}
    assert max(row["spacing"] for row in plan["spacing_search"]) <= .02
