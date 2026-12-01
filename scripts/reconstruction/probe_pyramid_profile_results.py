#!/usr/bin/env python3
"""Reopen retained mixed-run results; never launch a mesher or native solver.

Check all animation rows against the exported RAD, preserve every raw array,
exercise the isolated live-cache worker on copies, and open the saved Runner's
actual result button. Output must be a new directory; original run bytes remain.
"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time

import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT/'tests')]


def digest(path): return sha256(Path(path).read_bytes()).hexdigest()


def same(a,b):
    assert a.cells==b.cells and a.time==b.time
    for key in ('points','cell_types','node_ids','element_ids','part_ids','element_namespaces','element_id_coverage'):
        np.testing.assert_array_equal(getattr(a,key),getattr(b,key))
    assert set(a.fields)==set(b.fields)
    for key,field in a.fields.items():
        other=b.fields[key]
        np.testing.assert_array_equal(field.values,other.values)
        np.testing.assert_array_equal(field.coverage,other.coverage)
        assert (field.association,field.unit,field.quantity,field.basis,field.components)==(
            other.association,other.unit,other.quantity,other.basis,other.components)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adoption',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    output=args.output.resolve();output.mkdir(parents=True,exist_ok=False)
    os.environ['XDG_CONFIG_HOME']=str(output/'settings')
    summary=json.loads((args.adoption/'summary.json').read_text());run=Path(summary['run'])
    receipt=json.loads((run/'run.json').read_text())
    before={str(p):digest(p) for p in run.iterdir() if p.is_file()}
    paths=sorted(run.glob('mixedA[0-9][0-9][0-9]'))
    assert len(paths)==10
    units=receipt['request']['units']
    from test_generated_solid_adoption import _native
    from caelab_prep.reconstruction.results import read_animation
    from caelab_prep.reconstruction.results.animation_cache import AnimationCacheSource
    from caelab_prep.reconstruction.results.live_feed import LiveResultFeed
    import meshioplusplus as meshio
    import h5py
    raw_rad=(run/'mixed_0000.rad').read_bytes()
    nodes,cells,parts=_native(raw_rad)
    pyramids={int(v) for v in re.findall(rb'^# REA Pyramid5 element (\d+)',raw_rad,re.M)}
    frames=[];rows=[];arrays={};field_names=None
    for index,path in enumerate(paths):
        raw=meshio.read(path,file_format='radioss_anim');frame=read_animation(path,units=units)
        np.testing.assert_array_equal(raw.points,frame.points)
        np.testing.assert_array_equal(raw.point_data['radioss:node_id'],frame.node_ids)
        for name,values in raw.point_data.items():
            if name!='radioss:node_id':np.testing.assert_array_equal(values,frame.fields[name].values)
        for name,blocks in raw.cell_data.items():
            values=np.concatenate(blocks)
            if name=='radioss:element_id':actual=frame.element_ids
            elif name=='radioss:part':actual=frame.part_ids
            else:actual=frame.fields[name if name not in raw.point_data else 'element:'+name].values
            np.testing.assert_array_equal(values.reshape(actual.shape),actual)
        assert len(frame.cells)==len(cells) and set(map(int,frame.element_ids))==set(cells)
        assert len(frame.points)==len(nodes) and set(map(int,frame.node_ids))==set(nodes)
        for i,(identifier,conn,kind) in enumerate(zip(frame.element_ids,frame.cells,frame.cell_types)):
            part,expected=cells[int(identifier)]
            if int(identifier) in pyramids:expected=expected[:5];expected_type=14
            else:expected_type=10 if len(expected)==4 else 12
            assert tuple(map(int,frame.node_ids[list(conn)]))==expected
            assert kind==expected_type and int(frame.part_ids[i])==part
        assert Counter(map(int,frame.cell_types))=={10:1064,12:12,14:32}
        assert frame.metadata['radioss_tetra4_animation_collapses']==1064
        assert np.all(np.diff([f.time for f in frames]+[frame.time])>0)
        field_names=list(frame.fields) if field_names is None else field_names
        assert list(frame.fields)==field_names
        for field_index,name in enumerate(field_names):
            arrays[f'frame_{index:02d}_field_{field_index:02d}']=frame.fields[name].values
            arrays[f'frame_{index:02d}_coverage_{field_index:02d}']=frame.fields[name].coverage
        frames.append(frame)
        rows.append({'file':str(path),'sha256':digest(path),'time':frame.time,
            'nodes':len(frame.points),'cells':len(frame.cells),'types':dict(Counter(map(int,frame.cell_types))),
            'parts':list(map(int,np.unique(frame.part_ids))),'rad_connectivity_equal':True,'raw_arrays_equal':True})
    arrays.update(times=np.array([f.time for f in frames]),points=np.stack([f.points for f in frames]),
        node_ids=frames[0].node_ids,element_ids=frames[0].element_ids,part_ids=frames[0].part_ids,
        cell_types=frames[0].cell_types,offsets=np.r_[0,np.cumsum([len(c) for c in frames[0].cells])],
        connectivity=np.array([v for c in frames[0].cells for v in c]),
        element_namespaces=frames[0].element_namespaces,element_id_coverage=frames[0].element_id_coverage)
    np.savez_compressed(output/'all-frame-arrays.npz',**arrays)
    (output/'frame-audit.json').write_text(json.dumps({'frames':rows,'fields':{
        str(i):{'name':n,'association':frames[0].fields[n].association,'unit':frames[0].fields[n].unit,
                'components':frames[0].fields[n].components} for i,n in enumerate(field_names)}},indent=2)+'\n')

    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.reconstruction_results import ResultsDialog
    from caelab_prep.ui.reconstruction_runner import RunnerDialog
    app=QApplication.instance() or QApplication([])
    def wait(predicate,timeout=60):
        deadline=time.monotonic()+timeout
        while not predicate():
            app.processEvents()
            if time.monotonic()>deadline:raise TimeoutError('Result worker/view did not settle')
            time.sleep(.01)
        app.processEvents()
    copied=output/'live-cache';copied.mkdir()
    for path in paths[:5]:shutil.copy2(path,copied/path.name)
    states=[]
    feed=LiveResultFeed(copied,'mixed',units=units,publish=states.append,poll_seconds=.1,stable_seconds=.05).start()
    live=ResultsDialog();runner=None
    try:
        wait(lambda:feed.snapshot()['files']==5 or feed.snapshot()['state']=='failed')
        assert feed.snapshot()['state']!='failed',feed.snapshot()
        target=Path(feed.snapshot()['vtkhdf'])
        live.show();live.load_frames([target]);wait(lambda:live.frame is not None and not live._loading)
        live.field.setCurrentIndex(live.field.findData('radioss:alive'))
        live.component.setCurrentIndex(live.component.findData(0))
        live.auto_range.setChecked(False);live.clim_low.setValue(0);live.clim_high.setValue(1)
        live.edges.setChecked(True);live.render_frame()
        live.live_results.follow.setChecked(True);wait(lambda:live.frame_index==4 and not live._loading)
        camera=live.renderer.GetActiveCamera()
        view=(camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewUp(),camera.GetParallelScale())
        for path in paths[5:]:shutil.copy2(path,copied/path.name)
        assert feed.finish(timeout=30)
        assert feed.snapshot()['state']=='ready' and feed.snapshot()['files']==10,feed.snapshot()
        live.live_results.refresh.click();wait(lambda:len(live.paths)==10 and live.frame_index==9 and not live._loading)
        assert (camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewUp(),camera.GetParallelScale())==view
        assert live.field.currentData()=='radioss:alive' and live.component.currentData()==0
        assert not live.auto_range.isChecked() and (live.clim_low.value(),live.clim_high.value())==(0,1)
        assert live._render_error is None,live._render_error
        source=AnimationCacheSource(target)
        for index,frame in enumerate(frames):same(source.frame(index),frame)
        assert tuple(live._pick_actors[0].GetMapper().GetScalarRange())==(0.,1.)
        live.grab().save(str(output/'live-cache-last-frame.png'))

        # Actual saved Runner button uses the original receipt's A-files, since
        # its historical cache failure is deliberately retained without edits.
        runner=RunnerDialog(run_root=run.parent);runner.show();runner.load_records();runner.refresh()
        assert runner.run_id==run.name and runner.result_button.isEnabled()
        runner.result_button.click();wait(lambda:runner.result_dialog is not None)
        dialog=runner.result_dialog
        wait(lambda:dialog.frame is not None and not dialog._loading)
        assert len(dialog.paths)==10 and set(dialog.paths)==set(map(str,paths))
        for index,frame in enumerate(frames):
            dialog.select_frame(index);wait(lambda:not dialog._loading)
            same(dialog.frame,frame)
            assert dialog._render_error is None,dialog._render_error
        dialog.field.setCurrentIndex(dialog.field.findData('radioss:alive'))
        dialog.component.setCurrentIndex(dialog.component.findData(0))
        dialog.auto_range.setChecked(False);dialog.clim_low.setValue(0);dialog.clim_high.setValue(1)
        dialog.edges.setChecked(True);dialog.render_frame();app.processEvents()
        assert dialog._render_error is None and dialog._grid.GetNumberOfCells()==1108
        assert tuple(dialog._pick_actors[0].GetMapper().GetScalarRange())==(0.,1.)
        dialog.grab().save(str(output/'runner-last-frame.png'))
        result={'scope':'retained ten-frame postprocessing only; zero mesher/native solver launches',
            'original_run':str(run),'original_results_file':receipt['results_file'],
            'cache':feed.snapshot(),'cache_sha256':digest(target),'worker_states':states,
            'python':sys.executable,'dependencies':{'meshioplusplus':meshio.__version__,'h5py':h5py.__version__},
            'all_frames_rad_connectivity_and_raw_fields_preserved':True,'runner_button_all_ten_frames':True,
            'live_five_to_ten_frames':True,'live_camera_and_fixed_range_preserved':True,
            'display_scalar':'radioss:alive','display_range':[0,1],'display_unit':dialog.frame.fields['radioss:alive'].unit,
            'display_frame_label':dialog.frame_label.text(),'qt_platform':app.platformName(),
            'window_pixels':[dialog.width(),dialog.height()],'device_pixel_ratio':dialog.devicePixelRatioF()}
    finally:
        feed.finish(final=False,timeout=5);live.close()
        if runner is not None:runner.close()
        app.processEvents()
    assert before=={str(p):digest(p) for p in run.iterdir() if p.is_file()}
    result['original_run_all_file_hashes_unchanged']=True
    result['original_run_hashes']=before
    (output/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in {'original_run_hashes','worker_states'}},indent=2))


if __name__=='__main__':main()
