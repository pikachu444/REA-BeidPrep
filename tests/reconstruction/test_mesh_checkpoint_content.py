"""Content deduplication preserves every logical file and refuses unsafe inputs."""
import hashlib
import importlib.util
import json
from pathlib import Path
import stat
import zipfile

import pytest


spec = importlib.util.spec_from_file_location("checkpoint_content_test", Path(__file__).parents[2] / "scripts/reconstruction/mesh_checkpoint.py")
checkpoint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checkpoint)


def v1(path, *, legacy=True, distinct=False):
    files = {"candidate/mesh.npz": (b"same numerical bytes" * 100, 0o640),
             "copied/mesh.npz": (b"same numerical bytes" * 100, 0o600),
             "diagnostic/run.py": (b"not automatically executed\n", 0o755),
             "empty.log": (b"", 0o400)}
    if distinct:
        files["copied/mesh.npz"] = (b"different numerical bytes" * 100, 0o600)
    metadata = {"schema_version": 1, "state": "in_progress_recovery_checkpoint", "revision": 7,
                "notes": ["Failure is preserved; not an accepted candidate"], "published_checkpoint": "historical",
                "files": [{"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                          for name, (data, _) in files.items()]}
    if not legacy:
        metadata["schema"] = checkpoint.CONTINUATION_SCHEMA
    raw = (json.dumps(metadata, indent=1) + "\n  ").encode()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, (data, mode) in {**files, "checkpoint.json": (raw, 0o600)}.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFREG | mode) << 16
            archive.writestr(info, data)
    return files, raw


def rewrite(path, *, index=None, payload=None, extra=None):
    with zipfile.ZipFile(path) as archive:
        files = [(info, archive.read(info)) for info in archive.infolist()]
    with zipfile.ZipFile(path, "w") as archive:
        for info, data in files:
            if info.filename == "checkpoint.json" and index:
                value = json.loads(data); index(value); data = checkpoint.json_bytes(value)
            if payload:
                data = payload(info.filename, data)
                if data is None:
                    continue
            archive.writestr(info, data)
        if extra:
            archive.writestr(*extra)


@pytest.mark.parametrize("legacy", [False, True])
def test_compact_roundtrip_keeps_original_index_modes_and_independent_aliases(tmp_path, legacy):
    source, packed = tmp_path / "source.zip", tmp_path / "v2.zip"
    files, original_index = v1(source, legacy=legacy)
    before = source.read_bytes()
    result = checkpoint.compact_continuation(source, packed)
    assert source.read_bytes() == before
    assert result["source_payload_files"] == 4 and result["files"] == 5 and result["unique_blobs"] == 4
    assert checkpoint.inspect_archive(packed)["summary"]["payload_hashes_verified"]
    recovered = tmp_path / "new workspace"
    restored = checkpoint.restore(packed, recovered)
    assert restored["render_command"] is None and not (recovered / "render").exists()
    for name, (data, mode) in {**files, "checkpoint.json": (original_index, 0o600)}.items():
        target = recovered / "original" / name
        assert target.read_bytes() == data and stat.S_IMODE(target.stat().st_mode) == mode
    a, b = [recovered / "original" / name for name in ("candidate/mesh.npz", "copied/mesh.npz")]
    assert a.stat().st_ino != b.stat().st_ino
    a.write_bytes(b"edited separately")
    assert b.read_bytes() == files["copied/mesh.npz"][0]
    copied = tmp_path / "v2-again.zip"
    assert checkpoint.compact_continuation(packed, copied)["already_compact"]
    assert copied.read_bytes() == packed.read_bytes()


def test_duplicate_corruption_is_not_hidden_by_the_first_valid_alias(tmp_path):
    source, output = tmp_path / "source.zip", tmp_path / "v2.zip"
    v1(source)
    rewrite(source, payload=lambda name, data: b"x" * len(data) if name == "copied/mesh.npz" else data)
    with pytest.raises(ValueError, match="damaged"):
        checkpoint.compact_continuation(source, output)
    assert not output.exists() and not list(tmp_path.glob(".checkpoint-compact-*"))


def test_every_v1_payload_slot_survives_when_no_blob_can_be_deduplicated(tmp_path, monkeypatch):
    source, packed = tmp_path / "source.zip", tmp_path / "v2.zip"
    v1(source, distinct=True)
    monkeypatch.setattr(checkpoint, "MAX_FILES", 4)
    assert checkpoint.inspect_archive(source)["summary"]["files"] == 4
    assert checkpoint.compact_continuation(source, packed)["unique_blobs"] == 5
    with zipfile.ZipFile(packed) as archive:
        assert len(archive.infolist()) == 6  # Four files, original index blob, v2 index.
    assert checkpoint.restore(packed, tmp_path / "restored")["summary"]["source_payload_files"] == 4
    monkeypatch.setattr(checkpoint, "MAX_FILES", 3)
    with pytest.raises(ValueError, match="too many"):
        checkpoint.inspect_archive(source)  # Existing v1 limit must not be relaxed.


def test_v2_index_has_room_for_mapping_without_relaxing_original_index_limit(tmp_path, monkeypatch):
    source, packed = tmp_path / "source.zip", tmp_path / "v2.zip"
    v1(source)
    with zipfile.ZipFile(source) as archive:
        old_size = archive.getinfo("checkpoint.json").file_size
    monkeypatch.setattr(checkpoint, "MAX_INDEX_BYTES", old_size)
    monkeypatch.setattr(checkpoint, "MAX_CONTENT_INDEX_BYTES", 64 * 1024)
    checkpoint.compact_continuation(source, packed)
    with zipfile.ZipFile(packed) as archive:
        new_size = archive.getinfo("checkpoint.json").file_size
    assert new_size > old_size
    assert checkpoint.inspect_archive(packed)["summary"]["source_payload_files"] == 4
    monkeypatch.setattr(checkpoint, "MAX_INDEX_BYTES", old_size - 1)
    with pytest.raises(ValueError, match="index is oversized"):
        checkpoint.inspect_archive(source)
    with pytest.raises(ValueError, match="original index"):
        checkpoint.inspect_archive(packed)
    monkeypatch.setattr(checkpoint, "MAX_INDEX_BYTES", old_size)
    monkeypatch.setattr(checkpoint, "MAX_CONTENT_INDEX_BYTES", new_size - 1)
    with pytest.raises(ValueError, match="index is missing or oversized"):
        checkpoint.inspect_archive(packed)


@pytest.mark.parametrize("damage", ["missing", "extra", "corrupt", "duplicate", "wrong_reference", "wrong_mode", "wrong_provenance", "content_swap", "duplicate_path", "traversal", "prefix_conflict", "symlink"])
def test_v2_invalid_payload_or_mapping_never_publishes_restore(tmp_path, damage):
    source, packed = tmp_path / "source.zip", tmp_path / "v2.zip"
    v1(source); checkpoint.compact_continuation(source, packed)
    with zipfile.ZipFile(packed) as archive:
        metadata = json.loads(archive.read("checkpoint.json"))
        blob = next(row["blob"] for row in metadata["files"] if row["path"] == "candidate/mesh.npz")
        blob_data = archive.read(blob)
    if damage == "missing":
        rewrite(packed, payload=lambda name, data: None if name == blob else data)
    elif damage == "extra":
        rewrite(packed, extra=("blobs/" + "f" * 64, b"unindexed"))
    elif damage == "corrupt":
        rewrite(packed, payload=lambda name, data: b"x" * len(data) if name == blob else data)
    elif damage == "duplicate":
        with pytest.warns(UserWarning, match="Duplicate"):
            rewrite(packed, extra=(blob, blob_data))
    elif damage == "symlink":
        with zipfile.ZipFile(packed) as archive:
            data = [(info, archive.read(info)) for info in archive.infolist()]
        with zipfile.ZipFile(packed, "w") as archive:
            for info, value in data:
                if info.filename == blob: info.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(info, value)
    else:
        def change(value):
            if damage == "wrong_reference": value["files"][0]["blob"] = "../outside"
            elif damage == "wrong_mode": value["files"][0]["mode"] = 0o4755
            elif damage == "wrong_provenance": value["notes"] = ["Incorrectly approved"]
            elif damage == "content_swap":
                other = next(row for row in value["files"] if row["path"] == "diagnostic/run.py")
                value["files"][0].update({key: other[key] for key in ("blob", "bytes", "sha256")})
            elif damage == "duplicate_path": value["files"][0]["path"] = value["files"][1]["path"]
            elif damage == "traversal": value["files"][0]["path"] = "../outside"
            elif damage == "prefix_conflict": value["files"][0]["path"] = "checkpoint.json/child"
        rewrite(packed, index=change)
    with pytest.raises(ValueError):
        checkpoint.restore(packed, tmp_path / "restore")
    assert not (tmp_path / "restore").exists() and not list(tmp_path.glob(".checkpoint-restore-*"))
    assert not (tmp_path / "outside").exists()


def test_logical_expansion_and_compressed_output_limits_are_independent(tmp_path):
    source, packed = tmp_path / "source.zip", tmp_path / "v2.zip"
    v1(source); checkpoint.compact_continuation(source, packed)
    with zipfile.ZipFile(packed) as archive:
        physical = sum(info.file_size for info in archive.infolist())
        index = json.loads(archive.read("checkpoint.json"))
        logical = sum(row["bytes"] for row in index["files"]) + archive.getinfo("checkpoint.json").file_size
    assert physical < logical
    with pytest.raises(ValueError, match="logical restored-size"):
        checkpoint.restore(packed, tmp_path / "bounded", max_bytes=physical)
    assert not (tmp_path / "bounded").exists()
    with pytest.raises(ValueError, match="compressed archive limit"):
        checkpoint.compact_continuation(source, tmp_path / "too-large.zip", max_archive_bytes=1)
    assert not (tmp_path / "too-large.zip").exists()
    with pytest.raises(ValueError, match="existing data"):
        checkpoint.compact_continuation(source, source)
    with pytest.raises(ValueError, match="existing data"):
        checkpoint.compact_continuation(source, packed)


def test_publication_race_keeps_existing_output_and_cleans_temp(tmp_path, monkeypatch):
    source, output = tmp_path / "source.zip", tmp_path / "v2.zip"
    v1(source)
    original = checkpoint.inspect_archive
    def inspect_then_publish(path, max_bytes):
        result = original(path, max_bytes)
        if Path(path) != source:
            output.write_bytes(b"another completed archive")
        return result
    monkeypatch.setattr(checkpoint, "inspect_archive", inspect_then_publish)
    with pytest.raises(FileExistsError):
        checkpoint.compact_continuation(source, output)
    assert output.read_bytes() == b"another completed archive"
    assert not list(tmp_path.glob(".checkpoint-compact-*"))


def test_damage_after_inspect_still_cannot_publish_partial_restore(tmp_path, monkeypatch):
    source, packed = tmp_path / "source.zip", tmp_path / "v2.zip"
    v1(source); checkpoint.compact_continuation(source, packed)
    original = checkpoint.inspect_archive
    def inspect_then_change(path, max_bytes):
        metadata = original(path, max_bytes)
        blob = next(row["blob"] for row in metadata["files"] if row["path"] == "diagnostic/run.py")
        rewrite(path, payload=lambda name, data: b"x" * len(data) if name == blob else data)
        return metadata
    monkeypatch.setattr(checkpoint, "inspect_archive", inspect_then_change)
    with pytest.raises(ValueError, match="damaged"):
        checkpoint.restore(packed, tmp_path / "restore")
    assert not (tmp_path / "restore").exists() and not list(tmp_path.glob(".checkpoint-restore-*"))
