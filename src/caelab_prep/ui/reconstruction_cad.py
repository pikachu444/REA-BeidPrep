"""Native CAD extraction workflow using a separately installed OCCT worker."""
from __future__ import annotations
from ..product_identity import product_settings
import json
import os
from pathlib import Path
import shutil
import sys
from uuid import uuid4
import numpy as np
from PySide6.QtCore import QProcess,QProcessEnvironment,QSettings
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QComboBox,QDialog,QDoubleSpinBox,QFileDialog,QFormLayout,
    QHBoxLayout,QLabel,QLineEdit,QProgressBar,QPushButton,QSpinBox,QSplitter,
    QTableWidget,QTableWidgetItem,QTextBrowser,QVBoxLayout,QWidget)
from .viewport import MeshViewport


from .native_lifecycle import NativeDialog
from .cad_worker_config import cad_python, require_cad_python, cad_process_environment
from ..reconstruction.worker_paths import source_root as worker_source_root, module_arguments

class CadDialog(NativeDialog):
    def __init__(self,host,*,worker=None,enable_preview=True):
        super().__init__(host);self.host=host;self.report=None;self.report_folder=None;self.process=None;self.cancel_file=None
        self.setWindowTitle("CAD midsurface extraction");self.resize(1180,780)
        self.settings=product_settings('cad',factory=QSettings)
        layout=QVBoxLayout(self);split=QSplitter();layout.addWidget(split,1)
        self.viewport=MeshViewport(self) if enable_preview else None
        if self.viewport:split.addWidget(self.viewport)
        panel=QWidget();column=QVBoxLayout(panel);split.addWidget(panel)
        form=QFormLayout();column.addLayout(form)
        self.source=QLineEdit();self.output=QLineEdit()
        self.worker=QLineEdit(cad_python(worker, self.settings.value('cadPython','')))
        for label,field,kind in [('CAD file',self.source,'file'),('Output folder',self.output,'folder'),('Python with pythonocc-core',self.worker,'worker')]:
            row=QHBoxLayout();row.addWidget(field);button=QPushButton('Browse…');row.addWidget(button);form.addRow(label,row)
            button.clicked.connect(lambda checked=False,f=field,k=kind:self.browse(f,k))
        self.samples=QSpinBox();self.samples.setRange(3,2147483647);self.samples.setValue(5)
        self.samples.setToolTip('Wall grid resolution. Larger values increase work quadratically; available memory and the configured time limit are checked by the CAD worker.')
        self.timeout=QDoubleSpinBox();self.timeout.setRange(.1,86400);self.timeout.setValue(300)
        self.step=QDoubleSpinBox();self.step.setDecimals(6);self.step.setRange(.000001,1e6);self.step.setValue(.1)
        form.addRow('Wall samples per direction',self.samples);form.addRow('Time limit per solid (s)',self.timeout);form.addRow('Thickness grouping step',self.step)
        row=QHBoxLayout();self.run_button=QPushButton('Extract midsurfaces');self.cancel_button=QPushButton('Cancel')
        row.addWidget(self.run_button);row.addWidget(self.cancel_button);column.addLayout(row)
        self.run_button.clicked.connect(self.run);self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.setEnabled(False)
        self.progress=QProgressBar();self.progress.setRange(0,1);column.addWidget(self.progress)
        self.solids=QTableWidget(0,5);self.solids.setHorizontalHeaderLabels(['Solid','Status','Walls','Faces','Regions to review']);column.addWidget(self.solids)
        self.solids.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.solids.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.solids.itemSelectionChanged.connect(self.display_selected)
        self.mode=QComboBox();self.mode.addItem('Source CAD','source');self.mode.addItem('Extracted midsurface','midsurface');self.mode.setCurrentIndex(1)
        self.mode.currentIndexChanged.connect(self.display_selected);column.addWidget(self.mode)
        row=QHBoxLayout();self.contour_button=QPushButton('Thickness contour');self.export_button=QPushButton('Save selected BREP…');load=QPushButton('Open extraction report…')
        for b in (self.contour_button,self.export_button,load):row.addWidget(b)
        column.addLayout(row);self.contour_button.clicked.connect(self.thickness_contour);self.export_button.clicked.connect(self.export_brep);load.clicked.connect(self.open_report)
        self.mesh_button=QPushButton('Generate analysis mesh from selected CAD…');column.addWidget(self.mesh_button)
        self.mesh_button.clicked.connect(self.generate_analysis_mesh);self.mesh_dialog=None
        self.details=QTextBrowser();column.addWidget(self.details)
        self.status=QLabel('CAD preview triangles are display tessellation. Generate a separate analysis mesh before solving.')
        self.status.setWordWrap(True);layout.addWidget(self.status)

    def browse(self,field,kind):
        if kind=='folder':value=QFileDialog.getExistingDirectory(self,'Output folder',field.text())
        else:value=QFileDialog.getOpenFileName(self,'CAD input' if kind=='file' else 'Python executable',field.text(),'CAD (*.step *.stp *.iges *.igs *.brep *.brp);;All files (*)' if kind=='file' else 'All files (*)')[0]
        if value:field.setText(value)

    def run(self):
        if self.process is not None:return
        try:require_cad_python(self.worker.text())
        except ValueError as exc:self.status.setText(str(exc));return
        source=Path(self.source.text()).expanduser()
        if not source.is_file():self.status.setText('Choose an existing CAD file.');return
        if not self.output.text().strip():self.status.setText('Choose an output folder for the extracted geometry.');return
        folder=Path(self.output.text()).expanduser()/('midsurface-'+uuid4().hex[:12]);folder.mkdir(parents=True,exist_ok=True)
        self.cancel_file=folder/('.cancel-'+uuid4().hex)
        process=QProcess(self);environment=cad_process_environment(self.worker.text())
        source_root=str(worker_source_root())
        environment.insert('PYTHONPATH',source_root+os.pathsep+environment.value('PYTHONPATH',''))
        process.setProcessEnvironment(environment);process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.setProgram(require_cad_python(self.worker.text()));process.setArguments(module_arguments('caelab_prep.reconstruction.cad',str(source),'--output',str(folder),
            '--samples',str(self.samples.value()),'--timeout',str(self.timeout.value()),'--thickness-step',str(self.step.value()),'--cancel-file',str(self.cancel_file)))
        process.readyReadStandardOutput.connect(lambda:self.details.append(bytes(process.readAllStandardOutput()).decode('utf8','replace')))
        process.errorOccurred.connect(lambda error:self._process_error(error,process,folder))
        process.finished.connect(lambda code,status:self._finished(code,folder))
        self.process=process;self.progress.setRange(0,0);self.run_button.setEnabled(False);self.cancel_button.setEnabled(True)
        self.settings.setValue('cadPython',self.worker.text());self.status.setText('Extracting all solids…');process.start()

    def _process_error(self,error,process,folder):
        message=process.errorString()
        if error==QProcess.ProcessError.FailedToStart and self.process is process:
            self._finished(-1,folder)
        self.status.setText(message)

    def _finished(self,code,folder):
        process,self.process=self.process,None
        self.progress.setRange(0,1);self.progress.setValue(1);self.run_button.setEnabled(True);self.cancel_button.setEnabled(False)
        if process is not None:process.deleteLater()
        if self.cancel_file is not None:self.cancel_file.unlink(missing_ok=True)
        if (folder/'report.json').is_file():self.load_report(folder/'report.json')
        else:self.status.setText(f'CAD worker stopped with code {code}; no extraction report was produced.')

    def cancel(self):
        if self.cancel_file is not None and self.process is not None:
            self.cancel_file.touch();self.status.setText('Cancellation requested; waiting for the current geometry operation to return.')

    def open_report(self):
        path=QFileDialog.getOpenFileName(self,'Extraction report','','JSON (*.json)')[0]
        if path:
            try:self.load_report(path)
            except (ValueError,OSError,KeyError) as exc:self.status.setText(str(exc))

    def load_report(self,path):
        path=Path(path);report=json.loads(path.read_text())
        if report.get('schema_version')!=1 or not isinstance(report.get('solids'),list):raise ValueError('Unknown CAD extraction report.')
        self.report=report;self.report_folder=path.parent
        self.solids.setRowCount(len(report['solids']))
        for row,entry in enumerate(report['solids']):
            for col,value in enumerate((entry['source_solid_index'],entry['status'],entry.get('wall_count','—'),entry.get('output_face_count','—'),len(entry.get('regions',[])))):
                self.solids.setItem(row,col,QTableWidgetItem(str(value)))
        self.status.setText(f"Extraction {report['status']}: {len(report['solids'])} solids. Review omitted regions and junctions before meshing.")
        if report['solids']:self.solids.selectRow(0)

    def _selected(self):
        row=self.solids.currentRow()
        return None if self.report is None or row<0 else self.report['solids'][row]

    def _preview(self):
        entry=self._selected()
        if not entry:return None
        record=entry.get('previews',{}).get(self.mode.currentData(),{})
        if not record.get('file'):return None
        path=self.report_folder/record['file']
        with np.load(path,allow_pickle=False) as data:return path,{name:data[name].copy() for name in data.files}

    def display_selected(self,*_):
        entry=self._selected()
        if entry is None:return
        self.details.setPlainText(json.dumps({k:v for k,v in entry.items() if k not in ('previews','face_properties')},indent=2,ensure_ascii=False))
        preview=self._preview()
        if preview is None:return
        path,data=preview;identity=str(path.resolve());faces=data['face_ids'];nodes=np.arange(1,len(data['positions'])+1)
        projection={'document_id':identity,'document_epoch':identity,'revision':0,'projection_revision':0,
            'resource_revisions':{identity:0},'node_ids':nodes.tolist(),'node_resources':{int(n):[identity] for n in nodes},'points':data['positions'].tolist(),
            'cells':[{'id':i+1,'type':'triangle','nodes':(row+1).tolist(),'part_id':int(faces[i])+1,'resource_id':identity} for i,row in enumerate(data['triangles'])]}
        if self.viewport:self.viewport.set_mesh(projection)

    def thickness_contour(self):
        preview=self._preview()
        if preview is None:return
        path,data=preview
        from ..reconstruction.results.contracts import ResultFrame,ResultField,Provenance
        from .reconstruction_results import ResultsDialog
        field=ResultField('Thickness','element',data['thickness'],quantity='thickness',unit='CAD length unit')
        frame=ResultFrame(data['positions'],tuple(map(tuple,data['triangles'])),np.full(len(data['triangles']),5),{'Thickness':field},Provenance.of(path,'OCCT-display-tessellation','1'),geometry_state='reference')
        dialog=ResultsDialog(self);dialog.set_frame(frame,reset_camera=True);dialog.show();dialog.finished.connect(dialog.deleteLater)

    def export_brep(self):
        entry=self._selected()
        if entry is None:return
        key='input_brep' if self.mode.currentData()=='source' else 'output_brep'
        if key not in entry:self.status.setText('No BREP was produced for this solid.');return
        path=QFileDialog.getSaveFileName(self,'Save BREP',entry[key],'BREP (*.brep)')[0]
        if path:shutil.copy2(self.report_folder/entry[key],path)

    def generate_analysis_mesh(self):
        entry=self._selected()
        if entry is None:return
        key='input_brep' if self.mode.currentData()=='source' else 'output_brep'
        if key not in entry:self.status.setText('No BREP is available for the selected CAD.');return
        from .reconstruction_cad_mesh import CadMeshingDialog
        dialog=CadMeshingDialog(self.host,source=self.report_folder/entry[key]);self.mesh_dialog=dialog
        dialog.finished.connect(lambda:setattr(self,'mesh_dialog',None));dialog.finished.connect(dialog.deleteLater)
        dialog.show()



def install_cad_action(host):
    host.reconstruction_cad_dialog=None
    def show():
        if host.reconstruction_cad_dialog is None:
            dialog=CadDialog(host);host.reconstruction_cad_dialog=dialog
            dialog.finished.connect(lambda:setattr(host,'reconstruction_cad_dialog',None));dialog.finished.connect(dialog.deleteLater)
            dialog.show()
        host.reconstruction_cad_dialog.raise_();host.reconstruction_cad_dialog.activateWindow()
    action=QAction('CAD midsurfaces · thickness / junctions…',host);action.triggered.connect(show)
    host.command_menus['Mesh'].addAction(action);host.reconstruction_cad_action=action
