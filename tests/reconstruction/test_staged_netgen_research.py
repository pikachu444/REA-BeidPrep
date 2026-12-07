"""Bounds and checkpoint integrity for the independently resumable research CLI."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import signal
import subprocess
import time
from types import SimpleNamespace

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / 'scripts/research/staged_netgen_seed.py'
SPEC = importlib.util.spec_from_file_location('staged_netgen_research', SCRIPT)
staged = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(staged)


def checkpoint(tmp_path):
    source, native = tmp_path/'source.step', tmp_path/'surface.vol.gz'
    source.write_bytes(b'original CAD bytes')
    native.write_bytes(b'completed native checkpoint bytes')
    options = dict(maxh=10., grading=.3, curvaturesafety=2, segmentsperedge=1,
                   quad_dominated=False, blockfill=True)
    record = dict(source_sha256=staged.digest(source), native_sha256=staged.digest(native),
                  options=options, completed_step=4, cad_domain_selection={})
    staged.atomic_json(native.with_name(native.name+'.json'), record)
    return source, native, options, record


def test_resume_checks_original_cad_and_actual_native_bytes(tmp_path):
    source, native, options, record = checkpoint(tmp_path)
    assert staged.resume_record(native, staged.digest(source), options) == record
    source.write_bytes(b'different CAD bytes')
    with pytest.raises(ValueError, match='source or bytes'):
        staged.resume_record(native, staged.digest(source), options)
    native.write_bytes(b'damaged completed checkpoint bytes')
    with pytest.raises(ValueError, match='source or bytes'):
        staged.resume_record(native, record['source_sha256'], options)


def test_resume_rejects_changed_resolution_but_allows_recorded_blockfill_comparison(tmp_path):
    source, native, options, _ = checkpoint(tmp_path)
    with pytest.raises(ValueError, match='settings changed'):
        staged.resume_record(native, staged.digest(source), dict(options, maxh=11.))
    assert staged.resume_record(native, staged.digest(source), dict(options, blockfill=False))['completed_step'] == 4


@pytest.mark.parametrize('invalid', (True, 3.5, 0, 7))
def test_checkpoint_cannot_claim_an_unknown_completed_native_stage(tmp_path, invalid):
    source, native, options, record = checkpoint(tmp_path)
    record['completed_step'] = invalid
    staged.atomic_json(native.with_name(native.name+'.json'), record)
    with pytest.raises(ValueError, match='stage is invalid'):
        staged.resume_record(native, staged.digest(source), options)


def test_resume_never_skips_an_uncompleted_native_stage():
    assert staged.remaining_steps('all', 3) == [4, 5, 6]
    assert staged.remaining_steps('surface', 3) == [4]
    assert staged.remaining_steps('volume', 4) == [5]
    assert staged.remaining_steps('optimize', 5) == [6]
    for phase, completed in [('volume', 0), ('volume', 3), ('optimize', 4), ('volume', 5), ('surface', 4)]:
        with pytest.raises(ValueError, match='does not continue'):
            staged.remaining_steps(phase, completed)


@pytest.mark.skipif(os.name != 'posix', reason='This research supervisor uses POSIX process limits')
def test_native_worker_receives_memory_and_single_thread_limits(tmp_path):
    args = SimpleNamespace(output=tmp_path, active=None, seconds=5.)
    code = ('import os,resource,json; print(json.dumps({"limit":resource.getrlimit(resource.RLIMIT_AS),'
            '"threads":{k:os.environ[k] for k in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS")}}))')
    assert staged.supervise(args, [sys.executable, '-c', code]) == 0
    actual = json.loads((tmp_path/'native.log').read_text())
    assert actual['limit'] == [3*1024**3, 3*1024**3]
    assert set(actual['threads'].values()) == {'1'}
    assert json.loads((tmp_path/'ACTIVE.json').read_text())['pid'] is None


@pytest.mark.skipif(os.name != 'posix', reason='This research supervisor uses POSIX process limits')
def test_wall_budget_stops_worker_and_retains_a_resumable_status(tmp_path):
    args = SimpleNamespace(output=tmp_path, active=None, seconds=.1)
    started = time.monotonic()
    assert staged.supervise(args, [sys.executable, '-c', 'import time; time.sleep(10)']) == 124
    assert time.monotonic()-started < 3
    status = json.loads((tmp_path/'run.json').read_text())
    assert status['stage'] == 'timed_out' and status['pid'] is None
    assert status['returncode'] < 0
    assert 'checkpoint' in status and 'next_step' in status


@pytest.mark.skipif(os.name != 'posix', reason='The worker uses POSIX real-time alarms')
def test_native_worker_own_alarm_does_not_need_a_supervisor():
    code = (f'import sys;sys.path.insert(0,{str(SCRIPT.parent)!r});'
            'from staged_netgen_seed import arm_native_limits;'
            'arm_native_limits(.1);import time;time.sleep(10)')
    started = time.monotonic()
    worker = subprocess.run([sys.executable, '-c', code], timeout=3, check=False)
    assert worker.returncode == -signal.SIGALRM
    assert time.monotonic()-started < 3


@pytest.mark.skipif(os.name != 'posix', reason='The supervisor handles POSIX process groups')
def test_external_sigterm_stops_the_worker_group_and_records_interruption(tmp_path):
    code = (f'import sys;sys.path.insert(0,{str(SCRIPT.parent)!r});'
            'from staged_netgen_seed import supervise;from pathlib import Path;from types import SimpleNamespace;'
            f'args=SimpleNamespace(output=Path({str(tmp_path)!r}),active=None,seconds=30.);'
            'raise SystemExit(supervise(args,[sys.executable,"-c","import time;time.sleep(20)"]))')
    supervisor = subprocess.Popen([sys.executable, '-c', code])
    try:
        deadline = time.monotonic()+3
        while not (tmp_path/'ACTIVE.json').exists() and time.monotonic() < deadline:
            time.sleep(.01)
        active = json.loads((tmp_path/'ACTIVE.json').read_text())
        os.kill(supervisor.pid, signal.SIGTERM)
        supervisor.wait(timeout=3)
        status = json.loads((tmp_path/'run.json').read_text())
        assert status['stage'] == 'interrupted' and status['external_signal'] == signal.SIGTERM
        assert status['pid'] is None
        with pytest.raises(ProcessLookupError):
            os.kill(active['pid'], 0)
    finally:
        if supervisor.poll() is None:
            supervisor.kill()
            supervisor.wait()


@pytest.mark.parametrize('filename', ('native.log', 'surface.vol.gz', 'surface.npz', 'report.json.pending'))
def test_existing_log_or_completed_checkpoint_is_never_overwritten(tmp_path, filename):
    previous = tmp_path/filename
    previous.write_bytes(b'preserved previous work')
    with pytest.raises(ValueError, match='new empty output'):
        staged.require_fresh_output(tmp_path)
    assert previous.read_bytes() == b'preserved previous work'


def test_worker_allows_only_its_new_supervisor_log_and_live_status(tmp_path):
    for filename in ('native.log', 'ACTIVE.json', 'ACTIVE.json.pending'):
        (tmp_path/filename).write_bytes(b'live supervisor data')
    staged.require_fresh_output(tmp_path, native_worker=True)
    (tmp_path/'surface.npz').write_bytes(b'completed checkpoint')
    with pytest.raises(ValueError, match='new empty output'):
        staged.require_fresh_output(tmp_path, native_worker=True)


def test_applied_curve_plan_survives_two_source_bound_native_checkpoints(tmp_path):
    source, native, options, record = checkpoint(tmp_path)
    plan = dict(source_binding={'cad_sha256': staged.digest(source)}, global_maxh=10.,
                cad_domain_selection={}, edge_size_bounds={'2': .4}, geometry_modified=False)
    record['seed_retry_plan'] = plan
    staged.atomic_json(native.with_name(native.name+'.json'), record)
    for name, step in [('volume', 5), ('optimized', 6)]:
        resumed = staged.resume_record(native, staged.digest(source), options)
        native = tmp_path/(name+'.vol.gz')
        native.write_bytes(('completed '+name).encode())
        staged.checkpoint_metadata(native, source_hash=staged.digest(source), step=step,
                                   options=options, domain={}, previous=resumed)
        saved = staged.resume_record(native, staged.digest(source), options)
        assert saved['seed_retry_plan'] == plan
        assert saved['completed_step'] == step
        assert saved['native_sha256'] == staged.digest(native)
    # A caller cannot mutate the validated, retained history through an alias.
    copied = staged.retained_retry_plan(saved)
    copied['edge_size_bounds']['2'] = 100
    assert saved['seed_retry_plan']['edge_size_bounds']['2'] == .4


@pytest.mark.parametrize('plan, reason', [
    ([], 'finite JSON object'),
    ({'edge_size_bounds': {'2': float('nan')}}, 'finite JSON object'),
    ({'source_binding': {'cad_sha256': 'another CAD'}}, 'another original CAD'),
    ({'global_maxh': 20.}, 'global size changed'),
    ({'maximum_size': 20.}, 'global size changed'),
    ({'user_maximum_size': 20.}, 'global size changed'),
    ({'cad_domain_selection': {'faces': [1, 0]}}, 'CAD entity map changed'),
])
def test_inconsistent_retry_history_is_rejected_before_native_resume(tmp_path, plan, reason):
    source, native, options, record = checkpoint(tmp_path)
    record['seed_retry_plan'] = plan
    # Deliberately write invalid JSON floats to verify the reader, not writer.
    native.with_name(native.name+'.json').write_text(json.dumps(record))
    with pytest.raises(ValueError, match=reason):
        staged.resume_record(native, staged.digest(source), options)


@pytest.mark.parametrize('changed, reason', [
    ({'source_hash':'another CAD'}, 'another original CAD'),
    ({'options':{'maxh':20.}}, 'settings changed'),
    ({'domain':{'faces':[1,0]}}, 'CAD entity map changed'),
])
def test_sparse_legacy_plan_cannot_be_attached_to_a_changed_checkpoint(tmp_path, changed, reason):
    source, native, options, record = checkpoint(tmp_path)
    record['seed_retry_plan'] = {'edge_size_bounds':{'2':.4}}
    target = tmp_path/'volume.vol.gz'
    target.write_bytes(b'completed volume')
    arguments = dict(source_hash=staged.digest(source), step=5, options=options, domain={}, previous=record)
    arguments.update(changed)
    with pytest.raises(ValueError, match=reason):
        staged.checkpoint_metadata(target, **arguments)
    assert not target.with_name(target.name+'.json').exists()


def test_checkpoint_history_preserves_the_explicit_blockfill_comparison_exception(tmp_path):
    source, native, options, record = checkpoint(tmp_path)
    record['seed_retry_plan'] = {'edge_size_bounds':{'2':.4}}
    target = tmp_path/'volume.vol.gz'
    target.write_bytes(b'completed volume')
    new = staged.checkpoint_metadata(target, source_hash=staged.digest(source), step=5,
                                    options=dict(options, blockfill=False), domain={}, previous=record)
    assert new['seed_retry_plan'] == record['seed_retry_plan']
    assert new['options']['blockfill'] is False
