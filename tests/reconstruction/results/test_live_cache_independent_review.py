"""Independent cache integrity/ownership review using authored tiny states."""
from dataclasses import replace
from pathlib import Path
import json
import os
import sys
import subprocess
import time
import numpy as np
import pytest

from caelab_prep.reconstruction.results.contracts import Provenance, ResultField, ResultFrame, ResultError
from caelab_prep.reconstruction.results.animation_cache import update_animation_cache, AnimationCacheSource, cache_manifest
from caelab_prep.reconstruction.results.live_feed import LiveResultFeed, StableSeries


def own_series(tmp_path, count=3):
    paths=[];frames={}
    for index in range(count):
        path=tmp_path/f'caseA{index+1:03d}';path.write_bytes(bytes([index])*16);paths.append(path)
        frames[path]=ResultFrame(
            [[0,0,0],[1,0,0],[0,1,0],[0,0,1]],((0,1,2,3),),np.array([10]),
            {'S':ResultField('Own stress','element',[[index+1.,2.,3.]],'MPa','stress','global',('xx','yy','zz'))},
            Provenance.of(path,'independent-own-input','1'),float(index),
            np.arange(2**63+1,2**63+5,dtype=np.uint64),np.array([2**63+7],np.uint64),np.array([8]),
            'native','native','mm','ms','reference',{'source_identity':'own'})
    def reader(path,units=None):return frames[path]
    return paths,frames,reader


@pytest.mark.parametrize('first,second',[('NativeNodeId','Result_NativeNodeId'),('.','Result_.')])
def test_escaped_field_names_cannot_alias_in_one_frame(tmp_path,first,second):
    paths,frames,reader=own_series(tmp_path,1);frame=frames[paths[0]]
    fields={first:ResultField('first','node',[1,2,3,4]),second:ResultField('second','node',[10,20,30,40])}
    frames[paths[0]]=replace(frame,fields=fields)
    target=tmp_path/'result.vtkhdf';update_animation_cache(paths,target,reader=reader)
    loaded=AnimationCacheSource(target).frame(0)
    for name in fields:np.testing.assert_array_equal(loaded.fields[name].values,fields[name].values)
    np.testing.assert_array_equal(loaded.node_ids,frame.node_ids)


def test_cancel_after_new_schema_append_rolls_back_scalars_manifest_and_values(tmp_path):
    paths,frames,reader=own_series(tmp_path);target=tmp_path/'result.vtkhdf'
    update_animation_cache(paths[:1],target,reader=reader);before=cache_manifest(target)
    frames[paths[1]]=replace(frames[paths[1]],fields={**frames[paths[1]].fields,'new':ResultField('new','node',[1,2,3,4],'mm')})
    def interrupted(path,units=None):
        if path==paths[2]:raise InterruptedError('Own cancellation after one appended state')
        return reader(path,units)
    with pytest.raises(InterruptedError):update_animation_cache(paths,target,reader=interrupted)
    assert cache_manifest(target)==before and not Path(str(target)+'.incomplete').exists()
    source=AnimationCacheSource(target);assert len(source)==1 and set(source.frame(0).fields)=={'S'}
    update_animation_cache(paths[:2],target,reader=reader)
    loaded=AnimationCacheSource(target).frame(1)
    np.testing.assert_array_equal(loaded.fields['new'].values,frames[paths[1]].fields['new'].values)
    assert loaded.fields['S'].unit=='MPa' and loaded.node_id_source=='native'


def test_old_snapshot_rejects_rebuilt_unit_contract(tmp_path):
    paths,frames,reader=own_series(tmp_path,1);target=tmp_path/'result.vtkhdf'
    update_animation_cache(paths,target,reader=reader,units={'length':'mm'})
    old=AnimationCacheSource(target)
    update_animation_cache(paths,target,reader=reader,units={'length':'m'})
    with pytest.raises(ResultError,match='unit declarations changed'):old.frame(0)


def test_readiness_progresses_while_later_files_keep_arriving():
    series=StableSeries(3);rows=[];commits=[]
    for second in range(10):
        rows.append({'path':f'caseA{second:03d}','size':16,'mtime_ns':second})
        selected=series.select(rows,float(second))
        if selected:series.commit(selected);commits.append(len(selected))
    assert commits==list(range(1,8))
    rows[0]={**rows[0],'size':17}
    assert not series.select(rows,10.)
    assert len(series.select(rows,13.))==10


def test_cache_log_symlink_cannot_append_outside_run_folder(tmp_path,monkeypatch):
    folder=tmp_path/'run';folder.mkdir();outside=tmp_path/'outside.txt';outside.write_text('UNCHANGED')
    (folder/'case.results-cache.log').symlink_to(outside)
    source=folder/'caseA001';source.write_bytes(b'Own invalid animation input')
    import caelab_prep.reconstruction.results.live_feed as module
    # Actual child stdout/stderr, with a deterministic authored failure receipt.
    monkeypatch.setattr(module,'worker_command',lambda request:[sys.executable,'-c',
        "import sys;sys.stderr.write('OWN REVIEW DIAGNOSTIC\\n');print('{\"error\":\"own child failed\"}');sys.exit(1)"])
    feed=LiveResultFeed(folder,'case')
    feed._build([{'path':str(source),'size':source.stat().st_size,'mtime_ns':source.stat().st_mtime_ns}],final=True)
    assert outside.read_text()=='UNCHANGED'
    assert feed.snapshot()['state']=='failed'
    assert not tuple(folder.glob('.cache-request-*')) and not tuple(folder.glob('.cache-worker-output-*'))


def test_committed_cache_can_be_read_from_a_read_only_source_folder(tmp_path):
    folder=tmp_path/'read-only';folder.mkdir();paths,frames,reader=own_series(folder,1)
    target=folder/'result.vtkhdf';update_animation_cache(paths,target,reader=reader)
    for path in folder.iterdir():path.chmod(0o444)
    folder.chmod(0o555)
    try:
        result=subprocess.run([sys.executable,'-c',
            'import sys;from caelab_prep.reconstruction.results.animation_cache import AnimationCacheSource;assert len(AnimationCacheSource(sys.argv[1]).frame(0).points)==4',
            str(target)],capture_output=True,text=True,timeout=5)
        assert result.returncode==0,result.stderr
    finally:
        folder.chmod(0o755)
        for path in folder.iterdir():path.chmod(0o644)


def test_actual_public_binary_cache_opens_both_native_qt_frames(tmp_path,qt_widgets):
    root=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not root:pytest.skip('pinned public native-animation corpus not configured')
    from PySide6.QtWidgets import QApplication
    from caelab_prep.reconstruction.results.readers import read_animation
    from caelab_prep.ui.reconstruction_results import ResultsDialog
    source_paths=[Path(root)/'columnA001',Path(root)/'columnA002']
    target=tmp_path/'column.vtkhdf';units={'length':'mm','time':'ms','stress':'GPa'}
    update_animation_cache(source_paths,target,units=units)
    expected=[read_animation(path,units=units) for path in source_paths]
    app=QApplication.instance();dialog=ResultsDialog();dialog.show()
    try:
        digest=Provenance.of(target,'review','1').sha256
        dialog.load_frames([target],expected_hashes={str(target):digest})
        for index,want in enumerate(expected):
            if index:dialog.select_frame(index)
            deadline=time.monotonic()+10
            while dialog._loading and time.monotonic()<deadline:app.processEvents();time.sleep(.005)
            assert not dialog._loading and dialog.frame is not None,dialog.status.text()
            got=dialog.frame
            assert got.time==want.time and got.provenance==want.provenance and got.cells==want.cells
            assert (got.length_unit,got.time_unit,got.node_id_source,got.element_id_source)==(want.length_unit,want.time_unit,want.node_id_source,want.element_id_source)
            for key in ('points','cell_types','node_ids','element_ids','part_ids'):np.testing.assert_array_equal(getattr(got,key),getattr(want,key))
            assert got.fields.keys()==want.fields.keys()
            for key in got.fields:
                a,b=got.fields[key],want.fields[key]
                np.testing.assert_array_equal(a.values,b.values);np.testing.assert_array_equal(a.coverage,b.coverage)
                assert (a.unit,a.basis,a.quantity,a.components,a.value_form)==(b.unit,b.basis,b.quantity,b.components,b.value_form)
        assert len(dialog.paths)==2 and dialog._render_error is None
    finally:
        dialog.close();app.processEvents()
