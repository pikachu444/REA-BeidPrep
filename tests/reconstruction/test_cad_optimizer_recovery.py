"""Resume a real native call from the normal Qt CAD workflow after worker loss."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import time

import numpy as np
import pytest


_BRACKET = (Path(__file__).resolve().parents[2] /
            "docs/mesher-evidence/2026-11-02/midsurface/results/rounded_L/source.brep")
_CASES = [pytest.param(_BRACKET, 2., False, id="retained-bracket"),
          pytest.param(_BRACKET, 1., True, id="improved-bracket")]
if os.environ.get("BEIDPREP_TET_RECOVERY_SOURCE"):
    _CASES.append(pytest.param(Path(os.environ["BEIDPREP_TET_RECOVERY_SOURCE"]),
                               float(os.environ["BEIDPREP_TET_RECOVERY_SIZE"]), None, id="external-cad"))


@pytest.mark.parametrize("cad_source,size,expected_acceptance", _CASES)
def test_ui_recovers_interrupted_tet_call_and_adopts_exact_arrays(
        tmp_path, monkeypatch, qt_widgets, cad_source, size, expected_acceptance):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog
    from caelab_prep.application import PrepSession
    from caelab_prep.reconstruction import worker_paths
    from caelab_prep.reconstruction.cad_mesh_archive import ARRAYS
    from caelab_prep.reconstruction.cad_optimizer_recovery import CadOptimizerRecovery
    from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
    from test_cad_mesh_archive_ui import host_window

    runtime = os.environ.get("BEIDPREP_NETGEN_CHECKPOINT_ROOT")
    if not runtime:
        pytest.skip("Requires the locked Netgen optimizer build.")
    monkeypatch.setenv("CAELAB_NETGEN_ROOT", runtime)
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "1")
    monkeypatch.setenv("OMP_NUM_THREADS", "1")
    monkeypatch.setenv("BEIDPREP_TET_OPTIMIZER_AUDIT", "1")
    source = tmp_path / ("original" + cad_source.suffix)
    shutil.copyfile(cad_source, source)
    host = host_window(3)
    dialog = CadMeshingDialog(host, source=source, enable_preview=False)
    dialog.show()
    dialog.dimension.setCurrentIndex(dialog.dimension.findData(3))
    dialog.size.setValue(size)

    def until(predicate, seconds=240):
        end = time.monotonic() + seconds
        while not predicate() and time.monotonic() < end:
            QTest.qWait(20)
        assert predicate(), dialog.status.text()

    # Native continuous CAD generation, including the additional quality call.
    dialog.generate.click()
    until(lambda: dialog.task is None)
    original = dialog.mesh
    assert original is not None, dialog.status.text()
    baseline = original.report["volume_optimization"]
    assert baseline["native_call_completed"] and any(b["below_threshold"] for b in baseline["before"].values())
    if expected_acceptance is not None:
        assert baseline["accepted"] == expected_acceptance, baseline
    assert set(baseline["candidate_array_sha256"]) >= {"points", "tetrahedra", "triangles", "body_ids"}
    doc_before = host.session.document.tokens()

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path))
    dialog.pause_optimizer.click()
    until(lambda: dialog.task is None)
    markers = list(tmp_path.glob("tet-optimizer-*/tet-optimizer.json"))
    assert len(markers) == 1, dialog.status.text()
    bundle = tmp_path / "moved-checkpoint"
    markers[0].parent.rename(bundle)
    marker = bundle / CadOptimizerRecovery.marker
    pending = bundle / "pending.ngopt"
    original_digest = hashlib.sha256(pending.read_bytes()).hexdigest()
    assert host.session.document.tokens() == doc_before
    dialog.close()
    source.unlink()
    dialog = CadMeshingDialog(host, enable_preview=False)
    dialog.show()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(marker), ""))

    # Hold the isolated worker just after the real native call and before it
    # publishes a candidate. Clicking Cancel must leave the original pause usable.
    barrier = tmp_path / "optimizer-returned.json"
    intercept = tmp_path / "interrupt-worker.py"
    intercept.write_text(
        "from pathlib import Path\n"
        "import json, sys, time\n"
        "from caelab_prep.reconstruction.native_volume_checkpoint import LoadedVolumeCheckpoint\n"
        "from caelab_prep.reconstruction.cad_meshing import _worker\n"
        "optimize = LoadedVolumeCheckpoint.run_pending\n"
        "def hold_after_native(state):\n"
        "    optimize(state)\n"
        f"    Path({str(barrier)!r}).write_text(json.dumps([state.phase, state.call_id]))\n"
        "    time.sleep(100)\n"
        "LoadedVolumeCheckpoint.run_pending = hold_after_native\n"
        "_worker(Path(sys.argv[2]))\n", encoding="utf8")
    with monkeypatch.context() as m:
        m.setattr(worker_paths, "worker_script", lambda module: intercept)
        dialog.resume_optimizer.click()
        until(lambda: barrier.is_file() or dialog.task is None)
        assert barrier.is_file(), dialog.status.text()
        phase, interrupted_call = json.loads(barrier.read_text())
        assert phase == "after_call"
        dialog.cancel.click()
        until(lambda: dialog.task is None)
    assert dialog.generation_state == "cancelled" and dialog.mesh is None
    assert host.session.document.tokens() == doc_before
    assert hashlib.sha256(pending.read_bytes()).hexdigest() == original_digest

    # A new, unmodified worker restores the immutable pending call after the
    # first worker was terminated. Every raw candidate and final array agrees.
    dialog.resume_optimizer.click()
    until(lambda: dialog.task is None)
    resumed = dialog.mesh
    assert resumed is not None, dialog.status.text()
    resumed_quality = resumed.report["volume_optimization"]
    assert resumed_quality["native_call_completed"]
    assert resumed_quality["resumed_call_id"] == interrupted_call
    for key in ("before", "candidate", "candidate_array_sha256", "status", "accepted"):
        assert resumed_quality[key] == baseline[key], key
    for key in ARRAYS:
        np.testing.assert_array_equal(getattr(original, key), getattr(resumed, key))
    assert dialog.source.text() == str(bundle / ("source" + cad_source.suffix))
    assert dialog.adopt_button.isEnabled()
    directory = os.environ.get("BEIDPREP_TET_RECOVERY_EVIDENCE")
    if directory:
        destination = Path(directory)
        destination.mkdir(parents=True, exist_ok=True)
        name = "bracket" if cad_source == _BRACKET else cad_source.stem
        stem = f"cad-tet-resume-{name}-{size:g}"
        dialog.controls_scroll.ensureWidgetVisible(dialog.resume_optimizer)
        qt_widgets.processEvents()
        assert dialog.grab().save(str(destination / (stem + ".png")))
    dialog.adopt_button.click()
    count = len(resumed.tetrahedra)
    assert host.session.describe()["element_count"] == count
    host.session.undo()
    assert host.session.document.tokens() == doc_before
    host.session.redo()
    project = tmp_path / "recovered.caeprep"
    host.session.save_project(project)
    reopened = PrepSession()
    reopened.open_project(project)
    assert reopened.describe()["element_count"] == count

    if directory:
        record = {"model": "rounded L bracket" if cad_source == _BRACKET else cad_source.name, "size": size,
                  "nodes": len(resumed.points), "adopted_tets": count,
                  "quality_before": baseline["before"], "quality_candidate": baseline["candidate"],
                  "quality_decision": baseline["status"], "original_source_removed": True,
                  "interrupted_after_native_return": True, "pending_unchanged": True,
                  "native_candidate_arrays_equal": sorted(baseline["candidate_array_sha256"]),
                  "published_arrays_equal": list(ARRAYS), "reopened_tets": reopened.describe()["element_count"],
                  "phase_times_seconds": {"continuous_native_pass": baseline["seconds"],
                                          "resumed_native_pass": resumed_quality["seconds"],
                                          "continuous_worker": original.report["elapsed_seconds"],
                                          "resumed_worker": resumed.report["elapsed_seconds"]}}
        (destination / (stem + ".json")).write_text(json.dumps(record, indent=2), encoding="utf8")
    dialog.close()


def test_healthy_tet_needs_no_pause_and_is_ready_for_adoption(tmp_path, monkeypatch):
    from caelab_prep.reconstruction.cad_mesh_archive import CadMeshArchive
    from caelab_prep.reconstruction.cad_optimizer_recovery import CadOptimizerRecovery

    runtime = os.environ.get("BEIDPREP_NETGEN_CHECKPOINT_ROOT")
    if not runtime:
        pytest.skip("Requires the locked Netgen optimizer build.")
    monkeypatch.setenv("CAELAB_NETGEN_ROOT", runtime)
    source = (Path(__file__).resolve().parents[2] /
              "docs/research/beidprep-rea-20261130/netgen-lab/inputs/box.step")
    result = CadOptimizerRecovery.prepare(source, {"size": 2., "dimension": 3}, tmp_path)
    assert isinstance(result, CadMeshArchive)
    assert len(result.mesh.tetrahedra) > 0
    assert result.mesh.report["volume_optimization"]["status"] == "not_needed"
    assert list(tmp_path.iterdir()) == []
