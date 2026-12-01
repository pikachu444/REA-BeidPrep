"""The installer must not build a runtime with an unverified local patch."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest


def builder():
    path = Path(__file__).resolve().parents[2] / 'scripts/reconstruction/netgen-edge-parameters/build.py'
    spec = importlib.util.spec_from_file_location('netgen_patch_build', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_all_patches_are_verified_before_any_checkout_edit(tmp_path, monkeypatch):
    module = builder()
    monkeypatch.setattr(module, 'HERE', tmp_path)
    source = tmp_path / 'source'
    source.mkdir()
    (source / 'value.txt').write_text('original\n')
    patch = tmp_path / 'first.patch'
    patch.write_text('--- a/value.txt\n+++ b/value.txt\n@@ -1 +1 @@\n-original\n+changed\n')
    second = tmp_path / 'second.patch'
    second.write_text('corrupt independent patch')
    lock = {'independent_wrapper': {'path': patch.name, 'sha256': hashlib.sha256(patch.read_bytes()).hexdigest()},
            'independent_runtime_patches': [{'path': second.name, 'sha256': 'wrong'}]}
    with pytest.raises(RuntimeError, match='second.patch'):
        module.apply_independent_patches(source, lock)
    assert (source / 'value.txt').read_text() == 'original\n'


def test_runtime_patch_lock_matches_distributed_patch():
    module = builder()
    lock = json.loads((module.HERE / 'source-lock.json').read_text())
    assert any('triangulation' in row['path'] for row in lock['independent_runtime_patches'])
    for row in [lock['independent_wrapper'], *lock['independent_runtime_patches']]:
        assert hashlib.sha256((module.HERE / row['path']).read_bytes()).hexdigest() == row['sha256']


def test_portable_installer_includes_every_independent_patch():
    import runpy
    module = builder()
    assets = runpy.run_path(str(module.HERE / 'build_assets.py'))['resource_names']
    lock = json.loads((module.HERE / 'source-lock.json').read_text())
    names = assets(lock)
    assert all((module.HERE / name).is_file() for name in names)
    assert all(patch['path'] in names for patch in lock['independent_runtime_patches'])
    assert '0010-occt-face-triangulation-diagnostics.patch' in names
    future = dict(lock, independent_runtime_patches=lock['independent_runtime_patches'] +
                  [{'path': '0012-future.patch', 'sha256': 'unused'}])
    assert '0012-future.patch' in assets(future)
    with pytest.raises(ValueError, match='simple filename'):
        assets(dict(lock, independent_runtime_patches=[{'path': '../outside.patch'}]))
