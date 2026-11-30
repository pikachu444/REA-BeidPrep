from pathlib import Path
import json,os,shutil,time,threading
import pytest
from caelab_prep.reconstruction.results.live_feed import StableSeries,LiveResultFeed,animation_files,worker_command
from caelab_prep.reconstruction.results.animation_cache import AnimationCacheSource


def test_original_stability_schedule_and_changed_prefix_is_rebuilt_while_running():
    cases=json.loads(Path(__file__).with_name('fixtures').joinpath('rigid-live-original.json').read_text())['fixtures']
    expected={r['scenario']:r for r in cases if r['operation']=='live_poll'}
    for scenario in ['one','growing','append']:
        series=StableSeries();builds=[]
        for now in range(2,20,2):
            files=[{'path':'caseA001','size':100,'mtime_ns':1}]
            if scenario=='growing' and now<8:files[0].update(size=now*10,mtime_ns=now)
            if scenario=='append' and now>=10:files.append({'path':'caseA002','size':300,'mtime_ns':3})
            if series.ready(files,now,final=now==18):builds.append((float(now),len(files),now==18));series.commit(files)
        assert builds==[(r['time'],len(r['files']),r['final']) for r in expected[scenario]['builds']]
    series=StableSeries();first=[{'path':'A001','size':10,'mtime_ns':1}];changed=[{'path':'A001','size':20,'mtime_ns':2}]
    assert not series.ready(first,0);assert series.ready(first,3);series.commit(first)
    assert not series.ready(changed,4);assert series.ready(changed,7)  # intentional earlier repair than original final-only same-count update


def test_native_file_discovery_numeric_order_and_stale_exclusion(tmp_path):
    for name in ['caseA010','caseA002','caseA001','otherA001','caseAxyz']:(tmp_path/name).write_bytes(b'own')
    before={'caseA001':(tmp_path/'caseA001').stat().st_mtime_ns}
    result=animation_files(tmp_path,'case',before);assert [Path(v['path']).name for v in result]==['caseA002','caseA010']
    (tmp_path/'caseA2').write_bytes(b'other')
    with pytest.raises(ValueError,match='same frame'):animation_files(tmp_path,'case')


def test_continuous_new_files_publish_closed_prefix_and_wait_for_growing_middle():
    series=StableSeries(3);files=[];published=[]
    for now in range(12):
        files.append({'path':f'A{now+1:03d}','size':100,'mtime_ns':now})
        selected=series.select(files,now)
        if selected:published.append((now,len(selected)));series.commit(selected)
    assert published==[(now,now-2) for now in range(3,12)]
    files[1]={**files[1],'size':200,'mtime_ns':12}
    assert len(series.select(files,12))==1  # never skip a growing middle frame
    series.commit(files[:1]);assert series.select(files,14)==[]
    assert len(series.select(files,15))==12


def test_worker_rejects_foreign_names_external_paths_and_arbitrary_code(tmp_path,capsys):
    from caelab_prep.reconstruction.results.cache_worker import main
    base={'schema':1,'folder':str(tmp_path),'stem':'case','output':'case.results.vtkhdf','sources':['../otherA001'],'units':{}}
    request=tmp_path/'request.json'
    for changes in [{},{'sources':['otherA001']},{'sources':['caseA001'],'output':'../outside.vtkhdf'},{'sources':['caseA001'],'module':'os'}]:
        request.write_text(json.dumps({**base,**changes}));assert main([request])==1;assert 'error' in json.loads(capsys.readouterr().out)
    assert not list(tmp_path.glob('*.vtkhdf'))


def test_cli_static_dispatch_and_frozen_worker_argv(monkeypatch,tmp_path,capsys):
    from caelab_prep import cli
    import beidprep_replica_bootstrap
    monkeypatch.setattr(beidprep_replica_bootstrap,'assert_isolated_runtime',lambda:None)
    request=tmp_path/'bad.json';request.write_text('{}');assert cli.main(['result-cache-worker',str(request)])==1
    assert 'schema' in json.loads(capsys.readouterr().out)['error']
    import sys
    monkeypatch.setattr(sys,'frozen',True,raising=False)
    assert worker_command(request)==[sys.executable,'result-cache-worker',str(request)]


def test_actual_child_builds_during_run_then_appends_new_public_state(tmp_path):
    root=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not root:pytest.skip('pinned public animation corpus not configured')
    root=Path(root);shutil.copyfile(root/'columnA001',tmp_path/'columnA001');states=[]
    feed=LiveResultFeed(tmp_path,'column',publish=states.append,poll_seconds=.03,stable_seconds=.05).start()
    try:
        deadline=time.monotonic()+20
        while feed.snapshot()['files']<1 and time.monotonic()<deadline:time.sleep(.02)
        assert feed.snapshot()['files']==1,feed.snapshot()
        assert not feed.snapshot()['final'] and feed._thread.is_alive()
        shutil.copyfile(root/'columnA002',tmp_path/'columnA002')
        assert feed.finish(timeout=20)
        record=feed.snapshot();assert record['state']=='ready' and record['files']==2 and record['final']
        source=AnimationCacheSource(record['vtkhdf']);assert len(source)==2 and source.frame(1).time>source.frame(0).time
        assert any(s['files']==1 and not s['final'] for s in states)
    finally:feed.finish(final=False,timeout=5)


def test_half_written_animation_does_not_replace_ready_prefix(tmp_path):
    root=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not root:pytest.skip('pinned public animation corpus not configured')
    root=Path(root);shutil.copyfile(root/'columnA001',tmp_path/'columnA001')
    feed=LiveResultFeed(tmp_path,'column',poll_seconds=.03,stable_seconds=.04).start()
    try:
        deadline=time.monotonic()+20
        while feed.snapshot()['files']<1 and time.monotonic()<deadline:time.sleep(.02)
        assert feed.snapshot()['files']==1,feed.snapshot()
        (tmp_path/'columnA002').write_bytes((root/'columnA002').read_bytes()[:100])
        assert feed.finish(timeout=20);record=feed.snapshot();assert record['state']=='failed' and record['files']==1
        assert len(AnimationCacheSource(record['vtkhdf']))==1
    finally:feed.finish(final=False,timeout=5)


def test_real_worker_publishes_while_native_files_arrive_faster_than_stability(tmp_path):
    root=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not root:pytest.skip('pinned public animation corpus not configured')
    source=Path(root)/'columnA001';stop=threading.Event();produced=[]
    def writer():
        for index in range(1,251):
            if stop.is_set():break
            target=tmp_path/f'columnA{index:03d}';shutil.copyfile(source,target);produced.append(target)
            stop.wait(.04)
    thread=threading.Thread(target=writer);thread.start()
    feed=LiveResultFeed(tmp_path,'column',poll_seconds=.02,stable_seconds=.15).start()
    try:
        deadline=time.monotonic()+9
        while feed.snapshot()['files']<1 and time.monotonic()<deadline:time.sleep(.02)
        assert feed.snapshot()['files']>=1,feed.snapshot()
        assert thread.is_alive() and not stop.is_set() and not feed.snapshot()['final']
        assert len(produced)>feed.snapshot()['files']
        stop.set();thread.join();assert feed.finish(timeout=20)
        assert feed.snapshot()['files']==len(produced)
        assert len(AnimationCacheSource(feed.snapshot()['vtkhdf']))==len(produced)
    finally:stop.set();thread.join();feed.finish(final=False,timeout=5)


def test_parallel_stems_preserve_foreign_stdout_and_clean_only_owned_files(tmp_path):
    root=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not root:pytest.skip('pinned public animation corpus not configured')
    sentinel=tmp_path/'.cache-worker-output.json';sentinel.write_text('existing user data')
    feeds=[]
    try:
        for stem in ('first','second'):
            shutil.copyfile(Path(root)/'columnA001',tmp_path/(stem+'A001'))
            feeds.append(LiveResultFeed(tmp_path,stem,poll_seconds=.02,stable_seconds=0).start())
        for feed in feeds:assert feed.finish(timeout=20)
        for feed in feeds:
            record=feed.snapshot();assert record['state']=='ready' and record['files']==1,record
            assert Path(record['vtkhdf']).name==feed.stem+'.results.vtkhdf'
        assert sentinel.read_text()=='existing user data'
        assert not list(tmp_path.glob('.cache-worker-output-*.json')) and not list(tmp_path.glob('.cache-request-*.json'))
    finally:
        for feed in feeds:feed.finish(final=False,timeout=5)
