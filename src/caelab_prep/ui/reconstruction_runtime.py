"""Native solver installation, offline zip and existing-folder selection."""
from __future__ import annotations
from ..product_identity import product_settings,data_directory
from pathlib import Path
from threading import Event
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QSettings, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QProgressBar, QPushButton, QVBoxLayout, QWidget)
from .native_lifecycle import NativeDialog
from ..reconstruction.runtime_install import catalog, native_target, inspect_runtime, install_package


class _Signals(QObject):
    progress = Signal(str, object, object)
    settled = Signal(object, object, object)


class _InstallTask(QRunnable):
    def __init__(self, package, destination, archive, installer):
        super().__init__();self.setAutoDelete(False)
        self.package=package;self.destination=destination;self.archive=archive;self.installer=installer
        self.signals=_Signals();self.cancelled=Event();self.completed=Event()

    def run(self):
        result=None;error=None
        try:
            result=self.installer(self.package,self.destination,archive=self.archive,
                cancel=self.cancelled,progress=self.signals.progress.emit)
        except Exception as exc:error=exc
        finally:self.completed.set()
        self.signals.settled.emit(self,result,error)


class RuntimeDialog(NativeDialog):
    selected = Signal(object)

    def __init__(self,host=None,*,settings=None,installer=install_package):
        super().__init__(host);self._jobs=[];self.installer=installer
        self.settings=settings if settings is not None else product_settings('runtime',factory=QSettings)
        self.setWindowTitle('OpenCourant solver installation');self.resize(760,420)
        outer=QVBoxLayout(self);form=QFormLayout();outer.addLayout(form)
        self.target=QComboBox()
        for key,label in [('win64','Windows x86-64'),('linux64','Linux x86-64'),('linuxa64','Linux ARM64')]:
            self.target.addItem(label,key)
        try:self.target.setCurrentIndex(self.target.findData(native_target()))
        except ValueError:self.target.setCurrentIndex(-1)
        form.addRow('Package platform',self.target)
        self.release=QLabel();form.addRow('Pinned release',self.release)
        default=data_directory('solvers')
        self.destination=QLineEdit(str(self.settings.value('runtime/install_parent',str(default))))
        self.archive=QLineEdit();self.archive.setPlaceholderText('Blank: download the official package')
        self.existing=QLineEdit(str(self.settings.value('solver/solver_root','')))
        for label,edit,slot in [('Install in',self.destination,self._choose_destination),
                                ('Offline official ZIP',self.archive,self._choose_archive),
                                ('Existing solver folder',self.existing,self._choose_existing)]:
            row=QWidget();box=QHBoxLayout(row);box.setContentsMargins(0,0,0,0);box.addWidget(edit,1)
            button=QPushButton('Browse…');button.clicked.connect(slot);box.addWidget(button);form.addRow(label,row)
        self.notice=QLabel('OpenCourant is free software. The complete official package and its licenses are retained. Solver folders remain separate from the application and are preserved when the application is updated or removed.')
        self.notice.setWordWrap(True);outer.addWidget(self.notice)
        actions=QHBoxLayout();outer.addLayout(actions)
        self.install_button=QPushButton('Download / install selected release');self.use_button=QPushButton('Use existing folder');self.cancel_button=QPushButton('Cancel installation')
        for button in (self.install_button,self.use_button,self.cancel_button):actions.addWidget(button)
        self.progress=QProgressBar();self.progress.setRange(0,1000);outer.addWidget(self.progress)
        self.status=QLabel('Choose an existing installation or install a verified official package.');self.status.setWordWrap(True);outer.addWidget(self.status)
        self.target.currentIndexChanged.connect(self._target_changed);self._target_changed()
        self.install_button.clicked.connect(self.start_install);self.use_button.clicked.connect(self.use_existing)
        self.cancel_button.clicked.connect(self.cancel_install);self._busy(False)

    def _target_changed(self,*_):
        package=catalog().get(self.target.currentData())
        self.release.setText(package.release if package else 'No automatic package for this platform')

    def _choose_destination(self):
        value=QFileDialog.getExistingDirectory(self,'Solver installation parent',self.destination.text())
        if value:self.destination.setText(value)

    def _choose_archive(self):
        value,_=QFileDialog.getOpenFileName(self,'Official OpenCourant package',self.archive.text(),'ZIP archives (*.zip)')
        if value:self.archive.setText(value)

    def _choose_existing(self):
        value=QFileDialog.getExistingDirectory(self,'Existing solver installation',self.existing.text())
        if value:self.existing.setText(value)

    def _busy(self,value):
        for widget in (self.target,self.destination,self.archive,self.existing,self.install_button,self.use_button):widget.setEnabled(not value)
        self.cancel_button.setEnabled(value)

    def _select(self,result):
        if result['target']!=native_target():
            raise ValueError('This package targets another platform. It was preserved, but cannot be selected for local execution.')
        for key,value in [('solver_root',result['root']),('starter_exe',result['starter']),('engine_exe',result['engine'])]:
            self.settings.setValue('solver/'+key,value)
        self.settings.setValue('runtime/install_parent',self.destination.text());self.settings.sync()
        self.selected.emit(result)
        self.status.setText('Selected solver: '+result['root'])

    def use_existing(self):
        if self._jobs:return
        try:self._select(inspect_runtime(self.existing.text(),target=self.target.currentData()))
        except Exception as exc:self.status.setText(str(exc))

    def start_install(self):
        if self._jobs:return
        try:
            package=catalog()[self.target.currentData()]
            if not self.destination.text().strip():raise ValueError('Choose a solver installation folder.')
            task=_InstallTask(package,self.destination.text(),self.archive.text().strip() or None,self.installer)
            task.signals.progress.connect(self._progress,Qt.QueuedConnection)
            task.signals.settled.connect(self._settled,Qt.QueuedConnection)
            self._jobs.append(task);self._busy(True);self.progress.setValue(0);self.status.setText('Preparing solver installation…')
            QThreadPool.globalInstance().start(task)
        except Exception as exc:self.status.setText(str(exc))

    def _progress(self,phase,done,total):
        if getattr(self,'_native_close_requested',False):return
        self.progress.setRange(0,1000 if total else 0)
        if total:self.progress.setValue(int(1000*done/total))
        self.status.setText(f'{phase}: {done:,}'+(f' / {total:,} bytes' if total else ' bytes'))

    def _settled(self,task,result,error):
        if task in self._jobs:self._jobs.remove(task)
        if getattr(self,'_native_close_requested',False):return
        self._busy(False)
        if error is not None:self.status.setText(str(error));return
        self.existing.setText(result['root'])
        if task.cancelled.is_set():
            self.status.setText('Installation was already published before cancellation. It is preserved but has not been selected.');return
        try:self._select(result)
        except Exception as exc:self.status.setText(str(exc))

    def cancel_install(self):
        for task in self._jobs:task.cancelled.set()
        self.status.setText('Cancelling installation…')


def open_runtime_dialog(host,*,settings=None,selected=None):
    dialog=RuntimeDialog(host,settings=settings)
    if selected is not None:dialog.selected.connect(selected)
    dialog.finished.connect(dialog.deleteLater);dialog.show();dialog.raise_();return dialog


def install_runtime_action(host):
    action=QAction('OpenCourant solver installation…',host);action.setObjectName('reconstruction.runtime')
    action.triggered.connect(lambda:open_runtime_dialog(host))
    menu=next((host.command_menus[key] for key in ('Tools','Analysis','Conditions','Model') if key in host.command_menus),None)
    if menu is None:menu=host.menuBar().addMenu('Tools');host.command_menus['Tools']=menu
    menu.addAction(action);host.reconstruction_runtime_action=action;return action
