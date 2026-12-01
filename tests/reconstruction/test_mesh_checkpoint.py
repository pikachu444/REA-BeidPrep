"""A fresh workspace can render saved observations without inventing a rerun."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import zipfile

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"scripts/reconstruction/{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


checkpoint = load_script("mesh_checkpoint")


@pytest.mark.parametrize("legacy", [False, True])
def test_continuation_restores_portable_files_without_rewriting_or_running(tmp_path, legacy):
    import hashlib
    files = {
        "candidate/source.step": b"original CAD bytes",
        "candidate/mesh.npz": b"preserved numerical arrays",
        "candidate/report.json": b'{"source":"/gone/old-host.step","seconds":76.63}',
        "diagnostic/native-crash.json": b'{"partial diagnostic":',
        "experimental/engine": b"preserved executable; never run during restore",
    }
    metadata = {
        "schema_version": 1, "state": "in_progress_recovery_checkpoint", "revision": 4,
        "published_checkpoint": "original-code", "notes": ["Partial is not approved"],
        "files": [{"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                  for name, data in files.items()],
    }
    if not legacy:
        metadata["schema"] = checkpoint.CONTINUATION_SCHEMA
    archive = tmp_path / "continuation.zip"
    with zipfile.ZipFile(archive, "w") as output:
        for name, data in files.items():
            output.writestr(name, data)
        output.writestr("checkpoint.json", json.dumps(metadata))
    assert checkpoint.inspect_archive(archive)["summary"]["files"] == len(files)
    destination = tmp_path / "different machine"
    result = checkpoint.restore(archive, destination)
    assert result["render_command"] is None and result["render_only_files"] is None
    assert result["notes"] == ["Partial is not approved"]
    assert not (destination / "render").exists()
    for name, data in files.items():
        assert (destination / "original" / name).read_bytes() == data
    with pytest.raises(ValueError, match="existing data"):
        checkpoint.restore(archive, destination)


def test_damaged_continuation_never_publishes_partial_restore(tmp_path):
    metadata = {"schema_version": 1, "state": "in_progress_recovery_checkpoint",
                "files": [{"path": "candidate/source.step", "bytes": 3, "sha256": "0"*64}]}
    archive = tmp_path / "damaged.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("checkpoint.json", json.dumps(metadata))
        output.writestr("candidate/source.step", b"CAD")
    with pytest.raises(ValueError, match="damaged"):
        checkpoint.restore(archive, tmp_path / "new")
    assert not (tmp_path / "new").exists()
    assert not list(tmp_path.glob(".checkpoint-restore-*"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    return path


@pytest.fixture
def observation(tmp_path):
    old = tmp_path / "old host"
    work = old / "surface"
    source = old / "input.step"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"public CAD")
    manifest = write(old / "manifest.json", {"models": [{"id": "part", "name": "Part", "path": str(source), "size_mm": 1.}]})
    metadata = {"started_utc": "2026-12-01T00:01:00Z", "platform": "original host", "repetitions": 1,
                "execution_context": {"python": "/old/runtime/python", "product_identity": "original-code"}}
    write(work / "run-metadata.json", metadata)
    for method in ("source", "tri"):
        npz = work / f"part--{method}.npz"
        np.savez_compressed(npz, points=np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]]),
                            triangles=np.array([[0, 1, 2]]), quads=np.empty((0, 4), int))
        row = {"model": "part", "method": method, "status": "generated", "npz_path": str(npz),
               "actual_source_path": str(source), "seconds": .123, "isolated_process_seconds": .5,
               "execution_signature": "unchanged-signature", "runtime_configuration": {"python": "/old/runtime/python"},
               "geometry": {"faces": 1, "solids": 0, "bbox_mm": [0, 0, 0, 1, 1, 0]}, "metrics": {"triangles": 1}}
        write(work / f"part--{method}.json", row)
    return old, work, manifest


def test_portable_restore_renders_after_old_host_is_deleted(observation, tmp_path):
    old, work, manifest = observation
    original = (work / "part--tri.json").read_bytes()
    original_metadata = (work / "run-metadata.json").read_bytes()
    archive = tmp_path / "checkpoint.zip"
    checkpoint.pack(archive, works=[("surface", work)], manifests=[manifest], include_inputs=True)
    shutil.rmtree(old)
    destination = tmp_path / "new host"
    restored = checkpoint.restore(archive, destination)
    assert (destination / "original/work/surface/part--tri.json").read_bytes() == original
    assert (destination / "render/work/surface/run-metadata.json").read_bytes() == original_metadata
    rows = [checkpoint.read_json(destination / f"render/work/surface/part--{method}.json") for method in ("source", "tri")]
    assert all(Path(row["npz_path"]).is_file() for row in rows)
    assert Path(rows[1]["actual_source_path"]).read_bytes() == b"public CAD"
    assert rows[1]["seconds"] == .123 and rows[1]["execution_signature"] == "unchanged-signature"
    assert rows[1]["runtime_configuration"]["python"] == "/old/runtime/python"
    report = load_script("complex_mesh_comparison")
    models = report.Model.read([destination / "render/manifests/000-manifest.json"])
    output = destination / "images"
    renderer = report.ComparisonRenderer(output)
    filename = renderer.render(models[0], rows, stage="Restored observation")
    assert (output / filename).stat().st_size > 1000
    assert "--render-only" in restored["render_command"]


def test_custom_campaign_does_not_invent_nine_option_requirements(observation, tmp_path):
    _, work, manifest = observation
    payload = json.loads(manifest.read_text())
    payload["models"][0]["expected_methods"] = ["source", "tri", "tet", "hybrid_assembly"]
    write(manifest, payload)
    archive = tmp_path / "assembly.zip"
    result = checkpoint.pack(archive, works=[("surface", work)], manifests=[manifest])
    assert result["missing_cases"] == [{"model": "part", "method": "tet"},
                                       {"model": "part", "method": "hybrid_assembly"}]
    assert result["expected_case_count"] == 4
    restored = checkpoint.restore(archive, tmp_path / "assembly-restored")
    assert restored["render_command"] is None
    assert restored["summary"]["render_profile"] == "custom"
    assert (tmp_path / "assembly-restored/render/work/surface/part--tri.npz").is_file()


def test_postfix_batch_stays_separate_after_portable_restore(observation, tmp_path):
    old, work, manifest = observation
    postfix = old / "postfix"
    write(postfix / "run-metadata.json", {"execution_context": {"product_identity": "fixed-code"}})
    write(postfix / "part--tri.json", {"model": "part", "method": "tri", "status": "failed",
                                     "isolated_process_seconds": .5, "execution_signature": "fixed"})
    archive = tmp_path / "separate.zip"
    checkpoint.pack(archive, works=[("original", work), ("fixed", postfix)], manifests=[manifest],
                    supplemental_labels=["fixed"])
    shutil.rmtree(old)
    restored = checkpoint.restore(archive, tmp_path / "restored")
    import shlex
    argv = shlex.split(restored["render_command"])
    assert Path(argv[argv.index("--work-directory") + 1]).parts[-2:] == ("work", "original")
    assert Path(argv[argv.index("--supplemental-work-directory") + 1]).parts[-2:] == ("work", "fixed")
    assert "--additional-work-directory" not in argv
    assert checkpoint.read_json(tmp_path / "restored/render/work/original/measurements.json")[1]["status"] == "generated"
    assert checkpoint.read_json(tmp_path / "restored/render/work/fixed/measurements.json")[0]["status"] == "failed"


def test_timeouts_are_complete_but_worker_partial_results_are_not(observation, tmp_path):
    _, work, manifest = observation
    for method, values in {
        "quad-dom": {"status": "timeout", "isolated_process_seconds": 180., "execution_signature": "sig"},
        "quad-only": {"status": "generated", "npz_path": "/missing/worker.npz"},
        "tet": {"status": "generated", "npz_path": "/missing/finalized.npz", "isolated_process_seconds": 1., "execution_signature": "sig"},
    }.items():
        write(work / f"part--{method}.json", {"model": "part", "method": method, **values})
    write(work / "part--quad-dom-structured.request.json", {"model": {"id": "part"}, "method": "quad-dom-structured"})
    hex_work = tmp_path / "hex"
    write(hex_work / "run-metadata.json", {"execution_settings": {"worker_python": "/original/python"}})
    write(hex_work / "part/prepared_hex/result.json", {"model": "part", "method": "prepared_hex", "status": "not_applicable",
                                                       "wall_seconds": .3, "returncode": 0})
    archive = tmp_path / "checkpoint.zip"
    result = checkpoint.pack(archive, works=[("surface", work), ("hex", hex_work)], manifests=[manifest])
    missing = {(r["model"], r["method"]) for r in result["missing_cases"]}
    assert ("part", "quad-dom") not in missing
    assert ("part", "prepared_hex") not in missing
    assert ("part", "quad-only") in missing and ("part", "tet") in missing
    assert result["states"] == {"complete": 4, "unfinished": 2, "missing_artifacts": 1}
    restored = tmp_path / "restored"
    checkpoint.restore(archive, restored)
    assert not (restored / "render/work/surface/part--quad-only.json").exists()
    assert not (restored / "render/work/surface/part--tet.json").exists()
    assert (restored / "original/work/surface/part--tet.json").is_file()
    assert checkpoint.read_json(restored / "render/work/hex/results.json")[0]["status"] == "not_applicable"


def test_relative_recorded_paths_are_relocated_without_rewriting_originals(observation, tmp_path, monkeypatch):
    old, work, manifest = observation
    path = work / "part--tri.json"
    row = checkpoint.read_json(path)
    row["npz_path"] = str(Path(row["npz_path"]).relative_to(tmp_path))
    write(path, row)
    before = path.read_bytes()
    monkeypatch.chdir(tmp_path)
    archive = tmp_path / "relative.zip"
    checkpoint.pack(archive, works=[("surface", work)], manifests=[manifest])
    shutil.rmtree(old)
    destination = tmp_path / "restored"
    result = checkpoint.restore(archive, destination)
    assert result["summary"]["states"] == {"complete": 2}
    assert (destination / "original/work/surface/part--tri.json").read_bytes() == before
    restored = checkpoint.read_json(destination / "render/work/surface/part--tri.json")
    assert Path(restored["npz_path"]).is_file()


def test_checkpoint_is_deterministic_bounded_and_replaced_atomically(observation, tmp_path):
    _, work, manifest = observation
    (work / "engine.so").write_bytes(b"not a result")
    (work / ".env").write_bytes(b"SECRET=private")
    archive = tmp_path / "checkpoint.zip"
    checkpoint.pack(archive, works=[("work", work)], manifests=[manifest])
    first = archive.read_bytes()
    checkpoint.pack(archive, works=[("work", work)], manifests=[manifest])
    assert archive.read_bytes() == first
    assert all(".env" not in entry["path"] and "engine.so" not in entry["path"] for entry in checkpoint.inspect_archive(archive)["files"])
    with pytest.raises(ValueError, match="limit"):
        checkpoint.pack(archive, works=[("work", work)], manifests=[manifest], max_bytes=1)
    assert archive.read_bytes() == first
    write(work / "part--tri.json", {"bad": float("nan")})
    with pytest.raises(ValueError, match="model or method"):
        checkpoint.pack(archive, works=[("work", work)], manifests=[manifest])
    assert archive.read_bytes() == first


def test_comparison_pack_syncs_with_writable_descriptor(observation, tmp_path, monkeypatch):
    _, work, manifest = observation
    fsync, calls = os.fsync, []
    def require_writable(fd):
        os.write(fd, b"")
        calls.append(fd)
        fsync(fd)
    monkeypatch.setattr(checkpoint.os, "fsync", require_writable)
    archive = tmp_path / "comparison.zip"
    checkpoint.pack(archive, works=[("work", work)], manifests=[manifest])
    assert calls and checkpoint.inspect_archive(archive)["schema"] == checkpoint.SCHEMA


def unsafe_zip(path, name):
    # ZipInfo rewrites backslashes while writing on Windows. Put the actual
    # malformed spelling in both ZIP headers after creating a same-size name.
    assert name.isascii()
    placeholder = "x" * len(name)
    with zipfile.ZipFile(path, "w") as output:
        output.writestr(placeholder, b"untrusted")
    data = path.read_bytes()
    assert data.count(placeholder.encode("ascii")) == 2
    malformed = data.replace(placeholder.encode("ascii"), name.encode("ascii"))
    assert malformed.count(name.encode("ascii")) == 2
    path.write_bytes(malformed)
    with zipfile.ZipFile(path) as stream:
        assert stream.infolist()[0].orig_filename == name


@pytest.mark.parametrize("name", ["../escape", "/absolute", "C:/windows", "work\\escape", "work/../escape", "work\x00hidden"])
def test_restore_rejects_traversal_before_writing(tmp_path, name):
    archive = tmp_path / "bad.zip"
    unsafe_zip(archive, name)
    with pytest.raises(ValueError, match="Unsafe archive"):
        checkpoint.restore(archive, tmp_path / "new")
    assert not (tmp_path / "new").exists()


def test_original_zip_name_is_checked_before_separator_normalization(tmp_path, monkeypatch):
    archive = tmp_path / "raw-backslash.zip"
    unsafe_zip(archive, "work\\escape")
    original_info = zipfile.ZipInfo
    class NormalizedInfo(original_info):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.filename = self.filename.replace("\\", "/")
    monkeypatch.setattr(checkpoint.zipfile, "ZipInfo", NormalizedInfo)
    with zipfile.ZipFile(archive) as stream:
        info = stream.infolist()[0]
        assert info.orig_filename == "work\\escape" and info.filename == "work/escape"
    with pytest.raises(ValueError, match="Unsafe archive"):
        checkpoint.restore(archive, tmp_path / "new")
    assert not (tmp_path / "new").exists() and not list(tmp_path.glob(".checkpoint-restore-*"))


def test_restore_catalog_uses_utf8_under_legacy_locale(observation, tmp_path, monkeypatch):
    _, _, manifest = observation
    report = load_script("complex_mesh_comparison")
    catalog_root = tmp_path / "catalog-root"
    (catalog_root / "docs").mkdir(parents=True)
    catalog = {"models": [{"id": "part", "author": "원본 저작자", "source_url": "example"}]}
    (catalog_root / "docs/complex-meshing-inputs.json").write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf8")
    payload = checkpoint.read_json(manifest)
    payload["models"][0].update(name="검증 부품", source_url="example")
    manifest.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf8")
    monkeypatch.setattr(report, "ROOT", catalog_root)
    read_text = Path.read_text
    def legacy_default(path, encoding=None, errors=None):
        return read_text(path, encoding=encoding or "cp1252", errors=errors)
    monkeypatch.setattr(Path, "read_text", legacy_default)
    model = report.Model.read([manifest])[0]
    assert model.data["name"] == "검증 부품" and model.data["author"] == "원본 저작자"


def test_restore_rejects_symlinks_and_metadata_path_injection(observation, tmp_path):
    _, work, manifest = observation
    archive = tmp_path / "link.zip"
    info = zipfile.ZipInfo("work/link")
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr(info, "../../escape")
    with pytest.raises(ValueError, match="regular"):
        checkpoint.restore(archive, tmp_path / "new")
    good = tmp_path / "good.zip"
    checkpoint.pack(good, works=[("surface", work)], manifests=[manifest])
    with zipfile.ZipFile(good) as source, zipfile.ZipFile(archive, "w") as target:
        for entry in source.infolist():
            data = source.read(entry.filename)
            if entry.filename == "checkpoint.json":
                value = json.loads(data)
                value["roots"][0]["prefix"] = "../../escape"
                data = checkpoint.json_bytes(value)
            target.writestr(entry, data)
    with pytest.raises(ValueError, match="root"):
        checkpoint.restore(archive, tmp_path / "new")


def test_restoring_does_not_overwrite_and_detects_damaged_payload(observation, tmp_path):
    _, work, manifest = observation
    archive = tmp_path / "good.zip"
    checkpoint.pack(archive, works=[("surface", work)], manifests=[manifest])
    existing = tmp_path / "existing"
    existing.mkdir()
    with pytest.raises(ValueError, match="new directory"):
        checkpoint.restore(archive, existing)
    damaged = tmp_path / "damaged.zip"
    with zipfile.ZipFile(archive) as source, zipfile.ZipFile(damaged, "w") as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename.endswith("part--tri.npz"):
                data = bytes([data[0] ^ 1]) + data[1:]
            target.writestr(info, data)
    with pytest.raises(ValueError, match="damaged"):
        checkpoint.restore(damaged, tmp_path / "new")
    assert not (tmp_path / "new").exists()
