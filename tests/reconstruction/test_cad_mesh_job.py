"""CAD job contracts exercised through real isolated worker processes.

The protocol fixture is deliberately not a mesher: numerical CAD behavior is
covered separately by test_cad_meshing with the actual Netgen runtime.
"""

import json
import os
from pathlib import Path
import sys
import threading

import numpy as np
import pytest

from caelab_prep.reconstruction.cad_mesh_job import CadMeshRequest, CadMeshJob, source_digest
from caelab_prep.reconstruction.cad_meshing import mesh_cad


@pytest.fixture
def protocol_worker(tmp_path, monkeypatch):
    source = tmp_path / "source.step"
    source.write_text("valid")
    script = tmp_path / "worker.py"
    script.write_text("""
import json, os, sys, time
from pathlib import Path
import numpy as np
folder = Path(sys.argv[2])
request = json.loads((folder / 'request.json').read_text())
mode = Path(request['path']).read_text()
if mode == 'failed':
    print('Mesher refused the selected face', flush=True)
    raise SystemExit(7)
if mode == 'timeout':
    time.sleep(20)
if mode == 'source_changed':
    Path(os.environ['TEST_CAD_SOURCE']).write_text('edited concurrently')
points = np.array([[0., 0., 0.], [2., 0., 0.], [0., 1., 0.]])
if mode == 'degenerate':
    points[2] = points[1]
np.savez(folder / 'mesh.npz', points=points, triangles=np.array([[0, 1, 2]]),
         face_ids=np.array([0]), tetrahedra=np.empty((0, 4), np.int64),
         body_ids=np.empty(0, np.int64), boundary_edges=np.array([[0, 1], [1, 2], [2, 0]]))
report = {'dimension': 2, 'face_count': 2 if mode == 'missing_face' else 1,
          'solid_count': 0, 'display_only': False, 'worker_size': request['size']}
(folder / 'report.json').write_text(json.dumps(report))
print('Mesh complete', flush=True)
""")
    from caelab_prep.reconstruction import netgen_fill, worker_paths

    monkeypatch.setattr(
        netgen_fill,
        "_runtime",
        lambda: (sys.executable, dict(os.environ, TEST_CAD_SOURCE=str(source)), "protocol-fixture"),
    )
    monkeypatch.setattr(worker_paths, "worker_script", lambda module: script)
    return source


def test_request_owns_nested_options_and_returns_detached_worker_inputs(tmp_path):
    source = tmp_path / "source.brep"
    source.write_bytes(b"caller-owned CAD")
    faces = [0]
    seeds = {0: {"n_nodes": 8, "bias": 1.1}}
    boundary = {
        "source_sha256": source_digest(source),
        "nodes": {"4": [1, 2, 3]},
        "segments": [{"nodes": [4, 7], "faces": [0, 1]}],
    }
    request = CadMeshRequest.create(
        source, size=2, face_ids=faces, edge_seeds=seeds, locked_boundary=boundary, brep_unit="cm"
    )
    faces.append(9)
    seeds[0]["n_nodes"] = 999
    boundary["segments"][0]["faces"].append(8)
    data = request.worker_input(tmp_path / "snapshot.brep")
    assert data["face_ids"] == [0]
    assert data["edge_seeds"]["0"]["n_nodes"] == 8
    assert data["locked_boundary"]["segments"][0]["faces"] == [0, 1]
    assert request.coordinate_unit == "cm"
    data["locked_boundary"]["nodes"]["4"][0] = 100
    assert request.worker_input("second")["locked_boundary"]["nodes"]["4"] == [1, 2, 3]


def test_job_audits_and_publishes_an_independent_result(protocol_worker, tmp_path):
    destination = tmp_path / "published"
    result = mesh_cad(protocol_worker, size=2.5, output=destination)
    assert result.report["worker_size"] == 2.5
    assert result.report["mesh_area"] == 1.0
    assert result.report["runtime"] == "protocol-fixture"
    assert result.report["source_path"] == str(protocol_worker)
    assert result.report["elapsed_seconds"] > 0
    with np.load(destination / "mesh.npz", allow_pickle=False) as data:
        np.testing.assert_array_equal(result.triangles, data["triangles"])
    assert (destination / "source.step").read_bytes() == protocol_worker.read_bytes()
    assert "Mesh complete" in (destination / "worker.log").read_text()
    assert json.loads((destination / "report.json").read_text()) == result.report


@pytest.mark.parametrize(
    "mode, message",
    [
        ("failed", r"exit 7.*"),
        ("missing_face", "Incomplete CAD face coverage"),
        ("degenerate", "degenerate surface elements"),
        ("source_changed", "CAD source changed during meshing"),
    ],
)
def test_failed_jobs_never_publish_a_candidate(protocol_worker, tmp_path, mode, message):
    protocol_worker.write_text(mode)
    destination = tmp_path / "must_not_exist"
    with pytest.raises(RuntimeError, match=message) as failure:
        mesh_cad(protocol_worker, size=1, output=destination)
    if mode == "failed":
        assert "Mesher refused the selected face" in str(failure.value)
    assert not destination.exists()


def test_cancelled_job_does_not_even_resolve_or_start_runtime(tmp_path, monkeypatch):
    source = tmp_path / "input.step"
    source.write_text("valid")
    from caelab_prep.reconstruction import netgen_fill

    def forbidden():
        pytest.fail("A cancelled CAD job started runtime preparation")

    monkeypatch.setattr(netgen_fill, "_runtime", forbidden)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError, match="CAD meshing cancelled"):
        mesh_cad(source, size=1, cancel=cancel, output=tmp_path / "output")
    assert not (tmp_path / "output").exists()


def test_timeout_preserves_public_exception_and_never_publishes(protocol_worker, tmp_path):
    protocol_worker.write_text("timeout")
    with pytest.raises(TimeoutError, match="CAD meshing exceeded"):
        mesh_cad(protocol_worker, size=1, timeout=0.2, output=tmp_path / "output")
    assert not (tmp_path / "output").exists()


def test_changed_source_is_rejected_before_worker_launch(tmp_path, monkeypatch):
    source = tmp_path / "input.step"
    source.write_text("first geometry")
    request = CadMeshRequest.create(source, size=1)
    source.write_text("different geometry")
    folder = tmp_path / "snapshot"
    folder.mkdir()
    with pytest.raises(RuntimeError, match="input snapshot"):
        CadMeshJob(request)._snapshot(folder)


def test_output_write_failure_leaves_no_partial_package(protocol_worker, tmp_path, monkeypatch):
    from caelab_prep.reconstruction import cad_mesh_job

    destination = tmp_path / "output"

    def out_of_space(*args, **kwargs):
        raise OSError("Simulated full output disk")

    monkeypatch.setattr(cad_mesh_job.np, "savez_compressed", out_of_space)
    with pytest.raises(OSError, match="full output disk"):
        mesh_cad(protocol_worker, size=1, output=destination)
    assert not destination.exists()
    assert not list(tmp_path.glob(".cad-mesh-result-*"))


def test_partial_publication_rolls_back_only_new_output(protocol_worker, tmp_path, monkeypatch):
    from caelab_prep.reconstruction import cad_mesh_job

    destination = tmp_path / "output"
    real_replace = cad_mesh_job.os.replace
    moved = []

    def fail_after_one(source, target):
        if moved:
            raise OSError("Simulated publication failure")
        moved.append(str(target))
        return real_replace(source, target)

    monkeypatch.setattr(cad_mesh_job.os, "replace", fail_after_one)
    with pytest.raises(OSError, match="publication failure"):
        mesh_cad(protocol_worker, size=1, output=destination)
    assert moved and not destination.exists()
    assert protocol_worker.read_text() == "valid"


def test_existing_result_directory_is_never_replaced(protocol_worker, tmp_path):
    destination = tmp_path / "output"
    destination.mkdir()
    marker = destination / "user-work.txt"
    marker.write_text("preserve existing work")
    with pytest.raises(FileExistsError):
        mesh_cad(protocol_worker, size=1, output=destination)
    assert sorted(path.name for path in destination.iterdir()) == ["user-work.txt"]
    assert marker.read_text() == "preserve existing work"


def test_cancellation_during_output_preparation_never_publishes(protocol_worker, tmp_path, monkeypatch):
    from caelab_prep.reconstruction import cad_mesh_job

    cancel = threading.Event()
    real_save = cad_mesh_job.np.savez_compressed

    def cancel_after_compression(*args, **kwargs):
        real_save(*args, **kwargs)
        cancel.set()

    monkeypatch.setattr(cad_mesh_job.np, "savez_compressed", cancel_after_compression)
    with pytest.raises(InterruptedError, match="CAD meshing cancelled"):
        mesh_cad(protocol_worker, size=1, cancel=cancel, output=tmp_path / "output")
    assert not (tmp_path / "output").exists()
    assert not list(tmp_path.glob(".cad-mesh-result-*"))
