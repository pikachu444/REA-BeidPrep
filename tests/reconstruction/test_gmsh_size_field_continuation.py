"""Field persistence through real saved surface workers and fresh processes."""
from __future__ import annotations

from copy import deepcopy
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
SCRIPTS = ROOT / "scripts/research"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BATCHES = load("gmsh_surface_batches")
FIELDS = load("gmsh_size_fields")
ORDER = load("gmsh_curve_order")
DOMAIN = dict(inventory={"0": [1, 2], "1": [3], "2": [7], "3": [1]},
              types={"1:3": "Line"}, oriented_boundaries={"2:7": [[1, 3]]})
SETTINGS = {"Mesh.MeshSizeMin": 0., "Mesh.MeshSizeMax": 2., "Mesh.MeshSizeFactor": .75,
            "Mesh.MeshSizeFromPoints": 0., "Mesh.MeshSizeFromCurvature": 0.,
            "Mesh.MeshSizeExtendFromBoundary": 0., "Mesh.Algorithm": 6.}
POINT = dict(id="existing", kind="point_distance", point_mm=[0., 0., 0.],
             minimum_size_mm=.1, growth=.3)


def bound(tmp_path):
    source, mesh = tmp_path / "source.brep", tmp_path / "input.msh"
    source.write_bytes(b"original CAD"); mesh.write_bytes(b"saved mesh")
    plan = FIELDS.make_plan(source_sha256=BATCHES.digest(source), domain=DOMAIN,
                           size_options={key: SETTINGS[key] for key in FIELDS.SIZE_OPTIONS},
                           recipes=[POINT])
    producer = BATCHES.carry_size_fields(dict(source_sha256=BATCHES.digest(source),
        mesh_sha256=BATCHES.digest(mesh), settings=SETTINGS,
        source_policy="explicit_geometry_candidate"), {"active_size_fields": plan})
    return source, mesh, producer, plan


def test_normalization_keeps_factor_explicit_plan_and_legacy_embedded_plan(tmp_path):
    source, mesh, producer, plan = bound(tmp_path)
    before = deepcopy(producer)
    binding = BATCHES.normalize_record(producer, source, mesh)
    assert binding["active_size_fields"] == plan
    assert binding["settings"]["Mesh.MeshSizeFactor"] == .75
    binding["active_size_fields"]["recipes"].clear()
    assert producer == before
    legacy_wrapper = {key: value for key, value in producer.items()
                      if not key.startswith("active_size_fields")}
    legacy_wrapper["producer_record"] = producer
    recovered = BATCHES.normalize_record(legacy_wrapper, source, mesh)
    assert recovered["active_size_fields"] == plan
    assert recovered["source_policy"] == "explicit_geometry_candidate"


@pytest.mark.parametrize("change", ["missing", "changed"])
def test_recorded_plan_cannot_be_silently_removed_or_changed(tmp_path, change):
    source, mesh, producer, _ = bound(tmp_path)
    if change == "missing":
        del producer["active_size_fields"]
    else:
        producer["active_size_fields"]["recipes"][0]["minimum_size_mm"] = .2
    with pytest.raises(ValueError, match="(missing|digest changed)"):
        BATCHES.normalize_record(producer, source, mesh)


def test_options_precede_native_field_install_and_profile_mismatch_precedes_mutation(tmp_path, monkeypatch):
    source, mesh, producer, plan = bound(tmp_path)
    binding = BATCHES.normalize_record(producer, source, mesh)
    events, observed = [], {}
    def set_number(key, value):
        observed[key] = value; events.append(("option", key))
    def install(gmsh, recorded, **kwargs):
        assert all(observed[key] == SETTINGS[key] for key in FIELDS.SIZE_OPTIONS)
        events.append(("install", recorded)); return {"installed": True}
    helper = SimpleNamespace(SIZE_OPTIONS=FIELDS.SIZE_OPTIONS, validate_plan=FIELDS.validate_plan,
                             install_plan=install, plan_sha256=FIELDS.plan_sha256)
    monkeypatch.setattr(BATCHES, "size_fields_module", lambda: helper)
    monkeypatch.setattr(BATCHES, "domain_record", lambda model: DOMAIN)
    gmsh = SimpleNamespace(model=object(), option=SimpleNamespace(setNumber=set_number))
    assert BATCHES.restore_meshing_settings(gmsh, binding, source) == {"installed": True}
    assert events[-1] == ("install", plan)
    events.clear()
    binding["settings"]["Mesh.MeshSizeFactor"] = 1.
    with pytest.raises(ValueError, match="profile"):
        BATCHES.restore_meshing_settings(gmsh, binding, source)
    assert events == []


def test_exact_input_recipe_update_appends_or_explicitly_replaces_without_losing_others(tmp_path):
    source, mesh, producer, previous = bound(tmp_path)
    binding = BATCHES.normalize_record(producer, source, mesh)
    extra = dict(id="extra", kind="curve_distance", curves=[3], sampling=80,
                 minimum_size_mm=.2, growth=.4)
    update = dict(schema="rea.gmsh-size-field-update.v1", source_sha256=BATCHES.digest(source),
                  input_mesh_sha256=BATCHES.digest(mesh), recipes=[extra])
    updated = ORDER.append_size_plan(update, binding, DOMAIN, "b"*64)
    assert updated["active_size_fields"]["recipes"] == [POINT, extra]
    assert binding["active_size_fields"] == previous
    assert updated["active_size_fields"]["history"][-1]["previous_plan_sha256"] == FIELDS.plan_sha256(previous)
    with pytest.raises(ValueError, match="exact CAD and input mesh"):
        ORDER.append_size_plan({**update, "input_mesh_sha256": "c"*64}, binding, DOMAIN, "b"*64)
    replacement = {**POINT, "minimum_size_mm": .15}
    with pytest.raises(ValueError, match="explicitly"):
        ORDER.append_size_plan({**update, "recipes": [replacement]}, updated, DOMAIN, "b"*64)
    replaced = ORDER.append_size_plan({**update, "recipes": [replacement], "replace_ids": ["existing"]},
                                      updated, DOMAIN, "b"*64)
    assert replaced["active_size_fields"]["recipes"] == [extra, replacement]
    legacy = dict(source_sha256=BATCHES.digest(source), partial_mesh_sha256=BATCHES.digest(mesh),
                  curve_plan=[dict(curve=3, new_intervals=12, limit_mm=.2)])
    converted = ORDER.append_size_plan(legacy, binding, DOMAIN, "d"*64)
    assert converted["active_size_fields"]["recipes"][0] == POINT
    assert converted["active_size_fields"]["recipes"][1]["id"] == "curve-plan-"+"d"*64+"-3"


NATIVE = pytest.mark.skipif(os.name != "posix" or importlib.util.find_spec("gmsh") is None,
                          reason="Actual Gmsh and disposable POSIX workers are required")


def run(arguments, folder, label):
    environment = dict(os.environ, PYTHONPATH=str(ROOT / "src"), OPENBLAS_NUM_THREADS="1",
                       OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    log = folder / (label + ".log")
    with log.open("w") as stream:
        result = subprocess.run([sys.executable, *map(str, arguments)], cwd=ROOT, env=environment,
                                stdout=stream, stderr=subprocess.STDOUT, timeout=35)
    assert result.returncode == 0, log.read_text()[-6000:]


PREPARE = textwrap.dedent(r'''
    import importlib.util, json, math, sys
    from pathlib import Path
    scripts, folder, kind = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    spec=importlib.util.spec_from_file_location('batches', scripts/'gmsh_surface_batches.py')
    batches=importlib.util.module_from_spec(spec);spec.loader.exec_module(batches)
    batches.configure_limits(25.)
    import gmsh
    fields=batches.size_fields_module()
    source, mesh=folder/'source.brep',folder/'curves.msh'
    gmsh.initialize(readConfigFiles=False,interruptible=False)
    try:
        gmsh.option.setNumber('General.Terminal',0)
        gmsh.option.setNumber('General.NumThreads',1)
        gmsh.option.setString('Geometry.OCCTargetUnit','MM')
        if kind=='box':gmsh.model.occ.addBox(0,0,0,1,1,1)
        else:gmsh.model.occ.addCylinder(0,0,0,0,0,1,1,angle=math.pi)
        gmsh.model.occ.synchronize();gmsh.write(str(source));gmsh.clear()
        gmsh.model.occ.importShapes(str(source),highestDimOnly=True);gmsh.model.occ.synchronize()
        settings={'Mesh.MeshSizeMin':0.,'Mesh.MeshSizeMax':.5,'Mesh.MeshSizeFactor':.85,
                  'Mesh.MeshSizeFromPoints':0.,'Mesh.MeshSizeFromCurvature':0. if kind=='box' else 12.,
                  'Mesh.MeshSizeExtendFromBoundary':0.,'Mesh.Algorithm':6.}
        for key,value in settings.items():gmsh.option.setNumber(key,value)
        for key,value in {'Mesh.SaveAll':1,'Mesh.SaveParametric':1,'Mesh.Binary':1,
                          'Mesh.MshFileVersion':4.1,'Mesh.Renumber':0}.items():gmsh.option.setNumber(key,value)
        faces=[tag for _,tag in gmsh.model.getEntities(2)]
        if kind=='box':
            target=min(faces,key=lambda f:gmsh.model.occ.getCenterOfMass(2,f)[2])
            other=[f for f in faces if f!=target]
            curve=abs(gmsh.model.getBoundary([(2,target)],combined=False,oriented=True)[0][1])
            meta=dict(initial_face=other[0],order_faces=other[1:3],chart_face=other[3],target_face=target)
            point=[.5,.5,0.]
        else:
            curve=next(tag for _,tag in gmsh.model.getEntities(1) if gmsh.model.getType(1,tag)=='Circle')
            gmsh.model.mesh.setTransfiniteCurve(curve,41)
            meta=dict(curve=curve,face=next(f for f in faces if gmsh.model.getType(2,f)=='Plane'))
            point=[0.,0.,.5]
        recipes=[dict(id='center',kind='point_distance',point_mm=point,minimum_size_mm=.035,growth=.4),
                 dict(id='rim',kind='curve_distance',curves=[int(curve)],sampling=80,
                      minimum_size_mm=.14 if kind=='box' else .3,growth=.3)]
        plan=fields.make_plan(source_sha256=batches.digest(source),domain=batches.domain_record(gmsh.model),
                              size_options={key:settings[key] for key in fields.SIZE_OPTIONS},recipes=recipes)
        fields.install_plan(gmsh,plan,source_path=source)
        gmsh.model.mesh.generate(1);gmsh.write(str(mesh))
        producer=batches.carry_size_fields(dict(source_sha256=batches.digest(source),mesh_sha256=batches.digest(mesh),
            source_policy='representation_candidate',settings=settings,history=[dict(operation='original prescribed 1D')]),
            {'active_size_fields':plan})
        batches.atomic_json(folder/'producer.json',producer);batches.atomic_json(folder/'selection.json',meta)
    finally:gmsh.finalize()
''')


def prepare(folder, kind):
    folder.mkdir()
    run(["-c", PREPARE, SCRIPTS, folder, kind], folder, "prepare")
    return tuple(folder / name for name in ("source.brep", "curves.msh", "producer.json")), json.loads((folder / "selection.json").read_text())


def current(work):
    return json.loads((work / "CURRENT.json").read_text())


@NATIVE
def test_actual_batch_export_resume_replays_fields_and_differs_from_the_same_input_without_plan(tmp_path):
    (source, mesh, producer), meta = prepare(tmp_path / "case", "box")
    folder = source.parent; work = folder / "work"
    raw = json.loads(producer.read_text()); plan = raw["active_size_fields"]
    immutable = {path: path.read_bytes() for path in (source, mesh, producer)}
    run([SCRIPTS / "gmsh_surface_batches.py", "init", source, mesh, work, "--record", producer,
         "--faces", meta["initial_face"], "--seconds", 25], folder, "init")
    session_bytes = (work / "SESSION.json").read_bytes()
    exported = folder / "export"
    run([SCRIPTS / "gmsh_surface_batches.py", "export", work, exported], folder, "export")
    record = json.loads((exported / "producer-binding.json").read_text())
    assert record["active_size_fields"] == plan
    assert record["settings"]["Mesh.MeshSizeFactor"] == .85
    assert record["source_policy"] == "representation_candidate"
    snapshot = exported / "surface.msh"
    reference = folder / "reference"
    run([SCRIPTS / "gmsh_surface_batches.py", "init", source, snapshot, reference,
         "--record", exported / "producer-binding.json", "--faces", meta["target_face"], "--seconds", 25], folder, "reference")
    run([SCRIPTS / "gmsh_surface_batches.py", "resume", work, "--faces", meta["target_face"],
         "--seconds", 25], folder, "resume")
    reference_fp = current(reference)["current"]["fingerprints"]
    assert current(work)["current"]["fingerprints"] == reference_fp
    replay = json.loads((work / "ACTIVE.json").read_text())["size_field_replay"]
    assert replay["plan_sha256"] == FIELDS.plan_sha256(plan)
    assert replay["recipe_ids"] == ["center", "rim"]
    assert replay["size_options"]["Mesh.MeshSizeFactor"] == .85
    # Explicit ablation starts from identical MSH bytes and global settings.
    # It contains no inherited plan or history, unlike a legitimate continuation.
    omitted = folder / "without-plan.json"
    omitted.write_text(json.dumps({key: record[key] for key in ("source_sha256", "mesh_sha256", "settings", "source_policy")}))
    without = folder / "without-plan"
    run([SCRIPTS / "gmsh_surface_batches.py", "init", source, snapshot, without,
         "--record", omitted, "--faces", meta["target_face"], "--seconds", 25], folder, "without-plan")
    omitted_fp = current(without)["current"]["fingerprints"]
    target = str(meta["target_face"])
    assert omitted_fp["faces"][target]["elements"] < reference_fp["faces"][target]["elements"]
    assert omitted_fp["curves"] == reference_fp["curves"]
    assert omitted_fp["vertices"] == reference_fp["vertices"]
    assert (work / "SESSION.json").read_bytes() == session_bytes
    assert all(path.read_bytes() == data for path, data in immutable.items())


@NATIVE
def test_actual_curve_order_appends_recipe_and_chart_retains_plan_for_next_worker(tmp_path):
    (source, mesh, producer), meta = prepare(tmp_path / "case", "box")
    folder = source.parent; original = json.loads(producer.read_text())
    update = folder / "update.json"
    update.write_text(json.dumps(dict(schema="rea.gmsh-size-field-update.v1",
        source_sha256=BATCHES.digest(source), input_mesh_sha256=BATCHES.digest(mesh),
        recipes=[dict(id="new-center", kind="point_distance", point_mm=[1., .5, .5],
                      minimum_size_mm=.06, growth=.4)])))
    first, second = folder / "ordered-one", folder / "ordered-two"
    run([SCRIPTS / "gmsh_curve_order.py", source, mesh, producer, first, "--faces", meta["order_faces"][0],
         "--curve-plan", update, "--seconds", 25], folder, "ordered-one")
    one = json.loads((first / "producer-binding.json").read_text())
    assert one["active_size_fields"]["recipes"][:2] == original["active_size_fields"]["recipes"]
    assert [row["id"] for row in one["active_size_fields"]["recipes"]] == ["center", "rim", "new-center"]
    run([SCRIPTS / "gmsh_curve_order.py", source, first / "surface.msh", first / "producer-binding.json",
         second, "--faces", meta["order_faces"][1], "--seconds", 25], folder, "ordered-two")
    two = json.loads((second / "producer-binding.json").read_text())
    assert two["active_size_fields"] == one["active_size_fields"]
    assert json.loads((second / "report.json").read_text())["size_field_replay"]["recipe_ids"] == ["center", "rim", "new-center"]
    chart = folder / "chart"
    run([SCRIPTS / "physical_surface_chart.py", source, second / "surface.msh", second / "producer-binding.json",
         chart, "--faces", meta["chart_face"], "--seconds", 25], folder, "chart")
    chart_record = json.loads((chart / "producer-binding.json").read_text())
    assert chart_record["active_size_fields"] == two["active_size_fields"]
    assert chart_record["settings"] == two["settings"]
    final = folder / "chart-resume"
    run([SCRIPTS / "gmsh_surface_batches.py", "init", source, chart / "surface.msh", final,
         "--record", chart / "producer-binding.json", "--faces", meta["target_face"], "--seconds", 25], folder, "chart-resume")
    replay = json.loads((final / "ACTIVE.json").read_text())["size_field_replay"]
    assert replay["plan_sha256"] == FIELDS.plan_sha256(two["active_size_fields"])
    assert replay["size_options"]["Mesh.MeshSizeFactor"] == .85
    assert json.loads((final / "SESSION.json").read_text())["source_policy"] == "representation_candidate"


@NATIVE
def test_actual_circle_repartition_preserves_fields_and_next_process_restores_them(tmp_path):
    (source, mesh, producer), meta = prepare(tmp_path / "case", "circle")
    folder = source.parent; original = json.loads(producer.read_text())
    changed = folder / "repartition"
    run([SCRIPTS / "repartition_unmeshed_circle.py", source, mesh, producer, changed,
         "--curve", meta["curve"], "--intervals", 12, "--seconds", 25], folder, "repartition")
    output = json.loads((changed / "producer-binding.json").read_text())
    assert output["active_size_fields"] == original["active_size_fields"]
    assert output["settings"] == original["settings"]
    work = folder / "repartition-resume"
    run([SCRIPTS / "gmsh_surface_batches.py", "init", source, changed / "partial.msh", work,
         "--record", changed / "producer-binding.json", "--faces", meta["face"], "--seconds", 25], folder, "repartition-resume")
    replay = json.loads((work / "ACTIVE.json").read_text())["size_field_replay"]
    assert replay["recipe_ids"] == ["center", "rim"]
    assert replay["plan_sha256"] == FIELDS.plan_sha256(original["active_size_fields"])
