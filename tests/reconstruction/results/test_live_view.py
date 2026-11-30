"""An already-open native viewer follows committed cache growth without reopening."""
import threading
import time

import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from caelab_prep.reconstruction.results.animation_cache import update_animation_cache,AnimationCacheSource
from caelab_prep.ui.reconstruction_results import ResultsDialog
from test_animation_identity import animation


def wait(predicate,timeout=5):
    until=time.monotonic()+timeout
    while not predicate() and time.monotonic()<until:QApplication.processEvents();QTest.qWait(10)
    assert predicate()


def inputs(tmp_path,count=5):
    paths=[tmp_path/f'ownA{i+1:03d}' for i in range(count)]
    frames=[animation(path,i*.1) for i,path in enumerate(paths)]
    return paths,frames


def test_growing_cache_preserves_view_and_explicit_follow_latest(tmp_path,qt_widgets):
    paths,frames=inputs(tmp_path);target=tmp_path/'live.vtkhdf'
    units={'length':'mm','time':'ms'};update_animation_cache(paths[:1],target,units=units)
    d=ResultsDialog();d.show();d.live_results.timer.setInterval(40)
    try:
        d.load_frames([target]);wait(lambda:d.frame is not None and not d._loading)
        d.field.setCurrentIndex(d.field.findData('Own scalar'));d.field_unit.setText('MPa');d._set_field_unit()
        d.warp.setValue(2);d.auto_range.setChecked(False);d.clim_low.setValue(-1);d.clim_high.setValue(50)
        d.probe_panel.add('element',native_id=7,namespace='radioss:3D');d.probe_panel.add('element',row=0)
        camera=d.renderer.GetActiveCamera();camera.Azimuth(22);camera.Elevation(8)
        view=(camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewUp(),camera.GetParallelScale())
        selected=d.frame
        update_animation_cache(paths[:2],target,units=units)
        wait(lambda:len(d.paths)==2)
        assert d.frame is selected and d.frame_index==0 and len(d.probe_panel.pins)==2
        assert d.slider.maximum()==1 and '1/2' in d.frame_label.text()
        d.live_results.follow.setChecked(True);wait(lambda:d.frame_index==1)
        np.testing.assert_array_equal(d.frame.points,frames[1].points)
        assert d.probe_panel.pins==[('element',('radioss:3D',7),None)]
        update_animation_cache(paths[:3],target,units=units);wait(lambda:d.frame_index==2)
        for name,value in frames[2].fields.items():np.testing.assert_array_equal(d.frame.fields[name].values,value.values)
        assert d.field.currentData()=='Own scalar' and d.component.currentData()==0 and d.field_unit.text()=='MPa'
        assert d.warp.value()==2 and not d.auto_range.isChecked() and d.clim_low.value()==-1 and d.clim_high.value()==50
        assert view==(camera.GetPosition(),camera.GetFocalPoint(),camera.GetViewUp(),camera.GetParallelScale())
        d.select_frame(0);wait(lambda:not d._loading)
        assert not d.live_results.follow.isChecked()
        update_animation_cache(paths[:4],target,units=units);wait(lambda:len(d.paths)==4)
        assert d.frame_index==0
        d.live_results.automatic.setChecked(False);update_animation_cache(paths,target,units=units)
        QTest.qWait(150);assert len(d.paths)==4
        d.live_results.refresh.click();wait(lambda:len(d.paths)==5)
        assert d.frame_index==0 and d._render_error is None
    finally:d.close();QApplication.processEvents()


def test_replaced_prefix_and_pinned_receipt_keep_existing_view(tmp_path,qt_widgets):
    paths,_=inputs(tmp_path,2);target=tmp_path/'live.vtkhdf';update_animation_cache(paths[:1],target)
    d=ResultsDialog();d.show();d.live_results.timer.setInterval(40)
    try:
        d.load_frames([target]);wait(lambda:d.frame is not None and not d._loading);selected=d.frame
        update_animation_cache(paths[1:],target)
        wait(lambda:not d.live_results.automatic.isChecked())
        assert d.frame is selected and len(d.paths)==1 and 'SOURCE_CHANGED' in d.status.text()
        source=AnimationCacheSource(target)
        d.load_frames([target],expected_hashes={str(target):source.provenance.sha256})
        wait(lambda:d.frame is not None and not d._loading)
        assert not d.live_results.automatic.isEnabled() and not d.live_results.follow.isEnabled()
        assert not d.live_results.refresh.isEnabled()
    finally:d.close();QApplication.processEvents()


def test_cancelled_old_refresh_cannot_replace_new_source_or_touch_closed_view(tmp_path,qt_widgets,monkeypatch):
    paths,_=inputs(tmp_path,2);first=tmp_path/'first.vtkhdf';second=tmp_path/'second.vtkhdf'
    update_animation_cache(paths[:1],first);update_animation_cache(paths[1:],second)
    d=ResultsDialog();d.show();entered=threading.Event();release=threading.Event()
    original=AnimationCacheSource.refreshed
    def delayed(self,**kwargs):
        if self.path==str(first):entered.set();release.wait(5)
        return original(self,**kwargs)
    monkeypatch.setattr(AnimationCacheSource,'refreshed',delayed)
    try:
        d.load_frames([first]);wait(lambda:entered.is_set());old_job=d.live_results.job
        d.load_frames([second]);wait(lambda:d.frame is not None and not d._loading)
        assert old_job['cancel'].is_set();selected=d.frame
        release.set();wait(lambda:old_job['done'].is_set());QTest.qWait(80)
        assert d.frame is selected and d._series_source.path==str(second)
        d.live_results.check(force=True);job=d.live_results.job;d.close()
        if job is not None:wait(lambda:job['done'].is_set());assert job['cancel'].is_set()
        wait(lambda:getattr(d,'_native_done_emitted',False))
        assert not d.live_results.timer.isActive() and not d.live_results.poll_timer.isActive()
    finally:release.set();d.close();QApplication.processEvents()
