"""Source-preserving chart contracts and an actual partial CAD restart."""
from __future__ import annotations

import importlib.util
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import numpy as np
import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/research/physical_surface_chart.py"
spec = importlib.util.spec_from_file_location("physical_surface_chart", SCRIPT)
chart = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(chart)


@pytest.mark.parametrize('changed', ['source', 'mesh', 'record'])
def test_final_input_hash_check_rejects_changes_even_at_the_same_size(tmp_path, changed):
    paths = {key: tmp_path / key for key in ('source', 'mesh', 'record')}
    for path in paths.values():
        path.write_bytes(b'original')
    digest = lambda path: sha256(path.read_bytes()).hexdigest()
    binding = dict(source_sha256=digest(paths['source']), initial_mesh_sha256=digest(paths['mesh']),
                   producer_file_sha256=digest(paths['record']))
    chart.assert_inputs_unchanged(paths['source'], paths['mesh'], paths['record'], binding, digest)
    paths[changed].write_bytes(b'modified')
    with pytest.raises(ValueError, match='changed during'):
        chart.assert_inputs_unchanged(paths['source'], paths['mesh'], paths['record'], binding, digest)


def test_directed_loop_does_not_hide_open_branches_or_additional_wires():
    assert chart.directed_loop([(3, 1), (1, 2), (2, 3)]) == [1, 2, 3]
    for lines in ([], [(1, 2)], [(1, 2), (1, 3), (2, 1), (3, 1)],
                  [(1, 2), (2, 1), (3, 4), (4, 3)]):
        with pytest.raises(ValueError):
            chart.directed_loop(lines)


@pytest.mark.parametrize("points", [
    [[0, 0], [1, 1], [0, 1], [1, 0]],
    [[0, 0], [2, 0], [1, 1], [1, 0], [0, 1]],
    [[0, 0], [1, 0], [1, 0], [0, 1]],
    [[0, 0], [1, float("nan")], [0, 1]],
])
def test_non_simple_or_nonfinite_uv_boundaries_are_refused(points):
    with pytest.raises(ValueError):
        chart.require_simple_uv_loop(np.array(points, float))


def test_legitimate_tiny_uv_polygon_has_no_absolute_size_cutoff():
    points = 1e-15 * np.array([[0, 0], [2, 0], [2, 1], [0, 1]], float)
    assert chart.require_simple_uv_loop(points) == 0


@pytest.mark.parametrize("faces,boundary,triangles", [
    ([], 10, 10), ([1, 1], 10, 10), ([True], 10, 10), ([0], 10, 10),
    (list(range(1, 10)), 10, 10), ([1], 8193, 10), ([1], 10, 100001),
    ([1], 10., 10), ([1], 10, True),
])
def test_fixed_work_budgets_reject_invalid_requests(faces, boundary, triangles):
    with pytest.raises(ValueError):
        chart.validate_budgets(faces, boundary, triangles)


def vertex_case():
    choices = np.array([[0., 0.], [0., 2e-7]])
    values = np.array([[1., 2., 3.+2e-8], [1., 2., 3.+1e-8]])
    xyz = np.array([1., 2., 3.])
    return choices, values, xyz, xyz[None, :].copy(), np.array([3e-8]), np.ones(2)


def test_existing_endpoint_parameter_is_chosen_without_moving_source_vertex():
    inputs = vertex_case()
    originals = [value.copy() for value in inputs]
    selected, info = chart.choose_original_vertex_uv(*inputs)
    assert np.array_equal(selected, inputs[0][1])
    assert info["selected_parameter_option"] == 1
    assert info["original_vertex_tolerance_mm"] == 3e-8
    assert info["selected_original_residual_mm"] < info["maximum_original_residual_mm"]
    assert all(np.array_equal(before, after) for before, after in zip(originals, inputs))


@pytest.mark.parametrize("case", ["periodic", "over_tolerance", "unidentified", "coincident_stricter", "nonfinite"])
def test_endpoint_reconciliation_cannot_enlarge_or_bypass_original_tolerance(case):
    choices, values, xyz, vertices, tolerances, extent = vertex_case()
    if case == "periodic":
        choices[1, 1] = 1.
        values[1] = values[0]  # Same 3D position does not remove chart ambiguity.
    elif case == "over_tolerance":
        values[0, 2] += 1e-5
    elif case == "unidentified":
        vertices[0, 0] += 1e-5
    elif case == "coincident_stricter":
        vertices = np.vstack((vertices, vertices))
        tolerances = np.array([3e-8, 1e-10])
    else:
        tolerances[0] = float("inf")
    with pytest.raises(ValueError):
        chart.choose_original_vertex_uv(choices, values, xyz, vertices, tolerances, extent)


def test_metric_lengths_equal_the_affine_surface_lengths_and_round_trip():
    uv = np.array([[0., 0.], [2., 0.], [2., 1.], [0., 1.]])
    jacobian = np.array([[1000., .01], [0., .14], [.3, .02]])
    origin, metric, plane, lengths = chart.physical_metric_chart(uv, jacobian)
    actual = uv @ jacobian.T
    assert np.allclose(lengths, np.linalg.norm(actual-np.roll(actual, 1, axis=0), axis=1))
    assert np.allclose(plane @ np.linalg.inv(metric).T + origin, uv, atol=1e-12)
    with pytest.raises(ValueError, match="Singular"):
        chart.physical_metric_chart(uv, np.zeros((3, 2)))


def test_solid_orientation_prevents_native_reversal_and_preserves_original_rim():
    triangles = np.array([[0, 1, 2], [0, 2, 3]])
    tags = np.array([11, 22, 33, 44])
    original = np.array([[22, 11, 33], [33, 11, 44]])
    native, rows = chart.source_oriented_triangles(triangles, tags, -1, original)
    assert np.array_equal(native, [[0, 2, 1], [0, 3, 2]])
    assert chart.oriented_perimeter(rows) == chart.oriented_perimeter(original)
    with pytest.raises(ValueError, match="winding"):
        chart.source_oriented_triangles(triangles, tags, 1, original)


def test_physical_maximum_is_checked_after_mapping_not_in_uv_only():
    xyz = np.array([[0., 0., 0.], [2., 0., 0.], [0., .1, .1]])
    cells = np.array([[0, 1, 2]])
    with pytest.raises(ValueError, match="physical triangle edge"):
        chart.maximum_physical_edge(xyz, cells, 1.)
    assert chart.maximum_physical_edge(xyz, cells, 3.) == pytest.approx(np.sqrt(4.02))


def _native_run(arguments, tmp_path, label):
    environment = dict(os.environ, PYTHONPATH=str(ROOT / "src"), OMP_NUM_THREADS="1",
                       OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    log_path = tmp_path / (label + ".log")
    with log_path.open("w") as log:
        result = subprocess.run([sys.executable, *arguments], cwd=ROOT, env=environment,
                                stdout=log, stderr=subprocess.STDOUT, timeout=35)
    assert result.returncode == 0, log_path.read_text()[-4000:]


@pytest.mark.skipif(os.name != "posix" or importlib.util.find_spec("gmsh") is None,
                    reason="Requires an isolated actual Gmsh research worker")
def test_actual_partial_cad_chart_preserves_params_and_survives_native_resume(tmp_path):
    source, initial = tmp_path / "box.brep", tmp_path / "partial.msh"
    producer, selection = tmp_path / "producer.json", tmp_path / "faces.json"
    prepare = textwrap.dedent("""
        import hashlib, json, resource, signal, sys
        from pathlib import Path
        resource.setrlimit(resource.RLIMIT_AS, (3*1024**3, 3*1024**3))
        signal.signal(signal.SIGALRM, signal.SIG_DFL)
        signal.setitimer(signal.ITIMER_REAL, 25.)
        import gmsh
        source, initial, producer, selection = map(Path, sys.argv[1:])
        gmsh.initialize(readConfigFiles=False, interruptible=False)
        try:
            gmsh.option.setNumber('General.Terminal', 0)
            gmsh.option.setNumber('General.NumThreads', 1)
            gmsh.model.occ.addBox(0, 0, 0, 3, 1, .5)
            gmsh.model.occ.synchronize(); gmsh.write(str(source)); gmsh.clear()
            gmsh.model.occ.importShapes(str(source), highestDimOnly=True)
            gmsh.model.occ.synchronize()
            settings = {'Mesh.MeshSizeMax': .8, 'Mesh.MeshSizeMin': 0.,
                        'Mesh.MeshSizeFromCurvature': 6., 'Mesh.MeshSizeFromPoints': 1.,
                        'Mesh.MeshSizeExtendFromBoundary': 0., 'Mesh.Algorithm': 6.}
            for key, value in settings.items(): gmsh.option.setNumber(key, value)
            for key, value in {'Mesh.SaveAll':1, 'Mesh.SaveParametric':1,
                               'Mesh.Binary':1, 'Mesh.MshFileVersion':4.1}.items():
                gmsh.option.setNumber(key, value)
            gmsh.model.mesh.setSize(gmsh.model.getEntities(0), .2)
            gmsh.model.mesh.generate(1)
            uses = [t for _, t in gmsh.model.getBoundary(gmsh.model.getEntities(3),
                                                       combined=False, oriented=True)]
            positive = [t for t in uses if t > 0]
            negative = [-t for t in uses if t < 0]
            selected, unselected = [positive[0], negative[0]], positive[1]
            gmsh.option.setNumber('Mesh.MeshOnlyVisible', 1)
            gmsh.option.setNumber('Mesh.MeshOnlyEmpty', 1)
            gmsh.model.setVisibility(gmsh.model.getEntities(), 0, recursive=False)
            gmsh.model.setVisibility([(2, positive[0]), (2, unselected)], 1, recursive=False)
            gmsh.model.mesh.generate(2); gmsh.write(str(initial))
            producer.write_text(json.dumps(dict(source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                mesh_sha256=hashlib.sha256(initial.read_bytes()).hexdigest(), source_policy='original_geometry',
                settings=settings, original_vertex_size_request=.2)))
            selection.write_text(json.dumps(dict(selected=selected, unselected=unselected)))
        finally: gmsh.finalize()
    """)
    _native_run(["-c", prepare, str(source), str(initial), str(producer), str(selection)], tmp_path, "prepare")
    original = initial.read_bytes()
    chosen = json.loads(selection.read_text())
    output = tmp_path / "chart"
    _native_run([str(SCRIPT), str(source), str(initial), str(producer), str(output),
                 "--faces", *map(str, chosen["selected"]), "--seconds", "25"], tmp_path, "chart")
    report = json.loads((output / "report.json").read_text())
    assert report["serialized_reopen_verified"]
    assert report["original_0d_1d_unchanged"]
    assert report["other_owned_oriented_faces_and_parameters_unchanged"]
    assert report["source_CAD_modified"] is False
    assert report["full_mesh_accepted"] is False
    assert {row["source_solid_face_orientation"] for row in report["faces"]} == {-1, 1}
    assert all(row["actual_triangle_edge_limit_verified"] for row in report["faces"])
    assert initial.read_bytes() == original

    record1 = json.loads((output / 'producer-binding.json').read_text())
    assert record1['history'][0]['report_sha256'] == sha256((output / 'report.json').read_bytes()).hexdigest()
    assert record1['producer_record'] == json.loads(producer.read_text())
    repeated = tmp_path / 'repeated-chart'
    _native_run([str(SCRIPT), str(source), str(output / 'surface.msh'),
                 str(output / 'producer-binding.json'), str(repeated), '--faces',
                 str(chosen['selected'][0]), '--seconds', '25'], tmp_path, 'second-chart')
    record2 = json.loads((repeated / 'producer-binding.json').read_text())
    assert len(record2['history']) == 2
    assert record2['history'][0] == record1['history'][0]
    assert record2['producer_record'] == record1
    assert record2['history'][1]['input_record_sha256'] == sha256((output / 'producer-binding.json').read_bytes()).hexdigest()
    work = tmp_path / "resumed"
    _native_run([str(SCRIPT.with_name("gmsh_surface_batches.py")), "init", str(source),
                 str(repeated / "surface.msh"), str(work), "--record", str(repeated / 'producer-binding.json'),
                 "--batch-size", "1", "--max-batches", "6", "--seconds", "25"], tmp_path, "resume")
    state = json.loads((work / "CURRENT.json").read_text())
    assert len(state["current"]["completed_faces"]) == 6
    session = json.loads((work / "SESSION.json").read_text())
    assert state["current"]["fingerprints"]["curves"] == session["baseline"]["curves"]
    assert state["current"]["fingerprints"]["vertices"] == session["baseline"]["vertices"]

    # A Tet input must not retain stale volume connectivity after surface replacement.
    completed_mesh = Path(state['current']['mesh'])
    if not completed_mesh.is_absolute():
        completed_mesh = work / completed_mesh
    volume, volume_record = tmp_path / 'volume.msh', tmp_path / 'volume-producer.json'
    prepare_volume = textwrap.dedent('''
        import hashlib, json, resource, signal, sys
        from pathlib import Path
        resource.setrlimit(resource.RLIMIT_AS, (3*1024**3, 3*1024**3))
        signal.signal(signal.SIGALRM, signal.SIG_DFL); signal.setitimer(signal.ITIMER_REAL, 25.)
        import gmsh
        source, mesh, volume, producer, target = map(Path, sys.argv[1:])
        gmsh.initialize(readConfigFiles=False, interruptible=False)
        try:
            gmsh.option.setNumber('General.Terminal', 0); gmsh.option.setNumber('General.NumThreads', 1)
            gmsh.model.occ.importShapes(str(source), highestDimOnly=True); gmsh.model.occ.synchronize()
            gmsh.merge(str(mesh)); gmsh.option.setNumber('Mesh.MeshOnlyEmpty', 1)
            gmsh.option.setNumber('Mesh.SaveAll', 1); gmsh.option.setNumber('Mesh.SaveParametric', 1)
            gmsh.model.mesh.generate(3)
            assert any(len(ids) for ids in gmsh.model.mesh.getElements(3)[1])
            gmsh.write(str(volume))
            data = json.loads(producer.read_text())
            data['mesh_sha256'] = hashlib.sha256(volume.read_bytes()).hexdigest()
            target.write_text(json.dumps(data))
        finally: gmsh.finalize()
    ''')
    _native_run(['-c', prepare_volume, str(source), str(completed_mesh), str(volume),
                 str(repeated / 'producer-binding.json'), str(volume_record)], tmp_path, 'tet-input')
    reject_volume = textwrap.dedent('''
        import runpy, sys
        script, *arguments = sys.argv[1:]; sys.argv = [script, *arguments]
        try: runpy.run_path(script, run_name='__main__')
        except ValueError as error: assert 'existing volume elements' in str(error)
        else: raise AssertionError('A volume mesh was accepted for a surface-only operation')
    ''')
    rejected = tmp_path / 'rejected-volume'
    original_volume = volume.read_bytes()
    _native_run(['-c', reject_volume, str(SCRIPT), str(source), str(volume), str(volume_record),
                 str(rejected), '--faces', str(chosen['selected'][0]), '--seconds', '25'], tmp_path, 'reject-volume')
    assert not (rejected / 'surface.msh').exists()
    assert volume.read_bytes() == original_volume

    # Mutate a private source copy immediately after the real reload audit.
    # The late hash check must prevent final MSH/producer publication.
    late_source = tmp_path / 'late-source.brep'
    late_source.write_bytes(source.read_bytes())
    late_output = tmp_path / 'late-source-output'
    mutate_after_reopen = textwrap.dedent('''
        import importlib.util, sys
        from pathlib import Path
        script, *arguments = sys.argv[1:]
        spec = importlib.util.spec_from_file_location('chart_test', script)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        original_load = module.load_helper
        def load(path):
            helper = original_load(path); original_verify = helper.verify_serialized_checkpoint
            def verify(*args, **kwargs):
                original_verify(*args, **kwargs)
                source = Path(args[1]); source.write_bytes(source.read_bytes() + b'\\n')
            helper.verify_serialized_checkpoint = verify
            return helper
        module.load_helper = load
        try: module.main(arguments)
        except ValueError as error: assert 'Source CAD changed during' in str(error)
        else: raise AssertionError('Late source mutation was not rejected')
    ''')
    _native_run(['-c', mutate_after_reopen, str(SCRIPT), str(late_source), str(initial),
                 str(producer), str(late_output), '--faces', str(chosen['selected'][0]),
                 '--seconds', '25'], tmp_path, 'late-source-change')
    assert not (late_output / 'surface.msh').exists()
    assert not (late_output / 'producer-binding.json').exists()
    assert json.loads((late_output / 'report.json').read_text())['stage'] == 'failed'
    assert initial.read_bytes() == original
