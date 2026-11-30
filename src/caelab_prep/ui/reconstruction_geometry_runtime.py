"""Explicit native setup for the CAD and patched Netgen worker runtimes."""
from __future__ import annotations

from pathlib import Path
from threading import Event
import tempfile

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)
from shiboken6 import isValid

from ..reconstruction.geometry_runtime import (cad_interpreter, configuration_path,
    load_configuration, parse_probe, probe_command, save_runtime)
from ..reconstruction.geometry_install import install_geometry, run_command
from .native_lifecycle import NativeDialog


class _Signals(QObject):
    progress = Signal(str)
    settled = Signal(object, object, object)


class _Job(QRunnable):
    def __init__(self, operation, kind, values):
        super().__init__(); self.setAutoDelete(False)
        self.operation=operation; self.kind=kind; self.values=values
        self.cancelled=Event(); self.completed=Event(); self.signals=_Signals()

    def run(self):
        result=error=None
        try:
            if self.operation=='install':
                result=install_geometry(self.kind, self.values['destination'],
                    cancel=self.cancelled, progress=self.signals.progress.emit)
            else:
                command,env=probe_command(self.kind,self.values['python'],self.values.get('prefix',''))
                with tempfile.TemporaryDirectory(prefix='beidprep-geometry-check-') as temporary:
                    log=Path(temporary)/'check.log'
                    run_command(command,log=log,env=env,cancel=self.cancelled,
                        progress=self.signals.progress.emit,timeout=45)
                    result=parse_probe(log.read_text(encoding='utf-8',errors='replace'))
                if not result['usable']: raise RuntimeError(result['detail'])
                if self.cancelled.is_set(): raise InterruptedError('Runtime check cancelled')
                result.update(save_runtime(self.kind,self.values['python'],self.values.get('prefix','')))
        except Exception as exc: error=exc
        finally: self.completed.set()
        self.signals.settled.emit(self,result,error)


class GeometryRuntimeDialog(NativeDialog):
    selected = Signal(object)

    def __init__(self,host=None):
        super().__init__(host); self.host=host; self._jobs=[]
        self.setWindowTitle('CAD and meshing runtime setup'); self.resize(860,650)
        layout=QVBoxLayout(self)
        note=QLabel('Install public geometry kernels or select existing Python environments. Each selection runs a small native geometry check before it is saved. These workers stay separate from the desktop Python environment.')
        note.setWordWrap(True);layout.addWidget(note)
        try: current=load_configuration(); error=''
        except RuntimeError as exc: current={}; error=str(exc)
        form=QFormLayout();layout.addLayout(form)
        self.cad_python=QLineEdit(current.get('cad',{}).get('python',''))
        self.netgen_python=QLineEdit(current.get('netgen',{}).get('python',''))
        self.netgen_prefix=QLineEdit(current.get('netgen',{}).get('prefix',''))
        self.netgen_prefix.setPlaceholderText('Blank for a package installed directly in the selected Python')
        self._edits=[self.cad_python,self.netgen_python,self.netgen_prefix]
        self._browse=[]
        for label,edit,directory in [('CAD Python',self.cad_python,False),('Netgen Python',self.netgen_python,False),('Netgen install prefix',self.netgen_prefix,True)]:
            row=QWidget();box=QHBoxLayout(row);box.setContentsMargins(0,0,0,0);box.addWidget(edit,1)
            button=QPushButton('Browse…');box.addWidget(button);self._browse.append(button)
            button.clicked.connect(lambda checked=False,e=edit,d=directory:self.browse(e,d));form.addRow(label,row)
        row=QHBoxLayout();layout.addLayout(row)
        self.check_cad=QPushButton('Check and use CAD Python');self.check_netgen=QPushButton('Check and use Netgen')
        row.addWidget(self.check_cad);row.addWidget(self.check_netgen)
        self.check_cad.clicked.connect(lambda:self.check('cad'));self.check_netgen.clicked.connect(lambda:self.check('netgen'))
        override=QLabel('CAELAB_CAD_PYTHON and CAELAB_NETGEN_* environment variables override these saved choices. Close an active geometry window and reopen it after changing its runtime.')
        override.setWordWrap(True);layout.addWidget(override)
        self.kind=QComboBox();self.kind.addItem('PythonOCC 7.7.2 — CAD geometry','cad');self.kind.addItem('Netgen 6.2.2608 + public patches + exact edge bindings','netgen')
        self.destination=QLineEdit(str(configuration_path().parent));self._edits.append(self.destination)
        install_form=QFormLayout();layout.addLayout(install_form);install_form.addRow('Install runtime',self.kind)
        row=QWidget();box=QHBoxLayout(row);box.setContentsMargins(0,0,0,0);box.addWidget(self.destination,1)
        browse=QPushButton('Browse…');box.addWidget(browse);self._browse.append(browse);browse.clicked.connect(lambda:self.browse(self.destination,True))
        install_form.addRow('Installation folder',row)
        requirements=QLabel('CAD installation needs 3 GiB free. Patched Netgen builds from public source and needs 8 GiB, Git, and a C++ compiler (Windows: Visual Studio 2022 Build Tools; Linux: compiler and zlib development headers). Existing runtimes are preserved. No system environment settings are changed.')
        requirements.setWordWrap(True);layout.addWidget(requirements)
        buttons=QHBoxLayout();layout.addLayout(buttons)
        self.install_button=QPushButton('Download and install selected runtime');self.cancel_button=QPushButton('Cancel');close=QPushButton('Close')
        for button in (self.install_button,self.cancel_button,close):buttons.addWidget(button)
        self.install_button.clicked.connect(self.install);self.cancel_button.clicked.connect(self.cancel);close.clicked.connect(self.close)
        self.log=QPlainTextEdit();self.log.setReadOnly(True);self.log.setMaximumBlockCount(1200);layout.addWidget(self.log,1)
        self.status=QLabel(error or 'Choose an existing interpreter or install a new runtime. A standard Netgen wheel lacks the required exact edge bindings.')
        self.status.setWordWrap(True);layout.addWidget(self.status);self._busy(False)

    def browse(self,edit,directory):
        if directory:value=QFileDialog.getExistingDirectory(self,'Geometry runtime folder',edit.text())
        else:value=QFileDialog.getOpenFileName(self,'Python executable',edit.text(),'All files (*)')[0]
        if value:edit.setText(value)

    def _busy(self,value):
        for widget in [*self._edits,*self._browse,self.kind,self.check_cad,self.check_netgen,self.install_button]:widget.setEnabled(not value)
        self.cancel_button.setEnabled(value)

    def _start(self,operation,kind,values):
        if self._jobs:return
        task=_Job(operation,kind,values);task.signals.progress.connect(self._progress,Qt.QueuedConnection)
        task.signals.settled.connect(self._settled,Qt.QueuedConnection)
        self._jobs.append(task);self._busy(True);self.log.clear();self.status.setText('Installing…' if operation=='install' else 'Checking selected runtime…')
        QThreadPool.globalInstance().start(task)

    def check(self,kind):
        values={'python':self.cad_python.text().strip() if kind=='cad' else self.netgen_python.text().strip()}
        if kind=='netgen':values['prefix']=self.netgen_prefix.text().strip()
        self._start('check',kind,values)

    def install(self):
        if not self.destination.text().strip():self.status.setText('Choose an installation folder.');return
        self._start('install',self.kind.currentData(),{'destination':self.destination.text().strip()})

    def _progress(self,text):
        if not getattr(self,'_native_close_requested',False):self.log.appendPlainText(text.rstrip())

    def _settled(self,task,result,error):
        if task in self._jobs:self._jobs.remove(task)
        if getattr(self,'_native_close_requested',False):return
        self._busy(False)
        if error is not None:self.status.setText(str(error));return
        if task.kind=='cad':
            self.cad_python.setText(result['python'])
            for name in ('reconstruction_cad_document_dialog','reconstruction_cad_dialog'):
                window=getattr(self.host,name,None)
                if window is not None and isValid(window) and getattr(window,'process',None) is None:
                    window.worker.setText(cad_interpreter())
        else:
            self.netgen_python.setText(result['python']);self.netgen_prefix.setText(result.get('prefix',''))
        self.status.setText('Saved '+task.kind+' runtime: '+result['detail']);self.selected.emit(result)

    def cancel(self):
        for task in self._jobs:task.cancelled.set()
        self.status.setText('Cancelling owned runtime work…')


def open_geometry_runtime(host):
    current=getattr(host,'geometry_runtime_dialog',None)
    if current is not None and isValid(current) and not getattr(current,'_native_close_requested',False):
        current.show();current.raise_();return current
    dialog=GeometryRuntimeDialog(host);host.geometry_runtime_dialog=dialog
    dialog.finished.connect(dialog.deleteLater);dialog.show();dialog.raise_();return dialog


def install_geometry_runtime_action(host):
    action=QAction('CAD and meshing runtime setup…',host);action.setObjectName('reconstruction.geometry_runtime')
    action.triggered.connect(lambda:open_geometry_runtime(host))
    menu=host.command_menus.get('Tools')
    if menu is None:menu=host.menuBar().addMenu('Tools');host.command_menus['Tools']=menu
    menu.addAction(action);host.geometry_runtime_action=action;return action
