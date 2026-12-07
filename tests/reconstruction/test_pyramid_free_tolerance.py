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


def native_transaction(monkeypatch, *, fail_after_mutation=False, corrupt_readback=False,
                       fail_parameter_option=False):
    import sys
    original = np.array([[10., 20., 30.], [40., 50., 60.]])
    values = original.copy()
    parameters = [[.25], [.75]]
    calls = [0]
    option = [1.]
    option_failed = [False]

    def get_node(tag):
        index = tag//10-1
        return values[index].copy(), np.array(parameters[index]), 1, 7

    def set_node(tag, position, param):
        index = tag//10-1
        calls[0] += 1
        values[index] = position
        parameters[index] = list(param)
        if calls[0] == 2:
            if corrupt_readback:
                values[index, 0] += 1e-6
            if fail_after_mutation:
                raise OSError('Native setter failed after its mutation')

    def set_option(name, value):
        option[0] = value
        if fail_parameter_option and value == 0 and not option_failed[0]:
            option_failed[0] = True
            raise OSError('Native parameter option failed')

    monkeypatch.setitem(sys.modules, 'gmsh', SimpleNamespace(option=SimpleNamespace(
        getNumber=lambda name: option[0], setNumber=set_option)))
    model = SimpleNamespace(mesh=SimpleNamespace(getNode=get_node, setNode=set_node))
    return model, original, values, parameters, option


def test_native_setter_failure_restores_even_the_point_that_mutated_before_raising(monkeypatch):
    model, original, actual, parameters, option = native_transaction(monkeypatch, fail_after_mutation=True)
    with pytest.raises(OSError, match='after its mutation'):
        adapter._apply_accepted_coordinates(model, np.array([10, 20]), original+.01,
                                            np.array([0, 1]), lambda: None)
    assert np.array_equal(actual, original)
    assert parameters == [[.25], [.75]] and option[0] == 1


@pytest.mark.parametrize('stop_after,error', ((2, InterruptedError), (3, TimeoutError)))
def test_cancellation_or_deadline_during_native_application_restores_every_point(monkeypatch, stop_after, error):
    model, original, actual, parameters, option = native_transaction(monkeypatch)
    calls = [0]

    def check_time():
        calls[0] += 1
        if calls[0] == stop_after:
            raise error('Owned operation stopped')

    with pytest.raises(error, match='stopped'):
        adapter._apply_accepted_coordinates(model, np.array([10, 20]), original+.01,
                                            np.array([0, 1]), check_time)
    assert np.array_equal(actual, original)
    assert parameters == [[.25], [.75]] and option[0] == 1


def test_native_readback_mismatch_discards_the_whole_update(monkeypatch):
    model, original, actual, parameters, option = native_transaction(monkeypatch, corrupt_readback=True)
    with pytest.raises(ValueError, match='did not preserve'):
        adapter._apply_accepted_coordinates(model, np.array([10, 20]), original+.01,
                                            np.array([0, 1]), lambda: None)
    assert np.array_equal(actual, original)
    assert parameters == [[.25], [.75]] and option[0] == 1


def test_parameter_option_failure_also_rolls_back_coordinates_and_parameters(monkeypatch):
    model, original, actual, parameters, option = native_transaction(monkeypatch, fail_parameter_option=True)
    with pytest.raises(OSError, match='parameter option failed'):
        adapter._apply_accepted_coordinates(model, np.array([10, 20]), original+.01,
                                            np.array([0, 1]), lambda: None)
    assert np.array_equal(actual, original)
    assert parameters == [[.25], [.75]] and option[0] == 1


def test_successful_native_application_updates_only_final_coordinates(monkeypatch):
    model, original, actual, parameters, option = native_transaction(monkeypatch)
    final = original+.01
    adapter._apply_accepted_coordinates(model, np.array([10, 20]), final, np.array([0, 1]), lambda: None)
    assert np.array_equal(actual, final)
    assert parameters == [[], []] and option[0] == 0
