"""Native original-CAD checkpoint and restart regression."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/research/industrial_tet.py"


def _run(args, *, success):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    run = subprocess.run([sys.executable, SCRIPT, *args], check=False, capture_output=True,
                         env=env, timeout=60, text=True)
    assert (run.returncode == 0) == success, run.stdout + run.stderr
    return run.stderr


@pytest.mark.skipif(os.name != "posix", reason="POSIX worker limits and flock")
def test_checkpoint_restarts_without_remeshing_and_binds_inputs(tmp_path):
    gmsh = pytest.importorskip("gmsh")
    from caelab_prep.adapters.pyramid_free_provenance import digest, validate_seed_source

    source = tmp_path / "source.brep"
    work = tmp_path / "meshes"
    gmsh.initialize(["", "-nt", "1"], readConfigFiles=False)
    try:
        gmsh.model.occ.addBox(0, 0, 0, 4, 3, 2)
        gmsh.model.occ.synchronize()
        gmsh.write(str(source))
    finally:
        gmsh.finalize()
    cmd = [source, work, "--size", "1"]
    _run(cmd, success=True)
    first = json.loads((work / "result.json").read_text())
    assert first["faces"] == 6
    assert first["seed"]["audit"]["tets"] > 0
    assert first["seed"]["audit"]["volume_error"] < 1.e-12
    assert first["production_approved"] is False
    validate_seed_source(work / "seed.msh", source)

    # Simulate interruption after the surface checkpoint.
    for name in ("result.json", "seed.msh", "raw.msh", "raw.json"):
        (work / name).unlink()
    surface = digest(work / "surface.msh")
    _run([*cmd, "--resume"], success=True)
    assert digest(work / "surface.msh") == surface
    assert "differ from checkpoint" in _run([*cmd, "--resume", "--algorithm", "6"], success=False)
    validate_seed_source(work / "seed.msh", source)
    with (work / "raw.msh").open("ab") as stream:
        stream.write(b"corruption")
    assert "differ from checkpoint" in _run([*cmd, "--resume"], success=False)
