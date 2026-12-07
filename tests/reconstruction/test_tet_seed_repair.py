"""Fixed-facet obstruction and original-CAD tangent retry contracts."""

import math
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from caelab_prep.reconstruction.tet_seed_repair import (
    apply_edge_retry_plan,
    diagnose_seed_boundary,
    fixed_facet_sicn_bounds,
    plan_boundary_edge_retry,
    plan_tangent_edge_retry,
)


@pytest.mark.parametrize("kind", ["tangent", "boundary", "cavity"])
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
    assert plan_boundary_edge_retry(topology, arrays, .5) == dict(plan, kind="tangent")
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


def _junction_fixture():
    class Vertex:
        def __init__(self, point):
            self.p = point

    shared = Vertex((0., 0., 0.))

    class Curve:
        parameter_interval = (0., 10.)
        partition = None

        def __init__(self, slope):
            self.slope = slope
            self.vertices = [shared, Vertex(self.Value(10.))]
            primitive = lambda u: .5*(u*np.sqrt(1+u*u)+np.arcsinh(u))
            self.mass = float((primitive(slope)-primitive(slope-.6))/.06)

        def Value(self, parameter):
            return (parameter, self.slope*parameter-.03*parameter**2, 0.)

        def Tangent(self, parameter):
            return SimpleNamespace(x=1., y=self.slope-.06*parameter, z=0.)

    curves = [Curve(math.tan(math.radians(1.81))), Curve(0.)]
    topology = SimpleNamespace(complete=SimpleNamespace(edges=curves, faces=[SimpleNamespace(edges=curves)]),
                               original_edges={curve: i for i, curve in enumerate(curves)}, rebuild=lambda: None)
    points, lines, owners, first = [(0., 0., 0.)], [], [], []
    for owner, curve in enumerate(curves):
        previous = 0
        for value in np.linspace(.25, 10., 40):
            node = len(points)
            if previous == 0:
                first.append(node)
            points.append(curve.Value(value))
            lines.append((previous, node))
            owners.append(owner)
            previous = node
    arrays = dict(points=np.asarray(points), triangles=np.array(((0, *first),)), face_ids=np.array((0,)),
                  boundary_edges=np.array(lines), boundary_edge_ids=np.array(owners))
    return topology, arrays


def test_general_junction_selects_unequal_existing_curve_intervals_without_changing_cad():
    topology, arrays = _junction_fixture()
    assert not plan_tangent_edge_retry(topology, arrays, 6.)['eligible']
    original = arrays['points'].copy()
    plan = plan_boundary_edge_retry(topology, arrays, 6.)
    assert plan['eligible'] and plan['kind'] == 'junction'
    assert plan['predicted_min_facet_sicn'] > .08
    assert plan['total_first_interval_pairs_evaluated'] <= 4096
    assert not np.isclose(*[s['estimated_first_arc_interval'] for s in plan['selection']])
    assert all(s['estimated_first_arc_interval'] <= 6. for s in plan['selection'])
    assert all(s['planned_maximum_chord_mm'] <= 6. for s in plan['curve_chord_samples'].values())
    assert all(s['coordinate_recovery_error_mm'] < 1e-9 for s in plan['selection'])
    apply_edge_retry_plan(topology, plan)
    for i, curve in enumerate(topology.complete.edges):
        # Every retained partition is a native seed sample; later samples stay.
        assert np.allclose(np.array(curve.partition)*40, np.round(np.array(curve.partition)*40), atol=1e-8)
        assert curve.partition[-1] == pytest.approx(.975)
        assert curve.Value(10.) == tuple(original[40 if i == 0 else 80])
    np.testing.assert_array_equal(arrays['points'], original)
    assert plan['source_boundary_changed'] and not plan['cad_geometry_modified']


@pytest.mark.parametrize('obstruction', ['locked', 'size', 'missing_endpoint', 'off_curve'])
def test_general_junction_rejects_ineligible_curve_chains(obstruction):
    topology, arrays = _junction_fixture()
    options, size = {}, 6.
    if obstruction == 'locked':
        options['locked_edge_ids'] = [0]
    elif obstruction == 'size':
        size = .01
    elif obstruction == 'missing_endpoint':
        arrays['boundary_edges'] = np.delete(arrays['boundary_edges'], 39, axis=0)
        arrays['boundary_edge_ids'] = np.delete(arrays['boundary_edge_ids'], 39)
    elif obstruction == 'off_curve':
        arrays['points'][20, 2] += .01
    plan = plan_boundary_edge_retry(topology, arrays, size, **options)
    assert not plan['eligible'] and plan['partitions'] == {}
    assert not plan['source_boundary_changed']
