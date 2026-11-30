import io, json, zipfile
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.application import storage
from caelab_prep.reconstruction.files.beid import (
    BeidProject,
    read_beid,
    write_beid,
    _arrays,
)
from caelab_prep.reconstruction.files.project import save_beid, stage_beid


def test_preflight_above_previous_two_gib_ceiling_uses_actual_headroom(monkeypatch):
    # Header-only capacity test; no claim that a multi-GiB model was allocated.
    size = 3 * 1024**3
    archive = SimpleNamespace(
        infolist=lambda: [
            SimpleNamespace(file_size=size, filename="large", is_dir=lambda: False)
        ]
    )
    monkeypatch.setattr(storage, "available_memory", lambda: 4 * 1024**3)
    assert storage.preflight_archive(archive)["expanded_bytes"] == size
    monkeypatch.setattr(storage, "available_memory", lambda: 2 * 1024**3)
    with pytest.raises(ValueError, match="3,221,225,472.*2,147,483,648"):
        storage.preflight_archive(archive)


def test_actual_archive_above_previous_member_count_ceiling_roundtrips(tmp_path):
    members = {f"own/{i:05d}.bin": b"" for i in range(10005)}
    project = BeidProject(
        {"format": "beid", "version": "1.0", "name": "Many independent assets"},
        np.array([1]),
        np.zeros((1, 3)),
        {},
        members,
    )
    path = write_beid(project, tmp_path / "many.beid")
    assert read_beid(path).members == members
    storage.write_container(tmp_path / "many.caeprep", {"format": "own test"}, members)
    manifest, restored = storage.read_container(tmp_path / "many.caeprep")
    assert restored == members


def test_nested_npz_preflight_and_no_pickle_remain_active(monkeypatch):
    stream = io.BytesIO()
    np.savez_compressed(stream, ids=np.arange(1000), coords=np.zeros((1000, 3)))
    monkeypatch.setattr(storage, "available_memory", lambda: 2000)
    with pytest.raises(ValueError, match="Beid mesh arrays needs at least"):
        _arrays(stream.getvalue(), ("ids", "coords"))


def test_streamed_compression_buffers_and_failed_write_are_atomic(
    tmp_path, monkeypatch
):
    payload = b"abcdef" * (storage.CHUNK_BYTES // 2)
    sizes = []
    original = zipfile._ZipWriteFile.write

    def observed(stream, value):
        sizes.append(len(value))
        return original(stream, value)

    monkeypatch.setattr(zipfile._ZipWriteFile, "write", observed)
    target = tmp_path / "stream.caeprep"
    storage.write_container(target, {"name": "Own input"}, {"large.bin": payload})
    assert max(sizes) <= storage.CHUNK_BYTES
    assert storage.read_container(target)[1]["large.bin"] == payload
    before = target.read_bytes()

    def fail(*args, **kwargs):
        raise OSError("simulated disk full")

    monkeypatch.setattr(storage, "write_member", fail)
    with pytest.raises(OSError, match="disk full"):
        storage.write_container(target, {}, {"large.bin": payload})
    assert target.read_bytes() == before


def test_empty_working_beid_and_streamed_snapshot_roundtrip(tmp_path):
    session = PrepSession()
    session.new_document("Empty", {"mass": "Mg", "length": "mm", "time": "s"})
    path = tmp_path / "empty.beid"
    save_beid(session, path)
    restored = stage_beid(path)
    assert (
        restored.document.id == session.document.id
        and not restored.mesh_view()["node_ids"]
    )
    with zipfile.ZipFile(path) as archive:
        assert (
            archive.getinfo("caelab/document.caeprep").compress_type
            == zipfile.ZIP_STORED
        )
        assert archive.getinfo("mesh/nodes.npz").compress_type == zipfile.ZIP_STORED
