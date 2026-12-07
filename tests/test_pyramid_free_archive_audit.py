"""Full package validation can omit the derived preview without losing checks."""
from hashlib import sha256
import json
import os
import shutil
import struct
import subprocess
import sys

import pytest

from test_pyramid_free_application import mixed_package
from test_pyramid_free_stream_application import streamed_package


@pytest.mark.parametrize("fixture_name", ["mixed_package", "streamed_package"])
def test_audit_only_preserves_existing_preview_and_performs_full_checks(
    fixture_name, request, tmp_path,
):
    from caelab_prep.adapters.pyramid_free_archive import inspect_package

    package = request.getfixturevalue(fixture_name)
    originals = {p.name: sha256(p.read_bytes()).hexdigest() for p in package.iterdir() if p.is_file()}
    output = tmp_path / "audit"
    output.mkdir()
    preview = output / "mesh.npz"
    preview.write_bytes(b"an existing preview belongs to the caller")
    result = inspect_package(package, output, audit_only=True)
    assert result["ok"] and result["audit"]["accepted"] and result["audit_only"]
    assert result["audit"]["cad_faces"] == 6
    assert result["audit"]["source_binding"]
    assert preview.read_bytes() == b"an existing preview belongs to the caller"
    assert {p.name for p in output.iterdir()} == {"mesh.npz"}
    assert {p.name: sha256(p.read_bytes()).hexdigest() for p in package.iterdir() if p.is_file()} == originals

    normal_output = tmp_path / "normal-preview"
    normal_output.mkdir()
    normal = inspect_package(package, normal_output)
    assert normal["ok"] and "audit_only" not in normal
    assert normal["audit"] == result["audit"]
    assert (normal_output / "mesh.npz").stat().st_size > 0


def test_audit_only_cli_creates_result_directory_without_a_preview(streamed_package, tmp_path):
    output = tmp_path / "new" / "audit"
    environment = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    log = tmp_path / "audit.log"
    with log.open("w") as stream:
        process = subprocess.run(
            [sys.executable, "-m", "caelab_prep.adapters.pyramid_free_archive",
             str(streamed_package), str(output), "--audit-only"],
            env=environment, stdout=stream, stderr=subprocess.STDOUT, timeout=45,
        )
    assert process.returncode == 0, log.read_text()[-4000:]
    result = json.loads((output / "result.json").read_text())
    assert result["ok"] and result["audit_only"] and result["audit"]["accepted"]
    assert {p.name for p in output.iterdir()} == {"result.json"}
    assert result["audit"]["relative_seed_mesh_volume_error"] < 1e-9


def test_audit_only_still_rejects_inverted_saved_cells(streamed_package, tmp_path):
    from caelab_prep.adapters.pyramid_free_archive import inspect_package
    from caelab_prep.adapters.pyramid_free_stream import Msh41Index

    package = tmp_path / "inverted"
    shutil.copytree(streamed_package, package)
    mesh = package / "mesh.msh"
    index = Msh41Index(mesh)
    block = next(b for b in index.element_blocks if b.kind == 4 and b.count)
    with mesh.open("r+b") as stream:
        stream.seek(block.offset + 8)
        nodes = list(struct.unpack(index.endian + "4Q", stream.read(32)))
        nodes[0], nodes[1] = nodes[1], nodes[0]
        stream.seek(block.offset + 8)
        stream.write(struct.pack(index.endian + "4Q", *nodes))
    report_path = package / "report.json"
    report = json.loads(report_path.read_text())
    report["mesh_sha256"] = sha256(mesh.read_bytes()).hexdigest()
    report_path.write_text(json.dumps(report))
    output = tmp_path / "rejected"
    output.mkdir()
    with pytest.raises(ValueError):
        inspect_package(package, output, audit_only=True)
    assert not (output / "mesh.npz").exists()
