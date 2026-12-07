from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip('scipy')
from caelab_prep.adapters import pyramid_free_tolerance as adapter
from caelab_prep.adapters.pyramid_free_provenance import bind_gmsh_seed, digest


GEOMETRY = dict(exact_original_geometry=False, requested_tolerance_mm=.005,
                maximum_boundary_displacement_mm=.0024, changed_boundary_nodes_count=10,
                maximum_changed_node_curve_distance_mm=.00239,
                maximum_changed_node_face_distance_mm=.00239,
                original_cad_vertices_unchanged=True)


class UntouchedModel:
    def __getattr__(self, name):
        raise AssertionError('A disabled or invalid request must not touch the model')


def saved_input(tmp_path, *, geometry=None, bound=True):
    source = tmp_path / 'original.step'
    source.write_bytes(b'Original CAD used by the generation record')
    seed = tmp_path / 'seed.msh'
    seed.write_bytes(b'$MeshFormat\n4.1 1 8\n')
    if bound:
        bind_gmsh_seed(seed, source, geometry_provenance=geometry)
    return source, seed


def passing_model(monkeypatch):
    points = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 0., 1.]])
    tets = np.array([[0, 1, 2, 3]])
    faces = np.array([[1, 2, 3], [0, 3, 2], [0, 1, 3], [0, 2, 1]])
    entities = {(3, 1): tets, (2, 1): faces}
    monkeypatch.setattr(adapter, '_indexed_mesh', lambda model: (points.copy(), entities))
    return SimpleNamespace(
        mesh=SimpleNamespace(getNodes=lambda: (np.arange(1, 5), points.ravel(), [])),
        getCurrent=lambda: 'preserved seed', getEntities=lambda dim: [(3, 1)])


def test_default_disabled_does_not_read_or_mutate_the_active_model():
    pytest.importorskip('gmsh')
    report = adapter.repair_boundary_tolerance(UntouchedModel(), 'unread.step')
    assert not report['enabled'] and not report['applied']
    assert report['exact_original_geometry']


@pytest.mark.parametrize('tolerance', (0., .005))
def test_regularized_geometry_cannot_be_promoted_to_exact_on_resume(tmp_path, monkeypatch, tolerance):
    pytest.importorskip('gmsh')
    source, seed = saved_input(tmp_path, geometry=GEOMETRY)
    model = UntouchedModel() if tolerance == 0 else passing_model(monkeypatch)
    report = adapter.repair_boundary_tolerance(model, source, tolerance, source_seed=seed)
    for key, value in GEOMETRY.items():
        assert report[key] == value
    assert report['inherited_geometry_provenance']
    assert not report['applied']


def test_a_tighter_resume_tolerance_refuses_existing_deviation_before_mesh_access(tmp_path):
    pytest.importorskip('gmsh')
    source, seed = saved_input(tmp_path, geometry=GEOMETRY)
    with pytest.raises(ValueError, match='exceeds this tolerance'):
        adapter.repair_boundary_tolerance(UntouchedModel(), source, .001, source_seed=seed)


def test_wrong_reference_cad_refuses_before_mesh_access_even_when_disabled(tmp_path):
    pytest.importorskip('gmsh')
    source, seed = saved_input(tmp_path, geometry=GEOMETRY)
    source.write_bytes(b'A different CAD with the same suggested filename')
    for tolerance in (0., .005):
        with pytest.raises(ValueError, match='different original CAD'):
            adapter.repair_boundary_tolerance(UntouchedModel(), source, tolerance, source_seed=seed)


def test_verified_legacy_generation_record_is_carried_into_adapter_result(tmp_path, monkeypatch):
    pytest.importorskip('gmsh')
    source, seed = saved_input(tmp_path, bound=False)
    record = dict(accepted=True, method='ordered-simplex-thirding', seed='Gmsh Delaunay',
                  input=str(source), sha256=digest(source), seed_checkpoint_sha256=digest(seed))
    with pytest.raises(ValueError, match='no verified original CAD'):
        adapter.repair_boundary_tolerance(UntouchedModel(), source, .005, source_seed=seed)
    report = adapter.repair_boundary_tolerance(passing_model(monkeypatch), source, .005,
                                               source_seed=seed, source_record=record)
    assert report['accepted'] and not report['applied']
    assert report['source_binding']['kind'] == 'legacy_generation_record'
    assert report['source_binding']['generation_record']['seed_checkpoint_sha256'] == digest(seed)


@pytest.mark.parametrize('cells', (
    [[0, 1], [1, 2], [2, 0], [3, 4], [4, 5], [5, 3]],
    [[0, 1], [1, 2], [2, 0], [0, 3], [3, 4], [4, 0]],
    [[0, 1], [1, 2], [2, 3], [2, 4]],
    [[0, 0]],
))
def test_a_curve_group_cannot_hide_disconnected_or_branched_segments(cells):
    with pytest.raises(ValueError, match='chain|loop'):
        adapter._curve_endpoints(np.asarray(cells))


def test_curve_mapping_accepts_connected_open_and_closed_incidence():
    nodes, ends = adapter._curve_endpoints(np.array([[1, 2], [0, 1], [2, 3]]))
    assert np.array_equal(nodes, [0, 1, 2, 3]) and np.array_equal(ends, [0, 3])
    nodes, ends = adapter._curve_endpoints(np.array([[1, 2], [0, 1], [2, 0]]))
    assert np.array_equal(nodes, [0, 1, 2]) and len(ends) == 0
