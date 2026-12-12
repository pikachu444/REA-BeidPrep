"""Actual periodic CAD/1D/partial-surface/reopen coverage for the research CLI."""
from __future__ import annotations

from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/research/gmsh_surface_batches.py"
pytestmark = pytest.mark.skipif(
    os.name != "posix" or importlib.util.find_spec("gmsh") is None,
    reason="This research restart uses POSIX ownership and an actual Gmsh SDK",
)


def _run(arguments, tmp_path, label):
    environment = dict(os.environ)
    environment.update(PYTHONPATH=str(ROOT / "src"), OMP_NUM_THREADS="1",
                       OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    path = tmp_path / (label + ".log")
    with path.open("w") as log:
        result = subprocess.run([sys.executable, *arguments], cwd=ROOT,
                                env=environment, stdout=log,
                                stderr=subprocess.STDOUT, timeout=35)
    assert result.returncode == 0, path.read_text()[-3000:]


def test_periodic_cylinder_actual_partial_resume_and_immutable_export(tmp_path):
    source, mesh = tmp_path / "source.brep", tmp_path / "curves.msh"
    record, work = tmp_path / "producer.json", tmp_path / "work"
    prepare = textwrap.dedent("""
        from pathlib import Path
        import hashlib, json, resource, signal, sys
        resource.setrlimit(resource.RLIMIT_AS, (3*1024**3, 3*1024**3))
        signal.signal(signal.SIGALRM, signal.SIG_DFL)
        signal.setitimer(signal.ITIMER_REAL, 25.)
        import gmsh
        source, mesh, record = map(Path, sys.argv[1:])
        settings = {'Mesh.MeshSizeMax': .45, 'Mesh.MeshSizeMin': 0.,
                    'Mesh.MeshSizeFromCurvature': 6., 'Mesh.MeshSizeFromPoints': 1.,
                    'Mesh.MeshSizeExtendFromBoundary': 1., 'Mesh.Algorithm': 2.}
        gmsh.initialize(readConfigFiles=False, interruptible=False)
        try:
            gmsh.option.setNumber('General.Terminal', 0)
            gmsh.option.setNumber('General.NumThreads', 1)
            gmsh.model.occ.addCylinder(0, 0, 0, 0, 0, 2, 1)
            gmsh.model.occ.synchronize()
            gmsh.write(str(source))
            gmsh.clear()
            gmsh.model.occ.importShapes(str(source), highestDimOnly=True)
            gmsh.model.occ.synchronize()
            for name, value in settings.items(): gmsh.option.setNumber(name, value)
            for name, value in {'Mesh.SaveAll': 1, 'Mesh.SaveParametric': 1,
                                'Mesh.Binary': 1, 'Mesh.MshFileVersion': 4.1}.items():
                gmsh.option.setNumber(name, value)
            gmsh.model.mesh.generate(1)
            gmsh.write(str(mesh))
            record.write_text(json.dumps(dict(
                source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                mesh_sha256=hashlib.sha256(mesh.read_bytes()).hexdigest(),
                source_policy='original_geometry', settings=settings)))
        finally: gmsh.finalize()
    """)
    _run(["-c", prepare, str(source), str(mesh), str(record)], tmp_path, "prepare")
    initial_bytes = mesh.read_bytes()
    _run([str(SCRIPT), "init", str(source), str(mesh), str(work), "--record", str(record),
          "--batch-size", "1", "--seconds", "25"], tmp_path, "one-face")
    state = json.loads((work / "CURRENT.json").read_text())
    initial_session = (work / "SESSION.json").read_bytes()
    assert state["generation"] == 1
    assert sum(row["elements"] > 0 for row in state["current"]["fingerprints"]["faces"].values()) == 1

    _run([str(SCRIPT), "resume", str(work), "--batch-size", "1",
          "--max-batches", "4", "--seconds", "25"], tmp_path, "remaining-faces")
    state = json.loads((work / "CURRENT.json").read_text())
    assert state["generation"] == 3
    session = json.loads(initial_session)
    fingerprints = state["current"]["fingerprints"]
    assert all(row["elements"] > 0 for row in fingerprints["faces"].values())
    assert fingerprints["curves"] == session["baseline"]["curves"]
    assert fingerprints["vertices"] == session["baseline"]["vertices"]
    assert any(row["owned_nodes"]["parametric_layout"] == "2d"
               for row in fingerprints["faces"].values())
    assert (work / "SESSION.json").read_bytes() == initial_session
    assert mesh.read_bytes() == initial_bytes

    destination = tmp_path / "consumer"
    _run([str(SCRIPT), "export", str(work), str(destination)], tmp_path, "export")
    exported = json.loads((destination / "checkpoint.json").read_text())
    assert sha256((destination / "surface.msh").read_bytes()).hexdigest() == state["current"]["sha256"]
    assert exported["session"]["source_sha256"] == sha256(source.read_bytes()).hexdigest()
    assert exported["full_mesh_accepted"] is False
    assert (destination / "surface.msh").stat().st_mode & 0o222 == 0

    fill = SCRIPT.with_name("fill_gmsh_surface.py")
    volume = tmp_path / "volume"
    _run([str(fill), str(source), str(destination / "surface.msh"),
          str(destination / "producer-binding.json"), str(volume), "--seconds", "25"], tmp_path, "volume")
    saved = json.loads((volume / "report.json").read_text())
    assert saved["prescribed_surface_unchanged"] and saved["accepted"] is False
    assert saved["triangles"] == sum(r["elements"] for r in fingerprints["faces"].values())
    assert saved["checkpoint"]["audit"]["tets"] > 0
    assert saved["checkpoint"]["sha256"] == sha256((volume / "seed.msh").read_bytes()).hexdigest()
    assert saved["stage"] == "seed_quality_passed"
    _run(["-m", "caelab_prep.adapters.joint_tet_worker", str(source), str(tmp_path / "reopened"),
          "--seed", str(volume / "seed.msh"), "--mixed"], tmp_path, "verify-mixed")
    reopened = json.loads((tmp_path / "reopened/report.json").read_text())
    assert reopened["mixed_stage"] == "verified"
    assert reopened["initial"]["audit"] == saved["checkpoint"]["audit"]

    rejected = tmp_path / "rejected"
    attempt = subprocess.run([sys.executable, str(fill), str(source), str(mesh), str(record),
                              str(rejected), "--seconds", "25"], cwd=ROOT, timeout=35,
                             env=dict(os.environ, PYTHONPATH=str(ROOT / "src")), capture_output=True)
    assert attempt.returncode != 0
    error = json.loads((rejected / "report.json").read_text())
    assert error["stage"] == "failed" and "incomplete surface" in error["error"]
    assert not (rejected / "seed.msh").exists()
