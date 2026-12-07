"""Real worker deadlines survive SDK stalls, exec and an abruptly lost owner."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import textwrap
import time

import pytest

from caelab_prep.reconstruction.worker_limits import (
    DEADLINE_ENV, MEMORY_ENV, with_worker_deadline,
)


ROOT = Path(__file__).resolve().parents[2]
POSIX = pytest.mark.skipif(os.name == 'nt', reason='POSIX timer and resource limits')


def environment(timeout, extra=None):
    env = dict(os.environ)
    env.pop(DEADLINE_ENV, None)
    env.pop(MEMORY_ENV, None)
    env['PYTHONPATH'] = os.pathsep.join((str(ROOT/'src'), env.get('PYTHONPATH', '')))
    env.update(extra or {})
    return with_worker_deadline(env, timeout)


def test_children_share_the_earlier_deadline_without_mutating_the_owner(monkeypatch):
    import caelab_prep.reconstruction.worker_limits as module
    monkeypatch.setattr(module.time, 'monotonic', lambda: 100.)
    original = {DEADLINE_ENV: '150.', 'unrelated': 'value'}
    assert with_worker_deadline(original, 200)[DEADLINE_ENV] == '150.0'
    assert with_worker_deadline(original, 5)[DEADLINE_ENV] == '105.0'
    assert with_worker_deadline(original, None) == original
    assert original == {DEADLINE_ENV: '150.', 'unrelated': 'value'}


@pytest.mark.parametrize('value', [0, -1, float('nan'), float('inf'), True])
def test_invalid_time_budget_is_rejected(value):
    with pytest.raises(ValueError):
        with_worker_deadline({}, value)


@pytest.mark.parametrize('value', ['0', '-1', 'nan', 'inf', 'broken'])
def test_invalid_inherited_deadline_is_rejected(value):
    with pytest.raises(ValueError):
        with_worker_deadline({DEADLINE_ENV: value}, 10.)


@POSIX
def test_self_deadline_survives_exec_without_a_supervising_timeout():
    code = """import os,sys
from caelab_prep.reconstruction.worker_limits import arm_worker_limits
arm_worker_limits()
os.execv(sys.executable,[sys.executable,'-c','import time; time.sleep(30)'])
"""
    start = time.monotonic()
    result = subprocess.run([sys.executable, '-c', code], env=environment(.35), timeout=5)
    assert result.returncode == -signal.SIGALRM
    assert time.monotonic()-start < 4


@POSIX
def test_stricter_existing_memory_limit_and_timer_are_preserved():
    code = """import json,resource,signal
from caelab_prep.reconstruction.worker_limits import arm_worker_limits
cap=256*1024**2
resource.setrlimit(resource.RLIMIT_AS,(cap,cap))
signal.setitimer(signal.ITIMER_REAL,.4)
arm_worker_limits()
print(json.dumps({'memory':resource.getrlimit(resource.RLIMIT_AS),'timer':signal.getitimer(signal.ITIMER_REAL)[0]}))
"""
    result = subprocess.run([sys.executable, '-c', code], env=environment(5, {MEMORY_ENV:'512'}),
                            capture_output=True, text=True, timeout=6)
    assert result.returncode == 0, result.stderr
    values = json.loads(result.stdout)
    assert values['memory'] == [256*1024**2]*2
    assert 0 < values['timer'] <= .4


@POSIX
@pytest.mark.parametrize('module', [
    'caelab_prep.adapters.pyramid_free_worker',
    'caelab_prep.adapters.pyramid_free_netgen',
    'caelab_prep.adapters.pyramid_free_archive',
    'scripts/reconstruction/pyramid_free_hybrid.py',
])
def test_entry_deadline_is_armed_before_a_blocked_native_sdk_import(tmp_path, module):
    marker = tmp_path/'native-import-started'
    code = "import os,time; from pathlib import Path; Path(os.environ['SDK_MARKER']).write_text('started'); time.sleep(30)\n"
    for name in ('gmsh.py', 'numpy.py'):
        (tmp_path/name).write_text(code)
    env = environment(.75, {'SDK_MARKER':str(marker)})
    env['PYTHONPATH'] = str(tmp_path)+os.pathsep+env['PYTHONPATH']
    command = [sys.executable, module] if module.endswith('.py') else [sys.executable, '-m', module]
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, timeout=6)
    assert marker.exists(), result.stderr.decode(errors='replace')
    assert result.returncode == -signal.SIGALRM


@POSIX
@pytest.mark.parametrize('module', [
    'caelab_prep.adapters.pyramid_free_worker',
    'caelab_prep.adapters.pyramid_free_netgen',
    'caelab_prep.adapters.pyramid_free_archive',
])
def test_importing_an_adapter_in_the_host_does_not_arm_worker_limits(tmp_path, module):
    for name in ('gmsh.py', 'numpy.py'):
        (tmp_path/name).write_text("raise RuntimeError('SDK import reached without worker limits')\n")
    code = """import importlib,resource,signal,sys
before=resource.getrlimit(resource.RLIMIT_AS)
try: importlib.import_module(sys.argv[1])
except RuntimeError as error: assert str(error)=='SDK import reached without worker limits'
else: raise AssertionError('SDK sentinel was not imported')
assert signal.getitimer(signal.ITIMER_REAL)==(0.,0.)
assert resource.getrlimit(resource.RLIMIT_AS)==before
"""
    env = environment(None, {DEADLINE_ENV:'1.', MEMORY_ENV:'8'})
    env['PYTHONPATH'] = str(tmp_path)+os.pathsep+env['PYTHONPATH']
    result = subprocess.run([sys.executable, '-c', code, module], env=env, capture_output=True, timeout=6)
    assert result.returncode == 0, result.stderr.decode(errors='replace')


@POSIX
def test_owned_process_reports_its_child_alarm_as_a_timeout():
    from caelab_prep.reconstruction.meshing_process import OwnedMeshingProcess
    command = [sys.executable, '-c',
               'from caelab_prep.reconstruction.worker_limits import arm_worker_limits; '
               'arm_worker_limits(); import time; time.sleep(30)']
    with pytest.raises(subprocess.TimeoutExpired):
        OwnedMeshingProcess(command, env=environment(.25), timeout=5).run()


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux orphan reaping proof')
def test_both_worker_generations_expire_after_the_owner_is_sigkilled(tmp_path):
    # An isolated subreaper prevents this test from leaving orphan zombies in
    # the test host. Each generation arms the inherited absolute deadline.
    worker = tmp_path/'worker.py'
    worker.write_text(textwrap.dedent('''\
        import os,subprocess,sys,time
        from pathlib import Path
        from caelab_prep.reconstruction.worker_limits import arm_worker_limits
        arm_worker_limits()
        root=Path(sys.argv[1]); level=int(sys.argv[2])
        pid_path=root/('pid'+str(level)); temporary=pid_path.with_suffix('.pending')
        temporary.write_text(str(os.getpid())); temporary.replace(pid_path)
        if level==1: subprocess.Popen([sys.executable,__file__,str(root),'2'])
        time.sleep(30)
    '''))
    supervisor = textwrap.dedent('''\
        import ctypes,json,os,signal,subprocess,sys,time
        from pathlib import Path
        root=Path(sys.argv[1]); worker=sys.argv[2]
        if ctypes.CDLL(None).prctl(36,1,0,0,0)!=0: raise RuntimeError('subreaper unavailable')
        launcher="import subprocess,sys,time; subprocess.Popen([sys.executable,sys.argv[1],sys.argv[2],'1']); time.sleep(30)"
        parent=subprocess.Popen([sys.executable,'-c',launcher,worker,str(root)],start_new_session=True)
        pids=[]
        try:
            deadline=time.monotonic()+4
            while not (root/'pid2').exists():
                if time.monotonic()>deadline: raise RuntimeError('children not ready')
                time.sleep(.01)
            pids=[int((root/('pid'+str(i))).read_text()) for i in (1,2)]
            parent.kill(); parent.wait(timeout=2)
            result={}
            while pids and time.monotonic()<deadline:
                for pid in pids[:]:
                    try: child,status=os.waitpid(pid,os.WNOHANG)
                    except ChildProcessError: continue  # Its worker parent is still alive.
                    if child:
                        result[str(pid)]=os.waitstatus_to_exitcode(status);pids.remove(pid)
                time.sleep(.01)
            if pids: raise RuntimeError('orphan worker survived its deadline')
            print(json.dumps(list(result.values())))
        finally:
            if parent.poll() is None: parent.kill();parent.wait()
            for pid in pids:
                try: os.kill(pid,signal.SIGKILL);os.waitpid(pid,0)
                except (ProcessLookupError,ChildProcessError): pass
    ''')
    result = subprocess.run([sys.executable,'-c',supervisor,str(tmp_path),str(worker)],
                            env=environment(2.),capture_output=True,text=True,timeout=7)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [-signal.SIGALRM]*2
