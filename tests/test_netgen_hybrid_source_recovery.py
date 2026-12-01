"""Preserve source paths when reopening a completed saved-boundary result."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from caelab_prep.application.netgen_hybrid import (generate_hybrid_from_netgen_boundary,
                                                  read_saved_netgen_hybrid_candidate)
from caelab_prep.cae_core.errors import PrepError
from caelab_prep.reconstruction.cad_mesh_archive import CadMeshArchive
from test_netgen_hybrid_boundary import original_shapes, package_for


@pytest.fixture
def legacy_boundary_result(original_shapes):
    source = original_shapes / "independent.brep"
    _, package = package_for(source, original_shapes)
    current = generate_hybrid_from_netgen_boundary(package, original_shapes / "generated", core_size=100.,
        interface_policy="independent", allow_tet_fallback=True, timeout=40.)
    assert set(current.report["original_input_paths"]) >= {str(source), str(package / "source.brep")}
    legacy = original_shapes / "legacy-candidate"
    shutil.copytree(current.report_path.parent, legacy)
    report = json.loads((legacy / "report.json").read_text())
    request = json.loads((legacy / "request.json").read_text())
    for key in ("original_input_paths", "boundary_input_files", "boundary_input_sha256"):
        report.pop(key, None)
    for key in ("original_input_paths", "boundary_input_files"):
        request.pop(key, None)
    request["boundary_input_sha256"].pop("archive.json", None)
    (legacy / "request.json").write_text(json.dumps(request))
    report["assets"]["request"]["sha256"] = sha256((legacy / "request.json").read_bytes()).hexdigest()
    (legacy / "report.json").write_text(json.dumps(report))
    return source, package, current, legacy


def test_legacy_candidate_recovery_records_original_package_and_snapshot_without_remeshing(legacy_boundary_result, tmp_path):
    source, package, current, legacy = legacy_boundary_result
    original_bytes = {p.name: p.read_bytes() for p in legacy.iterdir() if p.is_file()}
    candidate = read_saved_netgen_hybrid_candidate(legacy / "report.json", tmp_path / "recovered", boundary_package=package)
    assert candidate.report_path.parent != legacy
    assert {p.name: p.read_bytes() for p in legacy.iterdir() if p.is_file()} == original_bytes
    assert candidate.native.nodes == current.native.nodes and candidate.native.elements == current.native.elements
    request = json.loads((candidate.report_path.parent / "request.json").read_text())
    report = candidate.report
    assert request["original_input_paths"] == report["original_input_paths"]
    assert {str(source), str(package / "source.brep"), str(package / "mesh.npz"),
            str(package / "report.json"), str(package / "archive.json")} <= set(request["original_input_paths"])
    assert {row["role"] for row in request["boundary_input_files"]} == {"cad", "report", "mesh", "manifest"}
    assert request["boundary_input_files"] == report["boundary_input_files"]
    assert report["boundary_reuse"]["protected_sources_recovered"]
    for row in request["boundary_input_files"]:
        assert row["sha256"] == request["boundary_input_sha256"][Path(row["path"]).name]
    moved = tmp_path / "moved"
    candidate.report_path.parent.rename(moved)
    snapshot = CadMeshArchive.load(moved / "boundary-input")
    assert snapshot.mesh.report["source_sha256"] == sha256(source.read_bytes()).hexdigest()
    assert request["boundary_snapshot_sha256"] == report["boundary_snapshot_sha256"]
    for name, expected in request["boundary_snapshot_sha256"].items():
        assert sha256((moved / "boundary-input" / name).read_bytes()).hexdigest() == expected
    source.unlink()
    shutil.rmtree(package)
    shutil.rmtree(legacy)
    shutil.rmtree(current.report_path.parent)
    reopened = read_saved_netgen_hybrid_candidate(moved / "report.json", tmp_path)
    assert reopened.native.nodes == candidate.native.nodes and reopened.native.elements == candidate.native.elements
    subprocess.run([sys.executable, "-c", '''import sys
from caelab_prep.application.netgen_hybrid import read_saved_netgen_hybrid_candidate
from caelab_prep.reconstruction.cad_mesh_archive import CadMeshArchive
from pathlib import Path
p=Path(sys.argv[1]); c=read_saved_netgen_hybrid_candidate(p/'report.json',p)
b=CadMeshArchive.load(p/'boundary-input')
assert len(c.native.parts)==b.mesh.report['solid_count']==2
''', str(moved)], check=True, capture_output=True, timeout=20)
    with (moved / "boundary-input" / "mesh.npz").open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(PrepError, match="captured boundary package"):
        read_saved_netgen_hybrid_candidate(moved / "report.json", tmp_path)


def test_legacy_without_boundary_snapshot_recovers_complete_selected_package(legacy_boundary_result, tmp_path):
    _, package, _, legacy = legacy_boundary_result
    shutil.rmtree(legacy / "boundary-input")
    candidate = read_saved_netgen_hybrid_candidate(legacy / "report.json", tmp_path / "recovered", boundary_package=package)
    snapshot = candidate.report_path.parent / "boundary-input"
    assert CadMeshArchive.load(snapshot).mesh.report["solid_count"] == 2
    for name in candidate.report["boundary_snapshot_sha256"]:
        assert (snapshot / name).read_bytes() == (package / name).read_bytes()


def test_legacy_candidate_requires_matching_boundary_package(legacy_boundary_result, tmp_path):
    _, package, _, legacy = legacy_boundary_result
    with pytest.raises(PrepError, match="Choose the saved boundary"):
        read_saved_netgen_hybrid_candidate(legacy / "report.json", tmp_path)
    wrong = tmp_path / "wrong"
    shutil.copytree(package, wrong)
    # A changed generation report cannot be attached to a historical result.
    (wrong / "archive.json").unlink()
    record = json.loads((wrong / "report.json").read_text())
    record["test_modified_record"] = True
    (wrong / "report.json").write_text(json.dumps(record))
    with pytest.raises(PrepError, match="not the one used"):
        read_saved_netgen_hybrid_candidate(legacy / "report.json", tmp_path, boundary_package=wrong)
    assert not list(tmp_path.glob("hybrid-recovered-*"))
