"""Reuse real source-owned Netgen boundaries in a separate Gmsh PLC filler."""
from collections import Counter
import json
import math
import os
from pathlib import Path
import subprocess

import numpy as np
import pytest

from caelab_prep.application.netgen_hybrid import generate_hybrid_from_netgen_boundary
from caelab_prep.cae_core.errors import PrepError
from caelab_prep.reconstruction.cad_mesh_archive import CadMeshArchive
from caelab_prep.reconstruction.cad_meshing import mesh_cad
from caelab_prep.reconstruction.geometry_runtime import load_configuration, netgen_runtime


@pytest.fixture
def original_shapes(tmp_path):
    if not (os.environ.get("CAELAB_NETGEN_ROOT") or os.environ.get("CAELAB_NETGEN_PYTHON")
            or load_configuration().get("netgen")):
        pytest.skip("A separately installed public Netgen OCC runtime is required.")
    pytest.importorskip("gmsh")
    python, env, _ = netgen_runtime()
    script = '''import sys
from pathlib import Path
from netgen.occ import Box, Pnt, Compound, Glue
p=Path(sys.argv[1])
a=Box(Pnt(0,0,0),Pnt(3,2,1)); b=Box(Pnt(3,0,0),Pnt(6,2,1))
Compound([a,b]).WriteBrep(str(p/'independent.brep'))
Glue([a,b]).WriteBrep(str(p/'conformal.brep'))
Compound([Box(Pnt(0,0,0),Pnt(6,6,6)),Box(Pnt(8,0,0),Pnt(14,6,6))]).WriteBrep(str(p/'thick.brep'))
'''
    subprocess.run([python, "-c", script, str(tmp_path)], env=env, check=True, capture_output=True, timeout=20)
    return tmp_path


def package_for(source, parent):
    mesh = mesh_cad(source, size=.65, dimension=2, threads=1, timeout=30)
    return mesh, CadMeshArchive(mesh, {"size": .65, "dimension": 2, "threads": 1}).save(parent)


@pytest.mark.parametrize("policy", ["conformal", "independent"])
def test_original_owned_boundary_fills_two_bodies_without_cad_remeshing(original_shapes, policy):
    source = original_shapes / f"{policy}.brep"
    before = source.read_bytes()
    mesh, package = package_for(source, original_shapes)
    source.unlink()
    moved = original_shapes / "moved"
    package.rename(moved)
    candidate = generate_hybrid_from_netgen_boundary(moved, original_shapes / "output",
        core_size=100., allow_tet_fallback=True, interface_policy=policy, timeout=40.)
    assert (moved / "source.brep").read_bytes() == before
    assert len(candidate.native.parts) == 2
    assert {cell.element_type for cell in candidate.native.elements} == {4}
    assert all(row["fallback_reason"] and row["cad_volume"] == pytest.approx(6.) and
               row["mesh_volume"] == pytest.approx(6.) for row in candidate.report["parts"].values())
    report = candidate.report
    assert report["sdk_reopen_verified"] and not report["boundary_reuse"]["cad_surface_remeshed"]
    assert report["boundary_reuse"]["input_volume_cells_reused"] is False
    assert report["preparation"]["operation"] == "none"
    assert report["preparation"]["boundary_checked_vertices"] > len(mesh.points)
    points = {node.id: node.xyz for node in candidate.native.nodes}
    per_part = []
    for mapping in report["preparation"]["source_volume_map"]:
        assert mapping["source_body_id"] == f"solid:{mapping['source_native_index']}"
        assert mapping["backend_tag"] == mapping["source_native_index"] + 1
        for index, output in mapping["source_node_map"]:
            assert all(abs(a-b) <= 8 * math.ulp(b) for a, b in zip(points[output], mesh.points[index]))
        per_part.append({output for _, output in mapping["source_node_map"]})
    if policy == "independent":
        assert not per_part[0] & per_part[1]
        assert report["interface_checks"]["shared_surface_count"] == 0
    else:
        assert per_part[0] & per_part[1]
        assert report["interface_checks"]["shared_surface_count"] == 1
    # The committed complete preparation is reused; the new Tet fill is still
    # independently audited, and the saved input boundary never gets regenerated.
    relocated = original_shapes / "relocated-again"
    moved.rename(relocated)
    second = generate_hybrid_from_netgen_boundary(relocated, original_shapes / "output",
        core_size=100., allow_tet_fallback=True, interface_policy=policy, timeout=40.)
    assert second.report["boundary_reuse"]["prepared_checkpoint_reused"]
    assert Counter(cell.element_type for cell in second.native.elements) == Counter(
        cell.element_type for cell in candidate.native.elements)


def test_preparation_signature_ignores_input_locations_but_not_contents_or_settings():
    from copy import deepcopy
    from caelab_prep.application.netgen_hybrid import _preparation_signature
    request = {"core_size": 3., "tet_size": 3., "timeout": 180., "interface_policy": "independent",
        "original_input_paths": ["/old/source.step"],
        "boundary_input_files": [{"role": "cad", "path": "/old/source.step", "sha256": "a" * 64}],
        "boundary_input_sha256": {"source.step": "a" * 64}}
    first = _preparation_signature(request, {"code.py": "code-a"})
    relocated = deepcopy(request)
    relocated["original_input_paths"] = ["/new/source.step"]
    relocated["boundary_input_files"][0]["path"] = "/new/source.step"
    relocated["timeout"] = 400.
    assert _preparation_signature(relocated, {"code.py": "code-a"}) == first
    for key, value in (("core_size", 2.), ("interface_policy", "conformal"),
                       ("boundary_input_sha256", {"source.step": "b" * 64})):
        changed = deepcopy(relocated)
        changed[key] = value
        assert _preparation_signature(changed, {"code.py": "code-a"}) != first
    assert _preparation_signature(relocated, {"code.py": "code-b"}) != first


def test_original_solid_classifier_excludes_void_and_boundary_by_clearance(original_shapes):
    python, env, _ = netgen_runtime()
    env["PYTHONPATH"] = os.pathsep.join((str(Path(__file__).parents[1] / "src"), env.get("PYTHONPATH", "")))
    script = '''import json
from types import SimpleNamespace
from netgen.occ import Box,Pnt,OCCGeometry,Vertex
from caelab_prep.adapters.netgen_hybrid_geometry import NetgenGeometry
shape=Box(Pnt(0,0,0),Pnt(2,2,2))-Box(Pnt(.5,.5,.5),Pnt(1.5,1.5,1.5))
geometry=NetgenGeometry(SimpleNamespace(complete=OCCGeometry(shape)))
points=[(.25,1,1),(1,1,1),(3,1,1),(0,1,1)]
inside=[geometry.isInside(3,1,p) for p in points]
distances=[min(float(face.Distance(Vertex(Pnt(*p)))) for face in geometry.faces.values()) for p in points]
assert inside==[True,False,False,True]
assert distances==[.25,.5,1.,0.]
print(json.dumps({'inside':inside,'face_clearance':distances,'solid_count':len(geometry.solids)}))
'''
    result = subprocess.run([python, "-c", script], env=env, check=True, capture_output=True, text=True, timeout=20)
    assert json.loads(result.stdout.strip().splitlines()[-1])["inside"] == [True, False, False, True]


@pytest.mark.parametrize("adaptive", [False, True])
def test_original_solid_classifier_builds_real_hex_pyramid_tet_cores(original_shapes, adaptive):
    mesh = mesh_cad(original_shapes / "thick.brep", size=1.5, dimension=2, threads=1, timeout=30)
    package = CadMeshArchive(mesh).save(original_shapes)
    candidate = generate_hybrid_from_netgen_boundary(package, original_shapes / "mixed", core_size=1.,
        interface_policy="independent", adaptive_core=adaptive, timeout=40.)
    assert {cell.element_type for cell in candidate.native.elements} == {4, 5, 7}
    assert candidate.report["boundary_reuse"]["tet_size"] == 1.
    assert json.loads((candidate.report_path.parent / "request.json").read_text())["tet_size"] == 1.
    assert len(candidate.native.parts) == 2
    assert all(part["fallback_reason"] is None and part["core_audit"]["core_voxels"] > 0
               for part in candidate.report["parts"].values())
    assert sum(part["mesh_volume"] for part in candidate.report["parts"].values()) == pytest.approx(432.)


@pytest.mark.parametrize("mutation", ["face_labels", "ownership", "version", "coordinate"])
def test_reuse_refuses_boundary_that_does_not_match_original_cad(original_shapes, mutation):
    mesh, package = package_for(original_shapes / "independent.brep", original_shapes)
    if mutation == "ownership":
        mesh.report["cad_bodies"]["solid:0"]["index"] = 1
    elif mutation == "version":
        mesh.report["netgen_version"] = "unrecorded-other-importer"
    elif mutation == "coordinate":
        mesh.points[0] += np.array([.02, .03, .04])
    else:
        mesh.face_ids[:] = np.where(mesh.face_ids == 0, 1, np.where(mesh.face_ids == 1, 0, mesh.face_ids))
    bad = CadMeshArchive(mesh).save(original_shapes)
    with pytest.raises(PrepError, match="original|ownership|version"):
        generate_hybrid_from_netgen_boundary(bad, original_shapes / "output", core_size=100.,
            allow_tet_fallback=True, interface_policy="independent", timeout=40.)
    assert not list((original_shapes / "output").glob("hybrid-*"))


def test_reuse_rejects_incompatible_original_interface_policy(original_shapes):
    _, independent = package_for(original_shapes / "independent.brep", original_shapes)
    with pytest.raises(PrepError, match="touch without shared"):
        generate_hybrid_from_netgen_boundary(independent, original_shapes / "out-a", core_size=100.,
            allow_tet_fallback=True, interface_policy="conformal")
    _, conformal = package_for(original_shapes / "conformal.brep", original_shapes)
    with pytest.raises(PrepError, match="already share"):
        generate_hybrid_from_netgen_boundary(conformal, original_shapes / "out-b", core_size=100.,
            allow_tet_fallback=True, interface_policy="independent")


def native_probe(directory, script, *arguments):
    python, env, _ = netgen_runtime()
    env["PYTHONPATH"] = os.pathsep.join((str(Path(__file__).parents[1] / "src"), env.get("PYTHONPATH", "")))
    result = subprocess.run([python, "-c", script, *map(str, arguments)], env=env, check=True,
                            text=True, capture_output=True, timeout=30)
    (directory / "native-probe.json").write_text(result.stdout.strip().splitlines()[-1])
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_clearance_first_preserves_exact_core_and_reduces_native_classification(original_shapes):
    mesh = mesh_cad(original_shapes / "thick.brep", size=1.5, dimension=2, threads=1, timeout=30)
    package = CadMeshArchive(mesh).save(original_shapes)
    result = native_probe(original_shapes, '''import json,sys
from pathlib import Path
from caelab_prep.reconstruction.cad_mesh_archive import CadMeshArchive
from caelab_prep.reconstruction.cad_mesh_pipeline import CadTopology
from caelab_prep.adapters.netgen_hybrid_geometry import verify_ownership,read_boundaries
from caelab_prep.adapters.hybrid_hex_core_worker import prepare_solid
m=CadMeshArchive.load(sys.argv[1]).mesh
t=CadTopology({'path':m.report['source_path'],'dimension':3})
model=verify_ownership(m,t,'independent')
r={'core_size':1.,'safety_margin':0.,'relative_volume_tolerance':.03,'allow_tet_fallback':False}
parts,_=read_boundaries(m,t,model,'independent',r,lambda *a,**kw:None)
inside=model.isInside; count=[0]
def tracked(*a):count[0]+=1;return inside(*a)
model.isInside=tracked
model.core_clearance_before_inside=False
old=prepare_solid(model,parts[0],r);before=count[0];count[0]=0
model.core_clearance_before_inside=True
new=prepare_solid(model,parts[0],r);after=count[0]
assert old==new and after<before
print(json.dumps({'old_classifications':before,'new_classifications':after,'exact_prepared_equality':old==new,'hexes':len(new['cells'][5])}))
''', package)
    assert result["exact_prepared_equality"] and result["new_classifications"] < result["old_classifications"]


def test_completed_boundary_and_first_core_survive_interrupted_second_core(original_shapes):
    _, package = package_for(original_shapes / "independent.brep", original_shapes)
    run = original_shapes / "first-run"
    run.mkdir()
    cache = original_shapes / "cache"
    request = dict(length_unit="mm", interface_policy="independent", prepared_cache=str(cache),
        preparation_signature="isolated-native-checkpoint-fixture", core_size=100.,
        safety_margin=0., relative_volume_tolerance=.03, allow_tet_fallback=True)
    settings = original_shapes / "settings.json"
    settings.write_text(json.dumps(request))
    first = native_probe(original_shapes, '''import json,sys
from pathlib import Path
from caelab_prep.adapters import hybrid_hex_core_worker as core
from caelab_prep.adapters.netgen_hybrid_worker import prepare
original=core.prepare_solid
def interrupt(model,skin,request):
 if skin[0]==2:raise RuntimeError('interrupted before second core')
 return original(model,skin,request)
core.prepare_solid=interrupt
try:prepare(Path(sys.argv[1]),Path(sys.argv[2]),json.loads(Path(sys.argv[3]).read_text()))
except RuntimeError as error:assert str(error)=='interrupted before second core'
else:raise AssertionError('Expected interruption')
print(json.dumps({'interrupted':True}))
''', package, run, settings)
    assert first["interrupted"]
    assert len(list(cache.glob("boundary-complete-*"))) == len(list(cache.glob("core-1-complete-*"))) == 1
    assert not list(cache.glob("prepared-complete-*"))
    again = original_shapes / "second-run"
    again.mkdir()
    second = native_probe(original_shapes, '''import json,sys
from pathlib import Path
from caelab_prep.adapters import hybrid_hex_core_worker as core, netgen_hybrid_geometry as geometry
from caelab_prep.adapters.netgen_hybrid_worker import prepare
def forbidden(*a,**kw):raise AssertionError('Completed boundary must not be recomputed')
geometry.read_boundaries=forbidden
original=core.prepare_solid
def remaining(model,skin,request):
 assert skin[0]==2,'Completed first core must not be recomputed'
 return original(model,skin,request)
core.prepare_solid=remaining
result=prepare(Path(sys.argv[1]),Path(sys.argv[2]),json.loads(Path(sys.argv[3]).read_text()))
print(json.dumps(result))
''', package, again, settings)
    assert second["boundary_reused"] and second["reused_core_solids"] == [1]
    assert len(list(cache.glob("prepared-complete-*"))) == 1
    record = json.loads((Path(second["prepared"]) / "prepared.json").read_text())
    assert record["contract"]["runtime"]["cache_reusable"]
    assert any("tkbrep" in f["name"].lower() for f in record["contract"]["runtime"]["native_libraries"])


def test_native_build_or_source_contract_change_invalidates_completed_checkpoint(tmp_path):
    from caelab_prep.adapters.netgen_hybrid_checkpoint import find_checkpoint, publish_checkpoint
    stage = tmp_path / "staging"
    stage.mkdir()
    (stage / "part.json").write_text("immutable prepared result")
    contract = {"signature": "source-and-CadTopology-code", "runtime": {"cache_reusable": True,
                "native_libraries": [{"name": "libTKBRep.so", "sha256": "native-build-one"}]}}
    publish_checkpoint(stage, tmp_path, "core-1", "core.json", contract, {"status": "certified_solid_core_only"})
    assert find_checkpoint(tmp_path, "core-1", "core.json", contract)
    changed = json.loads(json.dumps(contract))
    changed["runtime"]["native_libraries"][0]["sha256"] = "same-version-other-native-build"
    assert find_checkpoint(tmp_path, "core-1", "core.json", changed) is None
    changed = {**contract, "signature": "changed-source-or-CadTopology-code"}
    assert find_checkpoint(tmp_path, "core-1", "core.json", changed) is None
