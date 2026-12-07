"""A reduced circle partition must preserve completed surface work."""
from __future__ import annotations

import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT/"scripts/research/repartition_unmeshed_circle.py"
BATCH = ROOT/"scripts/research/gmsh_surface_batches.py"
spec = importlib.util.spec_from_file_location("repartition_circle_tested", SCRIPT)
circle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(circle)


def test_open_chain_uses_connectivity_and_keeps_direction():
    assert circle.ordered_open_chain([[2, 3], [4, 5], [1, 2], [3, 4]]) == [1, 2, 3, 4, 5]
    assert circle.ordered_open_chain([[3, 2], [2, 1]]) == [3, 2, 1]


@pytest.mark.parametrize("lines", [
    [], [[1, 1]], [[1, 2], [1, 3]], [[1, 2], [3, 2]],
    [[1, 2], [2, 1]], [[1, 2], [3, 4]],
    [[1, 2], [3, 4], [4, 3]], [[1, 2], [1, 2]],
])
def test_malformed_or_disconnected_source_is_not_silently_discarded(lines):
    with pytest.raises(ValueError):
        circle.ordered_open_chain(lines)


def test_curvature_is_a_real_constraint_even_for_short_chords():
    assert circle.validate_partition(0., math.pi, 8, 100, 16.) == math.pi/8
    with pytest.raises(ValueError, match="curvature"):
        circle.validate_partition(0., math.pi, 7, 100, 16.)


@pytest.mark.parametrize("lower,upper,intervals,old,curvature", [
    (0., 1., 3, 100, 6.), (0., 1., 8, 8, 6.), (0., 1., True, 8, 6.),
    (0., 1., 8.5, 100, 6.), (0., 1., 8193, 10000, 0.),
    (1., 0., 8, 100, 6.), (0., math.inf, 8, 100, 6.),
    (0., 7., 8, 100, 6.), (0., 1., 8, 100, -1.),
])
def test_invalid_budget_or_circle_domain_is_rejected(lower, upper, intervals, old, curvature):
    with pytest.raises(ValueError):
        circle.validate_partition(lower, upper, intervals, old, curvature)


def test_preservation_detects_native_parameter_change_in_other_curve():
    before = {"vertices": {}, "faces": {"1": {"uv": [1, 2]}},
              "curves": {"1": {"parameter": [.2]}, "2": {"parameter": [.3]}}}
    after = json.loads(json.dumps(before))
    after["curves"]["1"]["parameter"] = [.4]
    circle.check_unchanged(before, after, 1)
    after["curves"]["2"]["parameter"] = [.31]
    with pytest.raises(ValueError, match="unselected"):
        circle.check_unchanged(before, after, 1)


def _run(arguments, tmp_path, label, *, success=True):
    environment = dict(os.environ, PYTHONPATH=str(ROOT/"src"),
                       OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    log = tmp_path/(label+".log")
    with log.open("w") as stream:
        result = subprocess.run([sys.executable, *arguments], cwd=ROOT, env=environment,
                                stdout=stream, stderr=subprocess.STDOUT, timeout=35)
    if success:
        assert result.returncode == 0, log.read_text()[-3000:]
    else:
        assert result.returncode != 0, log.read_text()[-3000:]
    return log.read_text()


@pytest.mark.skipif(os.name != "posix" or importlib.util.find_spec("gmsh") is None,
                    reason="Actual research operation needs POSIX and Gmsh")
def test_actual_arc_repartition_preserves_partial_faces_and_resumes(tmp_path):
    prepare = textwrap.dedent("""
        import hashlib, json, math, resource, signal, sys
        from pathlib import Path
        resource.setrlimit(resource.RLIMIT_AS, (3*1024**3, 3*1024**3))
        signal.signal(signal.SIGALRM, signal.SIG_DFL)
        signal.setitimer(signal.ITIMER_REAL, 25.)
        import gmsh
        root=Path(sys.argv[1]);source=root/'source.brep';mesh=root/'partial.msh'
        settings={'Mesh.MeshSizeMax': .8, 'Mesh.MeshSizeMin': 0.,
                  'Mesh.MeshSizeFromCurvature': 8., 'Mesh.MeshSizeFromPoints': 1.,
                  'Mesh.MeshSizeExtendFromBoundary': 1., 'Mesh.Algorithm': 6.}
        gmsh.initialize(readConfigFiles=False, interruptible=False)
        try:
            gmsh.option.setNumber('General.Terminal', 0)
            gmsh.option.setNumber('General.NumThreads', 1)
            gmsh.model.occ.addCylinder(0,0,0,0,0,2,1, angle=math.pi)
            gmsh.model.occ.synchronize();gmsh.write(str(source));gmsh.clear()
            gmsh.model.occ.importShapes(str(source),highestDimOnly=True)
            gmsh.model.occ.synchronize()
            curves=[tag for _,tag in gmsh.model.getEntities(1)
                    if gmsh.model.getType(1,tag)=='Circle']
            curve=min(curves,key=lambda tag:gmsh.model.occ.getCenterOfMass(1,tag)[2])
            incident=set(map(int,gmsh.model.getAdjacencies(1,curve)[0]))
            face=next(tag for _,tag in gmsh.model.getEntities(2) if tag not in incident)
            for key,value in settings.items():gmsh.option.setNumber(key,value)
            for key,value in {'Mesh.SaveAll':1,'Mesh.SaveParametric':1,
                              'Mesh.Binary':1,'Mesh.MshFileVersion':4.1}.items():
                gmsh.option.setNumber(key,value)
            gmsh.model.mesh.setTransfiniteCurve(curve,101)
            gmsh.model.mesh.generate(1)
            gmsh.option.setNumber('Mesh.MeshOnlyVisible',1)
            gmsh.option.setNumber('Mesh.MeshOnlyEmpty',1)
            gmsh.model.setVisibility(gmsh.model.getEntities(),0,recursive=False)
            gmsh.model.setVisibility([(2,face)],1,recursive=False)
            gmsh.model.mesh.generate(2)
            gmsh.model.setVisibility(gmsh.model.getEntities(),1,recursive=False)
            gmsh.write(str(mesh))
            (root/'selection.json').write_text(json.dumps(dict(curve=curve,preserved_face=face)))
            (root/'producer.json').write_text(json.dumps(dict(
                source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                mesh_sha256=hashlib.sha256(mesh.read_bytes()).hexdigest(),
                source_policy='original_geometry',settings=settings)))
        finally:gmsh.finalize()
    """)
    _run(["-c", prepare, str(tmp_path)], tmp_path, "prepare")
    selection = json.loads((tmp_path/"selection.json").read_text())
    source, mesh, record = (tmp_path/name for name in ("source.brep", "partial.msh", "producer.json"))
    original = mesh.read_bytes()
    changed, work = tmp_path/"changed", tmp_path/"work"
    arguments = [str(SCRIPT), str(source), str(mesh), str(record), str(changed),
                 "--curve", str(selection["curve"]), "--intervals", "8", "--seconds", "25"]
    _run(arguments, tmp_path, "repartition")
    report = json.loads((changed/"report.json").read_text())
    assert report["old_intervals"] == 100 and report["new_intervals"] == 8
    assert report["all_existing_owned_faces_and_UV_unchanged"]
    assert report["all_other_curves_unchanged"] and report["original_CAD_vertex_data_unchanged"]
    assert report["serialized_reopen_verified"] and not report["full_mesh_accepted"]
    assert report["maximum_chord_mm"] < .8
    assert .019 < report["maximum_midpoint_chord_sample_error_mm"] < .020
    assert mesh.read_bytes() == original
    _run([str(BATCH), "init", str(source), str(changed/"partial.msh"), str(work),
          "--record", str(changed/"producer-binding.json"), "--batch-size", "1",
          "--max-batches", "8", "--seconds", "25"], tmp_path, "resume")
    state = json.loads((work/"CURRENT.json").read_text())
    assert len(state["current"]["completed_faces"]) == 5
    exported = tmp_path/"exported"
    _run([str(BATCH), "export", str(work), str(exported)], tmp_path, "export")
    completed = json.loads((changed/"producer-binding.json").read_text())
    from hashlib import sha256
    completed["mesh_sha256"] = sha256((exported/"surface.msh").read_bytes()).hexdigest()
    completed_record = tmp_path/"completed-record.json"
    completed_record.write_text(json.dumps(completed))
    rejected = tmp_path/"rejected"
    failure = _run([str(SCRIPT), str(source), str(exported/"surface.msh"),
                    str(completed_record), str(rejected), "--curve", str(selection["curve"]),
                    "--intervals", "4", "--seconds", "25"], tmp_path, "reject-complete", success=False)
    assert "All incident faces must be entirely unmeshed" in failure
    assert not (rejected/"partial.msh").exists()
