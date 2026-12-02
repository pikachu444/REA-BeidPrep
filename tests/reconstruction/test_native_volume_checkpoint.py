"""Fail before native decode on incompatible/incomplete optimizer checkpoints."""
from dataclasses import asdict
import json
from pathlib import Path
import zipfile

import pytest
from caelab_prep.reconstruction import native_volume_checkpoint as checkpoint


class NativeMesh:
    decoded = 0
    def ExportVolumeOptimizerState(self): return b'exact-original-local-h'
    @staticmethod
    def ImportVolumeOptimizerState(payload):
        NativeMesh.decoded += 1
        assert payload == b'exact-original-local-h'
        return NativeMesh()
    def VolumeOptimizerStateInfo(self):
        return {'local_h_slots': [0, 1, None, 0], 'locked_points': [5], 'global_h': .45}


@pytest.fixture
def compatible(monkeypatch):
    from types import SimpleNamespace
    NativeMesh.decoded = 0
    monkeypatch.setattr(checkpoint, '_native', lambda: SimpleNamespace(Mesh=NativeMesh))
    monkeypatch.setattr(checkpoint, 'runtime_binding', lambda: {'binary_sha256': 'original'})


def rewrite(path, mutate_manifest=None, mutate_state=None):
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read('manifest.json'))
        state = archive.read('state.bin')
    if mutate_manifest: mutate_manifest(manifest)
    if mutate_state: state = mutate_state(state)
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('manifest.json', json.dumps(manifest))
        archive.writestr('state.bin', state)


@pytest.mark.parametrize('case', ['runtime', 'recipe', 'version', 'phase', 'checksum', 'truncated'])
def test_rejects_incompatible_state_before_decoding(tmp_path, compatible, case):
    path = tmp_path / 'pending.ngopt'
    checkpoint.save_volume_checkpoint(path, NativeMesh())
    before = NativeMesh.decoded
    changes = {
        'runtime': lambda m: m['runtime'].update(binary_sha256='different'),
        'recipe': lambda m: m['recipe'].update(nthreads=2),
        'version': lambda m: m.update(schema=22),
        'phase': lambda m: m.update(phase='mid_iteration'),
    }
    if case in changes: rewrite(path, changes[case])
    elif case == 'checksum': rewrite(path, mutate_state=lambda b: b'wrong'+b[5:])
    else: path.write_bytes(path.read_bytes()[:70])
    with pytest.raises(checkpoint.OptimizerCheckpointError):
        checkpoint.load_volume_checkpoint(path)
    assert NativeMesh.decoded == before


def test_expected_recipe_is_checked_before_decode(tmp_path, compatible):
    path = tmp_path / 'pending.ngopt'
    checkpoint.save_volume_checkpoint(path, NativeMesh())
    before = NativeMesh.decoded
    with pytest.raises(checkpoint.OptimizerCheckpointError, match='differs'):
        checkpoint.load_volume_checkpoint(path, expected_recipe=checkpoint.VolumeOptimizerRecipe(optsteps3d=4))
    assert NativeMesh.decoded == before


@pytest.mark.parametrize('failure', ['encode', 'verify', 'cancel'])
def test_failed_publication_keeps_previous_checkpoint(tmp_path, compatible, monkeypatch, failure):
    path = tmp_path / 'state.ngopt'
    path.write_bytes(b'previous-complete-checkpoint')
    def fail(*args, **kwargs): raise InterruptedError('injected interruption')
    if failure == 'encode': monkeypatch.setattr(NativeMesh, 'ExportVolumeOptimizerState', fail)
    if failure == 'verify': monkeypatch.setattr(checkpoint, 'load_volume_checkpoint', fail)
    calls = 0
    def cancelled():
        nonlocal calls
        calls += 1
        return failure == 'cancel' and calls == 3  # after verifying the temporary file
    with pytest.raises(InterruptedError):
        checkpoint.save_volume_checkpoint(path, NativeMesh(), cancelled=cancelled)
    assert path.read_bytes() == b'previous-complete-checkpoint'
    assert list(tmp_path.iterdir()) == [path]


def test_completed_checkpoint_cannot_repeat_call(tmp_path, compatible):
    path = tmp_path / 'complete.ngopt'
    checkpoint.save_volume_checkpoint(path, NativeMesh(), phase='after_call')
    restored = checkpoint.load_volume_checkpoint(path)
    with pytest.raises(checkpoint.OptimizerCheckpointError, match='no pending'):
        restored.run_pending()


@pytest.mark.parametrize('expectation', [
    {'expected_phase': 'after_call'},
    {'expected_provenance': {'source_sha256': 'different CAD source'}},
])
def test_mismatched_cad_job_cannot_decode_native_state(tmp_path, compatible, expectation):
    path = tmp_path / 'pending.ngopt'
    checkpoint.save_volume_checkpoint(path, NativeMesh(), provenance={'source_sha256': 'original CAD'})
    before = NativeMesh.decoded
    with pytest.raises(checkpoint.OptimizerCheckpointError):
        checkpoint.load_volume_checkpoint(path, **expectation)
    assert NativeMesh.decoded == before


def test_legacy_runtime_is_not_claimed_as_exact_checkpoint(monkeypatch):
    from types import SimpleNamespace
    import sys
    old = SimpleNamespace(Mesh=NativeMesh)
    occ = SimpleNamespace()
    monkeypatch.setitem(sys.modules, 'netgen', SimpleNamespace(meshing=old, occ=occ))
    monkeypatch.setitem(sys.modules, 'netgen.meshing', old)
    monkeypatch.setitem(sys.modules, 'netgen.occ', occ)
    with pytest.raises(checkpoint.OptimizerCheckpointError, match='lacks exact'):
        checkpoint._native()


@pytest.mark.parametrize('values', [{'optimize3d':'cmd'}, {'nthreads':2}, {'parallel_meshing':False},
                                   {'opterrpow':float('nan')}, {'optsteps3d':True}])
def test_unsupported_recipe_is_explicit(values):
    with pytest.raises(checkpoint.OptimizerCheckpointError):
        checkpoint.VolumeOptimizerRecipe(**values)


def test_loaded_state_cannot_launch_with_changed_native_mesh(tmp_path, compatible, monkeypatch):
    path = tmp_path / 'pending.ngopt'
    checkpoint.save_volume_checkpoint(path, NativeMesh())
    restored = checkpoint.load_volume_checkpoint(path)
    monkeypatch.setattr(restored.mesh, 'ExportVolumeOptimizerState', lambda: b'changed-node-or-local-h')
    with pytest.raises(checkpoint.OptimizerCheckpointError, match='state changed'):
        restored.run_pending()


def test_loaded_recipe_is_immutable(tmp_path, compatible):
    from dataclasses import FrozenInstanceError
    path = tmp_path / 'pending.ngopt'
    checkpoint.save_volume_checkpoint(path, NativeMesh())
    restored = checkpoint.load_volume_checkpoint(path)
    with pytest.raises(FrozenInstanceError):
        restored.recipe = checkpoint.VolumeOptimizerRecipe(optsteps3d=4)


def test_real_two_layer_checkpoint_in_a_fresh_process(tmp_path):
    import os
    import subprocess
    from caelab_prep.reconstruction.geometry_runtime import netgen_runtime
    root = os.environ.get('BEIDPREP_NETGEN_CHECKPOINT_ROOT')
    if not root:
        pytest.skip('Select a separately built checkpoint runtime with BEIDPREP_NETGEN_CHECKPOINT_ROOT.')
    root = Path(root)
    python, env, _ = netgen_runtime(python=str(root / '.venv/bin/python'),
                                    prefix=str(root / 'patched-install'), configured=False)
    source = Path(__file__).resolve().parents[2]
    env['PYTHONPATH'] = str(source / 'src') + os.pathsep + env.get('PYTHONPATH', '')
    env.update(OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1')
    result = subprocess.run([python, str(source / 'scripts/reconstruction/probe_native_volume_checkpoint.py'),
                             '--output', str(tmp_path)], env=env, capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((tmp_path / 'result.json').read_text())
    assert all(report['before_exact'].values()) and all(report['after_exact'].values())
    assert report['locked_interior_exact'] and report['free_interior_moved']
