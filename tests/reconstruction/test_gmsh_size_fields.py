"""Bound field lineage, mutation rejection and actual fresh-process replay."""
from __future__ import annotations

from copy import deepcopy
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
SCRIPT = ROOT / "scripts/research/gmsh_size_fields.py"
SPEC = importlib.util.spec_from_file_location("size_fields", SCRIPT)
FIELDS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FIELDS)
DOMAIN = dict(inventory={"0": [1, 2], "1": [3], "2": [7], "3": [1]},
              types={"1:3": "Line"}, oriented_boundaries={"2:7": [[1, 3]]})
OPTIONS = dict(zip(FIELDS.SIZE_OPTIONS, (0., 2., 1., 0., 12., 0.)))
POINT = dict(id="pinch", kind="point_distance", point_mm=[1., 2., 3.],
             minimum_size_mm=.05, growth=.3)
CURVE = dict(id="edge", kind="curve_distance", curves=[3], sampling=64,
             minimum_size_mm=.1, growth=.3)
SOURCE = "a"*64


def plan(recipes=None, **kwargs):
    return FIELDS.make_plan(source_sha256=SOURCE, domain=DOMAIN, size_options=OPTIONS,
                            recipes=recipes if recipes is not None else [POINT], **kwargs)


def test_append_and_explicit_replace_preserve_original_recipes_and_lineage():
    first = plan()
    frozen = deepcopy(first)
    second = plan([CURVE], previous=first)
    assert first == frozen
    assert second["recipes"] == [POINT, CURVE]
    assert second["history"][-1]["previous_plan_sha256"] == FIELDS.plan_sha256(first)
    with pytest.raises(ValueError, match="explicitly"):
        plan([{**POINT, "minimum_size_mm": .04}], previous=second)
    third = plan([{**POINT, "minimum_size_mm": .04}], previous=second, replace_ids=["pinch"])
    assert third["recipes"] == [CURVE, {**POINT, "minimum_size_mm": .04}]
    assert third["history"][-1]["replaced_ids"] == ["pinch"]
    producer = dict(source_sha256=SOURCE, history=[{"operation": "fixed curve split"}], active_size_fields=second)
    attached = FIELDS.producer_with_plan(producer, third)
    assert attached["history"] == producer["history"]
    assert producer["active_size_fields"] == second
    with pytest.raises(ValueError, match="does not extend"):
        FIELDS.producer_with_plan(producer, first)


@pytest.mark.parametrize("recipe", [
    {**POINT, "minimum_size_mm": True}, {**POINT, "minimum_size_mm": float("nan")},
    {**POINT, "minimum_size_mm": 0}, {**POINT, "minimum_size_mm": 3},
    {**POINT, "growth": float("inf")}, {**POINT, "growth": -1},
    {**POINT, "point_mm": [0, 1]}, {**POINT, "point_mm": [0, False, 0]},
    {**POINT, "F": "System('untrusted')"}, {**CURVE, "sampling": True},
    {**CURVE, "sampling": 4097}, {**CURVE, "curves": [99]},
    {**CURVE, "curves": [3, 3]}, {**CURVE, "curves": [True]},
])
def test_invalid_recipes_are_rejected_before_native_calls(recipe):
    with pytest.raises(ValueError):
        plan([recipe])


@pytest.mark.parametrize("change", ["source", "domain", "profile"])
def test_source_domain_and_size_profile_are_independent_bindings(change):
    expected = dict(source_sha256=SOURCE, domain=deepcopy(DOMAIN), size_options=dict(OPTIONS))
    if change == "source":
        expected["source_sha256"] = "b"*64
    elif change == "domain":
        expected["domain"]["oriented_boundaries"]["2:7"] = [[1, -3]]
    else:
        expected["size_options"]["Mesh.MeshSizeExtendFromBoundary"] = 1.
    with pytest.raises(ValueError):
        FIELDS.validate_plan(plan(), **expected)


def test_official_extend_mode_two_is_recorded_and_bound():
    options = {**OPTIONS, "Mesh.MeshSizeExtendFromBoundary": 2.}
    result = FIELDS.make_plan(source_sha256=SOURCE, domain=DOMAIN, size_options=options, recipes=[POINT])
    assert result["size_options"]["Mesh.MeshSizeExtendFromBoundary"] == 2.
    with pytest.raises(ValueError, match="profile"):
        FIELDS.validate_plan(result, source_sha256=SOURCE, domain=DOMAIN, size_options=OPTIONS)


class FakeFields:
    def __init__(self, fail=False):
        self.values = {}
        self.added = []
        self.background = None
        self.fail = fail

    def list(self):
        return list(self.values)

    def add(self, kind):
        tag = len(self.added)+1
        self.added.append(tag)
        self.values[tag] = {"kind": kind}
        return tag

    def setNumbers(self, tag, name, values):
        self.values[tag][name] = list(values)

    def setNumber(self, tag, name, value):
        self.values[tag][name] = value

    def setString(self, tag, name, value):
        if self.fail:
            raise RuntimeError("Injected field construction error")
        self.values[tag][name] = value

    def setAsBackgroundMesh(self, tag):
        self.background = tag

    def remove(self, tag):
        del self.values[tag]


def fake_native(monkeypatch, tmp_path, *, fail=False):
    source = tmp_path / "source.brep"
    source.write_bytes(b"original source")
    source_hash = sha256(source.read_bytes()).hexdigest()
    recorded = FIELDS.make_plan(source_sha256=source_hash, domain=DOMAIN,
                                size_options=OPTIONS, recipes=[CURVE, POINT])
    field = FakeFields(fail)
    model = SimpleNamespace(mesh=SimpleNamespace(field=field))
    gmsh = SimpleNamespace(model=model, option=SimpleNamespace(getNumber=lambda name: OPTIONS[name]))
    helper = SimpleNamespace(digest=lambda path: sha256(path.read_bytes()).hexdigest(), domain_record=lambda model: DOMAIN)
    monkeypatch.setattr(FIELDS, "_batches", lambda: helper)
    return gmsh, recorded, source


def test_installation_failure_removes_only_its_uncommitted_fields(monkeypatch, tmp_path):
    gmsh, recorded, source = fake_native(monkeypatch, tmp_path, fail=True)
    with pytest.raises(RuntimeError, match="Injected"):
        FIELDS.install_plan(gmsh, recorded, source_path=source)
    assert gmsh.model.mesh.field.values == {}
    assert gmsh.model.mesh.field.background is None


def test_cleanup_continues_after_one_native_removal_error(monkeypatch, tmp_path):
    gmsh, recorded, source = fake_native(monkeypatch, tmp_path, fail=True)
    field = gmsh.model.mesh.field
    attempted = []
    def remove(tag):
        attempted.append(tag)
        if tag == 2:
            raise RuntimeError("Injected removal error")
        del field.values[tag]
    field.remove = remove
    with pytest.raises(RuntimeError, match="cleanup was incomplete") as error:
        FIELDS.install_plan(gmsh, recorded, source_path=source)
    assert attempted == [2, 1]
    assert isinstance(error.value.__cause__, RuntimeError)
    assert 1 not in field.values and 2 in field.values
    assert field.background is None


def test_existing_native_fields_are_never_overwritten(monkeypatch, tmp_path):
    gmsh, recorded, source = fake_native(monkeypatch, tmp_path)
    gmsh.model.mesh.field.values[51] = {"kind": "unrecorded"}
    with pytest.raises(ValueError, match="already exist"):
        FIELDS.install_plan(gmsh, recorded, source_path=source)
    assert gmsh.model.mesh.field.values == {51: {"kind": "unrecorded"}}
    assert gmsh.model.mesh.field.added == []


def test_source_mutation_before_background_commit_is_rejected(monkeypatch, tmp_path):
    gmsh, recorded, source = fake_native(monkeypatch, tmp_path)
    calls = 0
    def check():
        nonlocal calls
        calls += 1
        if calls == 3:
            source.write_bytes(b"different source")
    with pytest.raises(ValueError, match="bytes changed"):
        FIELDS.install_plan(gmsh, recorded, source_path=source, check=check)
    assert gmsh.model.mesh.field.values == {}
    assert gmsh.model.mesh.field.background is None


NATIVE = pytest.mark.skipif(os.name != "posix" or importlib.util.find_spec("gmsh") is None,
                          reason="Actual Gmsh and POSIX worker limits are required")

NATIVE_RUN = textwrap.dedent(r'''
    import importlib.util, json, sys
    from pathlib import Path
    module, folder, mode = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    spec=importlib.util.spec_from_file_location('fields',module)
    fields=importlib.util.module_from_spec(spec);spec.loader.exec_module(fields)
    batch=fields._batches();batch.configure_limits(30.)
    import gmsh
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber('General.Terminal',0)
        gmsh.option.setNumber('General.NumThreads',1)
        gmsh.option.setString('Geometry.OCCTargetUnit','MM')
        source=folder/'source.brep'
        if mode=='prepare':
            gmsh.model.occ.addBox(0,0,0,1,1,1);gmsh.model.occ.synchronize()
            gmsh.write(str(source));gmsh.clear()
        gmsh.model.occ.importShapes(str(source),highestDimOnly=True);gmsh.model.occ.synchronize()
        options=dict(zip(fields.SIZE_OPTIONS,(0.,.4,1.,0.,0.,0.)))
        for key,value in options.items():gmsh.option.setNumber(key,value)
        for key,value in {'Mesh.Algorithm':6,'Mesh.Renumber':0,'Mesh.SaveAll':1,
                          'Mesh.SaveParametric':1,'Mesh.MshFileVersion':4.1,'Mesh.Binary':1}.items():
            gmsh.option.setNumber(key,value)
        if mode=='prepare':
            curve=gmsh.model.getEntities(1)[0][1]
            recipes=[dict(id='interior',kind='point_distance',point_mm=[.5,.5,0.],minimum_size_mm=.025,growth=.35),
                     dict(id='rim',kind='curve_distance',curves=[curve],sampling=80,minimum_size_mm=.06,growth=.3)]
            plan=fields.make_plan(source_sha256=batch.digest(source),domain=batch.domain_record(gmsh.model),
                                   size_options=options,recipes=recipes)
            batch.atomic_json(folder/'plan.json',plan)
        else:
            plan=batch.load_json(folder/'plan.json')
            gmsh.merge(str(folder/'curves.msh'))
            assert list(gmsh.model.mesh.field.list())==[], 'MSH unexpectedly retained native fields'
        before=batch.fingerprints(gmsh.model)
        installed=None
        if mode!='without-plan':
            installed=fields.install_plan(gmsh,plan,source_path=source)
            assert batch.fingerprints(gmsh.model)==before, 'Installing fields changed the mesh'
        if mode=='prepare':
            gmsh.model.mesh.generate(1);gmsh.write(str(folder/'curves.msh'))
        else:
            gmsh.model.mesh.generate(2)
        batch.atomic_json(folder/(mode+'.json'),dict(fingerprints=batch.fingerprints(gmsh.model),
            triangles=len(gmsh.model.mesh.getElementsByType(2)[0]),installed=installed))
    finally:gmsh.finalize()
''')


@NATIVE
def test_actual_fresh_process_replays_fields_and_restores_the_reference_mesh(tmp_path):
    script = tmp_path / "native.py"
    script.write_text(NATIVE_RUN)
    environment = dict(os.environ, PYTHONPATH=str(ROOT / "src"), OPENBLAS_NUM_THREADS="1",
                       OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    # Both comparison runs start from the same serialized 1D state. A process
    # that has just generated 1D has a different native random/history state;
    # replaying a field recipe does not promise to restore that hidden state.
    for mode in ("prepare", "reference", "replay", "without-plan"):
        log = tmp_path / (mode+".log")
        with log.open("w") as stream:
            result = subprocess.run([sys.executable, str(script), str(SCRIPT), str(tmp_path), mode],
                                    env=environment, stdout=stream, stderr=subprocess.STDOUT, timeout=35)
        assert result.returncode == 0, log.read_text()[-5000:]
    reference, replay, absent = (json.loads((tmp_path/(mode+".json")).read_text())
                                 for mode in ("reference", "replay", "without-plan"))
    assert reference["fingerprints"] == replay["fingerprints"]
    assert reference["installed"]["plan_sha256"] == replay["installed"]["plan_sha256"]
    assert absent["triangles"] < replay["triangles"]
