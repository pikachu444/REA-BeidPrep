"""Real written meshes survive interruption without bypassing admission."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import signal
import struct
import subprocess
import sys
from threading import Event

import pytest

from test_pyramid_free_application import mixed_package


def _pending(seed, source, output):
    from caelab_prep.adapters.pyramid_free_worker import build
    import caelab_prep.adapters.pyramid_free_stream_inspect as inspection

    def stop_after_writer(*args, **kwargs):
        raise InterruptedError("Stopped after the complete binary writer")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(inspection, "inspect_stream_mesh", stop_after_writer)
        report = build(seed, output, reference_cad=source, storage_mode="stream")
    assert report["accepted"] is False
    assert report["storage_backend"] == "chunked_msh41"
    assert (output / "mesh-unverified.msh").is_file()
    assert (output / "stream-write-complete.json").is_file()
    assert not (output / "mesh.msh").exists()
    return output


@pytest.fixture(scope="module")
def pending_package(mixed_package, tmp_path_factory):
    return _pending(mixed_package / "seed.msh", mixed_package / "source.brep",
                    tmp_path_factory.mktemp("pending-stream") / "package")


def _copy(package, tmp_path):
    folder = tmp_path / "candidate"
    shutil.copytree(package, folder)
    return folder


def _environment():
    from caelab_prep.reconstruction.worker_limits import with_worker_deadline
    return with_worker_deadline(dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
                                    MKL_NUM_THREADS="1", REA_MESH_MEMORY_LIMIT_MIB="3072"), 40.)


def _process(folder, tmp_path, code=None, *, name="resume"):
    command = [sys.executable, "-u"]
    command += (["-c", code, str(folder)] if code else
                ["-m", "caelab_prep.adapters.pyramid_free_resume", str(folder)])
    log = tmp_path / (name + ".log")
    with log.open("w") as stream:
        result = subprocess.run(command, env=_environment(), stdout=stream, stderr=subprocess.STDOUT,
                                timeout=45, check=False)
    return result, log.read_text()


def _rewrite_report_snapshot(folder, change):
    """Make a self-consistent producer record; physical audits must still run."""
    from caelab_prep.adapters.pyramid_free_resume import _json_digest
    report_path, checkpoint_path = folder / "report.json", folder / "stream-write-complete.json"
    report, checkpoint = json.loads(report_path.read_text()), json.loads(checkpoint_path.read_text())
    change(report, checkpoint)
    checkpoint["report_snapshot"] = report
    checkpoint["report_snapshot_sha256"] = _json_digest(report)
    report_path.write_text(json.dumps(report))
    checkpoint_path.write_text(json.dumps(checkpoint))


def test_completed_writer_is_source_bound_before_native_audit(pending_package):
    from caelab_prep.adapters.pyramid_free_resume import _json_digest
    report = json.loads((pending_package / "report.json").read_text())
    checkpoint = json.loads((pending_package / "stream-write-complete.json").read_text())
    assert checkpoint["writer_complete"]
    assert checkpoint["report_snapshot_sha256"] == _json_digest(checkpoint["report_snapshot"])
    assert checkpoint["report_snapshot"]["stage"] == "awaiting_saved_mesh_audit"
    assert report["stage"] == "rejected" and "Stopped after" in report["error"]
    for asset in checkpoint["assets"].values():
        path = pending_package / asset["name"]
        assert asset["sha256"] == sha256(path.read_bytes()).hexdigest()
        assert asset["bytes"] == path.stat().st_size


def test_new_process_reopens_all_cells_and_promotes_the_same_msh(pending_package, tmp_path):
    from caelab_prep.adapters.pyramid_free_archive import inspect_package
    folder = _copy(pending_package, tmp_path)
    mesh_hash = sha256((folder / "mesh-unverified.msh").read_bytes()).hexdigest()
    result, log = _process(folder, tmp_path)
    assert result.returncode == 0, log
    report = json.loads((folder / "report.json").read_text())
    assert report["accepted"] and report["stage"] == "complete"
    assert report["mesh_sha256"] == mesh_hash == sha256((folder / "mesh.msh").read_bytes()).hexdigest()
    assert report["stream_manifest"]["path"] == "mesh.msh"
    assert report["audit_resume"]["audit_only"]
    assert report["relative_seed_mesh_volume_error"] < 1e-9
    assert report["relative_checkpoint_volume_error"] < .03
    assert all(report["quality"][name]["accepted"] for name in ("tet4", "hex8", "wedge6"))
    assert not (folder / "mesh-unverified.msh").exists()
    assert not (folder / "mesh.npz").exists()
    independent = inspect_package(folder, tmp_path, audit_only=True)
    assert independent["ok"] and independent["audit"]["quality"] == report["quality"]


def test_hard_exit_during_native_chunks_releases_lock_and_can_resume(pending_package, tmp_path):
    folder = _copy(pending_package, tmp_path)
    before = (folder / "report.json").read_bytes()
    code = """
import os, sys
from caelab_prep.adapters import pyramid_free_resume as resume
resume._arm_cli_limits()
def progress(value):
    if value['stage'] == 'checking_stream_quality' and value.get('checked_cells', 0):
        os._exit(91)
resume.resume_package(sys.argv[1], progress=progress)
"""
    result, log = _process(folder, tmp_path, code, name="interrupted")
    assert result.returncode == 91, log
    assert (folder / "report.json").read_bytes() == before
    state = json.loads((folder / "audit-resume.json").read_text())
    assert state["stage"] == "checking_stream_quality" and state["checked_cells"] > 0
    assert (folder / "mesh-unverified.msh").is_file()
    assert (folder / "audit-resume.lock").exists()
    result, log = _process(folder, tmp_path)
    assert result.returncode == 0, log
    assert json.loads((folder / "report.json").read_text())["accepted"]


def test_hard_exit_after_rename_recovers_without_a_second_mesh(pending_package, tmp_path):
    folder = _copy(pending_package, tmp_path)
    before = (folder / "report.json").read_bytes()
    mesh_hash = sha256((folder / "mesh-unverified.msh").read_bytes()).hexdigest()
    code = """
import os, sys
from caelab_prep.adapters import pyramid_free_resume as resume
resume._arm_cli_limits()
write = resume._atomic_json
def interrupt_report(path, value):
    if path.name == 'report.json' and value.get('accepted') is True:
        os._exit(92)
    write(path, value)
resume._atomic_json = interrupt_report
resume.resume_package(sys.argv[1])
"""
    result, log = _process(folder, tmp_path, code, name="after-rename")
    assert result.returncode == 92, log
    assert (folder / "report.json").read_bytes() == before
    assert not (folder / "mesh-unverified.msh").exists()
    assert sha256((folder / "mesh.msh").read_bytes()).hexdigest() == mesh_hash
    result, log = _process(folder, tmp_path)
    assert result.returncode == 0, log
    assert json.loads((folder / "report.json").read_text())["mesh_sha256"] == mesh_hash


def test_hard_exit_between_writer_anchor_and_report_recovers_exact_previous_report(mixed_package, tmp_path):
    folder = tmp_path / "candidate"
    code = f"""
import os, sys
from caelab_prep.adapters import pyramid_free_resume as resume
resume._arm_cli_limits()
from caelab_prep.adapters.pyramid_free_worker import build
from pathlib import Path
write = resume._atomic_json
def stop_before_new_report(path, value):
    if path.name == 'report.json' and value.get('stream_write_checkpoint'):
        os._exit(93)
    write(path, value)
resume._atomic_json = stop_before_new_report
build(Path({str(mixed_package / 'seed.msh')!r}), Path(sys.argv[1]),
      reference_cad=Path({str(mixed_package / 'source.brep')!r}), storage_mode='stream')
"""
    result, log = _process(folder, tmp_path, code, name="between-checkpoint-writes")
    assert result.returncode == 93, log
    raw_report = (folder / "report.json").read_bytes()
    checkpoint = json.loads((folder / "stream-write-complete.json").read_text())
    assert "stream_manifest" not in json.loads(raw_report)
    assert checkpoint["previous_report_sha256"] == sha256(raw_report).hexdigest()
    # Matching the earlier report's exact bytes cannot authorize a different
    # policy inside the newer checkpoint snapshot.
    from caelab_prep.adapters.pyramid_free_resume import _json_digest, resume_package
    changed = tmp_path / "changed-window"
    shutil.copytree(folder, changed)
    checkpoint["report_snapshot"]["requested_boundary_tolerance_mm"] = .2
    checkpoint["report_snapshot_sha256"] = _json_digest(checkpoint["report_snapshot"])
    (changed / "stream-write-complete.json").write_text(json.dumps(checkpoint))
    with pytest.raises(ValueError, match="previous report policy"):
        resume_package(changed)
    result, log = _process(folder, tmp_path)
    assert result.returncode == 0, log
    assert json.loads((folder / "report.json").read_text())["accepted"]


def test_auxiliary_progress_failure_after_report_commit_does_not_reverse_acceptance(
    pending_package, tmp_path, monkeypatch,
):
    from caelab_prep.adapters import pyramid_free_resume as resume
    folder = _copy(pending_package, tmp_path)
    write = resume._atomic_json

    def fail_last_progress(path, value):
        if path.name == "audit-resume.json" and value.get("ok") is True:
            assert json.loads((folder / "report.json").read_text())["accepted"]
            raise OSError("The auxiliary progress write failed after acceptance")
        write(path, value)

    monkeypatch.setattr(resume, "_atomic_json", fail_last_progress)
    result = resume.resume_package(folder)
    assert result["ok"] and result["stage"] == "complete"
    assert "auxiliary progress" in result["progress_write_error"]
    assert json.loads((folder / "report.json").read_text())["accepted"]
    assert (folder / "mesh.msh").is_file() and not (folder / "mesh-unverified.msh").exists()


def test_simultaneous_resume_is_nonblocking_and_does_not_change_progress(pending_package, tmp_path):
    from filelock import FileLock
    folder = _copy(pending_package, tmp_path)
    report = (folder / "report.json").read_bytes()
    with FileLock(folder / "audit-resume.lock", timeout=0):
        result, log = _process(folder, tmp_path)
    assert result.returncode == 1 and "already resuming" in log
    assert not (folder / "audit-resume.json").exists()
    assert (folder / "report.json").read_bytes() == report


def test_cooperative_cancel_does_not_publish_and_observer_cannot_mutate_state(pending_package, tmp_path):
    from caelab_prep.adapters.pyramid_free_resume import resume_package
    folder = _copy(pending_package, tmp_path)
    before = (folder / "report.json").read_bytes()
    cancel = Event()

    def progress(value):
        if value["stage"] == "checking_stream_quality":
            cancel.set()
        value.update(ok=True, stage="complete")

    with pytest.raises(InterruptedError, match="cancelled"):
        resume_package(folder, cancel=cancel, progress=progress)
    assert (folder / "report.json").read_bytes() == before
    state = json.loads((folder / "audit-resume.json").read_text())
    assert not state["ok"] and state["stage"] == "cancelled"
    assert (folder / "mesh-unverified.msh").is_file() and not (folder / "mesh.msh").exists()
    assert resume_package(folder)["ok"]


@pytest.mark.parametrize("role", ["source", "seed", "msh", "report"])
def test_changed_saved_asset_is_rejected(pending_package, tmp_path, role):
    from caelab_prep.adapters.pyramid_free_resume import resume_package
    folder = _copy(pending_package, tmp_path)
    checkpoint = json.loads((folder / "stream-write-complete.json").read_text())
    if role == "report":
        path = folder / "report.json"
        value = json.loads(path.read_text())
        value["requested_boundary_tolerance_mm"] = .5
        path.write_text(json.dumps(value))
    else:
        path = folder / checkpoint["assets"][role]["name"]
        with path.open("ab") as stream:
            stream.write(b"\n")
    before = (folder / "report.json").read_bytes()
    with pytest.raises(ValueError, match="changed|snapshot"):
        resume_package(folder)
    assert (folder / "report.json").read_bytes() == before
    assert not (folder / "mesh.msh").exists()


@pytest.mark.parametrize("name", ["../outside.brep", "..\\outside.brep", "C:\\outside.brep"])
def test_local_asset_paths_cannot_escape(pending_package, tmp_path, name):
    from caelab_prep.adapters.pyramid_free_resume import resume_package
    folder = _copy(pending_package, tmp_path)

    def change(report, checkpoint):
        report["source_cad"] = name
        checkpoint["assets"]["source"]["name"] = name

    _rewrite_report_snapshot(folder, change)
    with pytest.raises(ValueError, match="path traversal"):
        resume_package(folder)


@pytest.mark.parametrize("change", ["both", "partial", "no-checkpoint"])
def test_ambiguous_or_incomplete_writer_is_not_resumed(pending_package, tmp_path, change):
    from caelab_prep.adapters.pyramid_free_resume import resume_package
    folder = _copy(pending_package, tmp_path)
    if change == "both":
        shutil.copyfile(folder / "mesh-unverified.msh", folder / "mesh.msh")
    elif change == "partial":
        (folder / "mesh-unverified.msh.pending").write_bytes(b"partial")
    else:
        (folder / "stream-write-complete.json").unlink()
    before = (folder / "report.json").read_bytes()
    with pytest.raises(ValueError, match="exactly one|incomplete|Missing"):
        resume_package(folder)
    assert (folder / "report.json").read_bytes() == before


def test_symlink_asset_is_rejected(pending_package, tmp_path):
    from caelab_prep.adapters.pyramid_free_resume import resume_package
    folder = _copy(pending_package, tmp_path)
    source = folder / "source.brep"
    saved = tmp_path / "outside.brep"
    source.rename(saved)
    try:
        source.symlink_to(saved)
    except OSError:
        pytest.skip("Symbolic links are unavailable to this Windows test account")
    with pytest.raises(ValueError, match="symbolic links"):
        resume_package(folder)


def test_inverted_cell_fails_actual_native_checks_even_with_consistent_writer_hashes(
    pending_package, tmp_path, monkeypatch,
):
    from caelab_prep.adapters.pyramid_free_resume import resume_package
    from caelab_prep.adapters.pyramid_free_stream import Msh41Index
    import caelab_prep.adapters.pyramid_free_stream_inspect as inspection

    folder = _copy(pending_package, tmp_path)
    mesh = folder / "mesh-unverified.msh"
    index = Msh41Index(mesh)
    block = next(b for b in index.element_blocks if b.kind == 4 and b.count)
    with mesh.open("r+b") as stream:
        stream.seek(block.offset + 8)
        nodes = list(struct.unpack(index.endian + "4Q", stream.read(32)))
        nodes[0], nodes[1] = nodes[1], nodes[0]
        stream.seek(block.offset + 8)
        stream.write(struct.pack(index.endian + "4Q", *nodes))
    changed_hash = sha256(mesh.read_bytes()).hexdigest()

    def change(report, checkpoint):
        report["stream_manifest"]["sha256"] = changed_hash
        checkpoint["assets"]["msh"]["sha256"] = changed_hash

    _rewrite_report_snapshot(folder, change)
    before = (folder / "report.json").read_bytes()
    observed = {}
    original = inspection.audit_native_family

    def native(*args, **kwargs):
        value = original(*args, **kwargs)
        observed[args[1]] = value
        return value

    monkeypatch.setattr(inspection, "audit_native_family", native)
    with pytest.raises(ValueError):
        resume_package(folder)
    assert observed[4]["accepted"] is False
    assert set(observed) == {4, 5, 6}
    assert (folder / "report.json").read_bytes() == before
    assert not (folder / "mesh.msh").exists()


def test_original_checkpoint_cad_volume_gate_remains_active(pending_package, tmp_path):
    from caelab_prep.adapters.pyramid_free_resume import resume_package
    folder = _copy(pending_package, tmp_path)

    def change(report, checkpoint):
        report["checkpoint_cad_volume"] *= 1.1
        checkpoint["checkpoint_cad_volume"] = report["checkpoint_cad_volume"]

    _rewrite_report_snapshot(folder, change)
    before = (folder / "report.json").read_bytes()
    with pytest.raises(ValueError, match="checkpoint CAD volume"):
        resume_package(folder)
    assert (folder / "report.json").read_bytes() == before
    assert not (folder / "mesh.msh").exists()


def test_geometry_policy_cannot_be_changed_in_the_report(pending_package, tmp_path):
    from caelab_prep.adapters.pyramid_free_resume import resume_package
    folder = _copy(pending_package, tmp_path)
    _rewrite_report_snapshot(folder, lambda report, checkpoint: report.update(geometry_provenance={"changed": True}))
    with pytest.raises(ValueError, match="geometry repair policy"):
        resume_package(folder)


def test_source_and_seed_must_be_bound_even_when_all_producer_hashes_match(pending_package, tmp_path):
    from caelab_prep.adapters.pyramid_free_resume import resume_package
    folder = _copy(pending_package, tmp_path)
    source = folder / "source.brep"
    with source.open("ab") as stream:
        stream.write(b"\n")
    actual_hash = sha256(source.read_bytes()).hexdigest()

    def change(report, checkpoint):
        report["reference_cad"]["sha256"] = actual_hash
        checkpoint["assets"]["source"].update(sha256=actual_hash, bytes=source.stat().st_size)

    _rewrite_report_snapshot(folder, change)
    with pytest.raises(ValueError, match="different original CAD"):
        resume_package(folder)
    assert not (folder / "mesh.msh").exists()


def test_inherited_geometry_policy_is_preserved_instead_of_becoming_exact(mixed_package, tmp_path):
    from caelab_prep.adapters.pyramid_free_provenance import bind_gmsh_seed
    from caelab_prep.adapters.pyramid_free_resume import resume_package

    seed = tmp_path / "bound.msh"
    shutil.copyfile(mixed_package / "seed.msh", seed)
    # A valid inherited policy can record no additional movement in this seed.
    geometry = dict(exact_original_geometry=False, requested_tolerance_mm=.005,
                    maximum_boundary_displacement_mm=0., changed_boundary_nodes_count=0,
                    maximum_changed_node_curve_distance_mm=0., maximum_changed_node_face_distance_mm=0.,
                    original_cad_vertices_unchanged=True)
    bind_gmsh_seed(seed, mixed_package / "source.brep", geometry_provenance=geometry)
    folder = _pending(seed, mixed_package / "source.brep", tmp_path / "candidate")
    result = resume_package(folder)
    report = json.loads((folder / "report.json").read_text())
    assert result["ok"] and report["geometry_provenance"] == geometry
    assert report["geometry_provenance"]["exact_original_geometry"] is False
    assert "off_CAD_tolerance_used" not in report and "source_cad_modified" not in report


def test_source_changed_during_audit_is_rejected_before_publication(pending_package, tmp_path):
    from caelab_prep.adapters.pyramid_free_resume import resume_package
    folder = _copy(pending_package, tmp_path)
    before = (folder / "report.json").read_bytes()
    changed = False

    def progress(value):
        nonlocal changed
        if value["stage"] == "publishing_verified_mesh" and not changed:
            with (folder / "source.brep").open("ab") as stream:
                stream.write(b"\n")
            changed = True

    with pytest.raises(ValueError, match="changed during audit recovery"):
        resume_package(folder, progress=progress)
    assert changed and (folder / "report.json").read_bytes() == before
    assert not (folder / "mesh.msh").exists()


def test_import_does_not_load_sdk_or_arm_host_limits(tmp_path):
    code = """
import os, sys
before = dict(os.environ)
from caelab_prep.adapters import pyramid_free_resume
assert 'numpy' not in sys.modules and 'gmsh' not in sys.modules
assert before == dict(os.environ)
"""
    result, log = _process(tmp_path, tmp_path, code)
    assert result.returncode == 0, log


@pytest.mark.skipif(os.name == "nt", reason="POSIX child timer and address-space limits")
@pytest.mark.parametrize("requested, expected", [(768, 768), (4096, 3072)])
def test_resume_cli_limits_precede_a_stalled_native_import(pending_package, tmp_path, requested, expected):
    from caelab_prep.reconstruction.worker_limits import DEADLINE_ENV, with_worker_deadline
    folder = _copy(pending_package, tmp_path)
    marker = tmp_path / "native-entry.json"
    fake = tmp_path / "sdk"
    fake.mkdir()
    (fake / "numpy.py").write_text("""
import json, os, resource, signal, time
from pathlib import Path
Path(os.environ['SDK_MARKER']).write_text(json.dumps({
    'memory': resource.getrlimit(resource.RLIMIT_AS)[0],
    'timer': signal.getitimer(signal.ITIMER_REAL)[0],
    'threads': os.environ['OMP_NUM_THREADS']}))
time.sleep(30)
""")
    environment = dict(_environment(), SDK_MARKER=str(marker), REA_MESH_MEMORY_LIMIT_MIB=str(requested),
                       OMP_NUM_THREADS="8", PYTHONPATH=str(fake) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    environment.pop(DEADLINE_ENV, None)
    environment = with_worker_deadline(environment, .75)
    log = tmp_path / "blocked-sdk.log"
    before = (folder / "report.json").read_bytes()
    with log.open("w") as stream:
        result = subprocess.run([sys.executable, "-m", "caelab_prep.adapters.pyramid_free_resume", str(folder)],
                                env=environment, stdout=stream, stderr=subprocess.STDOUT, timeout=6)
    assert marker.exists(), log.read_text()
    values = json.loads(marker.read_text())
    assert result.returncode == -signal.SIGALRM
    assert values["memory"] == expected * 1024**2 and 0 < values["timer"] <= .75
    assert values["threads"] == "1"
    assert (folder / "report.json").read_bytes() == before
