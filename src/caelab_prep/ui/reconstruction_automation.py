"""Visible connection grants and exact-request approval in the desktop owner."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDockWidget,QWidget,QVBoxLayout,QFormLayout,QComboBox,
    QPushButton,QHBoxLayout,QLabel,QFileDialog,QPlainTextEdit,QCheckBox,QSpinBox,QDoubleSpinBox)


class AutomationDock(QDockWidget):
    def __init__(self,control):
        super().__init__('Local automation',control.host);self.control=control;self.policy=control.policy
        self.setObjectName('reconstructionAutomation');panel=QWidget();layout=QVBoxLayout(panel);self.setWidget(panel)
        form=QFormLayout();layout.addLayout(form)
        self.read=QComboBox()
        for label,value in [('Keep local','local'),('Structure','structure'),('Full values and pictures','full')]:self.read.addItem(label,value)
        self.write=QComboBox()
        for label,value in [('Read only','readonly'),('Ask for each action','ask'),('Allow changes','free')]:self.write.addItem(label,value)
        form.addRow('Read access',self.read);form.addRow('Changes',self.write)
        self.run_enabled=QCheckBox('Allow automated solver runs')
        self.run_threads=QSpinBox();self.run_threads.setRange(1,1024);self.run_threads.setValue(1)
        self.run_seconds=QDoubleSpinBox();self.run_seconds.setRange(.1,1e8);self.run_seconds.setValue(3600);self.run_seconds.setSuffix(' s')
        form.addRow(self.run_enabled);form.addRow('Total solver threads',self.run_threads);form.addRow('Maximum run time',self.run_seconds)
        for signal in (self.run_enabled.toggled,self.run_threads.valueChanged,self.run_seconds.valueChanged):signal.connect(self.configure_run)
        self.read.currentIndexChanged.connect(self.configure);self.write.currentIndexChanged.connect(self.configure)
        self.working=QLabel('No working folder selected');self.working.setWordWrap(True)
        self.templates=QLabel('No template folder selected');self.templates.setWordWrap(True)
        for kind,label in [('working',self.working),('templates',self.templates)]:
            layout.addWidget(label);button=QPushButton('Choose '+kind+' folder…');layout.addWidget(button);button.clicked.connect(lambda _,k=kind:self.choose(k))
        self.pending=QPlainTextEdit();self.pending.setReadOnly(True);layout.addWidget(self.pending)
        row=QHBoxLayout();self.approve=QPushButton('Approve exact action');self.reject=QPushButton('Reject');row.addWidget(self.approve);row.addWidget(self.reject);layout.addLayout(row)
        self.approve.clicked.connect(lambda:self.decide(True));self.reject.clicked.connect(lambda:self.decide(False))
        self.status=QLabel('Every new connection starts read-only with local reads.');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.policy.on_pending=lambda request:self.refresh()
        control.host.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,self);self.refresh()

    def configure(self):
        self.policy.configure(read_level=self.read.currentData(),write_mode=self.write.currentData());self.refresh()

    def configure_run(self,*_):
        self.policy.run_enabled=self.run_enabled.isChecked()
        self.policy.max_threads=self.run_threads.value()
        self.policy.max_run_seconds=self.run_seconds.value() if self.policy.run_enabled else None

    def choose(self,kind):
        path=QFileDialog.getExistingDirectory(self,'Choose '+kind+' folder')
        if path:self.policy.configure(**{kind:path});getattr(self,kind).setText(path)

    def refresh(self):
        import json
        request=next(iter(self.policy.pending.values()),None)
        self.pending.setPlainText('No pending action.' if request is None else request.action+'\n'+json.dumps(request.params,ensure_ascii=False,indent=2))
        self.approve.setEnabled(request is not None);self.reject.setEnabled(request is not None)

    def decide(self,approve):
        request=next(iter(self.policy.pending.values()),None)
        if request is None:return
        self.policy.decide(request.id,approve)
        if approve:
            try:
                result=self.control._request(request.action,request.params)
                self.status.setText('Approved action applied. The client may read the current document.')
                self.control._publish('automation.applied',{'approval_id':request.id,'result':self.policy.redact(result)})
            except Exception as exc:self.status.setText(str(exc))
        else:self.status.setText('Action rejected. The document was not changed.')
        self.refresh()
