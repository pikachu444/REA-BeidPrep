"""Independent semantic and lifecycle checks for an already-open live view."""
from dataclasses import replace
import threading

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from caelab_prep.reconstruction.results import ResultField
from caelab_prep.reconstruction.results.animation_cache import update_animation_cache, AnimationCacheSource
from caelab_prep.ui.reconstruction_results import ResultsDialog
from test_live_view import inputs, wait


@pytest.mark.parametrize('change', ['components', 'association', 'basis', 'quantity', 'value_form'])
def test_follow_preserves_inspected_component_when_field_semantics_change(tmp_path, qt_widgets, change):
    paths, frames = inputs(tmp_path, 2)
    first = ResultField('Selected stress', 'element', np.full(6, 10.), 'MPa', 'stress', 'global', ('xx',))
    options = {'components': ('yy',)} if change == 'components' else {change: {
        'association': 'node', 'basis': 'material', 'quantity': 'strain', 'value_form': 'imaginary'}[change]}
    if change == 'association':
        options['values'] = np.full(9, 20.)
        options['coverage'] = None
    second = replace(first, **options)
    frames = [replace(frame, fields={**frame.fields, 'Selected stress': field}) for frame, field in zip(frames, (first, second))]
    def reader(path, **kwargs):
        return frames[paths.index(path)]
    target = tmp_path / 'semantics.vtkhdf'
    update_animation_cache(paths[:1], target, reader=reader)
    dialog = ResultsDialog()
    try:
        dialog.load_frames([target])
        wait(lambda: dialog.frame is not None and not dialog._loading)
        dialog.live_results.timer.stop()
        wait(lambda: dialog.live_results.job is None)
        dialog.field.setCurrentIndex(dialog.field.findData('Selected stress'))
        inspected = dialog.frame
        dialog.live_results.follow.setChecked(True)
        dialog.live_results.timer.stop()
        wait(lambda: dialog.live_results.job is None)
        update_animation_cache(paths, target, reader=reader)
        dialog.live_results.check(force=True)
        wait(lambda: dialog.live_results.job is None)
        assert len(dialog.paths) == 2
        assert dialog.frame is inspected and dialog.frame_index == 0
        assert not dialog.live_results.follow.isChecked()
        assert dialog.component.currentText() == 'xx'
    finally:
        dialog.close()
        QApplication.processEvents()


def test_close_retains_live_refresh_owner_until_worker_acknowledges_cancel(tmp_path, qt_widgets, monkeypatch):
    paths, _ = inputs(tmp_path, 1)
    target = tmp_path / 'owned.vtkhdf'
    update_animation_cache(paths, target)
    dialog = ResultsDialog()
    entered, release = threading.Event(), threading.Event()
    original = AnimationCacheSource.refreshed
    def delayed(source, **kwargs):
        entered.set()
        assert release.wait(5), 'Test did not release live refresh'
        return original(source, **kwargs)
    job = None
    try:
        dialog.load_frames([target])
        wait(lambda: dialog.frame is not None and not dialog._loading)
        dialog.live_results.timer.stop()
        wait(lambda: dialog.live_results.job is None)
        monkeypatch.setattr(AnimationCacheSource, 'refreshed', delayed)
        dialog.live_results.check(force=True)
        wait(entered.is_set)
        job = dialog.live_results.job
        finished = []
        dialog.finished.connect(finished.append)
        dialog.close()
        QApplication.processEvents()
        assert job['cancel'].is_set()
        assert not job['done'].is_set()
        assert not finished, 'Native result dialog closed before its live refresh worker completed'
    finally:
        release.set()
        if job is not None:
            wait(lambda: job['done'].is_set() and not job['thread'].is_alive())
        dialog.close()
        QApplication.processEvents()


def test_manual_frame_choice_wins_over_inflight_latest_frame(tmp_path, qt_widgets, monkeypatch):
    paths, _ = inputs(tmp_path, 2)
    target = tmp_path / 'manual.vtkhdf'
    update_animation_cache(paths[:1], target)
    dialog = ResultsDialog()
    entered, release = threading.Event(), threading.Event()
    original = AnimationCacheSource.frame
    def delayed(source, index, **kwargs):
        if index == 1:
            entered.set()
            assert release.wait(5), 'Test did not release latest-frame read'
        return original(source, index, **kwargs)
    job = None
    try:
        dialog.load_frames([target])
        wait(lambda: dialog.frame is not None and not dialog._loading)
        dialog.live_results.timer.stop()
        wait(lambda: dialog.live_results.job is None)
        selected = dialog.frame
        update_animation_cache(paths, target)
        monkeypatch.setattr(AnimationCacheSource, 'frame', delayed)
        dialog.live_results.follow.setChecked(True)
        dialog.live_results.timer.stop()
        wait(entered.is_set)
        job = dialog.live_results.job
        dialog.select_frame(0)
        assert not dialog.live_results.follow.isChecked()
        release.set()
        wait(lambda: dialog.live_results.job is None)
        assert len(dialog.paths) == 2
        assert dialog.frame is selected and dialog.frame_index == 0
    finally:
        release.set()
        if job is not None:
            wait(lambda: job['done'].is_set() and not job['thread'].is_alive())
        dialog.close()
        QApplication.processEvents()
