"""Checkpoint invariants for the research-only staged Gmsh surface worker."""
from __future__ import annotations

from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import textwrap

import numpy as np
import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts/research/gmsh_surface_batches.py"
spec = importlib.util.spec_from_file_location("gmsh_surface_batches", SCRIPT)
batches = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(batches)


def minimal_fingerprints():
    return dict(nodes=4, vertices={"1": "vertex"}, curves={"1": "curve"},
                faces={"1": dict(elements=1, connectivity_sha256="old"),
                       "2": dict(elements=0, connectivity_sha256="empty")})


def test_triangle_identity_accepts_cyclic_rotation_but_rejects_reversal():
    keys = np.array([[0, 1, 0, 0, 0], [1, 7, 1, 0, 0], [2, 4, 0, 1, 0]], float)
    reference = batches.canonical_cells(keys, np.array([[0, 1, 2]]), cyclic=True)
    assert np.array_equal(reference, batches.canonical_cells(keys, np.array([[1, 2, 0]]), cyclic=True))
    assert not np.array_equal(reference, batches.canonical_cells(keys, np.array([[0, 2, 1]]), cyclic=True))


def test_coincident_coordinates_do_not_hide_different_cad_node_ownership():
    keys = np.array([[0, 1, 0, 0, 0], [0, 2, 0, 0, 0], [1, 7, 1, 0, 0], [2, 4, 0, 1, 0]], float)
    left = batches.canonical_cells(keys, np.array([[0, 2, 3]]), cyclic=True)
    right = batches.canonical_cells(keys, np.array([[1, 2, 3]]), cyclic=True)
    assert not np.array_equal(left, right)


@pytest.mark.parametrize("changed", ["vertices", "curves", "unselected_face", "missing_selected"])
def test_a_batch_cannot_commit_changed_boundary_or_unselected_triangles(changed):
    before = minimal_fingerprints()
    after = deepcopy(before)
    after["faces"]["2"] = dict(elements=3, connectivity_sha256="new")
    if changed in {"vertices", "curves"}:
        after[changed]["1"] = "changed"
    elif changed == "unselected_face":
        after["faces"]["1"]["connectivity_sha256"] = "reversed"
    else:
        after["faces"]["2"]["elements"] = 0
    with pytest.raises(ValueError):
        batches.check_preserved(before, before, after, [2])


def test_new_selected_face_preserves_source_and_other_faces():
    before = minimal_fingerprints()
    after = deepcopy(before)
    after["faces"]["2"] = dict(elements=3, connectivity_sha256="new")
    batches.check_preserved(before, before, after, [2])


def bound_record(tmp_path):
    source, mesh = tmp_path / "source.brep", tmp_path / "input.msh"
    source.write_bytes(b"source CAD"); mesh.write_bytes(b"original completed 1D")
    record = dict(source_sha256=batches.digest(source), mesh_sha256=batches.digest(mesh),
                  source_policy="representation_candidate", settings={
                      "Mesh.MeshSizeMax": 3., "Mesh.MeshSizeMin": 0.,
                      "Mesh.MeshSizeFromCurvature": 6., "Mesh.MeshSizeFromPoints": 1,
                      "Mesh.MeshSizeExtendFromBoundary": 1, "Mesh.Algorithm": 2})
    return source, mesh, record


@pytest.mark.parametrize("changed", ["source", "mesh", "policy", "settings"])
def test_stale_input_or_undeclared_candidate_is_rejected(tmp_path, changed):
    source, mesh, record = bound_record(tmp_path)
    if changed == "source":
        source.write_bytes(b"different CAD")
    elif changed == "mesh":
        mesh.write_bytes(b"different nodes")
    elif changed == "policy":
        del record["source_policy"]
    else:
        record["settings"]["Mesh.MeshSizeMax"] = float("inf")
    with pytest.raises(ValueError):
        batches.normalize_record(record, source, mesh)


def test_candidate_policy_and_size_are_carried_forward(tmp_path):
    source, mesh, record = bound_record(tmp_path)
    binding = batches.normalize_record(record, source, mesh)
    assert binding["source_policy"] == "representation_candidate"
    assert binding["settings"] == record["settings"]


@pytest.mark.parametrize("overrides", [
    {"Mesh.MeshSizeMax": 4}, {"Mesh.Algorithm": True}, {"Mesh.Algorithm": float("nan")},
    {"Mesh.Algorithm": 10}, {"Mesh.MeshSizeExtendFromBoundary": 3},
    {"Mesh.MeshSizeExtendFromBoundary": float("inf")}, [],
])
def test_surface_profile_rejects_unknown_boolean_nonfinite_or_unsupported_options(overrides):
    with pytest.raises(ValueError):
        batches.validate_surface_overrides(overrides)


def test_surface_profile_preserves_truthful_producer_settings_and_global_size():
    producer = {"Mesh.Algorithm": 2, "Mesh.MeshSizeExtendFromBoundary": 1,
                "Mesh.MeshSizeMax": 3., "Mesh.MeshSizeFromCurvature": 6.}
    original = dict(producer)
    result = batches.effective_surface_settings(producer,
        {"Mesh.Algorithm": 6, "Mesh.MeshSizeExtendFromBoundary": 0}, input_triangles=0)
    assert producer == original
    assert result["Mesh.Algorithm"] == 6
    assert result["Mesh.MeshSizeMax"] == 3.
    assert result["Mesh.MeshSizeFromCurvature"] == 6.


def test_surface_profile_cannot_be_changed_under_existing_partial_surface():
    with pytest.raises(ValueError, match="1D-only"):
        batches.effective_surface_settings({"Mesh.Algorithm": 2}, {"Mesh.Algorithm": 6}, input_triangles=1)


def test_resume_cli_does_not_accept_a_new_surface_profile(tmp_path):
    with pytest.raises(SystemExit) as error:
        batches.main(["resume", str(tmp_path), "--surface-settings", str(tmp_path / "different.json")])
    assert error.value.code == 2


def initial_state(tmp_path):
    mesh = tmp_path / "immutable-input.msh"
    mesh.write_bytes(b"input")
    state = dict(schema=batches.SCHEMA, generation=0, previous=None,
                 current=dict(mesh=str(mesh), sha256=batches.digest(mesh), fingerprints={}))
    batches.atomic_json(tmp_path / "CURRENT.json", state)
    return mesh, state


def test_two_rotating_slots_never_overwrite_original_input(tmp_path):
    source, state = initial_state(tmp_path)
    for step in range(1, 5):
        pending = tmp_path / "next.pending.msh"
        pending.write_bytes(f"completed {step}".encode())
        state = batches.commit_checkpoint(tmp_path, state, pending, dict(fingerprints={"step": step}))
        assert batches.resolve_current(tmp_path, state).read_bytes() == f"completed {step}".encode()
    assert source.read_bytes() == b"input"
    assert state["generation"] == 4
    assert len(list(tmp_path.glob("slot-*.msh"))) == 2
    assert (tmp_path / state["previous"]["mesh"]).read_bytes() == b"completed 3"


def test_interruption_before_pointer_commit_preserves_current(tmp_path, monkeypatch):
    original, state = initial_state(tmp_path)
    pending = tmp_path / "next.pending.msh"; pending.write_bytes(b"committed first")
    state = batches.commit_checkpoint(tmp_path, state, pending, dict(fingerprints={"step": 1}))
    current_bytes = batches.resolve_current(tmp_path, state).read_bytes()
    real_replace = batches.os.replace
    def interrupted_replace(source, target):
        if Path(target).name == "CURRENT.json":
            raise KeyboardInterrupt("simulated loss during final pointer update")
        real_replace(source, target)
    monkeypatch.setattr(batches.os, "replace", interrupted_replace)
    pending.write_bytes(b"uncommitted next")
    with pytest.raises(KeyboardInterrupt):
        batches.commit_checkpoint(tmp_path, state, pending, dict(fingerprints={"step": 2}))
    recovered = json.loads((tmp_path / "CURRENT.json").read_text())
    assert recovered["generation"] == 1
    assert batches.resolve_current(tmp_path, recovered).read_bytes() == current_bytes
    assert original.read_bytes() == b"input"


def test_corrupted_current_is_not_silently_rebound(tmp_path):
    mesh, state = initial_state(tmp_path)
    mesh.write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash"):
        batches.resolve_current(tmp_path, state)


def test_export_is_a_new_immutable_snapshot_and_cannot_overwrite(tmp_path):
    work = tmp_path / "work"; work.mkdir()
    original, state = initial_state(work)
    batches.atomic_json(work / "SESSION.json", dict(
        source_policy="representation_candidate", source_sha256="a"*64,
        initial_mesh_sha256=batches.digest(original), settings={},
        producer_record={"history": []}, domain={"inventory": {"3": [1]}}))
    state["session_sha256"] = batches.digest(work / "SESSION.json")
    batches.atomic_json(work / "CURRENT.json", state)
    destination = tmp_path / "consumer"
    result = batches.export_checkpoint(work, destination)
    assert (destination / "surface.msh").read_bytes() == original.read_bytes()
    assert result["session"]["source_policy"] == "representation_candidate"
    assert result["full_mesh_accepted"] is False
    producer = json.loads((destination / "producer-binding.json").read_text())
    assert producer["source_policy"] == "representation_candidate"
    assert producer["mesh_sha256"] == batches.digest(original)
    assert (destination / "surface.msh").stat().st_mode & 0o222 == 0
    with pytest.raises(FileExistsError):
        batches.export_checkpoint(work, destination)


def test_export_rejects_changed_source_policy_or_settings(tmp_path):
    original, state = initial_state(tmp_path)
    batches.atomic_json(tmp_path / "SESSION.json", {"source_policy": "representation_candidate"})
    state["session_sha256"] = batches.digest(tmp_path / "SESSION.json")
    batches.atomic_json(tmp_path / "CURRENT.json", state)
    batches.atomic_json(tmp_path / "SESSION.json", {"source_policy": "original_geometry"})
    with pytest.raises(ValueError, match="metadata changed"):
        batches.export_checkpoint(tmp_path, tmp_path / "consumer")


@pytest.mark.parametrize("inherited,expected", [("4096", "3072"), ("512", "512"), (None, "3072")])
def test_configured_memory_is_clamped_to_3gib_and_preserves_stricter_limit(monkeypatch, inherited, expected):
    from caelab_prep.reconstruction import worker_limits
    environment = {} if inherited is None else {"REA_MESH_MEMORY_LIMIT_MIB": inherited}
    monkeypatch.setattr(batches.os, "environ", environment)
    monkeypatch.setattr(worker_limits, "arm_worker_limits", lambda: None)
    batches.configure_limits(10.)
    assert environment["REA_MESH_MEMORY_LIMIT_MIB"] == expected


class NativeArrays:
    """Small classified mesh with UV information independent of XYZ."""
    def __init__(self, *, lost_curve_parameters=False, changed_face_uv=False, duplicate_identity=False):
        self.nodes = {(0, 1): ([1], [[0., 0., 0.]], []),
                      (0, 2): ([2], [[1., 0., 0.]], []),
                      (1, 9): ([3], [[.5, 0., 0.]], [] if lost_curve_parameters else [.5]),
                      (2, 12): ([4], [[.5, .5, 0.]], [.51 if changed_face_uv else .5, .5]),
                      (3, 1): ([], [], [])}
        if duplicate_identity:
            self.nodes[(2, 12)] = ([4, 5], [[.5, .5, 0.], [.5, .5, 0.]], [.5, .5, .5, .5])
        self.mesh = self

    def getEntities(self, dim):
        return [(d, tag) for d, tag in self.nodes if d == dim]

    def getNodes(self, dim=-1, tag=-1, returnParametricCoord=False):
        if dim == -1:
            values = list(self.nodes.values())
            tags = [t for row in values for t in row[0]]
            xyz = [v for row in values for point in row[1] for v in point]
            return np.array(tags), np.array(xyz), np.empty(0)
        tags, xyz, uv = self.nodes[(dim, tag)]
        return np.array(tags), np.array(xyz).ravel(), np.array(uv if returnParametricCoord else [])

    def getElements(self, dim, tag=-1):
        if dim == 0:
            return [15], [np.array([tag])], [np.array([tag])]
        if dim == 1:
            return [1], [np.array([3, 4])], [np.array([1, 3, 3, 2])]
        if dim == 2:
            return [2], [np.array([5, 6])], [np.array([1, 3, 4, 3, 2, 4])]
        return [], [], []


def test_lost_curve_parameters_fail_even_when_xyz_and_connectivity_are_equal():
    before = batches.fingerprints(NativeArrays())
    after = batches.fingerprints(NativeArrays(lost_curve_parameters=True))
    with pytest.raises(ValueError, match="0D/1D"):
        batches.check_preserved(before, before, after, [])


def test_unselected_face_uv_change_fails_even_when_triangles_are_equal():
    before = batches.fingerprints(NativeArrays())
    after = batches.fingerprints(NativeArrays(changed_face_uv=True))
    with pytest.raises(ValueError, match="unselected"):
        batches.check_preserved(before, before, after, [])


def test_distinct_nodes_with_indistinguishable_classification_and_xyz_are_rejected():
    with pytest.raises(ValueError, match="Distinct mesh nodes"):
        batches.fingerprints(NativeArrays(duplicate_identity=True))


def test_partial_triangle_patch_is_not_a_complete_cad_face():
    wire = [(np.array([[0, 1], [1, 2], [2, 3], [3, 0]]), 1)]
    result = batches.face_boundary_status(np.array([[0, 1, 2]]), wire)
    assert result["complete"] is False
    assert result["reason"] == "triangle_perimeter_does_not_match_CAD_curves"


def test_complete_face_preserves_inner_edge_and_periodic_seam_cancellation():
    triangles = np.array([[0, 1, 2], [0, 2, 3]])
    wire = [(np.array([[0, 1], [1, 2], [2, 3], [3, 0]]), 1),
            (np.array([[0, 2]]), 1), (np.array([[0, 2]]), -1)]
    result = batches.face_boundary_status(triangles, wire)
    assert result["complete"] is True
    assert result["boundary_edges"] == 4
    assert result["orientation_relative_to_CAD_wire"] == 1
    reversed_result = batches.face_boundary_status(triangles[:, ::-1], wire)
    assert reversed_result["complete"] is True
    assert reversed_result["orientation_relative_to_CAD_wire"] == -1


@pytest.mark.parametrize("triangles,reason", [
    ([[0, 1, 2], [0, 3, 2]], "nonmanifold_or_inconsistent_interior_edge"),
    ([[0, 1, 2], [2, 1, 0]], "duplicate_triangle"),
    ([[0, 1, 1]], "repeated_triangle_node"),
])
def test_invalid_face_interior_is_not_hidden_by_perimeter_only_comparison(triangles, reason):
    result = batches.face_boundary_status(np.array(triangles), [])
    assert result["complete"] is False
    assert result["reason"] == reason


def test_three_distinct_node_tags_with_zero_physical_area_are_incomplete():
    triangles = np.array([[1, 2, 3]])
    wire = [(np.array([[1, 2], [2, 3], [3, 1]]), 1)]
    result = batches.face_boundary_status(triangles, wire,
        triangle_coordinates=np.array([[[0., 0., 0.], [.5, 0., 0.], [1., 0., 0.]]]))
    assert result["complete"] is False
    assert result["reason"] == "zero_or_nonfinite_physical_triangle_area"


def test_nonzero_microedge_face_is_not_discarded_by_global_size_tolerance():
    triangles = np.array([[1, 2, 3]])
    wire = [(np.array([[1, 2], [2, 3], [3, 1]]), 1)]
    result = batches.face_boundary_status(triangles, wire,
        triangle_coordinates=np.array([[[0., 0., 0.], [4e-7, 0., 0.], [0., 1e-10, 0.]]]))
    assert result["complete"] is True


@pytest.mark.skipif(os.name != "posix", reason="The research restart tool uses POSIX flock")
def test_live_owner_excludes_second_process_and_sigkill_releases_lock(tmp_path):
    code = ("import runpy,sys,time; from pathlib import Path; "
            "api=runpy.run_path(sys.argv[1]); "
            "lock=api['work_lock'](Path(sys.argv[2])); lock.__enter__(); "
            "print('locked',flush=True); time.sleep(30)")
    child = subprocess.Popen([sys.executable, "-c", code, str(SCRIPT), str(tmp_path)], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "locked"
        with pytest.raises(RuntimeError, match="Another process"):
            with batches.work_lock(tmp_path):
                pass
        child.kill(); child.wait(timeout=2)
        with batches.work_lock(tmp_path):
            pass
    finally:
        if child.poll() is None:
            child.kill(); child.wait(timeout=2)


@pytest.mark.skipif(sys.platform != "linux", reason="Uses a Linux subreaper to collect orphan status")
def test_actual_batch_cli_deadline_survives_parent_sigkill_before_sdk_load(tmp_path):
    source, mesh, record = bound_record(tmp_path)
    record_path = tmp_path / "producer.json"; record_path.write_text(json.dumps(record))
    fake_sdk = tmp_path / "fake_sdk"; fake_sdk.mkdir()
    (fake_sdk / "gmsh.py").write_text(
        "import os,time\nfrom pathlib import Path\n"
        "Path(os.environ['BATCH_TEST_PID']).write_text(str(os.getpid()))\ntime.sleep(30)\n")
    worker_argv = [sys.executable, str(SCRIPT), "init", str(source), str(mesh), str(tmp_path / "work"),
                   "--record", str(record_path), "--seconds", "1.5"]
    supervisor = textwrap.dedent('''\
        import ctypes,json,os,signal,subprocess,sys,time
        from pathlib import Path
        if ctypes.CDLL(None).prctl(36,1,0,0,0): raise RuntimeError('subreaper unavailable')
        argv=json.loads(sys.argv[1]); pidfile=Path(os.environ['BATCH_TEST_PID'])
        launcher="import json,subprocess,sys,time; subprocess.Popen(json.loads(sys.argv[1])); time.sleep(30)"
        parent=subprocess.Popen([sys.executable,'-c',launcher,json.dumps(argv)])
        pid=None
        try:
            deadline=time.monotonic()+5
            while not pidfile.exists():
                if time.monotonic()>deadline: raise RuntimeError('worker not ready')
                time.sleep(.01)
            pid=int(pidfile.read_text()); parent.kill(); parent.wait(timeout=2)
            while time.monotonic()<deadline:
                child,status=os.waitpid(pid,os.WNOHANG)
                if child:
                    print(json.dumps({'returncode':os.waitstatus_to_exitcode(status)}));pid=None;break
                time.sleep(.01)
            if pid is not None: raise RuntimeError('worker outlived its self-enforced timer')
        finally:
            if parent.poll() is None: parent.kill();parent.wait()
            if pid is not None:
                try: os.kill(pid,signal.SIGKILL);os.waitpid(pid,0)
                except (ProcessLookupError,ChildProcessError): pass
    ''')
    env = dict(os.environ, BATCH_TEST_PID=str(tmp_path / "worker.pid"))
    env["PYTHONPATH"] = os.pathsep.join([str(fake_sdk), str(SCRIPT.parents[2] / "src"), env.get("PYTHONPATH", "")])
    result = subprocess.run([sys.executable, "-c", supervisor, json.dumps(worker_argv)], env=env,
                            capture_output=True, text=True, timeout=8)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["returncode"] == -signal.SIGALRM
    with batches.work_lock(tmp_path / "work"):
        pass
