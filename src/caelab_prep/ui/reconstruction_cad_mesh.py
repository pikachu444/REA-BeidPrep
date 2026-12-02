"""Native CAD-to-analysis-mesh workflow with explicit region adoption."""
from __future__ import annotations
from copy import deepcopy
import json
from pathlib import Path
import sys
import threading
import weakref
from uuid import uuid4
import numpy as np
from PySide6.QtCore import QObject, QRunnable, QSignalBlocker, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QDoubleSpinBox,QFileDialog,QFormLayout,
    QHBoxLayout,QLabel,QLineEdit,QPushButton,QScrollArea,QSpinBox,QSplitter,QTableWidget,
    QTableWidgetItem,QVBoxLayout,QWidget)
from ..reconstruction.cad_meshing import CadMeshingError, mesh_cad
from ..reconstruction.cad_mesh_archive import CadMeshArchive
from ..reconstruction.cad_optimizer_recovery import CadOptimizerRecovery
from ..reconstruction.adoption import adopt_generated_parts, PROPERTY_FAMILIES_BY_DIMENSION
from .viewport import MeshViewport


class _Signals(QObject):
    finished = Signal(object, object)


class _MeshTask(QRunnable):
    def __init__(self, source, options, cancel):
        super().__init__();self.source=source;self.options=deepcopy(options);self.cancel=cancel;self.signals=_Signals();self.completed=threading.Event();self.quality_summary=None
    def run(self):
        try:
            result=mesh_cad(self.source,cancel=self.cancel,**self.options)
            from ..reconstruction.cad_mesh_quality import inspect_cad_surface_quality
            self.quality_summary=inspect_cad_surface_quality(result,cancel=self.cancel)
            self.signals.finished.emit(result,None)
        except Exception as exc:self.signals.finished.emit(None,exc if isinstance(exc,CadMeshingError) else str(exc))
        finally:self.completed.set()


class _ArchiveTask(QRunnable):
    def __init__(self, path, cancel, stamp, archive=None, *, operation=None, source=None, options=None):
        super().__init__()
        self.path=path;self.cancel=cancel;self.stamp=stamp;self.archive=archive
        self.operation=operation or ('save' if archive is not None else 'load')
        self.source=source;self.options=deepcopy(options)
        self.signals=_Signals();self.completed=threading.Event();self.quality_summary=None

    def run(self):
        try:
            if self.operation=='save':
                result=self.archive.save(self.path,cancel=self.cancel)
            elif self.operation=='pause':
                result=CadOptimizerRecovery.prepare(self.source,self.options,self.path,cancel=self.cancel)
            else:
                result=(CadOptimizerRecovery.resume(self.path,cancel=self.cancel)
                        if self.operation=='resume' else CadMeshArchive.load(self.path,cancel=self.cancel))
            if isinstance(result,CadMeshArchive):
                from ..reconstruction.cad_mesh_quality import inspect_cad_surface_quality
                self.quality_summary=inspect_cad_surface_quality(result.mesh,cancel=self.cancel)
            self.signals.finished.emit(result,None)
        except Exception as exc:self.signals.finished.emit(None,str(exc))
        finally:self.completed.set()


from .native_lifecycle import NativeDialog

class CadMeshingDialog(NativeDialog):
    adopted = Signal(object)
    generation_state_changed = Signal()

    def __init__(self,host,*,source=None,enable_preview=True,cad_metadata=None,cad_uid=None):
        super().__init__(host);self.host=host;self.session=host.session;self.mesh=None;self.quality_summary=None;self.task=None;self.cancel_event=threading.Event();self._closing=False
        self._pending_replacement=None;self._replacement_parts={};self._candidate_options=None
        self._saved_candidate=False;self._saved_replacement_signature=None
        self._failure_details=None
        self._failure_location=None
        self.finished.connect(self._clear_failed_face_bounds)
        self.generation_id=0;self.generation_state='idle';self._generation_invalidated=False
        self.cad_metadata=deepcopy(cad_metadata or {})
        self.cad_uid=cad_uid
        self.setWindowTitle('CAD analysis mesh');self.resize(1160,780)
        outer=QVBoxLayout(self);split=QSplitter();outer.addWidget(split,1)
        self.viewport=MeshViewport(self) if enable_preview else None
        if self.viewport:split.addWidget(self.viewport)
        panel=QWidget();layout=QVBoxLayout(panel)
        self.controls_scroll=QScrollArea();self.controls_scroll.setObjectName('cad.mesh.controls_scroll')
        self.controls_scroll.setAccessibleName('CAD mesh controls and results')
        self.controls_scroll.setWidgetResizable(True);self.controls_scroll.setWidget(panel)
        split.addWidget(self.controls_scroll)
        form=QFormLayout();form.setRowWrapPolicy(QFormLayout.WrapLongRows);layout.addLayout(form)
        self.source=QLineEdit(str(source or ''));row=QHBoxLayout();row.addWidget(self.source);browse=QPushButton('Browse…');row.addWidget(browse);form.addRow('CAD file',row);browse.clicked.connect(self.browse)
        self.dimension=QComboBox();self.dimension.addItem('Surface mesh',2);self.dimension.addItem('Solid tetrahedra',3);form.addRow('Analysis mesh',self.dimension)
        self.surface_mode=QComboBox()
        for label,value in [('Tri-Only','tri-only'),('Quad-Dom','quad-dom'),('Quad-Only (remaining triangles reported)','quad-only')]:self.surface_mode.addItem(label,value)
        form.addRow('Surface elements',self.surface_mode)
        self.structured=QCheckBox('Map compatible CAD faces to structured quads');self.structured.setChecked(True);form.addRow(self.structured)
        self.surface_note=QLabel();self.surface_note.setWordWrap(True);form.addRow(self.surface_note)
        self.faces=QLineEdit();self.faces.setPlaceholderText('Blank = all; e.g. 0, 2, 7');form.addRow('CAD face IDs (zero-based)',self.faces)
        self.seeds=QLineEdit();self.seeds.setPlaceholderText('edge : node count : adjacent bias, e.g. 0:11:1.05');form.addRow('Exact edge seeds',self.seeds)
        self.recipes=QComboBox();self.recipes.addItem('Saved mesh recipes…',None)
        from ..application.feature_archives import load_feature
        archive=load_feature(self.session,'cad-mesh-sources')
        for identity,recipe in (archive or {}).get('data',{}).get('recipes',{}).items():
            self.recipes.addItem(f"{recipe.get('name','CAD mesh')} · parts {recipe.get('part_ids',[])}",recipe)
        form.addRow('Restore mesh controls',self.recipes);self.recipes.currentIndexChanged.connect(self._restore_recipe)
        self.size=QDoubleSpinBox();self.size.setDecimals(8);self.size.setRange(1e-8,1e12);self.size.setValue(2);form.addRow('Maximum element size',self.size)
        self.wall_layers=QSpinBox();self.wall_layers.setRange(0,32);self.wall_layers.setValue(0)
        self.wall_layers.setSpecialValueText('Off');form.addRow('Elements through wall',self.wall_layers)
        self.wall_layers.setToolTip('Use the distance to the opposite boundary of each solid to size thin walls. The layer count is a target for an isotropic mesh.')
        self.grading=QDoubleSpinBox();self.grading.setDecimals(4);self.grading.setRange(.0001,1);self.grading.setValue(.3);form.addRow('Mesh grading',self.grading)
        self.curvature=QDoubleSpinBox();self.curvature.setRange(.01,1e6);self.curvature.setValue(2);form.addRow('Curvature safety',self.curvature)
        self.segments=QDoubleSpinBox();self.segments.setRange(.01,1e6);self.segments.setValue(1);form.addRow('Segments per edge',self.segments)
        self.threads=QSpinBox();self.threads.setRange(1,1024);form.addRow('Mesher threads',self.threads)
        self.local_sizes=QLineEdit();self.local_sizes.setPlaceholderText('0: 0.5, 2: 1.0');form.addRow('Local face sizes (zero-based)',self.local_sizes)
        self.unit=QComboBox();self.unit.addItems(['mm','m','cm','um','in']);units=self.session._model_resource(None).unit_context().get('global') or {}
        self.unit.setCurrentText('mm');form.addRow('Imported geometry unit',self.unit)
        self.model_unit=units.get('length')
        self.source.textChanged.connect(self._source_unit)
        self._source_unit()
        self.grouping=QComboBox();self.grouping.addItem('One shell part per CAD body','body');self.grouping.addItem('One shell part for all faces','all');self.grouping.addItem('One shell part per face','face');form.addRow('Surface parts',self.grouping)
        self.operation=QComboBox();self.operation.addItem('Create new analysis parts','append');self.operation.addItem('Replace existing CAD meshes','replace');form.addRow('Adoption',self.operation)
        if cad_uid is not None and self.cad_metadata.get('face_part_ids'):
            self.grouping.insertItem(0,'Use assigned CAD thickness parts','assigned');self.grouping.setCurrentIndex(0)
            self.operation.insertItem(0,'Fill / remesh assigned CAD parts','fill');self.operation.setCurrentIndex(0)
        self._operation_dimension=2
        self._operations_by_dimension={2:self.operation.currentData(),3:'append'}
        self.generate=QPushButton('Generate analysis mesh');self.cancel=QPushButton('Cancel');self.cancel.setEnabled(False)
        row=QHBoxLayout();row.addWidget(self.generate);row.addWidget(self.cancel);layout.addLayout(row)
        self.generate.clicked.connect(self.start);self.cancel.clicked.connect(self.cancel_event.set)
        self.open_button=QPushButton('Open saved mesh…');self.open_button.setObjectName('cad.mesh.open_saved')
        layout.addWidget(self.open_button);self.open_button.clicked.connect(lambda:self.open_saved_mesh())
        self.pause_optimizer=QPushButton('Generate Tet mesh and pause before optimization…')
        self.pause_optimizer.setObjectName('cad.mesh.pause_optimizer')
        self.resume_optimizer=QPushButton('Resume Tet optimization…')
        self.resume_optimizer.setObjectName('cad.mesh.resume_optimizer')
        self.pause_optimizer.setToolTip('Save a single-threaded Linux Tet mesh and its original sizing field before the additional quality pass.')
        self.resume_optimizer.setToolTip('Open a trusted Tet optimizer folder you created with the same Linux runtime and CPU.')
        layout.addWidget(self.pause_optimizer);layout.addWidget(self.resume_optimizer)
        self.pause_optimizer.clicked.connect(lambda:self.choose_optimizer_checkpoint('pause'))
        self.resume_optimizer.clicked.connect(lambda:self.choose_optimizer_checkpoint('resume'))
        self.tet_hex_button=QPushButton('Tet4 → Hex8 subdivision…');self.tet_hex_button.setObjectName('cad.mesh.tet_to_hex')
        self.tet_hex_button.setToolTip('Explicitly subdivide the complete linear Tet4 candidate. Four Hex8 per Tet; no CAD fitting or quality improvement.')
        layout.addWidget(self.tet_hex_button);self.tet_hex_button.clicked.connect(self.open_tet_hex_conversion)
        self.replacement_bar=QWidget();review_layout=QVBoxLayout(self.replacement_bar);review_layout.setContentsMargins(0,0,0,0)
        self.replacement_note=QLabel();self.replacement_note.setWordWrap(True);review_layout.addWidget(self.replacement_note)
        review_buttons=QHBoxLayout();review_layout.addLayout(review_buttons)
        self.replace_confirm=QPushButton('Replace existing mesh');self.replace_cancel=QPushButton('Cancel replacement')
        self.replace_confirm.setObjectName('cad.mesh.replace');self.replace_cancel.setObjectName('cad.mesh.cancel_replace')
        review_buttons.addWidget(self.replace_confirm);review_buttons.addWidget(self.replace_cancel)
        self.replace_confirm.clicked.connect(self._confirm_replacement);self.replace_cancel.clicked.connect(self._cancel_replacement)
        layout.addWidget(self.replacement_bar);self.replacement_bar.hide()
        self.regions=QTableWidget(0,5);self.regions.setHorizontalHeaderLabels(['Region','Elements','Material','Property','Existing PART']);layout.addWidget(self.regions,1)
        self.adopt_button=QPushButton('Adopt all regions');self.save_button=QPushButton('Save mesh and source…');row=QHBoxLayout();row.addWidget(self.adopt_button);row.addWidget(self.save_button);layout.addLayout(row)
        self.adopt_button.clicked.connect(self.adopt);self.save_button.clicked.connect(self.save)
        self.quality_warning=QLabel();self.quality_warning.setObjectName('cad.mesh.quality_summary')
        self.quality_warning.setWordWrap(True);self.quality_warning.setTextFormat(Qt.PlainText)
        self.quality_warning.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.quality_warning);self.quality_warning.hide()
        self.status=QLabel('Choose CAD geometry and element size. Surface and solid identities are retained.');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.status.setTextFormat(Qt.PlainText);self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.failure_select=QPushButton('Locate failed CAD faces');self.failure_select.setObjectName('cad.mesh.select_failed_faces')
        self.failure_select.setToolTip('Select in the same exact CAD body and show its CAD bounds. Bounds are not a face mesh or a repair.')
        self.failure_select.hide();layout.addWidget(self.failure_select);self.failure_select.clicked.connect(self._select_failed_faces)
        self.grouping.currentIndexChanged.connect(self._populate)
        self.operation.currentIndexChanged.connect(self._operation_changed)
        for control in (self.source,self.dimension,self.surface_mode,self.structured,self.faces,self.seeds,self.size,self.grading,self.wall_layers,self.curvature,self.segments,self.threads,self.local_sizes,self.unit):
            signal=control.textChanged if isinstance(control,QLineEdit) else control.currentIndexChanged if isinstance(control,QComboBox) else control.toggled if isinstance(control,QCheckBox) else control.valueChanged
            signal.connect(self._invalidate)
        self._buttons()
        self._operation_changed()
        self.dimension.currentIndexChanged.connect(self._dimension_controls)
        self.surface_mode.currentIndexChanged.connect(self._dimension_controls)
        self.size.setToolTip('Maximum target edge length in the imported geometry unit. Curvature and local controls may create smaller elements.')
        self.grading.setToolTip('Controls how quickly element sizes change. Smaller values spread refinement over a larger region.')
        self.curvature.setToolTip('Larger values refine curved edges and faces. This can increase element count and generation time.')
        self.segments.setToolTip('Minimum sampling preference along CAD edges. Exact edge seeds override automatic sampling on the selected edges.')
        self.local_sizes.setToolTip('Refine selected CAD faces without reducing the size of the entire model. Example: 0:0.5, 2:1.0.')
        self.seeds.setToolTip('Node count includes both endpoints. Bias is the adjacent segment-length ratio, in CAD edge direction.')
        self.surface_mode.setToolTip('Quad-Dom combines triangles into quads. Quad-Only also advances a quad front; unconverted triangles remain visible in the result.')
        self._dimension_controls()
        if self.viewport:split.setSizes([580,560])

    def showEvent(self,event):
        super().showEvent(event)
        self.fit_to_available_screen()
        # Native window-frame margins can become available only after show.
        QTimer.singleShot(0,self.fit_to_available_screen)

    def _dimension_controls(self,*_):
        dimension=self.dimension.currentData();surface=dimension==2
        fill_index=self.operation.findData('fill')
        if fill_index>=0:self.operation.model().item(fill_index).setEnabled(surface)
        if dimension!=self._operation_dimension:
            self._operations_by_dimension[self._operation_dimension]=self.operation.currentData()
            self._operation_dimension=dimension
            operation=self._operations_by_dimension.get(dimension,'append')
            index=self.operation.findData(operation)
            self.operation.setCurrentIndex(index if index>=0 else self.operation.findData('append'))
        self.wall_layers.setEnabled(not surface)
        self.surface_mode.setEnabled(surface)
        self.structured.setEnabled(surface and self.surface_mode.currentData()!='tri-only')
        self.faces.setEnabled(surface)
        self.grouping.setEnabled(surface and self.operation.currentData()!='fill')
        self.surface_note.setText(
            'Structured mapping applies to compatible faces. Quad-Only can retain triangles; check the result counts.'
            if surface else
            'Tetrahedra use every CAD face and triangular boundary facets. Surface-only settings are retained for switching back, but are not applied to solids.')

    def _operation_changed(self,*_):
        dimension=self.dimension.currentData()
        filling=self.operation.currentData()=='fill'
        if filling and dimension==3:
            # Recipes and automation can select disabled combo entries too.
            operation=self._operations_by_dimension.get(3,'append')
            self.operation.setCurrentIndex(self.operation.findData(operation if operation!='fill' else 'append'))
            return
        self._operations_by_dimension[dimension]=self.operation.currentData()
        self.grouping.setEnabled(not filling and dimension==2)
        if filling and self.grouping.findData('assigned')>=0:self.grouping.setCurrentIndex(self.grouping.findData('assigned'))
        elif self.grouping.currentData()=='assigned':self.grouping.setCurrentIndex(self.grouping.findData('body'))
        self._populate()

    def _stamp(self):
        d=self.session.describe();return d['document_id'],d['document_epoch'],d['revision']

    def _source_unit(self,*_):
        unitless=Path(self.source.text()).suffix.lower() in {'.brep','.brp'}
        self.unit.setEnabled(unitless)
        if not unitless:self.unit.setCurrentText('mm')
        self.unit.setToolTip('BREP coordinates need an explicit unit.' if unitless else
                            'The STEP/IGES reader converts file units to millimetres.')

    def _buttons(self):
        self.generate.setEnabled(self.task is None);self.cancel.setEnabled(self.task is not None)
        self.open_button.setEnabled(self.task is None)
        self.pause_optimizer.setVisible(sys.platform=='linux' and self.dimension.currentData()==3)
        self.pause_optimizer.setEnabled(self.task is None and self.threads.value()==1)
        self.resume_optimizer.setVisible(sys.platform=='linux')
        self.resume_optimizer.setEnabled(self.task is None)
        self.adopt_button.setEnabled(self.mesh is not None and self.task is None and self._stamp()==self.stamp and
            self._pending_replacement is None and
            not (self._saved_candidate and self._replacement_parts and self._saved_replacement_signature is None) and
            (self.mesh.report.get('thickness_mapping') or {}).get('adoptable',True))
        self.save_button.setEnabled(self.mesh is not None and self.task is None)
        # A complete saved conversion is sufficient for recovery. Opening its
        # dialog must not require loading or regenerating a Tet candidate first.
        self.tet_hex_button.setEnabled(self.task is None)

    def open_tet_hex_conversion(self):
        if self.task is not None:return
        from .reconstruction_tet_hex import TetHexConversionDialog
        archive=(CadMeshArchive(self.mesh,self._candidate_options)
                 if self.mesh is not None and self.mesh.dimension==3 and self._stamp()==self.stamp else None)
        self.tet_hex_dialog=TetHexConversionDialog(self.host,archive,parent=self,
                                                  enable_preview=self.viewport is not None)
        self.tet_hex_dialog.adopted.connect(self.adopted.emit)
        self.tet_hex_dialog.show()

    def _set_generation_state(self,state):
        self.generation_state=state;self.generation_state_changed.emit()

    def _invalidate(self,*_):
        self._clear_failed_face_bounds()
        self._failure_details=None;self.failure_select.hide()
        active=self.generation_state in {'awaiting_review','running','candidate'}
        if self.task is not None:self.cancel_event.set();self._generation_invalidated=True
        self._pending_replacement=None;self._replacement_parts={};self.replacement_bar.hide()
        self._saved_candidate=False;self._saved_replacement_signature=None
        self.mesh=None;self._candidate_options=None;self.quality_summary=None;self.quality_warning.clear();self.quality_warning.hide();self.regions.setRowCount(0);self._buttons()
        if active and self.task is None:
            self.status.setText('Mesh controls changed. Generate a new preview before adoption.')
            self._set_generation_state('stale')

    def browse(self):
        path=QFileDialog.getOpenFileName(self,'CAD input',self.source.text(),'CAD (*.step *.stp *.iges *.igs *.brep *.brp)')[0]
        if path:self.source.setText(path)

    def open_saved_mesh(self,path=None):
        if self.task is not None:return
        if path is None:
            path=QFileDialog.getOpenFileName(self,'Open saved CAD mesh',
                str(Path(self.source.text()).parent) if self.source.text() else '',
                'Saved CAD mesh (report.json archive.json)')[0]
        if not path:return
        self._start_archive_task(path)

    def choose_optimizer_checkpoint(self,operation):
        if self.task is not None:return
        if operation=='pause':
            try:
                options=self._options()
                if not Path(self.source.text()).is_file():
                    raise ValueError('Choose the CAD source before preparing a Tet checkpoint.')
            except ValueError as exc:
                self.status.setText(str(exc));return
            selected=QFileDialog.getExistingDirectory(self,'Select folder for the Tet optimizer checkpoint')
        else:
            options=None
            selected=QFileDialog.getOpenFileName(self,'Resume your saved Tet optimizer checkpoint','',
                                                  'Tet optimizer (tet-optimizer.json)')[0]
        if selected:self._start_archive_task(selected,operation=operation,options=options)

    def _start_archive_task(self,path,archive=None,*,operation=None,options=None):
        self._clear_failed_face_bounds()
        self._failure_details=None;self.failure_select.hide()
        self.cancel_event.clear();self._generation_invalidated=False;self.generation_id+=1
        self.task=_ArchiveTask(path,self.cancel_event,self._stamp(),archive,operation=operation,
                               source=self.source.text(),options=options)
        task=self.task;self._connect_task_completion(task)
        QThreadPool.globalInstance().start(task)
        messages={'save':'Saving a complete CAD mesh package…','load':'Reading and checking the saved CAD mesh…',
                  'pause':'Generating Tet mesh and saving its pending optimizer call…',
                  'resume':'Restoring the saved Tet mesh and running its pending quality pass…'}
        self.status.setText(messages[task.operation])
        self._buttons();self._set_generation_state('running')

    def _restore_archive_controls(self,archive):
        # A recovered file is independent of the currently selected CAD body or
        # a pending replacement review. Do not accidentally fill that old body.
        controls=(self.source,self.dimension,self.surface_mode,self.structured,self.faces,self.seeds,
            self.size,self.grading,self.wall_layers,self.curvature,self.segments,self.threads,self.local_sizes,self.unit,
            self.operation,self.grouping)
        blockers=[QSignalBlocker(control) for control in controls]
        try:
            options=archive.options or {};mesh=archive.mesh
            self.source.setText(mesh.report['source_path'])
            self.wall_layers.setValue(options.get('wall_layers',0))
            self.dimension.setCurrentIndex(self.dimension.findData(mesh.dimension))
            for control,key in ((self.size,'size'),(self.grading,'grading'),(self.curvature,'curvature_safety'),
                    (self.segments,'segments_per_edge'),(self.threads,'threads')):
                if key in options:control.setValue(options[key])
            if 'surface_mode' in options:self.surface_mode.setCurrentIndex(self.surface_mode.findData(options['surface_mode']))
            if 'structured' in options:self.structured.setChecked(options['structured'])
            self.faces.setText(', '.join(map(str,options.get('face_ids') or mesh.report['selected_face_ids'])) if mesh.dimension==2 else '')
            self.seeds.setText(', '.join(f"{edge}:{seed['n_nodes']}:{seed.get('bias',1)}" for edge,seed in (options.get('edge_seeds') or {}).items()))
            self.local_sizes.setText(', '.join(f'{face}:{size}' for face,size in (options.get('face_sizes') or {}).items()))
            self._source_unit();self.unit.setCurrentText(mesh.report['coordinate_unit'])
            self.cad_uid=None;self.cad_metadata={}
            if options.get('thickness_field') is not None:self.cad_metadata['thickness_field']=deepcopy(options['thickness_field'])
            self.operation.setCurrentIndex(self.operation.findData('append'))
            self.grouping.setCurrentIndex(self.grouping.findData('body'))
            self._operation_dimension=mesh.dimension;self._operations_by_dimension={2:'append',3:'append'}
            self._pending_replacement=None;self._replacement_parts={};self.replacement_bar.hide()
            self._dimension_controls()
        finally:
            del blockers

    def _options(self):
        sizes={}
        if self.local_sizes.text().strip():
            for record in self.local_sizes.text().split(','):
                face,value=record.split(':');sizes[int(face.strip())]=float(value)
        seeds={}
        for record in self.seeds.text().split(','):
            if not record.strip():continue
            fields=record.split(':')
            if len(fields) not in (2,3):raise ValueError('Edge seeds use edge : node count : adjacent bias.')
            edge=int(fields[0]);count=int(fields[1]);bias=float(fields[2]) if len(fields)==3 else 1.
            if edge in seeds:raise ValueError('An edge can have only one seed.')
            seeds[edge]={'n_nodes':count,'bias':bias}
        dimension=self.dimension.currentData()
        faces=([int(value.strip()) for value in self.faces.text().split(',') if value.strip()] or None) if dimension==2 else None
        wall_settings = {'wall_layers': self.wall_layers.value()} if dimension == 3 and self.wall_layers.value() else {}
        return dict(**wall_settings,size=self.size.value(),dimension=dimension,grading=self.grading.value(),
                    curvature_safety=self.curvature.value(),segments_per_edge=self.segments.value(),
                    threads=self.threads.value(),face_sizes=sizes,brep_unit=self.unit.currentText(),
                    face_ids=faces,edge_seeds=seeds,surface_mode=self.surface_mode.currentData() if dimension==2 else 'tri-only',
                    structured=self.structured.isChecked() if dimension==2 else False,
                    thickness_field=self.cad_metadata.get('thickness_field') if dimension==2 else None)

    def _restore_recipe(self,*_):
        recipe=self.recipes.currentData()
        if recipe is None:return
        from ..reconstruction.cad_bindings import model_bindings
        binding=next((b for b in model_bindings(self.session) if b['shape_sha256']==recipe['source_sha256']),None)
        if binding is None:self.status.setText('The saved recipe has no current CAD source binding.');return
        options=recipe['options'];self.source.setText(binding['shape_path'])
        if recipe.get('cad_uid'):
            from ..reconstruction.cad.archive import load_document
            body=next((body for body in load_document(self.session)['data']['bodies'] if body['uid']==recipe['cad_uid']),None)
            if body is None:self.status.setText('The saved recipe references a missing CAD document body.');return
            self.cad_uid=body['uid'];self.cad_metadata=body.get('metadata',{}).copy()
            if self.cad_metadata.get('face_part_ids'):
                if self.operation.findData('fill')<0:self.operation.addItem('Fill / remesh assigned CAD parts','fill')
                if self.grouping.findData('assigned')<0:self.grouping.addItem('Use assigned CAD thickness parts','assigned')
        for control,key in ((self.size,'size'),(self.grading,'grading'),(self.curvature,'curvature_safety'),(self.segments,'segments_per_edge'),(self.threads,'threads')):control.setValue(options[key])
        self.wall_layers.setValue(options.get('wall_layers',0))
        self.dimension.setCurrentIndex(self.dimension.findData(options['dimension']))
        self.surface_mode.setCurrentIndex(self.surface_mode.findData(options.get('surface_mode','tri-only')))
        self.structured.setChecked(options.get('structured',True))
        self.unit.setCurrentText(options['brep_unit'])
        self.grouping.setCurrentIndex(self.grouping.findData(recipe.get('grouping','all')))
        self.faces.setText(', '.join(map(str,options.get('face_ids') or [])))
        self.seeds.setText(', '.join(f"{edge}:{value['n_nodes']}:{value['bias']}" for edge,value in options.get('edge_seeds',{}).items()))
        self.local_sizes.setText(', '.join(f'{face}:{size}' for face,size in options['face_sizes'].items()))
        if not recipe.get('cad_uid'):self.cad_metadata['thickness_field']=options.get('thickness_field')
        self.operation.setCurrentIndex(self.operation.findData('fill' if recipe.get('cad_uid') and self.cad_metadata.get('face_part_ids') else 'replace'))
        self.status.setText('Restored mesh controls. Generate a preview before adoption.')

    def _existing_replacement(self, options):
        from ..reconstruction.cad_meshing import _digest
        from ..reconstruction.cad_bindings import model_bindings
        from ..reconstruction.surface_session import SurfaceRemesh
        source=Path(self.source.text()).resolve();digest=_digest(source)
        existing=model_bindings(self.session)
        if self.cad_uid is not None and any(binding.get('cad_uid')==self.cad_uid and binding['shape_sha256']!=digest for binding in existing):
            raise ValueError('This CAD body has a mesh from an earlier geometry. Reconcile its source and face mapping before remeshing.')
        bindings=[binding for binding in existing if binding['shape_sha256']==digest
                  and (self.cad_uid is None or binding.get('cad_uid') in {None,self.cad_uid})]
        from ..reconstruction.cad_mesh_ancestry import verify_current_cad_source
        identities={binding['cad_uid'] for binding in bindings if binding.get('cad_uid')}
        if self.cad_uid is not None:identities.add(self.cad_uid)
        for identity in identities:verify_current_cad_source(self.session,identity,digest)
        if self.cad_uid is None and len({b.get('cad_uid') for b in bindings if b.get('cad_uid')})>1:
            raise ValueError('This source is used by multiple CAD document bodies. Open meshing from the specific CAD body.')
        if not bindings:return None
        cells=self.session.mesh_view(mutable=True)['cells'];meshed={cell.get('part_id') for cell in cells}
        from ..application.feature_archives import load_feature
        archive=load_feature(self.session,'cad-mesh-sources') or {'data':{}}
        ancestry=archive['data'].get('face_ancestry',{})
        if not isinstance(ancestry,dict) or any(not isinstance(entry,dict) for entry in ancestry.values()):
            raise ValueError('Existing CAD face ancestry metadata is unreadable.')
        historical_parts={entry.get('part_id') for entry in ancestry.values()}
        selected=set(options['face_ids']) if options['face_ids'] is not None else None
        parts={}
        for binding in bindings:
            pid=binding['native_part_id'];faces=set(binding.get('face_ids',()))
            if pid in meshed and not faces:
                raise ValueError('An existing mesh has no verified CAD face ownership. Resolve its source mapping before meshing.')
            requested=faces if selected is None else faces & selected
            if not requested:continue
            if pid not in meshed:
                if pid not in historical_parts:continue  # Never-meshed assigned parts retain their fill route.
                from ..reconstruction.cad_mesh_ancestry import exact_part_face_map
                history=exact_part_face_map(self.session,binding,include_deleted=True)
                if not any(value['face_id'] in requested for value in history.values()):
                    raise ValueError('The empty CAD PART has no exact recorded elements for the requested faces.')
            if pid in parts:raise ValueError('An existing PART has multiple CAD source bindings.')
            parts[pid]=sorted(requested)
        if not parts:return None
        check=SurfaceRemesh(self.session).preflight(parts,face_ids_by_part=parts)
        if check['blocked']:
            raise ValueError('Existing mesh cannot be replaced: '+'; '.join(item['reason'] for item in check['blocked']))
        boundary=None;boundary_note=''
        if options['dimension']==2:
            from ..reconstruction.cad_boundary_constraints import native_boundary_constraints
            from ..cae_core import PrepError
            try:boundary=native_boundary_constraints(self.session,parts)
            except PrepError as exc:
                if exc.code!='missing_boundary_ancestry':raise
                boundary_note=' Automatic boundary seeds are unavailable for this legacy mesh; adoption still requires the exact existing interface nodes and edges.'
        return {'parts':parts,'check':check,'boundary':boundary,'boundary_note':boundary_note,
            'signature':(self._stamp(),str(source),digest,json.dumps(options,sort_keys=True))}

    def _cancel_replacement(self):
        saved=self._pending_replacement is not None and self._pending_replacement.get('saved_candidate')
        self._pending_replacement=None;self.replacement_bar.hide()
        if not saved:self._replacement_parts={}
        self._saved_replacement_signature=None
        self.cancel_event.set()
        self.status.setText('Replacement cancelled. The current mesh and source model are unchanged.')
        self._buttons();self._set_generation_state('cancelled')

    def _confirm_replacement(self):
        review=self._pending_replacement
        if review is None:return
        if review.get('saved_candidate'):
            try:
                current=self._existing_replacement(self._saved_mesh_scope())
                if current is None or current['signature']!=review['signature']:
                    raise ValueError('The model or source changed after review. Open the saved mesh again.')
                self._saved_replacement_signature=current['signature']
                self._pending_replacement=None;self.replacement_bar.hide();self.cancel_event.clear()
                self._populate();self._buttons();self._set_generation_state('candidate')
                self.status.setText(self.status.text()+' Reviewed: the saved arrays will replace these existing parts without meshing.')
            except Exception as exc:
                self.status.setText(str(exc));self._buttons();self._set_generation_state('stale')
            return
        self.replacement_bar.hide();self._pending_replacement=None
        self.start(confirmed=review['signature'])

    def _saved_mesh_scope(self):
        return {'dimension':self.mesh.dimension,
                'face_ids':self.mesh.report['selected_face_ids'] if self.mesh.dimension==2 else None}

    def _review_saved_replacement(self,review):
        """Review the existing native scope while retaining the saved arrays."""
        self._replacement_parts=review['parts'];self._saved_replacement_signature=None
        self._pending_replacement=dict(review,saved_candidate=True)
        blockers=[QSignalBlocker(self.operation),QSignalBlocker(self.grouping)]
        try:
            self.operation.setCurrentIndex(self.operation.findData('replace'))
            if self.grouping.findData('existing')<0:self.grouping.addItem('Preserve existing CAD parts','existing')
            self.grouping.setCurrentIndex(self.grouping.findData('existing'))
        finally:del blockers
        self.replace_confirm.setText('Use saved mesh to replace')
        self.replacement_note.setText(f"Existing mesh: {review['check']['element_count']:,} elements in "
            +', '.join(f'PART {pid} / faces {faces}' for pid,faces in review['parts'].items())
            +'. Review replacement with the saved mesh. Existing PART assignments and references are checked; no mesh will be generated.'
            +review['boundary_note'])
        self.replacement_bar.show()

    def start(self, *, confirmed=None):
        try:
            if self.task is not None:return
            if confirmed is None:
                self._clear_failed_face_bounds()
                self._failure_details=None;self.failure_select.hide()
                self.quality_summary=None;self._show_quality()
                self.generation_id+=1;self._generation_invalidated=False
                self._pending_replacement=None;self.replacement_bar.hide()
                self._saved_candidate=False;self._saved_replacement_signature=None
            if getattr(self.host,'_busy',False) or self.host.file_edits.has_draft() or self.host.modeling.active:
                raise ValueError('Finish the active model operation before CAD meshing.')
            options=self._options();review=self._existing_replacement(options)
            if review is not None and review['signature']!=confirmed:
                self._pending_replacement=review;self.mesh=None;self.regions.setRowCount(0)
                restoring=review['check']['element_count']==0 and review['check']['deleted_element_count']>0
                self.replace_confirm.setText('Mesh missing faces' if restoring else 'Replace existing mesh')
                self.replacement_note.setText(('Restore missing mesh in ' if restoring else f"Existing mesh: {review['check']['element_count']:,} elements in ")
                    +', '.join(f"PART {pid} / faces {faces}" for pid,faces in review['parts'].items())
                    +('. Mesh these exact faces?' if restoring else '. Replace these exact faces?')
                    +' Other native faces and their references are retained.'+review['boundary_note'])
                self.replacement_bar.show();self.status.setText('Choose Replace or Cancel before generating a replacement preview.');self._buttons()
                self._set_generation_state('awaiting_review');return
            if confirmed is not None and review is None:raise ValueError('The reviewed existing mesh changed. Generate a fresh preview.')
            self._replacement_parts=review['parts'] if review else {}
            if review and self.operation.currentData()!='fill':
                self.operation.setCurrentIndex(self.operation.findData('replace'))
                if self.grouping.findData('existing')<0:self.grouping.addItem('Preserve existing CAD parts','existing')
                self.grouping.setCurrentIndex(self.grouping.findData('existing'))
            worker_options=dict(options)
            if review and review['boundary'] is not None:worker_options['locked_boundary']=review['boundary']
            self.mesh=None;self._candidate_options=None;self.quality_summary=None;self.quality_warning.clear();self.quality_warning.hide();self.stamp=self._stamp();self.cancel_event.clear();self.task=_MeshTask(self.source.text(),worker_options,self.cancel_event)
            task=self.task;self._connect_task_completion(task)
            QThreadPool.globalInstance().start(task)
            self.status.setText('Generating a CAD-conforming analysis mesh…');self._buttons();self._set_generation_state('running')
        except Exception as exc:
            self.task=None;self.status.setText(str(exc));self._buttons();self._set_generation_state('failed')

    def _connect_task_completion(self,task):
        task.completion_slot=lambda result,error:self._finished(result,error,task)
        task.signals.finished.connect(task.completion_slot)

    def _finished(self,result,error,task=None):
        task=task or self.task
        if task is not None and not task.completed.is_set():
            QTimer.singleShot(0,lambda:self._finished(result,error,task));return
        if getattr(task,'completion_slot',None) is not None:
            # Qt owns the lambda until disconnected. The lambda in turn owns
            # this dialog and the task, so a finished worker would otherwise
            # retain a closed dialog's entire Python/VTK mesh indefinitely.
            task.signals.finished.disconnect(task.completion_slot)
            task.completion_slot=None
        if task is not self.task:return
        self.task=None
        if self._closing:self._set_generation_state('cancelled');super().reject();return
        if self.cancel_event.is_set():
            self.status.setText('Mesh controls changed during generation. Generate a new preview.' if self._generation_invalidated else 'CAD meshing cancelled.');self._buttons()
            self._set_generation_state('stale' if self._generation_invalidated else 'cancelled');return
        if error:
            self._show_failure(error);self._buttons();self._set_generation_state('failed');return
        if isinstance(task,_ArchiveTask) and task.operation=='save':
            self.status.setText(f'Saved CAD mesh package: {result}');self._buttons()
            self._set_generation_state('candidate' if self.mesh is not None else 'idle');return
        if isinstance(task,_ArchiveTask) and task.operation=='pause' and isinstance(result,Path):
            self.status.setText(f'Tet optimization paused. Resume using {result}');self._buttons()
            self._set_generation_state('candidate' if self.mesh is not None else 'paused');return
        loading=isinstance(task,_ArchiveTask)
        if self._stamp()!=(task.stamp if loading else self.stamp):
            self.status.setText('The model changed while preparing the mesh. Open or generate it again before adoption.');self._buttons();self._set_generation_state('stale');return
        previous=self._candidate_state() if loading else None
        self.mesh=result.mesh if loading else result
        self._saved_candidate=loading;self._saved_replacement_signature=None
        self._candidate_options=deepcopy(result.options if loading else getattr(task,'options',None))
        self.quality_summary=getattr(task,'quality_summary',None)
        try:
            if loading:
                self._restore_archive_controls(result);self.stamp=task.stamp
                review=self._existing_replacement(self._saved_mesh_scope())
                if review is not None:self._review_saved_replacement(review)
            self._show_quality();self._populate();self._display()
        except Exception as exc:
            if loading:self._restore_candidate_state(previous)
            else:self.mesh=None;self._candidate_options=None;self.quality_summary=None;self._show_quality()
            self.status.setText(str(exc));self._buttons();self._set_generation_state('failed');return
        self._buttons();self._set_generation_state('awaiting_review' if self._pending_replacement is not None else 'candidate')

    def _show_failure(self,error):
        self._clear_failed_face_bounds()
        self._failure_details=deepcopy(error.diagnostics) if isinstance(error,CadMeshingError) else None
        self.failure_select.setVisible(self._failure_details is not None)
        message=str(error)
        if self._failure_details is not None:
            message+='\nInput: '+self._failure_details['source_path']
            message+='\nUse CAD bodies · import / edit / holes… to inspect the exact body, or repair in the source CAD editor, then mesh again. Repair is an explicit edit; no automatic repair was applied.'
            message+=' A face without display triangles may not be shaded; inspect its boundary curves.'
        self.status.setText(message)

    def _failure_selection_target(self):
        from ..reconstruction.cad_mesh_job import source_digest
        from ..reconstruction.cad.archive import load_document
        import hashlib

        details=self._failure_details
        if details is None:raise ValueError('There is no failed CAD face to select.')
        try:current_hash=source_digest(self.source.text())
        except OSError as exc:raise ValueError('The CAD input is no longer available; selection unchanged.') from exc
        if current_hash!=details['source_sha256']:
            raise ValueError('The CAD input changed after the failure; selection unchanged.')
        dialog=getattr(self.host,'reconstruction_cad_document_dialog',None)
        selection=getattr(dialog,'face_selection',None)
        expected=(self.cad_uid,details['source_sha256'])
        if self.cad_uid is None or selection is None or selection.key!=expected:
            raise ValueError('Display the same exact CAD body in CAD bodies before selecting these zero-based face IDs; selection unchanged.')
        current=load_document(self.session)
        body=next((b for b in current['data']['bodies'] if b['uid']==self.cad_uid),None)
        if body is None or hashlib.sha256(current['files'][body['brep']]).hexdigest()!=expected[1]:
            raise ValueError('The archived CAD body changed after the failure; selection unchanged.')
        selection._ready()
        return dialog,selection

    def _select_failed_faces(self):
        try:
            dialog,selection=self._failure_selection_target()
            selection.select(self._failure_details['failed_face_ids'])
            located=self._show_failed_face_bounds(dialog)
            dialog.tabs.setCurrentWidget(selection);dialog.show();dialog.raise_()
            note=('Located CAD bounds in orange. These boxes are not a face mesh and are cleared when the CAD view refreshes.'
                  if located else 'Face IDs selected, but no location preview is available. The failed surface may not be visible; inspect it in the source CAD editor.')
            selection.message.setText(note)
            self.status.setText(str(CadMeshingError(self._failure_details))+'\n'+note)
        except (ValueError,RuntimeError,OSError,KeyError) as exc:
            self.status.setText(str(CadMeshingError(self._failure_details))+'\n'+str(exc) if self._failure_details is not None else str(exc))

    def _show_failed_face_bounds(self,dialog):
        self._clear_failed_face_bounds()
        viewport=dialog.viewport
        if viewport is None:return False
        retained=[]
        for actor,kind in dialog._region_actors:
            if kind=='meshing_failure':viewport._renderer.RemoveActor(actor)
            else:retained.append((actor,kind))
        dialog._region_actors=retained
        boxes=[]
        bounds_by_face=self._failure_details.get('failed_face_bounds',{})
        if not isinstance(bounds_by_face,dict):
            viewport.render();return False
        for face_id in self._failure_details['failed_face_ids']:
            value=bounds_by_face.get(str(face_id))
            if value is None:continue
            try:box=np.asarray(value,dtype=float)
            except (ValueError,TypeError):continue
            if box.shape==(2,3) and np.isfinite(box).all() and np.all(box[0]<=box[1]) and np.any(box[0]<box[1]):boxes.append(box)
        if not boxes:
            viewport.render();return False
        import vtk
        # Reuse the CAD dialog's overlay ownership. Changing displayed bodies or
        # refreshing an edited archive already removes every actor in this list.
        owned=[]
        self._failure_location=(weakref.ref(dialog),owned)
        for box in boxes:
            outline=vtk.vtkOutlineSource();outline.SetBounds(tuple(box.T.ravel()))
            mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(outline.GetOutputPort())
            actor=vtk.vtkActor();actor.SetMapper(mapper);actor.GetProperty().SetColor(1.,.3,.05)
            actor.GetProperty().SetLineWidth(3.);actor.GetProperty().LightingOff();actor.PickableOff()
            viewport._renderer.AddActor(actor);dialog._region_actors.append((actor,'meshing_failure'))
            owned.append(actor)
        low=np.min([box[0] for box in boxes],axis=0);high=np.max([box[1] for box in boxes],axis=0)
        padding=max(float(np.linalg.norm(high-low))*.25,1e-6)
        viewport._renderer.ResetCamera(tuple(np.column_stack((low-padding,high+padding)).ravel()))
        try:viewport.render()
        except RuntimeError:
            self._clear_failed_face_bounds();return False
        if getattr(viewport,'_render_failed',False):
            self._clear_failed_face_bounds();return False
        return True

    def _clear_failed_face_bounds(self,*_):
        location,self._failure_location=self._failure_location,None
        if location is None:return
        dialog=location[0]()
        if dialog is None:return
        viewport=getattr(dialog,'viewport',None)
        if viewport is None:return
        try:
            owned={id(actor) for actor in location[1]}
            for actor in location[1]:viewport._renderer.RemoveActor(actor)
            dialog._region_actors=[(actor,kind) for actor,kind in dialog._region_actors if id(actor) not in owned]
            selection=getattr(dialog,'face_selection',None)
            if selection is not None and selection.message.text().startswith('Located CAD bounds in orange.'):
                selection.message.setText('Previous failure location cleared; CAD face selection unchanged.')
            if not getattr(viewport,'_render_failed',False):viewport.render()
        except (RuntimeError,ReferenceError):
            pass  # The CAD window may already have been closed or destroyed.

    def _candidate_state(self):
        # Only small UI state is copied; the previous large arrays remain owned
        # until the new candidate has populated and displayed successfully.
        controls=[]
        for control in (self.source,self.dimension,self.surface_mode,self.structured,self.faces,self.seeds,
                self.size,self.grading,self.wall_layers,self.curvature,self.segments,self.threads,self.local_sizes,self.unit,
                self.operation,self.grouping):
            getter,setter=('text','setText') if isinstance(control,QLineEdit) else ('currentIndex','setCurrentIndex') if isinstance(control,QComboBox) else ('isChecked','setChecked') if isinstance(control,QCheckBox) else ('value','setValue')
            controls.append((control,setter,getattr(control,getter)()))
        attributes={key:getattr(self,key,None) for key in ('mesh','quality_summary','_candidate_options','stamp',
            'cad_uid','cad_metadata','_operation_dimension','_operations_by_dimension','_pending_replacement','_replacement_parts',
            '_saved_candidate','_saved_replacement_signature')}
        choices=[[self.regions.cellWidget(row,col).currentData() for col in (2,3,4)] for row in range(self.regions.rowCount())]
        return controls,attributes,choices,self.replacement_bar.isVisible()

    def _restore_candidate_state(self,state):
        controls,attributes,choices,review=state
        blockers=[QSignalBlocker(control) for control,_,_ in controls]
        try:
            for control,setter,value in controls:getattr(control,setter)(value)
            for key,value in attributes.items():setattr(self,key,value)
            self._source_unit();self._dimension_controls();self.replacement_bar.setVisible(review)
        finally:del blockers
        self._show_quality();self.regions.setRowCount(0)
        if self.mesh is not None:
            self._populate()
            for row,values in enumerate(choices):
                for col,value in zip((2,3,4),values):
                    combo=self.regions.cellWidget(row,col);combo.setCurrentIndex(combo.findData(value))
            try:self._display()
            except Exception:pass  # Preserve the old candidate even if rendering failed.

    def _show_quality(self):
        summary=self.quality_summary
        self.quality_warning.setVisible(summary is not None)
        if summary is None:
            self.quality_warning.clear();self.quality_warning.setToolTip('');return
        self.quality_warning.setText(summary.text())
        self.quality_warning.setToolTip(summary.text(max_faces=None))

    def _populate(self,*_):
        if self.mesh is None:return
        mesh=self.mesh;self._parts=[];self._new_region_rows=set()
        if mesh.dimension==3:
            for body in sorted(set(mesh.body_ids)):
                identity=f'solid:{int(body)}'
                faces=mesh.report['cad_bodies'][identity]['face_ids']
                if (self.operation.currentData()=='replace' and self._replacement_parts
                        and not any(set(faces)&set(bound) for bound in self._replacement_parts.values())):
                    self._new_region_rows.add(len(self._parts))
                self._parts.append((f'Solid {int(body)}',{'tetra':mesh.tetrahedra[mesh.body_ids==body]},identity,faces))
        elif self.operation.currentData()=='replace' and self.grouping.currentData()=='existing':
            assigned=set()
            for pid,faces in sorted(self._replacement_parts.items()):
                actual=sorted(set(faces)&set(mesh.report['selected_face_ids']));assigned.update(actual)
                if not actual:continue
                owners=sorted({body for face in actual for body in mesh.report['cad_face_bodies'][face]})
                self._parts.append((f'Existing PART {pid}',{'triangle':mesh.triangles[np.isin(mesh.face_ids,actual)],
                    'quad':mesh.quads[np.isin(mesh.quad_face_ids,actual)]},owners[0] if len(owners)==1 else 'multiple',actual))
            remaining=sorted(set(mesh.report['selected_face_ids'])-assigned)
            if remaining:
                owners=sorted({body for face in remaining for body in mesh.report['cad_face_bodies'][face]})
                self._new_region_rows.add(len(self._parts))
                self._parts.append(('Previously unmeshed faces',{'triangle':mesh.triangles[np.isin(mesh.face_ids,remaining)],
                    'quad':mesh.quads[np.isin(mesh.quad_face_ids,remaining)]},owners[0] if len(owners)==1 else 'multiple',remaining))
        elif self.operation.currentData()=='fill':
            groups={};mapping=self.cad_metadata.get('face_part_ids',{})
            for face in mesh.report['selected_face_ids']:groups.setdefault(mapping.get(str(face)),[]).append(face)
            self._fill_parts=[]
            for pid,faces in groups.items():
                owners=sorted({body for face in faces for body in mesh.report['cad_face_bodies'][face]})
                self._parts.append((f'CAD PART {pid}' if pid is not None else 'Unassigned faces',
                    {'triangle':mesh.triangles[np.isin(mesh.face_ids,faces)],'quad':mesh.quads[np.isin(mesh.quad_face_ids,faces)]},
                    owners[0] if len(owners)==1 else 'multiple',faces))
                self._fill_parts.append(pid)
        elif self.grouping.currentData()=='face':
            for face in sorted(set(np.r_[mesh.face_ids,mesh.quad_face_ids])):
                owners=mesh.report['cad_face_bodies'][int(face)]
                self._parts.append((f'Face {int(face)}',{'triangle':mesh.triangles[mesh.face_ids==face],'quad':mesh.quads[mesh.quad_face_ids==face]},owners[0] if len(owners)==1 else 'multiple',[int(face)]))
        elif self.grouping.currentData()=='body':
            groups={}
            for face in mesh.report['selected_face_ids']:
                # A non-manifold shared face stays one region, with all owners
                # recorded, instead of duplicating coincident elements.
                owners=tuple(mesh.report['cad_face_bodies'][face]);groups.setdefault(owners,[]).append(face)
            for owners,faces in groups.items():
                self._parts.append((' / '.join(owners),{'triangle':mesh.triangles[np.isin(mesh.face_ids,faces)],'quad':mesh.quads[np.isin(mesh.quad_face_ids,faces)]},owners[0] if len(owners)==1 else 'multiple',faces))
        else:
            faces=mesh.report['selected_face_ids'];owners=sorted({body for face in faces for body in mesh.report['cad_face_bodies'][face]})
            self._parts=[('Selected faces',mesh.blocks(),owners[0] if len(owners)==1 else 'multiple',faces)]
        references={'MAT':[],'PROP':[]}
        for card in self.session.list_cards():
            tokens=card['keyword'].strip('/').split('/')
            if tokens[0]=='MAT' or (tokens[0]=='PROP' and len(tokens)>1 and tokens[1] in PROPERTY_FAMILIES_BY_DIMENSION[mesh.dimension]):
                references[tokens[0]].append((f"{card['title']} [{card['keyword']}]",card['id']))
        self.regions.setRowCount(len(self._parts))
        replacing=self.operation.currentData()=='replace';filling=self.operation.currentData()=='fill'
        from ..reconstruction.cad_bindings import model_bindings
        existing=model_bindings(self.session)
        self.regions.setColumnHidden(4,not (replacing or filling))
        self.adopt_button.setText('Fill assigned CAD parts' if filling else 'Replace selected meshes' if replacing else 'Adopt all regions')
        assignments={};native_refs={'MAT':{},'PROP':{}}
        for card in self.session.list_cards():
            tokens=card['keyword'].strip('/').split('/')
            if tokens[0] in native_refs and len(tokens)>2 and tokens[2].isdigit():native_refs[tokens[0]].setdefault(int(tokens[2]),[]).append(card['id'])
        if filling:
            for resource in self.session._deck_resources():
                lines=resource.render().decode('latin1').splitlines()
                for card in resource.cards:
                    if card.keyword.upper().startswith('/PART/') and len(card.data)>1:
                        values=lines[card.data[1]]
                        try:assignments[int(card.keyword.split('/')[2])]=(int(values[10:20].strip() or 0),int(values[:10].strip() or 0))
                        except ValueError:continue
        for row,(label,blocks,body,faces) in enumerate(self._parts):
            self.regions.setItem(row,0,QTableWidgetItem(label));self.regions.setItem(row,1,QTableWidgetItem(str(sum(map(len,blocks.values())))))
            for column,key in ((2,'MAT'),(3,'PROP')):
                combo=QComboBox()
                if filling:combo.addItem('Choose material…' if key=='MAT' else 'Missing assigned property',None)
                for label,identity in references[key]:combo.addItem(label,identity)
                if filling:
                    ids=assignments.get(self._fill_parts[row],(0,0));matches=native_refs[key].get(ids[0 if key=='MAT' else 1],[])
                    if len(matches)==1:combo.setCurrentIndex(combo.findData(matches[0]))
                combo.setEnabled((not replacing or row in self._new_region_rows) and not (filling and key=='PROP'))
                self.regions.setCellWidget(row,column,combo)
            part_combo=QComboBox();part_combo.addItem('Choose existing PART…',None)
            for binding in existing:
                part_combo.addItem(f"PART {binding['native_part_id']} · {binding['body_id']}",binding['native_part_id'])
            matching=[binding['native_part_id'] for binding in existing if binding['shape_sha256']==mesh.report['source_sha256'] and
                binding['body_id']==body and set(faces or [])<=set(binding.get('face_ids',[]))]
            if len(matching)==1:part_combo.setCurrentIndex(part_combo.findData(matching[0]))
            if row in self._new_region_rows:
                part_combo.clear();part_combo.addItem('Create a new PART',None);part_combo.setEnabled(False)
            if filling:
                pid=self._fill_parts[row]
                if pid is not None:
                    part_combo.clear();part_combo.addItem(f'Assigned PART {pid}',pid);part_combo.setEnabled(False)
                else:
                    for pid in sorted(assignments):
                        if part_combo.findData(pid)<0:part_combo.addItem(f'Fallback PART {pid}',pid)
            self.regions.setCellWidget(row,4,part_combo)
        cad_measure=sum(mesh.report['cad_body_volumes'] if mesh.dimension==3 else (mesh.report['cad_face_areas'][i] for i in mesh.report['selected_face_ids']))
        actual=mesh.report['mesh_volume'] if mesh.dimension==3 else mesh.report['mesh_area']
        error=abs(actual/cad_measure-1) if cad_measure else float('nan')
        self.status.setText(f'{len(mesh.points):,} nodes · {len(mesh.triangles):,} triangles · {len(mesh.quads):,} quads · {len(mesh.tetrahedra):,} tetrahedra. '
                           f'CAD measure {cad_measure:.8g}; mesh measure {actual:.8g}; relative difference {error:.4%}. '
                           'Assign a material and property to every region.')
        mapping=mesh.report.get('thickness_mapping')
        if mapping:
            message='Measured CAD thickness is mapped to every element centre.' if mapping['adoptable'] else 'Thickness coverage is incomplete; adoption is blocked: '+ '; '.join(f"face {face}: {value.get('reason','uncovered')}" for face,value in mapping['faces'].items() if not value['adoptable'])
            self.status.setText(self.status.text()+' '+message)
        if mesh.report.get('preserved_edge_partitions'):
            self.status.setText(self.status.text()+f" Preserved {len(mesh.report['preserved_edge_partitions'])} existing CAD interface edge partitions.")
        if self._candidate_options is None:
            self.status.setText(self.status.text()+' Original generation settings were not recorded. These controls apply only when generating a new mesh.')

    def _display(self):
        if self.viewport is None:return
        mesh=self.mesh;volume=mesh.dimension==3;identity=uuid4().hex
        rows=[(c,'tetra',tag) for c,tag in zip(mesh.tetrahedra,mesh.body_ids)] if volume else [*( (c,'triangle',tag) for c,tag in zip(mesh.triangles,mesh.face_ids)),*( (c,'quad',tag) for c,tag in zip(mesh.quads,mesh.quad_face_ids))]
        projection={'document_id':identity,'document_epoch':identity,'revision':0,'projection_revision':0,
                    'node_ids':list(range(1,len(mesh.points)+1)),'points':mesh.points.tolist(),'node_resources':{},'resource_revisions':{'cad':0},
                    'cells':[{'id':i+1,'type':kind,'nodes':(c+1).tolist(),'part_id':int(tag)+1,'resource_id':'cad'} for i,(c,kind,tag) in enumerate(rows)]}
        self.viewport.set_mesh(projection)

    def adopt(self):
        preview_state=None
        try:
            if self.mesh is None or self._stamp()!=self.stamp:raise ValueError('Generate a current mesh before adoption.')
            if self._saved_candidate:
                review=self._existing_replacement(self._saved_mesh_scope())
                if review is not None and self._saved_replacement_signature!=review['signature']:
                    self._review_saved_replacement(review);self._populate();self._buttons();self._set_generation_state('awaiting_review')
                    raise ValueError('This CAD source already has a mesh. Review Use saved mesh to replace, or cancel.')
            if self._replacement_parts and self.operation.currentData()=='append':
                raise ValueError('This source already has a mesh. Use the reviewed replacement operation before adoption.')
            if not (self.mesh.report.get('thickness_mapping') or {}).get('adoptable',True):raise ValueError('Complete the CAD thickness sample coverage before adopting this analysis mesh.')
            if getattr(self.host,'_busy',False) or self.host.file_edits.has_draft() or self.host.modeling.active:raise ValueError('Finish the active model operation first.')
            from ..reconstruction.cad_meshing import _digest
            if _digest(self.mesh.report['source_path'])!=self.mesh.report['source_sha256']:
                raise ValueError('The CAD source changed since generation. Generate a new mesh.')
            factors={'m':1.,'mm':.001,'cm':.01,'um':1e-6,'in':.0254}
            source_unit=self.mesh.report['coordinate_unit']
            model_unit=(self.session._model_resource(None).unit_context().get('global') or {}).get('length')
            if model_unit not in factors:raise ValueError('Declare a supported model length unit before adoption.')
            points=self.mesh.points*(factors[source_unit]/factors[model_unit])
            parts=[]
            from ..reconstruction.cad_bindings import model_bindings
            existing_bindings=model_bindings(self.session)
            for row,(name,blocks,body,faces) in enumerate(self._parts):
                binding={'body_id':body,'shape_path':self.mesh.report['source_path'],'shape_sha256':self.mesh.report['source_sha256'],'length_unit':source_unit}
                if self.mesh.report.get('source_original_path') is not None:
                    binding['source_original_path']=self.mesh.report['source_original_path']
                if self.cad_uid is not None:
                    binding['cad_uid'] = self.cad_uid
                elif self.operation.currentData() in {'replace','fill'}:
                    pid=self.regions.cellWidget(row,4).currentData()
                    matching=[old for old in existing_bindings if old['native_part_id']==pid]
                    if len(matching)==1 and matching[0].get('cad_uid'):
                        binding['cad_uid']=matching[0]['cad_uid']
                    elif row in self._new_region_rows:
                        identities={old.get('cad_uid') for old in existing_bindings
                            if old['shape_sha256']==self.mesh.report['source_sha256'] and old.get('cad_uid')}
                        if len(identities)==1:binding['cad_uid']=identities.pop()
                if faces is not None:
                    binding.update(face_ids=faces,body_ids=sorted({owner for face in faces for owner in self.mesh.report['cad_face_bodies'][face]}),
                        face_body_ids={str(face):self.mesh.report['cad_face_bodies'][face] for face in faces},ownership='occt-topology')
                parts.append({'name':name,'blocks':blocks,'material_id':self.regions.cellWidget(row,2).currentData(),
                              'property_id':self.regions.cellWidget(row,3).currentData(),'cad_binding':binding})
                if self.mesh.dimension == 2:
                    parts[-1]['cad_face_ids'] = {kind: values[np.isin(values, faces)]
                        for kind, values in (('triangle', self.mesh.face_ids), ('quad', self.mesh.quad_face_ids))
                        if kind in blocks and len(blocks[kind])}
                if self.mesh.report.get('thickness_mapping'):
                    factor=factors[source_unit]/factors[model_unit]
                    parts[-1]['thickness']={'triangle':self.mesh.triangle_thickness[np.isin(self.mesh.face_ids,faces)]*factor,
                        'quad':self.mesh.quad_thickness[np.isin(self.mesh.quad_face_ids,faces)]*factor}
                    parts[-1]['thickness']={kind:values for kind,values in parts[-1]['thickness'].items() if len(values)}
            recipe=({'name':Path(self.source.text()).stem,'options':deepcopy(self._candidate_options),'grouping':self.grouping.currentData(),'cad_uid':self.cad_uid}
                    if self._candidate_options is not None else None)
            if self.viewport is not None:
                # The typed candidate remains available until publication. Its
                # derived Python/VTK preview need not coexist with the growing
                # native document; reconstruct it only if adoption fails.
                camera=self.viewport._renderer.GetActiveCamera()
                saved_camera=camera.NewInstance();saved_camera.DeepCopy(camera)
                preview_state=(saved_camera,dict(self.viewport._selection),set(self.viewport._hidden_parts))
                self.viewport.set_mesh({},reset_camera=False)
            if self.operation.currentData()=='fill':
                from ..reconstruction.cad_part_fill import CadPartFill
                blocks={kind:values for kind,values in self.mesh.blocks().items() if len(values)}
                faces={kind:(self.mesh.face_ids if kind=='triangle' else self.mesh.quad_face_ids) for kind in blocks}
                material_by_part={};own_part=None
                for row in range(len(self._parts)):
                    pid=self.regions.cellWidget(row,4).currentData();mat=self.regions.cellWidget(row,2).currentData()
                    if pid is None:raise ValueError('Select a fallback PART for every unassigned face region.')
                    if mat is not None:material_by_part[pid]=mat
                    if self._fill_parts[row] is None:own_part=pid
                thickness=None
                if self.mesh.report.get('thickness_mapping'):
                    thickness={kind:(self.mesh.triangle_thickness if kind=='triangle' else self.mesh.quad_thickness)*factors[source_unit]/factors[model_unit] for kind in blocks}
                service=CadPartFill(self.session,self.cad_uid,self.mesh.report['source_sha256'],self.cad_metadata.get('geometry_revision',0))
                candidate=service.prepare(points,blocks,faces,ownership=self.mesh.report,source_path=self.mesh.report['source_path'],length_unit=model_unit,
                    material_by_part=material_by_part,own_part_id=own_part,recipe=recipe,thickness=thickness)
                if not candidate.admissible:raise ValueError('CAD part fill blocked: '+ '; '.join(item['reason'] for item in candidate.blocked))
                result=service.commit(candidate)
            elif self.operation.currentData()=='replace':
                from ..reconstruction.surface_session import SurfaceRemesh
                new_parts=[];replacements=[]
                for row,part in enumerate(parts):
                    if row in self._new_region_rows:new_parts.append(part)
                    else:
                        part['part_id']=self.regions.cellWidget(row,4).currentData();replacements.append(part)
                service=SurfaceRemesh(self.session);candidate=service.prepare(points,replacements,length_unit=model_unit,recipe=recipe,new_parts=new_parts)
                if not candidate.admissible:
                    raise ValueError('Replacement blocked: '+ '; '.join(item['reason'] for item in candidate.blocked))
                result=service.commit(candidate)
            else:
                result=adopt_generated_parts(self.session,points,parts,length_unit=model_unit,expected_revision=self.stamp[2],recipe=recipe)
            self.mesh=None;self._candidate_options=None;self._parts=[];self._buttons()
            message=f"Adopted {len(result['parts'])} parts and shared interface nodes in one Undo operation."
            try:
                self.host.refresh_document(rebuild_viewport=True)
                if self.viewport is not None:
                    # Share the document's immutable projection instead of retaining
                    # a second full Python connectivity graph for the old candidate.
                    self.viewport.set_mesh(self.session.mesh_view(),reset_camera=False)
                    self.viewport._renderer.GetActiveCamera().DeepCopy(preview_state[0])
                    self.viewport.render()
                    if self.viewport._render_failed:raise RuntimeError('Preview rendering failed.')
            except Exception as exc:
                # Publication already succeeded. A renderer error must not claim
                # that adoption failed or invite a duplicate adoption.
                message+=f' Mesh adopted; display refresh failed: {exc}'
            self.status.setText(message);self.adopted.emit(result);return result
        except Exception as exc:
            message=str(exc)
            if preview_state is not None and self.mesh is not None:
                try:
                    self._display()
                    camera,selection,hidden=preview_state
                    self.viewport._renderer.GetActiveCamera().DeepCopy(camera)
                    self.viewport.set_hidden_parts(hidden)
                    self.viewport.set_selection({**selection,**self.viewport._projection_stamp})
                    self.viewport.render()
                    if self.viewport._render_failed:raise RuntimeError('Preview rendering failed.')
                except Exception:
                    self.stamp=None;self._buttons()
                    message+=' Preview restoration failed. Reopen the saved mesh before adoption.'
            self.status.setText(message);return None

    def save(self):
        if self.mesh is None or self.task is not None:return
        folder=QFileDialog.getExistingDirectory(self,'Save CAD mesh package')
        if not folder:return
        self._start_archive_task(folder,CadMeshArchive(self.mesh,deepcopy(self._candidate_options)))



def install_cad_meshing_action(host):
    host.reconstruction_cad_mesh_dialog=None
    def show():
        if host.reconstruction_cad_mesh_dialog is None:
            dialog=CadMeshingDialog(host);host.reconstruction_cad_mesh_dialog=dialog
            dialog.finished.connect(lambda:setattr(host,'reconstruction_cad_mesh_dialog',None));dialog.finished.connect(dialog.deleteLater)
        host.reconstruction_cad_mesh_dialog.show();host.reconstruction_cad_mesh_dialog.raise_()
    action=QAction('CAD analysis mesh · surface / solid…',host);action.triggered.connect(show)
    host.command_menus['Mesh'].addAction(action);host.reconstruction_cad_meshing_action=action
