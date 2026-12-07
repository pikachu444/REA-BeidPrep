"""Diagnosed narrow faces receive bounded size hints without CAD or lock edits."""
from copy import deepcopy

import numpy as np
import pytest

occ = pytest.importorskip("netgen.occ")

from caelab_prep.reconstruction.cad_mesh_pipeline import CadTopology
from caelab_prep.reconstruction.cad_surface_width import apply_surface_width_plan, plan_surface_width_retry
from caelab_prep.reconstruction.cad_surface_width import measure_width_retry_curves


@pytest.fixture
def strip(tmp_path):
    path = tmp_path / "strip.brep"
    occ.WorkPlane().Rectangle(100, 1).Face().WriteBrep(str(path))
    topology = CadTopology({"path": str(path), "dimension": 2})
    arrays = dict(points=np.array([[0.,0.,0.],[100.,0.,0.],[100.,1.,0.],[0.,1.,0.]]),
                  triangles=np.array([[0,1,2],[0,2,3]]), face_ids=np.zeros(2,dtype=int),
                  boundary_edges=np.array([[0,1],[1,2],[2,3],[3,0]]), boundary_edge_ids=np.arange(4))
    return path, topology, arrays


def test_width_bounds_preserve_cad_coordinates_input_arrays_and_global_maximum(strip):
    path, topology, arrays = strip
    before = path.read_bytes()
    original = {k:v.copy() for k,v in arrays.items()}
    vertices = [tuple(p.p) for p in topology.complete.vertices]
    plan = plan_surface_width_retry(topology, arrays, 50.)
    assert plan['eligible'] and plan['diagnosis']['deficient_facets'] == 2
    assert plan['estimated_intervals'] == 54
    assert plan['face_size_bounds'][0]['maximum_size'] == pytest.approx(400/101)
    apply_surface_width_plan(topology, plan)
    assert topology.complete.faces[0].maxh == pytest.approx(400/101)
    assert all(edge.maxh <= 50. for edge in topology.complete.edges)
    assert [tuple(p.p) for p in topology.complete.vertices] == vertices
    assert path.read_bytes() == before
    assert all(np.array_equal(arrays[key], value) for key, value in original.items())
    assert plan['source_boundary_changed'] and not plan['cad_geometry_modified']


def test_locked_or_explicit_curve_partitions_are_never_overridden(strip):
    _, topology, arrays = strip
    assert not plan_surface_width_retry(topology, arrays, 50., locked_edge_ids=[0])['eligible']
    topology.complete.edges[0].partition = [.3, .8]
    assert not plan_surface_width_retry(topology, arrays, 50.)['eligible']
    assert list(topology.complete.edges[0].partition) == [.3, .8]


def test_scope_and_interval_budget_do_not_expand_into_unbounded_refinement(strip):
    _, topology, arrays = strip
    assert not plan_surface_width_retry(topology, arrays, 50., maximum_intervals=8)['eligible']
    assert not plan_surface_width_retry(topology, arrays, 1.)['eligible']
    with pytest.raises(ValueError, match='budget'):
        plan_surface_width_retry(topology, arrays, 50., maximum_intervals=4097)
    with pytest.raises(ValueError, match='facet budget'):
        plan_surface_width_retry(topology, arrays, 50., maximum_deficient_facets=129)


def test_wrong_cad_plan_is_rejected_before_any_size_hint_changes(strip):
    _, topology, arrays = strip
    plan = plan_surface_width_retry(topology, arrays, 50.)
    changed = deepcopy(plan)
    changed['face_size_bounds'][0]['original_area'] *= 2
    before = [e.maxh for e in topology.complete.edges], topology.complete.faces[0].maxh
    with pytest.raises(ValueError, match='original CAD face'):
        apply_surface_width_plan(topology, changed)
    assert ([e.maxh for e in topology.complete.edges], topology.complete.faces[0].maxh) == before


def _native_curve_arrays(topology):
    points, edges, owners = [], [], []
    for i, edge in enumerate(topology.complete.edges):
        count = max(1, int(np.ceil(float(edge.mass)/2)))
        first, last = map(float, edge.parameter_interval)
        start = len(points)
        points.extend(tuple(edge.Value(float(t))) for t in np.linspace(first, last, count+1))
        edges.extend((start+j, start+j+1) for j in range(count))
        owners.extend([i]*count)
    return dict(points=np.asarray(points), boundary_edges=np.asarray(edges), boundary_edge_ids=np.asarray(owners))


def test_unavailable_parameter_recovery_keeps_actual_chords_and_never_fakes_zero_deviation(strip, monkeypatch):
    from caelab_prep.reconstruction import cad_surface_width
    _, topology, arrays = strip
    plan = plan_surface_width_retry(topology, arrays, 50.)
    native = _native_curve_arrays(topology)

    def unavailable(*args):
        raise ValueError("Tolerated source endpoint differs from the shared CAD vertex")

    monkeypatch.setattr(cad_surface_width, "measure_curve_discretization", unavailable)
    measurements = measure_width_retry_curves(topology, native, plan)
    assert set(map(int, measurements)) == set(plan['affected_edge_ids'])
    for row in measurements.values():
        assert row['complete_connected_native_chain']
        assert row['intervals'] > 0 and 0 < row['maximum_native_chord_mm'] <= 2.0000001
        assert row['exact_cad_parameter_recovery'] is False
        assert 'shared CAD vertex' in row['parameter_recovery_unavailable_reason']
        assert 'sampled_maximum_deviation_mm' not in row


@pytest.mark.parametrize('defect', ('missing', 'duplicate', 'disconnected'))
def test_native_curve_inventory_and_connectivity_remain_mandatory(strip, defect):
    _, topology, arrays = strip
    plan = plan_surface_width_retry(topology, arrays, 50.)
    native = _native_curve_arrays(topology)
    curve = max(plan['affected_edge_ids'], key=lambda i: np.count_nonzero(native['boundary_edge_ids'] == i))
    indices = np.flatnonzero(native['boundary_edge_ids'] == curve)
    if defect == 'duplicate':
        native['boundary_edges'] = np.vstack((native['boundary_edges'], native['boundary_edges'][indices[0]]))
        native['boundary_edge_ids'] = np.r_[native['boundary_edge_ids'], curve]
    else:
        keep = np.ones(len(native['boundary_edges']), dtype=bool)
        keep[indices if defect == 'missing' else indices[len(indices)//2]] = False
        native['boundary_edges'], native['boundary_edge_ids'] = native['boundary_edges'][keep], native['boundary_edge_ids'][keep]
    with pytest.raises(ValueError, match='missing|Duplicate|chain|Disconnected'):
        measure_width_retry_curves(topology, native, plan)
