"""Keep screening outcomes, geometry scope, and measured clocks truthful."""
import importlib.util
import json
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('complex_mesh_report', ROOT / 'scripts/reconstruction/complex_mesh_comparison.py')
report = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = report
SPEC.loader.exec_module(report)


def test_zero_reference_measure_is_not_a_zero_percent_match():
    result = report.GeometryMetrics.differences(np.array([0., 2.]), np.array([1., 2.]))
    assert result['maximum_relative_error_percent'] is None
    assert result['zero_reference_nonzero_ids'] == [0]
    assert result['maximum_absolute_error'] == 1.
    with pytest.raises(ValueError, match='Nonfinite'):
        report.GeometryMetrics.differences(np.array([2.]), np.array([np.nan]))


def test_hex_api_clock_and_memory_scope_remain_distinct():
    original = {'model': {'id': 'part'}, 'method': 'hybrid_hex', 'seconds': 15., 'wall_seconds': 15., 'api_seconds': 10., 'status': 'generated'}
    result = report.external_rows([original])[0]
    assert result['model'] == 'part'
    assert result['seconds'] == 10.
    assert result['pipeline_seconds'] == 15.
    assert '100 ms' in result['rss_scope']
    assert original['seconds'] == 15.
    original['api_seconds'] = None
    assert report.external_rows([original])[0]['seconds'] == 15.


def test_original_geometry_missing_faces_cannot_publish_as_complete():
    rows = [{'model': 'part', 'method': 'source', 'status': 'generated', 'geometry': {'faces': 8, 'solids': 1, 'volume_mm3': 10.}},
            {'model': 'part', 'method': 'tet', 'status': 'generated', 'metrics': {'cad_faces': 7, 'cad_bodies': 1, 'body_volume': {'mesh_total': 9.}}}]
    report.compare_original_geometry(rows)
    assert rows[1]['status'] == 'failed'
    assert rows[1]['api_status'] == 'generated'
    assert rows[1]['metrics']['original_cad_volume_error_percent'] == 10.


def test_selected_part_summary_is_readable_without_internal_paths():
    model = report.Model({'id':'part','name':'Part','path':'/private/part.brep','size_mm':1.,
                          'selection': {'original_assembly':'/private/all.step','selected_component_name':'Crankcase'}})
    summary = report.selection_description(model)
    assert 'Crankcase' in summary and '완전한 부품' in summary
    assert '/private/' not in summary


def test_render_only_preserves_original_environment(tmp_path, monkeypatch):
    work = tmp_path / 'work'; work.mkdir()
    metadata = {'platform':'original host','repetitions':1,'threads_per_case':1}
    path = work / 'run-metadata.json'; path.write_text(json.dumps(metadata))
    before = path.read_bytes()
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps([{'id':'part','name':'Part','path':'original.step','size_mm':2}]))
    def unexpected_probe(): raise AssertionError('Rendering cannot replace the original measuring host')
    monkeypatch.setattr(report.platform, 'platform', unexpected_probe)
    monkeypatch.setattr(sys, 'argv', ['comparison','--manifest',str(manifest),'--work-directory',str(work),'--render-only','--no-render'])
    report.main()
    assert path.read_bytes() == before


@pytest.fixture
def fake_execution_context(monkeypatch):
    value = {'engine': {'version': 'recorded-engine'}, 'python': 'selected/python',
             'binary_identity': {'library': 'binary-content-a'}, 'product_identity': 'product-a'}
    monkeypatch.setattr(report.ExecutionContext, 'observe', lambda: json.loads(json.dumps(value)))
    monkeypatch.setattr(report.ExecutionContext, 'product_identity', lambda: value['product_identity'])
    return value


def cached_result(tmp_path, context):
    source = tmp_path/'input.step'; source.write_bytes(b'first CAD contents')
    model = report.Model({'id':'part','name':'Part','path':str(source),'size_mm':2.})
    runner = report.IsolatedRunner(tmp_path/'work', 30, .5)
    signature = report.ExecutionContext.signature(model,'tri',30,runner.memory_bytes,context)
    report.write_json(runner.directory/'part--tri.json', {'model':'part','method':'tri','status':'generated','execution_signature':signature})
    return runner, model


def test_same_path_and_size_but_changed_cad_cannot_reuse_result(tmp_path, fake_execution_context):
    runner,model=cached_result(tmp_path,fake_execution_context)
    assert runner.execute(model,'tri')['status']=='generated'
    model.path.write_bytes(b'other CAD contents')
    with pytest.raises(ValueError,match='source/settings changed'):runner.execute(model,'tri')


@pytest.mark.parametrize('change', ['timeout','memory','python','engine','binary','product'])
def test_execution_changes_require_a_new_work_directory(tmp_path,fake_execution_context,change):
    runner,model=cached_result(tmp_path,fake_execution_context)
    timeout,memory=30,.5
    if change=='timeout':timeout=31
    elif change=='memory':memory=.6
    elif change=='python':fake_execution_context['python']='another/python'
    elif change=='engine':fake_execution_context['engine']['version']='changed-engine'
    elif change=='binary':fake_execution_context['binary_identity']['library']='changed-native-code'
    elif change=='product':fake_execution_context['product_identity']='changed-backend'
    with pytest.raises(ValueError,match='fresh work directory'):
        report.IsolatedRunner(runner.directory,timeout,memory)


def test_legacy_records_are_read_only(tmp_path,fake_execution_context):
    old=tmp_path/'old';old.mkdir();(old/'run-metadata.json').write_text('{"platform":"original"}')
    with pytest.raises(ValueError,match='render-only'):report.IsolatedRunner(old,30,.5)
    assert json.loads((old/'run-metadata.json').read_text())=={'platform':'original'}
    runner,model=cached_result(tmp_path,fake_execution_context)
    report.write_json(runner.directory/'part--tri.json',{'status':'generated'})
    with pytest.raises(ValueError,match='source/settings changed'):runner.execute(model,'tri')


def test_backend_content_changes_product_identity(tmp_path,monkeypatch):
    folder=tmp_path/'src/caelab_prep/reconstruction';folder.mkdir(parents=True)
    backend=folder/'cad_worker.py';backend.write_text('VERSION = 1\n')
    runner=tmp_path/'comparison.py';runner.write_text('runner')
    monkeypatch.setattr(report,'ROOT',tmp_path);monkeypatch.setattr(report,'__file__',str(runner))
    before=report.ExecutionContext.product_identity()
    backend.write_text('VERSION = 2\n')
    assert report.ExecutionContext.product_identity()!=before


def test_native_crash_and_api_timeout_have_distinct_labels():
    assert '비정상 종료' in report.failure_explanation({'status':'failed','reason':'CAD meshing failed (exit -11):'})
    assert report.failure_explanation({'status':'timeout','timeout_scope':'api','api_timeout_seconds':165,'wall_timeout_seconds':180})=='165초 API 제한 초과'


def test_recovered_hex_file_order_keeps_original_panel_order():
    rows=[{'model':'part','method':method,'status':'not_applicable'}
          for method in ('hybrid_hex','prepared_hex','revolved_hex')]
    assert [r['method'] for r in report.external_rows(rows)]==['prepared_hex','revolved_hex','hybrid_hex']


def test_thin_plate_cut_keeps_part_of_the_plate_visible():
    assert report.ComparisonRenderer.default_cut_axis([0,0,0],[144,12.5,135])==0
    assert report.ComparisonRenderer.default_cut_axis([0,0,0],[500,250,500])==1


def test_display_refinement_preserves_original_planar_area():
    p=np.array([[0.,0.,0.],[8.,0.,0.],[0.,8.,0.]])
    facets=report.ComparisonRenderer.display_facets(p,np.array([[0,1,2]]),1.)
    areas=np.linalg.norm(np.cross(facets[:,1]-facets[:,0],facets[:,2]-facets[:,0]),axis=1)/2
    assert len(facets)>1 and areas.sum()==pytest.approx(32.)
    assert np.all(facets[:,:,2]==0)


def test_interrupting_coordinator_reaps_native_descendants(tmp_path,monkeypatch,fake_execution_context):
    import subprocess,time,psutil
    runner,model=cached_result(tmp_path,fake_execution_context)
    (runner.directory/'part--tri.json').unlink()
    pid_file=tmp_path/'child.pid'
    code="import subprocess,sys,time;from pathlib import Path;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],start_new_session=True);Path(sys.argv[1]).write_text(str(p.pid));time.sleep(60)"
    original_popen=subprocess.Popen;original_sleep=time.sleep;started=[];interrupted=False
    def launch(*args,**kwargs):
        process=original_popen([sys.executable,'-c',code,str(pid_file)],**kwargs)
        started.append(process);return process
    def interrupt(_):
        nonlocal interrupted
        if interrupted:
            original_sleep(_);return
        interrupted=True
        deadline=time.monotonic()+3
        while not pid_file.exists() and time.monotonic()<deadline:original_sleep(.01)
        raise KeyboardInterrupt()
    monkeypatch.setattr(report.subprocess,'Popen',launch)
    monkeypatch.setattr(report.time,'sleep',interrupt)
    with pytest.raises(KeyboardInterrupt):runner.execute(model,'tri')
    assert started[0].poll() is not None
    pid=int(pid_file.read_text())
    try:assert not psutil.Process(pid).is_running() or psutil.Process(pid).status()==psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:pass


def test_worker_exit_does_not_leave_its_child_running(tmp_path):
    import subprocess,time,psutil,os
    if os.name=='nt':pytest.skip('POSIX process-group ownership test')
    pid_file=tmp_path/'orphan.pid'
    code="import subprocess,sys,time;from pathlib import Path;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],start_new_session=True);Path(sys.argv[1]).write_text(str(p.pid));time.sleep(.1)"
    process=subprocess.Popen([sys.executable,'-c',code,str(pid_file)],start_new_session=True)
    deadline=time.monotonic()+3
    while not pid_file.exists() and time.monotonic()<deadline:time.sleep(.01)
    child=psutil.Process(int(pid_file.read_text()));process.wait(timeout=3)
    try:report.IsolatedRunner.reap(process,{child.pid:child})
    finally:
        try:child.kill()
        except psutil.Error:pass
    try:assert not child.is_running() or child.status()==psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:pass
