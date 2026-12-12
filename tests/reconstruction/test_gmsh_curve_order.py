"""Identity-preserving curve order and actual periodic surface restart."""
from __future__ import annotations

from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/research/gmsh_curve_order.py"
SPEC = importlib.util.spec_from_file_location("curve_order", SCRIPT)
ORDER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ORDER)
NATIVE = pytest.mark.skipif(os.name != "posix" or importlib.util.find_spec("gmsh") is None,
                          reason="Actual Gmsh and POSIX worker limits are required")


@pytest.mark.parametrize("value", [[], [1, 1], [0], [-1], [True], [1.5], list(range(1, 34))])
def test_invalid_selection_before_native_mutation(value):
    with pytest.raises(ValueError):
        ORDER._positive_ids(value, 32, "face")


def test_output_producer_retains_source_policy_history_and_exact_inputs():
    previous = {"operation": "source curve split", "accepted": False}
    producer = {"history": [previous], "source_policy": "representation_candidate"}
    binding = dict(source_sha256="s", initial_mesh_sha256="m", producer_file_sha256="p",
                   source_policy="representation_candidate", settings={"Mesh.Algorithm": 6})
    report = dict(selected_faces=[7], curve_order={"reordered_curves": [3]}, background_fields=[],
                  script_sha256="script", helper_sha256="helper", output_mesh_sha256="new")
    result = ORDER.output_producer_record(producer, binding, report, "report")
    assert result["history"][0] == previous
    assert result["history"][1]["input_mesh_sha256"] == "m"
    assert result["history"][1]["input_record_sha256"] == "p"
    assert result["source_policy"] == "representation_candidate"
    assert result["full_mesh_accepted"] is False
    assert result["producer_record"] == producer
    assert producer["history"] == [previous]


def test_local_size_plan_binding_and_budgets():
    binding = dict(source_sha256="cad", initial_mesh_sha256="mesh", settings={"Mesh.MeshSizeMax": 2.})
    plan = dict(source_sha256="cad", partial_mesh_sha256="mesh",
                curve_plan=[dict(curve=3, new_intervals=16, limit_mm=.1)])
    assert ORDER._size_plan(plan, binding, {3}) == [dict(curve=3, limit_mm=.1, sampling=64, growth=.3)]
    for change in ({"source_sha256": "other"}, {"partial_mesh_sha256": "other"},
                   {"curve_plan": [dict(curve=4, new_intervals=16, limit_mm=.1)]},
                   {"curve_plan": [dict(curve=3, new_intervals=16, limit_mm=float("nan"))]},
                   {"curve_plan": [dict(curve=3, new_intervals=16, limit_mm=3.)]}):
        with pytest.raises(ValueError):
            ORDER._size_plan({**plan, **change}, binding, {3})


def test_exact_tags_and_unselected_uv_are_preserved():
    before = {"0:1": {"nodes": "vertex"}, "1:1": {"nodes": "curve"},
              "2:1": {"uv": "original"}, "2:2": {"uv": "empty"}}
    ORDER.check_tagged_preserved(before, {**before, "2:2": {"uv": "new"}}, [2])
    for key in ("0:1", "1:1", "2:1"):
        with pytest.raises(ValueError):
            ORDER.check_tagged_preserved(before, {**before, key: {"changed": True}}, [2])


def test_standalone_helper_rejects_volume_before_accessing_curve_nodes():
    model = SimpleNamespace(mesh=SimpleNamespace(getElements=lambda dim: ([4], [[1]], [[1, 2, 3, 4]])))
    with pytest.raises(ValueError, match="existing volume"):
        ORDER.reorder_curve_nodes(model, [1])


def _run(arguments, tmp_path, label, *, success=True):
    environment = dict(os.environ)
    environment.update(PYTHONPATH=str(ROOT / "src"), OPENBLAS_NUM_THREADS="1",
                       OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    log = tmp_path / (label + ".log")
    with log.open("w") as stream:
        result = subprocess.run([sys.executable, *arguments], cwd=ROOT, env=environment,
                                stdout=stream, stderr=subprocess.STDOUT, timeout=45)
    assert (result.returncode == 0) == success, log.read_text()[-5000:]
    return log


PREPARE = textwrap.dedent(r"""
    import importlib.util, json, sys
    from pathlib import Path
    script, output, direction = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
    spec = importlib.util.spec_from_file_location('curve_order', script)
    helper = importlib.util.module_from_spec(spec); spec.loader.exec_module(helper)
    batches = helper._batches(); batches.configure_limits(35.)
    import gmsh, numpy as np
    output.mkdir(exist_ok=False)
    settings = {'Mesh.MeshSizeMax': .25, 'Mesh.MeshSizeMin': 0.,
                'Mesh.MeshSizeFromCurvature': 12., 'Mesh.MeshSizeFromPoints': 1.,
                'Mesh.MeshSizeExtendFromBoundary': 1., 'Mesh.Algorithm': 6.}
    cases = []
    for variant in ('append', 'cache_rebuild', 'ordered', 'rollback', 'blocked', 'reversed_lines'):
        gmsh.initialize(readConfigFiles=False, interruptible=False)
        try:
            gmsh.option.setNumber('General.Terminal', 0)
            gmsh.option.setNumber('General.NumThreads', 1)
            for key, value in {**settings, 'Mesh.MeshOnlyEmpty': 1, 'Mesh.MaxRetries': 0,
                               'Mesh.Renumber': 0, 'Mesh.SaveParametric': 1, 'Mesh.SaveAll': 1,
                               'Mesh.Binary': 1, 'Mesh.MshFileVersion': 4.1}.items():
                gmsh.option.setNumber(key, value)
            gmsh.model.occ.addCylinder(0, 0, 0, 0, 0, direction, 1, angle=np.pi)
            gmsh.model.occ.synchronize()
            if variant == 'append': gmsh.write(str(output/'source.brep'))
            # All variants use reloaded source identity, as the real CLI does.
            gmsh.clear()
            gmsh.model.occ.importShapes(str(output/'source.brep'), highestDimOnly=True)
            gmsh.model.occ.synchronize()
            gmsh.model.mesh.generate(1)
            curve = next(c for _, c in gmsh.model.getEntities(1) if gmsh.model.getType(1,c) == 'Circle')
            curved = [f for _, f in gmsh.model.getEntities(2) if gmsh.model.getType(2,f) == 'Cylinder']
            all_faces = [f for _, f in gmsh.model.getEntities(2)]
            all_tags, flat, parameters = gmsh.model.mesh.getNodes(1,curve,includeBoundary=True,returnParametricCoord=True)
            parameter = dict(zip(map(int,all_tags),parameters))
            owned, old_xyz, old_parameters = gmsh.model.mesh.getNodes(1,curve,returnParametricCoord=True)
            old_owned = owned.copy()
            old_coordinates = old_xyz.copy()
            line_tags, old_lines = gmsh.model.mesh.getElementsByType(1,curve)
            lines = old_lines.reshape(-1,2)
            if variant == 'reversed_lines': lines = lines[:, ::-1]
            next_tag = int(gmsh.model.mesh.getNodes()[0].max())+1
            next_element = int(max(max(tags) for tags in gmsh.model.mesh.getElements()[1] if len(tags)))+1
            new_ids, new_xyz, new_parameters, new_lines = [],[],[],[]
            for left,right in lines:
                u=(parameter[int(left)]+parameter[int(right)])/2
                new_ids.append(next_tag); new_xyz.append(gmsh.model.getValue(1,curve,[u])); new_parameters.append(u)
                new_lines.extend([[int(left),next_tag],[next_tag,int(right)]]); next_tag+=1
            gmsh.model.mesh.removeElements(1,curve)
            gmsh.model.mesh.addNodes(1,curve,new_ids,np.asarray(new_xyz).ravel(),new_parameters)
            gmsh.model.mesh.addElementsByType(curve,1,np.arange(next_element,next_element+len(new_lines)),
                                              np.asarray(new_lines,dtype=np.uint64).ravel())
            before = batches.fingerprints(gmsh.model)
            tagged_before = helper.tagged_fingerprints(gmsh.model)
            raw_before = tuple(np.array(v).copy() for v in gmsh.model.mesh.getNodes(1,curve,returnParametricCoord=True))
            if variant == 'append':
                gmsh.write(str(output/'input.msh'))
                batches.atomic_json(output/'producer.json',dict(source_sha256=batches.digest(output/'source.brep'),
                    mesh_sha256=batches.digest(output/'input.msh'),source_policy='original_geometry',settings=settings,
                    history=[{'operation':'original-CAD midpoint curve refinement'}]))
                sample=gmsh.model.getValue(1,curve,np.linspace(*[float(np.asarray(v).item()) for v in gmsh.model.getParametrizationBounds(1,curve)],9)).reshape(-1,3)
                signed_xy_area=float(np.cross(sample[:-1],sample[1:])[:,2].sum())
                batches.atomic_json(output/'fixture.json',dict(curve=curve,curved_faces=curved,
                    remaining_faces=[f for f in all_faces if f not in curved],all_faces=all_faces,
                    intrinsic_arc_signed_xy_area=signed_xy_area,negative_face_wire_uses=sum(c<0 for f in all_faces
                    for d,c in gmsh.model.getBoundary([(2,f)],combined=False,oriented=True)),
                    tagged_fingerprints=tagged_before,logical_fingerprints=before))
            if variant == 'cache_rebuild':
                gmsh.model.mesh.rebuildNodeCache(False);gmsh.model.mesh.rebuildElementCache(False)
            if variant in ('ordered', 'reversed_lines'):
                result=helper.reorder_curve_nodes(gmsh.model,[curve])
                assert result['reordered_curves']==[curve]
                assert helper.tagged_fingerprints(gmsh.model)==tagged_before
                assert np.all(np.diff(gmsh.model.mesh.getNodes(1,curve,returnParametricCoord=True)[2])>0)
                line_ids, line_nodes=gmsh.model.mesh.getElementsByType(1,curve)
                assert np.array_equal(line_nodes,np.asarray(new_lines).ravel())
                if variant == 'reversed_lines':
                    cases.append(dict(variant=variant,original_reversed_Line2_direction_preserved=True));continue
            if variant == 'rollback':
                actual=gmsh.model.mesh.addNodes; count=[0]
                def fail_once(*args,**kwargs):
                    count[0]+=1
                    if count[0]==1: raise RuntimeError('injected registration failure')
                    return actual(*args,**kwargs)
                gmsh.model.mesh.addNodes=fail_once
                try:
                    try: helper.reorder_curve_nodes(gmsh.model,[curve])
                    except RuntimeError as error: assert 'injected registration failure' in str(error)
                    else: raise AssertionError('Expected registration failure')
                finally:gmsh.model.mesh.addNodes=actual
                assert helper.tagged_fingerprints(gmsh.model)==tagged_before
                assert all(np.array_equal(a,b)for a,b in zip(raw_before,gmsh.model.mesh.getNodes(1,curve,returnParametricCoord=True)))
                cases.append(dict(variant=variant,exact_original_storage_restored=True));continue
            if variant == 'blocked':
                actual=gmsh.model.mesh.getElements
                incident=int(gmsh.model.getAdjacencies(1,curve)[0][0])
                def nonempty(dim=-1,tag=-1):
                    if dim==2 and tag==incident:return np.array([2]),[np.array([999999])],[np.array([1,2,3])]
                    return actual(dim,tag)
                gmsh.model.mesh.getElements=nonempty
                try:
                    try:helper.reorder_curve_nodes(gmsh.model,[curve])
                    except ValueError as error:assert 'incident face' in str(error)
                    else:raise AssertionError('Expected incident-face refusal')
                finally:gmsh.model.mesh.getElements=actual
                assert helper.tagged_fingerprints(gmsh.model)==tagged_before
                cases.append(dict(variant=variant,input_unchanged=True));continue
            gmsh.model.setVisibility(gmsh.model.getEntities(),0,recursive=False)
            gmsh.model.setVisibility([(2,f)for f in curved],1,recursive=False)
            gmsh.option.setNumber('Mesh.MeshOnlyVisible',1)
            error=None
            try:gmsh.model.mesh.generate(2)
            except Exception as exception:error=str(exception)
            completion=batches.native_face_completion(gmsh.model,curved)
            after=batches.fingerprints(gmsh.model)
            assert before['vertices']==after['vertices'] and before['curves']==after['curves']
            for tag, xyz in zip(old_owned,old_coordinates.reshape(-1,3)):
                assert np.array_equal(gmsh.model.mesh.getNode(int(tag))[0],xyz)
            cases.append(dict(variant=variant,error=error,completion=completion,
                prescribed_0D_1D=dict(vertices=before['vertices'],curves=before['curves'])))
        finally:gmsh.finalize()
    assert cases[0]['error'] and 'periodic' in cases[0]['error'].lower()
    assert cases[1]['error'] and 'periodic' in cases[1]['error'].lower()
    assert cases[2]['error'] is None and all(r['complete']for r in cases[2]['completion'].values())
    assert cases[0]['prescribed_0D_1D']==cases[1]['prescribed_0D_1D']==cases[2]['prescribed_0D_1D']
    batches.atomic_json(output/'reproduction.json',dict(gmsh_version=gmsh.__version__,cases=cases))
""")


@NATIVE
@pytest.mark.parametrize("direction", [1, -1])
def test_actual_periodic_order_failure_repair_saved_reopen_and_followup(tmp_path, direction):
    fixture = tmp_path / "fixture"
    _run(["-c", PREPARE, str(SCRIPT), str(fixture), str(direction)], tmp_path, "prepare")
    fixture_info = json.loads((fixture / "fixture.json").read_text())
    assert fixture_info["negative_face_wire_uses"] > 0
    assert fixture_info["intrinsic_arc_signed_xy_area"] * direction > 0
    original = {p.name: p.read_bytes() for p in fixture.iterdir() if p.is_file()}
    first = tmp_path / "first"
    _run([str(SCRIPT), str(fixture / "source.brep"), str(fixture / "input.msh"),
          str(fixture / "producer.json"), str(first), "--faces",
          *map(str, fixture_info["curved_faces"]), "--seconds", "25"], tmp_path, "ordered-resume")
    report = json.loads((first / "report.json").read_text())
    assert report["curve_order"]["reordered_curves"] == [fixture_info["curve"]]
    assert report["unchanged_original_node_and_element_IDs"]
    assert report["serialized_reopen_verified"]
    assert report["full_mesh_accepted"] is False
    assert all(row["complete"] for row in report["selected_face_completion"].values())
    assert all(row["minimum_normal_alignment"] > 0 for row in report["source_normal_observations"])
    first_bytes = (first / "surface.msh").read_bytes()
    second = tmp_path / "second"
    # The actual saved MSH/producer is consumed by another native process.
    _run([str(SCRIPT), str(fixture / "source.brep"), str(first / "surface.msh"),
          str(first / "producer-binding.json"), str(second), "--faces",
          *map(str, fixture_info["remaining_faces"]), "--seconds", "25"], tmp_path, "fresh-process-followup")
    final = json.loads((second / "report.json").read_text())
    assert all(row["elements"] > 0 for row in final["fingerprints"]["faces"].values())
    assert final["fingerprints"]["vertices"] == fixture_info["logical_fingerprints"]["vertices"]
    assert final["fingerprints"]["curves"] == fixture_info["logical_fingerprints"]["curves"]
    assert final["curve_order"]["reordered_curves"] == []
    assert final["serialized_reopen_verified"]
    assert final["full_mesh_accepted"] is False
    for face in fixture_info["curved_faces"]:
        assert final["tagged_fingerprints"][f"2:{face}"] == report["tagged_fingerprints"][f"2:{face}"]
    producer = json.loads((second / "producer-binding.json").read_text())
    assert len(producer["history"]) == 3
    assert producer["mesh_sha256"] == sha256((second / "surface.msh").read_bytes()).hexdigest()
    assert (first / "surface.msh").read_bytes() == first_bytes
    assert all((fixture / name).read_bytes() == data for name, data in original.items())
    # Wrong producer binding is rejected before an output directory is created.
    bad_record = tmp_path / "wrong.json"
    bad = json.loads((fixture / "producer.json").read_text()); bad["mesh_sha256"] = "0" * 64
    bad_record.write_text(json.dumps(bad))
    refused = tmp_path / "refused"
    _run([str(SCRIPT), str(fixture / "source.brep"), str(fixture / "input.msh"),
          str(bad_record), str(refused), "--faces", *map(str, fixture_info["curved_faces"]),
          "--seconds", "25"], tmp_path, "wrong-binding", success=False)
    assert not refused.exists()


@NATIVE
def test_sampled_chord_refinement_inserts_and_remeshes_both_uses(tmp_path):
    fixture = tmp_path / "fixture"
    _run(["-c", PREPARE, str(SCRIPT), str(fixture), "1"], tmp_path, "prepare")
    original = {p.name: p.read_bytes() for p in fixture.iterdir() if p.is_file()}
    source = fixture / "source.brep"
    output = tmp_path / "refined"
    command = [str(SCRIPT), str(source), str(fixture / "input.msh"), str(fixture / "producer.json")]
    _run([*command, str(output), "--refine-chord-mm", ".001", "--seconds", "25"], tmp_path, "split")
    report = json.loads((output / "report.json").read_text())
    row = report["refinement"]
    assert len(row["incident_faces"]) == 2 and row["incident_faces"] == report["selected_faces"]
    assert row["added_nodes"] > 0 and row["sampled_after_mm"] <= .001 < row["sampled_before_mm"]
    assert report["serialized_reopen_verified"] and not report["unchanged_prescribed_owned_0D_1D"]
    assert report["unchanged_original_node_and_element_IDs"]
    assert all(r["complete"] for r in report["selected_face_completion"].values())
    assert all(r["minimum_normal_alignment"] > 0 for r in report["source_normal_observations"])
    assert not report["full_mesh_accepted"]
    history = json.loads((output / "producer-binding.json").read_text())["history"]
    assert history[-1]["refinement"] == row
    refused = tmp_path / "unnecessary"
    _run([*command, str(refused), "--refine-chord-mm", "5."], tmp_path, "no-change", success=False)
    assert not (refused / "surface.msh").exists()
    assert all((fixture / name).read_bytes() == data for name, data in original.items())


@NATIVE
def test_fresh_curve_checkpoint_reopens_and_replays_closed_circular_wire(tmp_path):
    source = tmp_path / "cylinder.brep"
    _run(["-c", textwrap.dedent("""
        import gmsh, sys
        gmsh.initialize(readConfigFiles=False)
        gmsh.model.occ.addCylinder(0, 0, 0, 0, 0, 1, 1)
        gmsh.model.occ.synchronize()
        gmsh.write(sys.argv[1])
        gmsh.finalize()
    """), str(source)], tmp_path, "cad")
    seed = tmp_path / "seed"
    _run([str(SCRIPT.with_name("prepare_curve_checkpoint.py")), str(source), str(seed),
          "--size-mm", ".35", "--seconds", "25"], tmp_path, "curves")
    producer = json.loads((seed / "producer.json").read_text())
    assert producer["mesh_sha256"] == sha256((seed / "curves.msh").read_bytes()).hexdigest()
    assert producer["line_elements"] > 0
    output = tmp_path / "split"
    _run([str(SCRIPT), str(source), str(seed / "curves.msh"), str(seed / "producer.json"),
          str(output), "--refine-chord-mm", ".003", "--seconds", "25"], tmp_path, "circle")
    result = json.loads((output / "report.json").read_text())
    assert result["refinement"]["added_nodes"] > 0
    assert result["serialized_reopen_verified"]
    assert len(result["selected_faces"]) == 2
