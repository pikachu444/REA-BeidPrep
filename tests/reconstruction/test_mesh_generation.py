"""Candidate ownership and cancellation, independent of Qt and VTK."""
from pathlib import Path
import os
import subprocess
import sys
from threading import Event, Timer

import numpy as np
import pytest

from caelab_prep.reconstruction.mesh_generation import (
    MeshGenerationRequest, MeshGenerationService, generate_candidate,
)
from caelab_prep.reconstruction.native.quad import QuadOptions
from caelab_prep.reconstruction.meshing_process import OwnedMeshingProcess


def surface():
    return (np.array([[0., 0, 0], [2, 0, 0], [2, 2, 0], [0, 2, 0], [.7, .8, 0]]),
            np.array([[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4]], np.int32),
            np.empty((0, 4), np.int32), [10, 20, 30, 40, 50])


def test_captured_request_retains_input_and_preserves_locked_boundary():
    source = surface()
    original = source[0].copy()
    masks = np.ones(4, np.uint64)
    request = MeshGenerationRequest.capture(source, "smooth", QuadOptions(), stamp=("doc", 1, 2),
                                            name="shell", tetra_options={"masks": masks})
    masks[:] = 7
    np.testing.assert_array_equal(request.tetra_options["masks"], np.ones(4, np.uint64))
    source[0][:] = 99
    source[1][:] = 0
    source[3][:] = []
    result = MeshGenerationService().generate(request)
    np.testing.assert_array_equal(result.points[:4], original[:4])
    assert len(result.blocks["triangle"]) == 4
    assert np.isfinite([row[2] for row in result.qualities]).all()
    assert request.source[0].flags.writeable is False
    result.points[:] = -100
    np.testing.assert_array_equal(request.source[0], original)


def test_cancelled_request_never_enters_strategy():
    class UnexpectedStrategy:
        def generate(self, *args, **kwargs):
            pytest.fail("A cancelled request launched its kernel")
    cancelled = Event(); cancelled.set()
    request = MeshGenerationRequest.capture(surface(), "smooth", QuadOptions(), stamp=(), name="shell")
    with pytest.raises(InterruptedError):
        MeshGenerationService({"smooth": UnexpectedStrategy()}).generate(request, cancel=cancelled)


def test_unknown_operation_does_not_silently_generate_quads():
    with pytest.raises(ValueError, match="Unknown mesh operation"):
        generate_candidate(surface(), "typo", QuadOptions(), stamp=(), name="shell")


def test_source_constraints_are_checked_before_kernel():
    with pytest.raises(ValueError, match="outside the source"):
        generate_candidate(surface(), "quad", QuadOptions(), stamp=(), name="shell", fixed_ids=[999])
    with pytest.raises(ValueError, match="absent from the source"):
        generate_candidate(surface(), "smooth", QuadOptions(), stamp=(), name="shell", locked_ids=[(10, 30)])


def test_owned_worker_cancellation_stops_real_process_and_keeps_log(tmp_path):
    cancelled = Event()
    log = tmp_path / "worker.log"
    task = OwnedMeshingProcess([sys.executable, "-u", "-c",
        "import os,time; print(os.getpid(),flush=True); time.sleep(30)"], cancel=cancelled)
    timer = Timer(.4, cancelled.set); timer.start()
    try:
        with pytest.raises(InterruptedError):
            task.run(log_path=log)
    finally:
        timer.cancel()
    assert task.elapsed_seconds < 5
    pid = int(log.read_text().strip())
    if os.name != "nt":
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)


def test_owned_worker_timeout_and_bounded_log():
    with pytest.raises(subprocess.TimeoutExpired):
        OwnedMeshingProcess([sys.executable, "-c", "import time; time.sleep(30)"], timeout=.05).run()
    result = OwnedMeshingProcess([sys.executable, "-c", "print('a'*50000); print('finished')"]).run()
    assert result.returncode == 0 and result.stdout.endswith("finished\n")
    assert len(result.stdout) <= 12000


def test_cancellation_during_fast_fill_cannot_launch_standard_fallback(monkeypatch):
    from caelab_prep.reconstruction import netgen_fill
    from caelab_prep.reconstruction.native.tetra import TetraResult
    cancelled = Event()
    def refuse(*args, **kwargs):
        cancelled.set()
        return TetraResult(np.zeros((0, 3)), np.zeros((0, 4), np.uint32),
                           np.zeros(0, np.uint64), 4, "quality refusal", {})
    monkeypatch.setattr(netgen_fill, "_isolated_fast", refuse)
    monkeypatch.setattr(netgen_fill, "standard_fill", lambda *a, **kw: pytest.fail("Cancelled fallback launched"))
    with pytest.raises(InterruptedError):
        netgen_fill.fill_with_fallback([], [], cancel=cancelled)


def test_cancelled_standard_fill_is_not_relabelled_as_runtime_failure(monkeypatch):
    from caelab_prep.reconstruction import netgen_fill
    from caelab_prep.reconstruction.native.tetra import TetraResult
    monkeypatch.setattr(netgen_fill, "_isolated_fast", lambda *a, **kw:
        TetraResult(np.zeros((0, 3)), np.zeros((0, 4), np.uint32), np.zeros(0, np.uint64), 4, "refusal", {}))
    def cancel(*args, **kwargs):
        raise InterruptedError("Meshing cancelled.")
    monkeypatch.setattr(netgen_fill, "standard_fill", cancel)
    with pytest.raises(InterruptedError):
        netgen_fill.fill_with_fallback([], [])


def test_service_import_does_not_load_gui_packages():
    result = subprocess.run([sys.executable, "-c",
        "import sys; import caelab_prep.reconstruction.mesh_generation; "
        "assert not any(n.startswith(('PySide6', 'vtk')) for n in sys.modules)"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
