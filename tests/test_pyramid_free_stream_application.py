"""Installed generation/reopen/export with bounded MSH processing."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import struct

import pytest

from caelab_prep.application.pyramid_free import (
    generate_pyramid_free_candidate, load_pyramid_free_candidate, write_calculix_include,
)
from caelab_prep.cae_core.errors import PrepError
from test_pyramid_free_application import mixed_package


@pytest.fixture(scope="module")
def streamed_package(mixed_package, tmp_path_factory):
    from caelab_prep.adapters.pyramid_free_worker import build
    output = tmp_path_factory.mktemp("stream-parent") / "candidate"
    report = build(mixed_package / "seed.msh", output,
                   reference_cad=mixed_package / "source.brep", storage_mode="stream")
    assert report["accepted"], report.get("error", report.get("failed"))
    assert report["storage_backend"] == "chunked_msh41"
    assert report["relative_seed_mesh_volume_error"] < 1e-12
    return output


def test_bound_msh_seed_streams_reopens_and_exports_every_family(streamed_package, tmp_path):
    candidate = load_pyramid_free_candidate(streamed_package)
    assert candidate.admissible and candidate.element_count > 1000
    assert candidate.audit["cad_faces"] == 6
    assert candidate.audit["boundary"]["original_cad_vertices_unchanged"]
    assert candidate.audit["source_binding"]["kind"] == "msh_source_sha256"
    path = write_calculix_include(candidate, tmp_path / "mesh.inp")
    text = path.read_text()
    assert all("TYPE=" + family in text for family in ("C3D4", "C3D8", "C3D6"))


def test_stream_reopen_reconstructs_seed_coordinates_instead_of_trusting_manifest(streamed_package, tmp_path):
    from caelab_prep.adapters.pyramid_free_stream import Msh41Index, coordinate_digest
    folder = tmp_path / "changed"
    shutil.copytree(streamed_package, folder)
    path = folder / "mesh.msh"
    index = Msh41Index(path)
    block = next(b for b in index.node_blocks if b.dimension == 1 and b.count)
    offset = block.offset + block.count * 8  # node tags followed by xyz values
    with path.open("r+b") as stream:
        stream.seek(offset)
        value, = struct.unpack(index.endian + "d", stream.read(8))
        stream.seek(offset)
        stream.write(struct.pack(index.endian + "d", value + 1e-6))
    report_path = folder / "report.json"
    report = json.loads(report_path.read_text())
    report["mesh_sha256"] = sha256(path.read_bytes()).hexdigest()
    # Even a changed producer expectation must not replace the saved seed.
    report["stream_manifest"]["expected_node_coordinates_sha256"] = coordinate_digest(Msh41Index(path).read_points()[0])
    report_path.write_text(json.dumps(report))
    with pytest.raises(PrepError, match="coordinates changed"):
        load_pyramid_free_candidate(folder)


def test_fresh_netgen_stream_uses_verified_private_preview_transfer(mixed_package, tmp_path, monkeypatch):
    interpreter = os.environ.get("REA_TEST_NETGEN_PYTHON")
    if not interpreter:
        pytest.skip("Stock Netgen interpreter not selected")
    import caelab_prep.application.pyramid_free as api
    def unexpected_duplicate_inspection(*args, **kwargs):
        raise AssertionError("Generation must reuse its already verified private transfer")
    with monkeypatch.context() as patch:
        patch.setattr(api, "load_pyramid_free_candidate", unexpected_duplicate_inspection)
        candidate = generate_pyramid_free_candidate(mixed_package / "source.brep", tmp_path,
            size_mm=1.5, netgen_python=Path(interpreter), storage_mode="stream", timeout=60)
    assert candidate.admissible and candidate.report["storage_backend"] == "chunked_msh41"
    reopened = load_pyramid_free_candidate(candidate.folder)
    assert reopened.element_count == candidate.element_count
    assert reopened.audit["quality"] == candidate.audit["quality"]
