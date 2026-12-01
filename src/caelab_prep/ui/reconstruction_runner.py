"""Qt entry point for exporting and executing a standalone solver run."""
from __future__ import annotations
from ..product_identity import product_settings,data_directory

from pathlib import Path
import os
import re

from PySide6.QtCore import QTimer, QSettings
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QSpinBox, QVBoxLayout, QWidget, QApplication)

from ..reconstruction.runner import RunRequest, RunService
from ..reconstruction.runner.service import TERMINAL
from ..reconstruction.runner.paths import (SolverPathError, ensure_request_paths,
    path_issues, request_paths, safe_run_root)
from ..reconstruction.results.units import coherent_units


from .native_lifecycle import NativeDialog

class RunnerDialog(NativeDialog):
    def __init__(self,host=None,*,run_root=None):
        super().__init__(host)
        self.settings=QSettings(str(Path(run_root)/"ui-settings.ini"),QSettings.Format.IniFormat) if run_root is not None else product_settings("runtime",factory=QSettings)
        self.host=host;self.service=None;self.run_id=None;self._last_state=None;self.result_dialog=None;self._units={}
        self.setWindowTitle("OpenRadioss 해석 실행");self.setObjectName("reconstructionRunnerDialog");self.resize(900,680)
        layout=QVBoxLayout(self);form=QFormLayout();layout.addLayout(form)
        self.starter=QLineEdit();self.solver_root=QLineEdit();self.starter_exe=QLineEdit();self.engine_exe=QLineEdit();self.mpi=QLineEdit()
        self.starter.textChanged.connect(self._clear_units)
        default_root = data_directory("runs")
        if run_root is None and path_issues({'run folder': str(default_root)}): default_root = safe_run_root()
        self.run_root=QLineEdit(str(run_root or default_root))
        def path_row(label,edit,choose):
            row=QWidget();box=QHBoxLayout(row);box.setContentsMargins(0,0,0,0);box.addWidget(edit,1);button=QPushButton("찾기…");button.clicked.connect(choose);box.addWidget(button);form.addRow(label,row)
        path_row("Starter / Engine 입력",self.starter,lambda:self._pick_file(self.starter,"Radioss 입력 (*.rad)"))
        export=QPushButton("현재 모델에서 Starter / Engine 내보내기…");form.addRow(export);export.setEnabled(host is not None and hasattr(host,"session"));export.clicked.connect(self.export_model)
        path_row("솔버 설치 폴더",self.solver_root,self._pick_root)
        runtime_button=QPushButton("OpenCourant 다운로드 / 기존 설치 선택…")
        runtime_button.clicked.connect(self._open_runtime);form.addRow(runtime_button)
        path_row("Starter 실행 파일",self.starter_exe,lambda:self._pick_file(self.starter_exe))
        path_row("Engine 실행 파일",self.engine_exe,lambda:self._pick_file(self.engine_exe))
        from .solver_profile import SolverProfileSelector
        self.solver_profile=SolverProfileSelector(self.starter_exe,self.engine_exe,
            counts=lambda:(self.processes.value(),self.threads.value()),parent=self)
        form.addRow("요소 해석 프로필",self.solver_profile)
        path_row("MPI 실행 파일 (다중 프로세스)",self.mpi,lambda:self._pick_file(self.mpi))
        path_row("실행 기록 폴더",self.run_root,self._pick_runs)
        self.path_note=QLabel();self.path_note.setWordWrap(True);form.addRow(self.path_note)
        self.safe_run_button=QPushButton("호환되는 별도 폴더에서 실행")
        self.safe_run_button.setObjectName('runner.safe_folder')
        self.safe_run_button.clicked.connect(self.run_in_safe_folder)
        self.safe_run_button.hide();form.addRow(self.safe_run_button)
        self._path_problem=None
        counts=QWidget();row=QHBoxLayout(counts);row.setContentsMargins(0,0,0,0)
        self.threads=QSpinBox();self.threads.setRange(1,1024);self.processes=QSpinBox();self.processes.setRange(1,1024)
        self.timeout=QDoubleSpinBox();self.timeout.setRange(.1,1e8);self.timeout.setValue(3600);self.timeout.setSuffix(" s")
        for label,widget in [("스레드",self.threads),("프로세스",self.processes),("시간 제한",self.timeout)]:row.addWidget(QLabel(label));row.addWidget(widget)
        form.addRow(counts)
        unit_row=QWidget();unit_layout=QHBoxLayout(unit_row);unit_layout.setContentsMargins(0,0,0,0);self.unit_fields={}
        for key,label,choices in (("mass","질량",["kg","g","mg","Mg","t"]),("length","길이",["m","mm","cm"]),("time","시간",["s","ms","us"])):
            combo=QComboBox();combo.addItems(["unknown",*choices]);self.unit_fields[key]=combo;unit_layout.addWidget(QLabel(label));unit_layout.addWidget(combo)
        form.addRow("결과 출력 단위",unit_row)
        advanced_button=QPushButton("Engine 연속 실행 / 재시작 설정");advanced_button.setCheckable(True);form.addRow(advanced_button)
        self.sequence_controls=QWidget();sequence_form=QFormLayout(self.sequence_controls);sequence_form.setContentsMargins(0,0,0,0)
        self.engine_files=QPlainTextEdit();self.engine_files.setMaximumHeight(65);self.engine_files.setPlaceholderText("Engine 파일을 실행 순서대로 한 줄에 하나씩. 비우면 선택 입력의 Engine만 실행합니다.")
        sequence_form.addRow("Engine 순서",self.engine_files)
        choose_engines=QPushButton("Engine 파일 선택…");choose_engines.clicked.connect(self._pick_engines);sequence_form.addRow(choose_engines)
        self.restart_folder=QLineEdit();restart_row=QWidget();restart_layout=QHBoxLayout(restart_row);restart_layout.setContentsMargins(0,0,0,0);restart_layout.addWidget(self.restart_folder,1)
        choose_restart=QPushButton("찾기…");choose_restart.clicked.connect(self._pick_restart);restart_layout.addWidget(choose_restart)
        sequence_form.addRow("이전 restart 폴더",restart_row);sequence_form.addRow(QLabel("Engine 직접 실행은 이전 run의 모든 .rst partition을 복사합니다."))
        form.addRow(self.sequence_controls);self.sequence_controls.hide();advanced_button.toggled.connect(self.sequence_controls.setVisible)
        self.arguments=QLineEdit();form.addRow("추가 인자",self.arguments)
        actions=QHBoxLayout();layout.addLayout(actions)
        self.start_button=QPushButton("해석 시작");self.stop_button=QPushButton("정상 중지 / 재시작 저장");self.cancel_button=QPushButton("즉시 중단")
        for b in (self.start_button,self.stop_button,self.cancel_button):actions.addWidget(b)
        self.command=QComboBox();self.command.addItems(["INFO","ANIM","RFILE","OUTP","KILL"]);actions.addWidget(self.command)
        self.command.setToolTip("INFO: 상태, ANIM: 결과 프레임, RFILE: 재시작, OUTP: 출력, KILL: 재시작 없이 정상 중지")
        self.send_button=QPushButton("명령 전송");actions.addWidget(self.send_button)
        self.status=QLabel("입력과 재시작 파일의 사본으로 실행하고 단계별 기록을 저장합니다.");self.status.setWordWrap(True);layout.addWidget(self.status)
        self.progress=QLabel();layout.addWidget(self.progress)
        self.metrics=QLabel();self.metrics.setWordWrap(True);layout.addWidget(self.metrics)
        self.log=QPlainTextEdit();self.log.setReadOnly(True);layout.addWidget(self.log,1)
        bottom=QHBoxLayout();layout.addLayout(bottom)
        self.result_button=QPushButton("결과 등고선 열기");self.history_button=QPushButton("시간이력 열기");bottom.addWidget(self.result_button);bottom.addWidget(self.history_button)
        self.saved_runs=QComboBox();bottom.addWidget(self.saved_runs,1);reload=QPushButton("기록 새로고침");bottom.addWidget(reload)
        note=QLabel("실행 중 이 창을 닫으면 해당 해석이 중단됩니다.");layout.addWidget(note)
        self.start_button.clicked.connect(self.start_run);self.cancel_button.clicked.connect(self.cancel_run);self.stop_button.clicked.connect(lambda:self.send("STOP"))
        self.send_button.clicked.connect(lambda:self.send(self.command.currentText()));self.result_button.clicked.connect(lambda:self.open_results(False));self.history_button.clicked.connect(lambda:self.open_results(True))
        self.saved_runs.currentIndexChanged.connect(self._select_saved);reload.clicked.connect(self.load_records)
        self.timer=QTimer(self);self.timer.setInterval(100);self.timer.timeout.connect(self.refresh);self.timer.start()
        for name in ("starter","solver_root","starter_exe","engine_exe","mpi","arguments"):
            getattr(self,name).setText(str(self.settings.value("solver/"+name,"")))
        if run_root is None:self.run_root.setText(str(self.settings.value("solver/run_root",self.run_root.text())))
        for name in ("threads","processes","timeout"):
            widget=getattr(self,name)
            try:widget.setValue(float(self.settings.value("solver/"+name,widget.value())) if name=="timeout" else int(self.settings.value("solver/"+name,widget.value())))
            except (ValueError,TypeError):pass
        self.solver_profile.set_profile_id(str(self.settings.value("solver/experimental_profile","")))
        for field in (self.starter,self.solver_root,self.starter_exe,self.engine_exe,self.mpi,self.run_root):
            field.textChanged.connect(self._refresh_path_problem)
        self.processes.valueChanged.connect(self._refresh_path_problem)
        self.engine_files.textChanged.connect(self._refresh_path_problem)
        self._refresh_path_problem();self.load_records();self.refresh()
        QApplication.instance().aboutToQuit.connect(self._cleanup)

    def _pick_file(self,edit,filter="모든 파일 (*)"):
        path,_=QFileDialog.getOpenFileName(self,"파일 선택",edit.text(),filter)
        if path:edit.setText(path)

    def _open_runtime(self):
        from .reconstruction_runtime import open_runtime_dialog
        def selected(result):
            self.solver_root.setText(result['root']);self.starter_exe.setText(result['starter']);self.engine_exe.setText(result['engine'])
        return open_runtime_dialog(self,settings=self.settings,selected=selected)

    def _clear_units(self):
        self._units={}
        for widget in getattr(self,"unit_fields",{}).values():widget.setCurrentIndex(0)
        if hasattr(self,"engine_files"):self.engine_files.clear();self.restart_folder.clear()

    def _pick_engines(self):
        paths,_=QFileDialog.getOpenFileNames(self,"실행할 Engine 덱 순서 선택",self.starter.text(),"Radioss Engine (*.rad)")
        if paths:self.engine_files.setPlainText("\n".join(sorted(paths)))

    def _pick_restart(self):
        path=QFileDialog.getExistingDirectory(self,"이전 실행의 restart 파일 폴더",self.restart_folder.text())
        if path:self.restart_folder.setText(path)

    def _save_settings(self):
        for name in ("starter","solver_root","starter_exe","engine_exe","mpi","arguments","run_root"):
            self.settings.setValue("solver/"+name,getattr(self,name).text())
        for name in ("threads","processes","timeout"):self.settings.setValue("solver/"+name,getattr(self,name).value())
        self.settings.setValue("solver/experimental_profile",self.solver_profile.profile_id)
        self.settings.sync()

    def _pick_root(self):
        path=QFileDialog.getExistingDirectory(self,"솔버 설치 폴더",self.solver_root.text())
        if not path:return
        self.solver_root.setText(path);root=Path(path);directory=root/"exec" if (root/"exec").is_dir() else root
        files=list(directory.glob("*"));windows=os.name=="nt"
        for prefix,edit in [("starter",self.starter_exe),("engine",self.engine_exe)]:
            choices=sorted(p for p in files if p.is_file() and p.name.lower().startswith(prefix) and (p.suffix.lower()==".exe" if windows else not p.suffix))
            serial=[p for p in choices if not any(x in p.name.lower() for x in ("_impi","_ompi","_mpi"))]
            if serial or choices:edit.setText(str((serial or choices)[0]))

    def _pick_runs(self):
        if self.service is not None:
            current=self.service.snapshot()
            if current and current["state"] not in TERMINAL:self.status.setText("해석 중에는 실행 기록 폴더를 바꿀 수 없습니다.");return
        path=QFileDialog.getExistingDirectory(self,"실행 기록 폴더",self.run_root.text())
        if path:self.run_root.setText(path);self.load_records()

    def export_model(self):
        try:
            if getattr(self.host,"_busy",False) or not self.host._finish_pending_edits():return
            from .mesh_workflow import SolverExportDialog
            dialog=SolverExportDialog(self.host.session,self,solver_selection=self.solver_profile.selection())
            if dialog.exec():
                self.starter.setText(dialog.result["starter_path"]);self._units=dialog.result.get("units",{})
                for key,widget in self.unit_fields.items():widget.setCurrentText(self._units.get(key,"unknown"))
                selected=dialog.result.get("solver_selection")
                if selected is not None:
                    self.starter_exe.setText(selected["starter_executable"])
                    self.engine_exe.setText(selected["engine_executable"])
                    self.solver_profile.set_profile_id(selected["profile_id"])
                else:
                    self.solver_profile.set_profile_id("")
        except Exception as exc:self.status.setText(str(exc))

    def _service(self):
        if not self.run_root.text().strip(): raise ValueError('실행 기록 폴더를 지정하세요.')
        root=Path(self.run_root.text()).expanduser().resolve()
        if self.service is None or self.service.root!=root:
            if self.service is not None:
                current=self.service.snapshot()
                if current and current["state"] not in TERMINAL:raise RuntimeError("해석 중에는 실행 기록 폴더를 바꿀 수 없습니다.")
                if not self.service.close(timeout=0):raise RuntimeError("현재 해석을 먼저 중단하세요.")
                self.run_id=None;self._last_state=None
            self.service=RunService(root)
            self.destroyed.connect(lambda *_,owner=self.service:owner.close())
        return self.service

    def start_run(self):
        try:
            self.start_configured_run()
        except Exception as exc:self.status.setText(str(exc))

    def _configured_request(self):
        return RunRequest(self.starter.text(),self.starter_exe.text(),self.engine_exe.text(),
            solver_root=self.solver_root.text() or None,threads=self.threads.value(),processes=self.processes.value(),
            mpi_executable=self.mpi.text() or None,extra_arguments=self.arguments.text(),timeout=self.timeout.value(),units=coherent_units({key:w.currentText() for key,w in self.unit_fields.items()}),
            engine_inputs=tuple(line.strip() for line in self.engine_files.toPlainText().splitlines() if line.strip()),restart_from=self.restart_folder.text().strip() or None,
            solver_selection=self.solver_profile.selection())

    def _refresh_path_problem(self,*_):
        from types import SimpleNamespace
        try:
            # Path diagnosis must not disappear when another input (for
            # example MPI count or argument quoting) is temporarily invalid.
            selected=SimpleNamespace(starter=self.starter.text(),solver_root=self.solver_root.text() or None,
                starter_executable=self.starter_exe.text(),engine_executable=self.engine_exe.text(),
                mpi_executable=self.mpi.text() or None,processes=self.processes.value(),
                engine_inputs=tuple(line.strip() for line in self.engine_files.toPlainText().splitlines() if line.strip()))
            issues=path_issues(request_paths(selected,self.run_root.text()))
            self._path_problem=SolverPathError(issues,safe_root=safe_run_root()) if issues else None
        except (ValueError,OSError) as exc: self._path_problem=exc
        self.path_note.setText(str(self._path_problem) if self._path_problem else '')
        self.path_note.setVisible(bool(self._path_problem))
        self.safe_run_button.setVisible(bool(getattr(self._path_problem,'fixable',False)))

    def run_in_safe_folder(self):
        try:
            current=self.service.snapshot() if self.service else None
            if current and current['state'] not in TERMINAL:
                raise RuntimeError('해석 중에는 실행 기록 폴더를 바꿀 수 없습니다.')
            self._refresh_path_problem()
            if not getattr(self._path_problem,'fixable',False):
                raise ValueError('폴더 이동만으로 해결할 수 있는 실행 경로 문제가 아닙니다.')
            self.run_root.setText(self._path_problem.safe_root)
            return self.start_configured_run()
        except Exception as exc:
            self.status.setText(str(exc));return None

    def start_configured_run(self):
        if not self.run_root.text().strip(): raise ValueError('실행 기록 폴더를 지정하세요.')
        request=self._configured_request()
        ensure_request_paths(request,self.run_root.text())
        self.run_id=self._service().start(request);self._save_settings();self._last_state=None;self.refresh()
        return self.run_id

    def cancel_run(self):
        if self.service:self.service.cancel();self.refresh()

    def send(self,command):
        try:self._service().send(command);self.status.setText(f"/{command} 명령을 전송했습니다.")
        except Exception as exc:self.status.setText(str(exc))

    def load_records(self):
        try:
            service=self._service();records=service.records();selected=self.run_id
            self.saved_runs.blockSignals(True);self.saved_runs.clear()
            for row in records:self.saved_runs.addItem(f"{row['created_at'][:19]} · {Path(row['request']['starter']).name} · {row['state']}",row["id"])
            index=self.saved_runs.findData(selected);self.saved_runs.setCurrentIndex(index if index>=0 else len(records)-1);self.saved_runs.blockSignals(False)
            if selected is None:self.run_id=self.saved_runs.currentData()
        except Exception as exc:self.status.setText(str(exc))

    def _select_saved(self):
        self.run_id=self.saved_runs.currentData();self._last_state=None;self.refresh()

    def refresh(self):
        try:
            current=self.service.snapshot() if self.service is not None else None
            active=bool(current and current["state"] not in TERMINAL)
            if active:self.run_id=current["id"]
            record=self.service.snapshot(self.run_id) if self.service is not None and self.run_id else None
        except Exception as exc:self.status.setText(str(exc));return
        self.start_button.setEnabled(not active and self._path_problem is None);self.cancel_button.setEnabled(active)
        self.safe_run_button.setEnabled(not active)
        self.saved_runs.setEnabled(not active);self.run_root.setReadOnly(active)
        engine=active and record.get("phase")=="engine"
        self.stop_button.setEnabled(bool(engine));self.send_button.setEnabled(bool(engine))
        self.result_button.setEnabled(bool(record and any(re.search(r"A\d{3}$|\.vtu$",p,re.I) for p in record.get("artifacts",{}))))
        self.history_button.setEnabled(bool(record and any(re.search(r"T\d{2}$",p,re.I) for p in record.get("artifacts",{}))))
        if record:
            cache=record.get('results_file',{})
            if cache.get('files',0)>0 and cache.get('vtkhdf'):self.result_button.setEnabled(True)
            self.result_button.setToolTip(cache.get('message',''))
        if not record:return
        state=(record["state"],record.get("phase"),record.get("error"),record.get("active_engine"))
        if state!=self._last_state:
            labels={"preparing":"입력 준비","running":"실행 중","completed":"완료","failed":"실패","cancelled":"중단","interrupted":"이전 실행 중단","user_stopped":"사용자 정상 중지"}
            phase=f"Engine {state[3]:04d}" if state[1]=="engine" and state[3] is not None else state[1] or ""
            self.status.setText(f"{labels.get(state[0],state[0])} · {phase} {state[2] or ''}");self._last_state=state
            if state[0] in TERMINAL:self.load_records()
        p=record.get("progress",{});labels={"cycle":"최근 기록 cycle","time":"최근 기록 t","total_cycles":"최종 cycle","elapsed_seconds":"경과 s","remaining_seconds":"예상 잔여 s"}
        self.progress.setText(" · ".join(f"{labels.get(key,key)}={value:.7g}" for key,value in p.items()))
        cache=record.get('results_file',{})
        if cache:self.progress.setText(self.progress.text()+f"\n결과 캐시: {cache.get('state','waiting')} · {cache.get('files',0)} 프레임 · {cache.get('message','')}")
        metrics=record.get("control_state",{});units=record["request"].get("units",{})
        labels={"time_step":("dt",units.get("time","unknown")),"energy_error_percent":("에너지 오차","%"),
                "internal_energy":("내부 에너지",units.get("energy","unknown")),"kinetic_energy":("운동 에너지",units.get("energy","unknown")),
                "external_work":("외부 일",units.get("energy","unknown")),"relative_mass_error":("상대 질량 오차","")}
        values=[f"{label}={metrics[key]:.7g} {unit}" for key,(label,unit) in labels.items() if key in metrics]
        if "time_step_limiter" in metrics:values.append(f"dt 제한: {metrics['time_step_limiter']} {metrics['time_step_entity']}")
        self.metrics.setText(" · ".join(values))
        text=record.get("log_tail","")
        if not text:
            logs=[Path(record["workdir"])/s["log"] for s in record["stages"] if s.get("log")]
            if logs and logs[-1].is_file():
                with logs[-1].open("rb") as stream:stream.seek(max(0,logs[-1].stat().st_size-32768));text=stream.read().decode("utf-8",errors="replace")
        if self.log.toPlainText()!=text:self.log.setPlainText(text);self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    def open_results(self,history=False):
        try:
            record=self.service.snapshot(self.run_id)
            pattern=r"T\d{2}$" if history else r"A\d{3}$|\.vtu$"
            if record["id"]!=self.run_id:raise ValueError("실행 기록 ID가 일치하지 않습니다.")
            folder=(self.service.root/self.run_id).resolve();expected={}
            for relative,metadata in record["artifacts"].items():
                if not re.search(pattern,relative,re.I):continue
                path=(folder/relative).resolve()
                if not path.is_relative_to(folder):raise ValueError("실행 폴더 밖을 가리키는 결과 경로입니다.")
                expected[str(path)]=metadata["sha256"]
            paths=sorted(expected)
            cache=record.get('results_file',{})
            if not history and cache.get('files',0)>0 and cache.get('vtkhdf'):
                cached=Path(cache['vtkhdf']).resolve()
                if not cached.is_relative_to(folder):raise ValueError('실행 폴더 밖의 결과 캐시입니다.')
                paths=[str(cached)];relative=cached.relative_to(folder).as_posix()
                expected={str(cached):record['artifacts'][relative]['sha256']} if relative in record['artifacts'] else {}
            if not paths:raise ValueError("이 실행에 해당 결과 파일이 없습니다.")
            if self.result_dialog is None:
                from .reconstruction_results import ResultsDialog
                self.result_dialog=ResultsDialog(self);self.result_dialog.finished.connect(lambda:setattr(self,"result_dialog",None));self.result_dialog.finished.connect(self.result_dialog.deleteLater)
            dialog=self.result_dialog
            for key,widget in [("mass",dialog.mass_unit),("length",dialog.length_unit),("time",dialog.time_unit),("stress",dialog.stress_unit)]:
                index=widget.findText(record["request"]["units"].get(key,"unknown"));widget.setCurrentIndex(max(0,index))
            if history:dialog.load_history_files(paths,expected_hashes=expected)
            else:dialog.load_frames(paths,expected_hashes=expected)
            dialog.show();dialog.raise_()
        except Exception as exc:self.status.setText(str(exc))

    def _cleanup(self):
        if self.service is not None and not self.service.close(timeout=0):
            self.status.setText("해석 프로세스 정리를 기다리고 있습니다.");return False
        self.timer.stop()
        if self.result_dialog is not None:self.result_dialog.close()
        self._save_settings()
        return True

    def done(self,result):
        from .native_lifecycle import request_dialog_close
        if request_dialog_close(self,result) and self._cleanup():super().done(result)

    def closeEvent(self,event):
        super().closeEvent(event)


def install_runner_action(host):
    host.reconstruction_runner_dialog=None
    def open_dialog():
        if host.reconstruction_runner_dialog is None:
            dialog=RunnerDialog(host);host.reconstruction_runner_dialog=dialog
            dialog.finished.connect(lambda:setattr(host,"reconstruction_runner_dialog",None));dialog.finished.connect(dialog.deleteLater)
        host.reconstruction_runner_dialog.show();host.reconstruction_runner_dialog.raise_();host.reconstruction_runner_dialog.activateWindow()
    action=QAction("OpenRadioss 해석 실행…",host);action.setObjectName("reconstruction.run");action.triggered.connect(open_dialog)
    menu=next((host.command_menus[key] for key in ("Conditions","Analysis","Model","Tools","Edit") if key in host.command_menus),None)
    if menu is None:
        menu=host.menuBar().addMenu("Analysis");host.command_menus["Analysis"]=menu
    menu.addAction(action);host.reconstruction_runner_action=action
    return action
