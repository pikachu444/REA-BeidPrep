from pathlib import Path
import os
import shutil
import subprocess
import sys
import numpy as np
import pytest
from caelab_prep.reconstruction.worker_paths import source_root,worker_script


@pytest.mark.parametrize('package', [False, True])
def test_module_worker_pins_source_without_changing_relative_input_paths(tmp_path,monkeypatch,package):
    import json
    from caelab_prep.reconstruction import worker_paths
    source=tmp_path/'product-src';own=source/'caelab_prep';own.mkdir(parents=True)
    (own/'__init__.py').write_text('')
    target=own/'probe.py'
    if package:
        folder=own/'probe';folder.mkdir();(folder/'__init__.py').write_text('');target=folder/'__main__.py'
    target.write_text('import json,sys;from pathlib import Path;print(json.dumps({"source":__file__,"value":Path(sys.argv[1]).read_text(),"cwd":str(Path.cwd())}))')
    cwd=tmp_path/'foreign-src';foreign=cwd/'caelab_prep';foreign.mkdir(parents=True)
    marker=tmp_path/'foreign-imported'
    (foreign/'__init__.py').write_text(f'from pathlib import Path;Path({str(marker)!r}).write_text("wrong")')
    (cwd/'relative.txt').write_text('same relative user file')
    monkeypatch.setattr(worker_paths,'source_root',lambda:source)
    env={**os.environ,'PYTHONPATH':str(cwd)};env.pop('PYTHONSAFEPATH',None)
    result=subprocess.run([sys.executable,*worker_paths.module_arguments('caelab_prep.probe','relative.txt')],cwd=cwd,env=env,capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr
    assert json.loads(result.stdout)=={'source':str(target),'value':'same relative user file','cwd':str(cwd)}
    assert not marker.exists()
    with pytest.raises(ValueError):worker_paths.module_arguments('caelab_prep...outside')
    with pytest.raises(RuntimeError):worker_paths.module_arguments('caelab_prep.missing')


def test_frozen_external_worker_source_and_missing_runtime(tmp_path,monkeypatch):
    root=source_root();destination=tmp_path/'worker_source'/'caelab_prep'
    shutil.copytree(root/'caelab_prep',destination,ignore=shutil.ignore_patterns('__pycache__','*.so','*.dll'))
    monkeypatch.setattr(sys,'frozen',True,raising=False);monkeypatch.setattr(sys,'_MEIPASS',str(tmp_path),raising=False)
    assert source_root()==destination.parent
    assert worker_script('caelab_prep.reconstruction.cad_meshing').read_bytes()==(root/'caelab_prep/reconstruction/cad_meshing.py').read_bytes()
    with pytest.raises(ValueError):worker_script('caelab_prep...outside')
    from caelab_prep.reconstruction.netgen_fill import _runtime
    for key in ('CAELAB_NETGEN_ROOT','CAELAB_NETGEN_PYTHON','CAELAB_NETGEN_PREFIX'):monkeypatch.delenv(key,raising=False)
    with pytest.raises(RuntimeError,match='CAD and meshing runtime setup'):_runtime()
    shutil.rmtree(destination)
    with pytest.raises(RuntimeError,match='missing'):source_root()


def test_packaged_entry_dispatches_real_independent_fast_worker(tmp_path):
    root=Path(__file__).resolve().parents[2]
    script=root/'scripts/packaging/prep_entry.py'
    xyz=np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1]],float)
    triangles=np.array([[0,2,1],[0,1,3],[1,2,3],[2,0,3]],np.int32)
    source=tmp_path/'source.npz';out=tmp_path/'result.npz'
    np.savez(source,points=xyz,triangles=triangles,masks=np.empty(0,np.uint64),options='{}')
    env=os.environ.copy();env['PYTHONPATH']=str(source_root())
    result=subprocess.run([sys.executable,str(script),'-m','caelab_prep.reconstruction.netgen_fill','--fast-worker',str(source),str(out)],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    with np.load(out,allow_pickle=False) as data:
        assert data['tetrahedra'].shape==(1,4)
        np.testing.assert_array_equal(data['points'],xyz)
