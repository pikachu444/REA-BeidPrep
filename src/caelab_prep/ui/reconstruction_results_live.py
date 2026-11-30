"""Keep an open native result view attached to a growing committed cache."""
import threading
from types import SimpleNamespace

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget,QHBoxLayout,QCheckBox,QPushButton,QLabel

from ..reconstruction.results import ResultError
from ..reconstruction.results.animation_cache import AnimationCacheSource


class LiveCacheControls(QWidget):
    def __init__(self,dialog):
        super().__init__(dialog);self.dialog=dialog;self.source=None;self.job=None;self.owned=[]
        if not hasattr(dialog,'_jobs'):dialog._jobs=[]
        row=QHBoxLayout(self);row.setContentsMargins(0,0,0,0)
        self.automatic=QCheckBox('새 프레임 자동 갱신');self.follow=QCheckBox('최신 프레임 따라가기')
        self.refresh=QPushButton('새 프레임 확인');self.state=QLabel()
        for widget in (self.automatic,self.follow,self.refresh,self.state):row.addWidget(widget)
        row.addStretch()
        self.automatic.setToolTip('완료된 캐시 프레임을 추가합니다. 현재 보고 있는 프레임과 표시 설정은 유지됩니다.')
        self.follow.setToolTip('새 프레임이 도착하면 마지막 프레임을 표시합니다. 직접 프레임을 선택하면 따라가기가 해제됩니다.')
        self.timer=QTimer(self);self.timer.setInterval(1000);self.timer.timeout.connect(self.check)
        self.poll_timer=QTimer(self);self.poll_timer.setInterval(30);self.poll_timer.timeout.connect(self.poll)
        self.automatic.toggled.connect(self._automatic);self.follow.toggled.connect(self._follow)
        self.refresh.clicked.connect(lambda:self.check(force=True));self.hide()

    def _cancel(self):
        if self.job is not None:self.job['cancel'].set();self.job=None
        if self.owned:self.poll_timer.start()
        else:self.poll_timer.stop()

    def reset(self):
        self._cancel();self.timer.stop();self.source=None
        for widget in (self.automatic,self.follow):widget.blockSignals(True);widget.setChecked(False);widget.blockSignals(False)
        self.hide()

    def attach(self,source,*,pinned=False):
        self.reset()
        if not isinstance(source,AnimationCacheSource):return
        self.source=source;self.show()
        for widget in (self.automatic,self.follow,self.refresh):widget.setEnabled(not pinned)
        self.state.setText('저장된 실행 기록 · 고정된 파일' if pinned else f'{len(source):,} 프레임 · 현재 프레임 유지')
        self.automatic.setChecked(not pinned)

    def _automatic(self,enabled):
        if enabled and self.source is not None:self.timer.start();self.check()
        else:
            self.timer.stop();self._cancel();self.follow.setChecked(False)
            if self.source is not None:self.state.setText(f'{len(self.source):,} 프레임 · 자동 갱신 중지')

    def _follow(self,enabled):
        if not enabled:
            if self.source is not None:self.state.setText(f'{len(self.source):,} 프레임 · 현재 프레임 유지')
            return
        self.dialog.play.setChecked(False)
        self.automatic.setChecked(True);self.check(force=True)

    def check(self,*,force=False):
        d=self.dialog
        if self.source is None or self.job is not None or d._closed or getattr(d,'_native_close_requested',False) or not self.refresh.isEnabled():return
        if not force and not self.automatic.isChecked():return
        source=self.source;generation=d._generation;index=d.frame_index
        follow=self.follow.isChecked() and not d._loading
        job={'cancel':threading.Event(),'done':threading.Event(),'source':source,'generation':generation,'answer':None,'error':None}
        job['owner']=SimpleNamespace(cancelled=job['cancel'],completed=job['done'])
        self.job=job;self.owned.append(job);d._jobs.append(job['owner'])
        def check_cancelled():
            if job['cancel'].is_set():raise ResultError('CANCELLED','live result refresh cancelled')
        def work():
            try:
                snapshot=source.refreshed(check_cancelled=check_cancelled) or source
                check_cancelled()
                frame=snapshot.frame(len(snapshot)-1,check_cancelled=check_cancelled) if follow and index!=len(snapshot)-1 else None
                check_cancelled();job['answer']=(snapshot,frame)
            except Exception as exc:job['error']=str(exc)
            finally:job['done'].set()
        job['thread']=threading.Thread(target=work,daemon=True,name='result-cache-refresh');job['thread'].start();self.poll_timer.start()

    def poll(self):
        d=self.dialog
        if getattr(d,'_native_close_requested',False):self.timer.stop();self._cancel()
        for retired in self.owned[:]:
            if retired['done'].is_set() and not retired['thread'].is_alive():
                self.owned.remove(retired);d._jobs.remove(retired['owner'])
        if not self.owned:self.poll_timer.stop()
        job=self.job
        if job is None or not job['done'].is_set() or job['thread'].is_alive():return
        self.job=None
        if job['cancel'].is_set() or d._closed or self.source is not job['source'] or d._series_source is not job['source']:return
        if job['error']:
            self.automatic.setChecked(False);self.state.setText('갱신 중지 · 현재 결과 유지');d.status.setText(job['error']);return
        source,frame=job['answer'];self.source=source;d._series_source=source
        if len(source)!=len(d.paths):
            d.paths=[source.path]*len(source)
            d.slider.blockSignals(True);d.slider.setRange(0,len(source)-1);d.slider.setValue(d.frame_index);d.slider.blockSignals(False)
            if not d._loading:d._update_frame_label()
        if frame is not None and self.follow.isChecked() and d._generation==job['generation'] and not d._loading:
            name=d.field.currentData();old=d.frame.fields.get(name) if d.frame is not None else None;new=frame.fields.get(name)
            component=d.component.currentData()
            def contract(field):return (field.association,field.quantity,field.basis,field.components,field.value_form,field.unit,field.values.shape[1])
            if name is not None and (new is None or old is not None and contract(new)!=contract(old) or isinstance(component,int) and component>=new.values.shape[1]):
                self.follow.setChecked(False);d.status.setText('새 프레임에서 선택한 결과의 위치·성분·좌표계·표현·단위가 달라 따라가기를 멈췄습니다. 현재 결과를 유지합니다.')
            else:
                d._generation+=1;d.frame_index=len(source)-1
                d.slider.blockSignals(True);d.slider.setValue(d.frame_index);d.slider.blockSignals(False)
                d._cache[d.frame_index]=frame
                while len(d._cache)>3:d._cache.popitem(last=False)
                d._times[d.frame_index]=frame.time;d.set_frame(frame)
        self.state.setText(f'{len(source):,} 프레임 · '+('최신 프레임 따라가기' if self.follow.isChecked() else '현재 프레임 유지'))
