"""Portable CAD document editing through the shared isolated geometry worker."""
from __future__ import annotations
from ..product_identity import product_settings
import json,os,sys,tempfile
from pathlib import Path
from uuid import uuid4
import numpy as np
from PySide6.QtCore import QProcess,QProcessEnvironment,QSettings,QTimer,Qt,Signal
from PySide6.QtGui import QAction,QColor
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QSplitter,QTableWidget,QTableWidgetItem,
    QLineEdit,QPushButton,QLabel,QComboBox,QDoubleSpinBox,QSpinBox,QCheckBox,QFileDialog,QColorDialog,QTabWidget,QTextBrowser)
from ..reconstruction.cad.archive import load_document,materialize,materialize_combined,store_worker_result,update_properties,promote_body
from .viewport import MeshViewport


from .native_lifecycle import NativeDialog
from .cad_worker_config import cad_python, require_cad_python, cad_process_environment
from ..reconstruction.worker_paths import source_root as worker_source_root, module_arguments

class CadDocumentDialog(NativeDialog):
    changed=Signal()
    def __init__(self,host,*,enable_preview=True,worker=None):
        super().__init__(host);self.host=host;self.session=host.session;self.process=None;self.jobs={};self.latest_job=None;self.scan=None;self._closing=False;self._region_actors=[];self._edge_actor=None;self._edge_ids=[]
        self._thickness_legend=None
        self.workspace=tempfile.TemporaryDirectory(prefix='caelab-cad-');self.root=Path(self.workspace.name);self.settings=product_settings('cad',factory=QSettings)
        self.setWindowTitle('CAD bodies and geometry');self.resize(1280,850)
        outer=QVBoxLayout(self);split=QSplitter();outer.addWidget(split,1);left=QWidget();left_layout=QVBoxLayout(left);split.addWidget(left)
        self.table=QTableWidget(0,4);self.table.setHorizontalHeaderLabels(['Body','Faces','Solids','Origin']);self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows);self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection);self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);left_layout.addWidget(self.table)
        self.table.itemSelectionChanged.connect(self.display_selected)
        self.viewport=MeshViewport(self) if enable_preview else None
        if self.viewport:left_layout.addWidget(self.viewport,2);self.viewport.entityPicked.connect(self._picked);self.viewport.set_pick_mode('element');self.viewport._widget.AddObserver('LeftButtonPressEvent',self._pick_cad_edge)
        panel=QWidget();layout=QVBoxLayout(panel);split.addWidget(panel);settings=QFormLayout();layout.addLayout(settings)
        self.worker=QLineEdit(cad_python(worker, self.settings.value('cadPython','')));settings.addRow('CAD Python executable',self.worker)
        self.timeout=self._number(0,0,86400,1);self.timeout.setSpecialValueText('No deadline');settings.addRow('Operation deadline (s; 0 = none)',self.timeout)
        self.quality=QComboBox();self.quality.addItems(['Fast','Balanced','Fine']);self.quality.setCurrentText('Balanced');settings.addRow('Display quality',self.quality)
        self.show_thickness=QCheckBox('Color by thickness');self.show_thickness.toggled.connect(self.display_selected);settings.addRow(self.show_thickness)
        display_apply=QPushButton('Apply quality to selected bodies');display_apply.clicked.connect(self.apply_quality);settings.addRow(display_apply)
        tabs=QTabWidget();layout.addWidget(tabs,1)
        imp=QWidget();form=QFormLayout(imp);tabs.addTab(imp,'Import')
        self.sewing=QCheckBox('Sew faces into one body per file');form.addRow(self.sewing)
        self.sew_tolerance=self._number(1e-5,1e-10,1e3,10);form.addRow('Sewing tolerance',self.sew_tolerance)
        self.imprint=QCheckBox('Imprint shared boundaries across imported bodies');form.addRow(self.imprint)
        self.brep_unit=QComboBox();self.brep_unit.addItems(['mm','m','cm','um','in']);form.addRow('Unit for unitless BREP files',self.brep_unit)
        button=QPushButton('Import STEP / IGES / BREP files…');button.clicked.connect(self.import_dialog);form.addRow(button)
        note=QLabel('STEP and IGES units are read from the file and normalized to mm. Exact geometry and display caches are saved in the project.');note.setWordWrap(True);form.addRow(note)
        edit=QWidget();form=QFormLayout(edit);tabs.addTab(edit,'Geometry')
        self.operation=QComboBox()
        for label,value in [('Midsurface','midsurface'),('Sew','sew'),('Imprint / glue','imprint'),('Boolean','boolean'),('Offset','offset'),('Fillet','fillet'),('Chamfer','chamfer'),('Trim by plane','trim'),('Heal face soup','heal'),('Consolidate hole fragments','consolidate'),('Repair projected holes','repair_holes')]:self.operation.addItem(label,value)
        form.addRow('Operation',self.operation)
        self.mode=QComboBox();self.mode.addItem('Create new body','append');self.mode.addItem('Replace selected bodies','replace');form.addRow('Result',self.mode)
        self.boolean_mode=QComboBox();self.boolean_mode.addItems(['union','difference','intersection']);form.addRow('Boolean',self.boolean_mode)
        self.glue=QComboBox();self.glue.addItems(['off','shift','full']);form.addRow('Glue mode',self.glue)
        self.distance=self._number(1,-1e9,1e9,6);form.addRow('Distance / radius',self.distance)
        self.edges=QLineEdit('0');form.addRow('Edge indices (zero-based)',self.edges)
        self.origin=QLineEdit('0, 0, 0');self.normal=QLineEdit('0, 0, 1');self.points=QLineEdit();self.points.setPlaceholderText('Optional: x,y,z; x,y,z; x,y,z')
        form.addRow('Plane origin',self.origin);form.addRow('Plane normal',self.normal);form.addRow('Three plane points',self.points)
        self.face=QSpinBox();self.face.setRange(-1,100000000);self.face.setValue(-1);self.face.setSpecialValueText('Use plane values');form.addRow('Picked flat face',self.face)
        self.keep=QComboBox();self.keep.addItems(['positive','negative','both']);form.addRow('Trim side',self.keep)
        self.threshold=self._number(.10,.01,.50,3);form.addRow('Face-soup threshold',self.threshold)
        self.overlaps=QCheckBox('Fragment overlapping faces before sewing');form.addRow(self.overlaps)
        self.step=self._number(.1,1e-8,1e9,6);form.addRow('Thickness grouping step',self.step)
        self.opacity=self._number(.15,.05,.5,2);form.addRow('Original body opacity',self.opacity)
        self.geometry_tolerance=self._number(1e-5,1e-10,1e3,10);form.addRow('Geometry tolerance',self.geometry_tolerance)
        self._geometry_form=form
        self._geometry_fields={self.boolean_mode:{'boolean'},self.glue:{'imprint'},self.distance:{'offset','fillet','chamfer'},self.edges:{'fillet','chamfer'},self.origin:{'trim'},self.normal:{'trim'},self.points:{'trim'},self.face:{'trim'},self.keep:{'trim'},self.threshold:{'heal'},self.overlaps:{'heal'},self.step:{'midsurface'},self.opacity:{'midsurface'},self.geometry_tolerance:{'sew','imprint'}}
        self.operation.currentIndexChanged.connect(self._operation_fields);self._operation_fields()
        button=QPushButton('Run geometry operation');button.clicked.connect(self.run_selected);form.addRow(button)
        holes=QWidget();form=QFormLayout(holes);tabs.addTab(holes,'Holes')
        self.hole_workflow=QComboBox();self.hole_workflow.addItems(['Washers','Defeature']);form.addRow('Hole workflow',self.hole_workflow)
        self.minimum=self._number(4,1e-8,1e9,5);self.maximum=self._number(10,1e-8,1e9,5);self.washer_width=self._number(3,.01,500,4)
        form.addRow('Minimum diameter',self.minimum);form.addRow('Maximum diameter',self.maximum);form.addRow('Washer width',self.washer_width)
        self.minimum.valueChanged.connect(self.invalidate_scan);self.maximum.valueChanged.connect(self.invalidate_scan);self.hole_workflow.currentIndexChanged.connect(lambda index:(self.minimum.setValue(.5 if index else 4),self.maximum.setValue(12 if index else 10)))
        button=QPushButton('Scan circular holes');button.clicked.connect(self.scan_holes);form.addRow(button)
        pick_hint=QLabel('After scanning, click a circular hole rim in the viewport or include rows below. Ctrl-click adds another rim.');pick_hint.setWordWrap(True);form.addRow(pick_hint)
        self.holes=QTableWidget(0,4);self.holes.setHorizontalHeaderLabels(['Include','Face','Diameter','Center']);form.addRow(self.holes)
        for label,kind in [('Create washers','washers'),('Remove one hole','single'),('Remove included holes','remove_holes')]:
            button=QPushButton(label);button.clicked.connect(lambda checked=False,value=kind:self.edit_holes(value));form.addRow(button)
        review=QWidget();form=QFormLayout(review);tabs.addTab(review,'Regions to review')
        self.show_left=QCheckBox('Show left-out regions in orange');self.show_left.setChecked(True);self.show_unjoined=QCheckBox('Show disconnected regions in magenta');self.show_unjoined.setChecked(True)
        self.show_left.toggled.connect(self._region_visibility);self.show_unjoined.toggled.connect(self._region_visibility);form.addRow(self.show_left);form.addRow(self.show_unjoined)
        self.region_table=QTableWidget(0,3);self.region_table.setHorizontalHeaderLabels(['Region','Area','Reason']);self.region_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows);self.region_table.itemSelectionChanged.connect(self.focus_region);form.addRow(self.region_table)
        props=QWidget();form=QFormLayout(props);tabs.addTab(props,'Properties')
        self.uid=QLineEdit();self.uid.setReadOnly(True);self.name=QLineEdit();self.visible=QCheckBox('Visible');self.style=QComboBox();self.style.addItems(['shaded_edges','shaded','wireframe','points']);self.body_opacity=self._number(1,0,1,2);self.color=(.72,.76,.82)
        for label,widget in [('ID',self.uid),('Name',self.name),('',self.visible),('Display',self.style),('Opacity',self.body_opacity)]:form.addRow(label,widget)
        color=QPushButton('Choose color…');color.clicked.connect(self.choose_color);form.addRow(color)
        for label,fn in [('Apply properties',self.save_properties),('Promote to CAD part',self.promote),('Export selected CAD…',self.export_selected),('Generate analysis mesh…',self.mesh_selected)]:
            button=QPushButton(label);button.clicked.connect(fn);form.addRow(button)
        from .cad_face_selection import CadFaceSelection
        self.face_selection=CadFaceSelection(self);tabs.addTab(self.face_selection,'Selection');self.tabs=tabs
        self.measure_button=self.face_selection.measure_button
        self.details=QTextBrowser();layout.addWidget(self.details)
        row=QHBoxLayout();self.cancel_button=QPushButton('Stop');self.cancel_button.clicked.connect(self.cancel);self.refresh_button=QPushButton('Refresh / show Undo changes');self.refresh_button.clicked.connect(self.refresh);row.addWidget(self.cancel_button);row.addWidget(self.refresh_button);layout.addLayout(row)
        self.status=QLabel('Select imported CAD bodies to edit. Display triangles are not an analysis mesh.');self.status.setWordWrap(True);outer.addWidget(self.status)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(lambda:self.cancel(reason='deadline'))
        self.refresh();self.document_timer=QTimer(self);self.document_timer.setInterval(250);self.document_timer.timeout.connect(self._sync_document);self.document_timer.start()

    def _sync_document(self):
        try:
            if self.process is None and self._seen_stamp!=self._stamp():self.refresh()
        except Exception:pass

    def _operation_fields(self,*_):
        for widget,operations in self._geometry_fields.items():self._geometry_form.setRowVisible(widget,self.operation.currentData() in operations)

    @staticmethod
    def _number(value,minimum,maximum,decimals):
        widget=QDoubleSpinBox();widget.setDecimals(decimals);widget.setRange(minimum,maximum);widget.setValue(value);return widget
    def _stamp(self):
        row=self.session.describe();return row['document_id'],row['document_epoch'],row['revision']
    def _error(self,exc):self.status.setText(str(exc));return None
    def selected_uids(self):return [self.table.item(row,0).data(Qt.ItemDataRole.UserRole) for row in sorted({index.row() for index in self.table.selectionModel().selectedRows()})]
    def selected(self):
        selected=set(self.selected_uids());return [body for body in self.snapshot['data']['bodies'] if body['uid'] in selected]
    def refresh(self):
        old=self.selected_uids() if self.table.rowCount() else [];self._seen_stamp=self._stamp();self.snapshot=load_document(self.session);self.table.blockSignals(True);self.table.setRowCount(len(self.snapshot['data']['bodies']))
        for row,body in enumerate(self.snapshot['data']['bodies']):
            topology=body.get('topology',body.get('metadata',{}).get('topology',{}))
            for col,value in enumerate((body['name'],topology.get('face_count','?'),topology.get('solid_count','?'),body.get('provenance','imported'))):self.table.setItem(row,col,QTableWidgetItem(str(value)))
            self.table.item(row,0).setData(Qt.ItemDataRole.UserRole,body['uid'])
        if old:
            for row in range(self.table.rowCount()):
                if self.table.item(row,0).data(Qt.ItemDataRole.UserRole)==old[0]:self.table.selectRow(row);break
        elif self.table.rowCount():self.table.selectRow(0)
        self.table.blockSignals(False);self.display_selected()
        self.cancel_button.setEnabled(self.process is not None);self.invalidate_scan()
    def invalidate_scan(self,*_):self.scan=None;self.holes.setRowCount(0)
    def _pick_cad_edge(self,*_):
        if self.viewport is None or self._edge_actor is None:return
        import vtk
        x,y=self.viewport._widget.GetEventPosition();picker=vtk.vtkCellPicker();picker.SetTolerance(.01);picker.AddPickList(self._edge_actor);picker.PickFromListOn()
        if picker.Pick(x,y,0,self.viewport._renderer) and 0<=picker.GetCellId()<len(self._edge_ids):self.select_edge(self._edge_ids[picker.GetCellId()])
    def select_edge(self,edge_id):
        self.edges.setText(str(edge_id))
        if self.scan is None:return None
        matches=[hole for hole in self.scan['metadata']['holes'] if edge_id in hole['edge_indices']]
        if len(matches)!=1:return None
        from PySide6.QtWidgets import QApplication
        identity=matches[0]['id'];additive=bool(QApplication.keyboardModifiers()&Qt.KeyboardModifier.ControlModifier)
        for row in range(self.holes.rowCount()):
            item=self.holes.item(row,0);selected=item.data(Qt.ItemDataRole.UserRole)==identity
            if selected or not additive:item.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
            if selected:self.holes.selectRow(row)
        self.status.setText('Selected exact CAD rim '+identity);return identity
    def _picked(self,pick):
        if pick.get('part_id') is None:return
        face_index=int(pick['part_id'])-1;self.face.setValue(face_index)
        try:self.face_selection.picked(face_index)
        except ValueError as exc:self.face_selection.message.setText(str(exc))
        if self.scan is None or not self.viewport:return
        import vtk
        x,y=self.viewport._widget.GetEventPosition();picker=vtk.vtkCellPicker();picker.SetTolerance(.005);picker.AddPickList(self.viewport._actor);picker.PickFromListOn()
        if picker.Pick(x,y,0,self.viewport._renderer):self.select_hole_at(picker.GetPickPosition(),face_index)
    def select_hole_at(self,point,face_index):
        if self.scan is None:return None
        from PySide6.QtWidgets import QApplication
        point=np.asarray(point,dtype=float);matches=[]
        for hole in self.scan['metadata']['holes']:
            if hole['face_index']!=face_index:continue
            delta=point-np.asarray(hole['center']);normal=np.asarray(hole['normal']);height=float(delta@normal);radial=float(np.linalg.norm(delta-height*normal));distance=float(np.hypot(radial-hole['radius'],height));matches.append((distance,hole))
        matches.sort(key=lambda row:row[0]);tolerance=max(.05,2*{'Fast':.5,'Balanced':.2,'Fine':.05}[self.quality.currentText()])
        if not matches or matches[0][0]>tolerance:return None
        if len(matches)>1 and abs(matches[0][0]-matches[1][0])<1e-8:self.status.setText('Ambiguous coincident rims; choose a hole row.');return None
        identity=matches[0][1]['id'];additive=bool(QApplication.keyboardModifiers()&Qt.KeyboardModifier.ControlModifier)
        for row in range(self.holes.rowCount()):
            item=self.holes.item(row,0);selected=item.data(Qt.ItemDataRole.UserRole)==identity
            if selected or not additive:item.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
            if selected:self.holes.selectRow(row)
        self.status.setText('Selected circular rim '+identity);return identity
    def display_selected(self):
        self.invalidate_scan();self.region_table.setRowCount(0)
        if self.viewport:
            self.viewport._actor.SetVisibility(False)
            if self._thickness_legend is not None:self.viewport._renderer.RemoveViewProp(self._thickness_legend)
            for actor,kind in self._region_actors:self.viewport._renderer.RemoveActor(actor)
            if self._edge_actor is not None:self.viewport._renderer.RemoveActor(self._edge_actor)
        self._edge_actor=None;self._edge_ids=[]
        self._thickness_legend=None
        self._region_actors=[];bodies=self.selected()
        if not bodies:
            self.uid.clear();self.name.clear()
            self.face_selection.clear()
            if self.viewport:self.viewport.render()
            return
        body=bodies[0];self.uid.setText(body['uid']);self.name.setText(body['name']);self.visible.setChecked(body.get('visible',True));self.style.setCurrentText(body.get('style','shaded_edges'));self.body_opacity.setValue(body.get('opacity',1));self.color=tuple(body.get('color',(.72,.76,.82)));self.details.setPlainText(self._body_summary(body))
        self.face_selection.display(body,self.snapshot)
        regions=body.get('metadata',{}).get('regions',[]);self.region_table.setRowCount(len(regions))
        for row,region in enumerate(regions):
            for col,value in enumerate((region.get('kind','left_out'),f"{region.get('area_mm2',0):.8g}",region.get('reason',''))):self.region_table.setItem(row,col,QTableWidgetItem(str(value)))
        preview=body.get('preview')
        if not self.viewport or not preview:return
        import io
        with np.load(io.BytesIO(self.snapshot['files'][preview['file']]),allow_pickle=False) as data:
            points=data['positions'];triangles=data['triangles'];face_ids=data['face_ids'];thickness=data['thickness'].copy() if 'thickness' in data else np.full(len(triangles),np.nan)
            edge_positions=data['edge_positions'].copy() if 'edge_positions' in data else None;edge_segments=data['edge_segments'].copy() if 'edge_segments' in data else None;self._edge_ids=data['edge_ids'].tolist() if 'edge_ids' in data else []
        identity=body['uid'];stamp=self._stamp();projection={'document_id':identity,'document_epoch':str(stamp[1]),'revision':stamp[2],'projection_revision':stamp[2],'resource_revisions':{identity:stamp[2]},'node_ids':list(range(1,len(points)+1)),'points':points.tolist(),'node_resources':{},'cells':[{'id':i+1,'type':'triangle','nodes':(cell+1).tolist(),'part_id':int(face_ids[i])+1,'resource_id':identity} for i,cell in enumerate(triangles)]}
        self.viewport.set_mesh(projection);self.face_selection.paint();face_colors=body.get('metadata',{}).get('face_colors',[])
        if any(color is not None for color in face_colors):
            self.viewport._buffers['part_colors']=np.asarray([np.asarray(face_colors[int(index)] if int(index)<len(face_colors) and face_colors[int(index)] is not None else self.color)*255 for index in face_ids],dtype=np.uint8);self.viewport._color_mode='part';self.viewport._refresh_cell_colors();self.viewport._mapper.ScalarVisibilityOn()
        else:self.viewport._mapper.ScalarVisibilityOff()
        if self.show_thickness.isChecked() and np.any(np.isfinite(thickness)):
            import vtk
            from vtk.util.numpy_support import numpy_to_vtk
            values=numpy_to_vtk(np.asarray(thickness,dtype=np.float64),deep=True);values.SetName('CAD thickness');self.viewport._grid.GetCellData().SetScalars(values)
            finite=thickness[np.isfinite(thickness)];low,high=float(np.min(finite)),float(np.max(finite))
            if high<=low:high=low+max(abs(low)*1e-6,1e-9)
            lookup=vtk.vtkLookupTable();lookup.SetHueRange(.67,0.);lookup.SetRange(low,high);lookup.SetNanColor(.5,.5,.5,1);lookup.Build()
            mapper=self.viewport._mapper;mapper.SetLookupTable(lookup);mapper.SetScalarModeToUseCellData();mapper.SetColorModeToMapScalars();mapper.SetScalarRange(low,high);mapper.ScalarVisibilityOn()
            legend=vtk.vtkScalarBarActor();legend.SetLookupTable(lookup);legend.SetTitle('Thickness ('+str(body.get('metadata',{}).get('units') or 'unit unknown')+')');legend.SetNumberOfLabels(5);legend.SetWidth(.12);legend.SetHeight(.6);legend.SetPosition(.86,.2)
            self.viewport._renderer.AddViewProp(legend);self._thickness_legend=legend
        actor=self.viewport._actor;actor.SetVisibility(body.get('visible',True));prop=actor.GetProperty();prop.SetColor(*self.color);prop.SetOpacity(body.get('opacity',1));prop.SetEdgeVisibility(False)
        {'wireframe':prop.SetRepresentationToWireframe,'points':prop.SetRepresentationToPoints}.get(body.get('style'),prop.SetRepresentationToSurface)()
        if edge_positions is not None and len(edge_segments):
            import vtk
            from vtk.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray
            ep=vtk.vtkPoints();ep.SetData(numpy_to_vtk(np.ascontiguousarray(edge_positions),deep=True));lines=vtk.vtkCellArray();lines.SetData(numpy_to_vtkIdTypeArray(np.arange(0,2*len(edge_segments)+1,2,dtype=np.int64),deep=True),numpy_to_vtkIdTypeArray(np.ascontiguousarray(edge_segments,dtype=np.int64).ravel(),deep=True));poly=vtk.vtkPolyData();poly.SetPoints(ep);poly.SetLines(lines);mapper=vtk.vtkPolyDataMapper();mapper.SetInputData(poly);self._edge_actor=vtk.vtkActor();self._edge_actor.SetMapper(mapper);self._edge_actor.GetProperty().SetColor(.12,.18,.24);self._edge_actor.GetProperty().SetLineWidth(1.5);self._edge_actor.SetVisibility(body.get('visible',True) and body.get('style') in ('shaded_edges','wireframe'));self.viewport._renderer.AddActor(self._edge_actor)
            if body.get('style')=='wireframe':actor.SetVisibility(False)
        source=body.get('metadata',{}).get('source_preview')
        if source:self._add_preview_actor(source,(.55,.60,.65),body.get('metadata',{}).get('source_preview_opacity',.15),'source')
        for region in body.get('region_previews',[]):self._add_preview_actor(region['preview'],(1.,.45,.05) if region['kind']=='left_out' else (1.,.05,.85),.8,region['kind'])
        self._region_visibility();self.viewport.render()
    def _add_preview_actor(self,record,color,opacity,kind):
        import io,vtk
        from vtk.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray
        if record.get('file') not in self.snapshot['files']:return
        with np.load(io.BytesIO(self.snapshot['files'][record['file']]),allow_pickle=False) as data:points=np.ascontiguousarray(data['positions']);triangles=np.ascontiguousarray(data['triangles'],dtype=np.int64)
        vertices=vtk.vtkPoints();vertices.SetData(numpy_to_vtk(points,deep=True));cells=vtk.vtkCellArray();cells.SetData(numpy_to_vtkIdTypeArray(np.arange(0,3*len(triangles)+1,3,dtype=np.int64),deep=True),numpy_to_vtkIdTypeArray(triangles.ravel(),deep=True));poly=vtk.vtkPolyData();poly.SetPoints(vertices);poly.SetPolys(cells);mapper=vtk.vtkPolyDataMapper();mapper.SetInputData(poly);actor=vtk.vtkActor();actor.SetMapper(mapper);actor.GetProperty().SetColor(*color);actor.GetProperty().SetOpacity(opacity);actor.PickableOff();self.viewport._renderer.AddActor(actor);self._region_actors.append((actor,kind))
    def _region_visibility(self,*_):
        if not self.viewport:return
        for actor,kind in self._region_actors:actor.SetVisibility(self.show_left.isChecked() if kind=='left_out' else self.show_unjoined.isChecked() if kind=='not_joined' else True)
        self.viewport.render()
    def focus_region(self):
        if not self.viewport or not self.selected():return
        row=self.region_table.currentRow();regions=self.selected()[0].get('metadata',{}).get('regions',[])
        if not 0<=row<len(regions):return
        region=regions[row];center=region.get('location');size=max(1e-3,float(region.get('area_mm2',1))**.5/2)
        if center and len(center)==3:self.viewport._renderer.ResetCamera(tuple(v for x in center for v in (x-size,x+size)));self.viewport.render()
    def _guard(self):
        if self.process is not None:raise ValueError('A CAD operation is already running')
        if getattr(self.host,'_busy',False) or self.host.file_edits.has_draft() or self.host.modeling.active:raise ValueError('Finish the active model operation first')
    def start_job(self,request,*,mode='append',replace_uids=(),adopt=True,worker_module='caelab_prep.reconstruction.cad.operation_worker'):
        if worker_module not in {'caelab_prep.reconstruction.cad.operation_worker','caelab_prep.reconstruction.automation.tooling_worker'}:
            raise ValueError('Unknown isolated CAD worker module.')
        self._guard();require_cad_python(self.worker.text());identity=uuid4().hex;folder=self.root/identity;folder.mkdir();request_file=folder/'request.json';request_file.write_text(json.dumps(request),encoding='utf-8')
        cancel=folder/'cancel';process=QProcess(self);environment=cad_process_environment(self.worker.text());source_root=str(worker_source_root());environment.insert('PYTHONPATH',source_root+os.pathsep+environment.value('PYTHONPATH',''));process.setProcessEnvironment(environment);process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.setProgram(require_cad_python(self.worker.text()));process.setArguments(module_arguments(worker_module,str(request_file),'--output',str(folder),'--cancel-file',str(cancel)))
        self.jobs[identity]={'id':identity,'state':'running','operation':request['operation'],'folder':folder,'cancel':cancel,'stamp':self._stamp(),'mode':mode,'replace_uids':list(replace_uids),'adopt':adopt,'cancelled':False,'source_opacity':self.opacity.value(),'thickness_step':self.step.value()};self.latest_job=identity;self.process=process
        process.readyReadStandardOutput.connect(lambda:self._collect_log(identity,process));process.finished.connect(lambda code,status:self._finished(identity,code));process.errorOccurred.connect(lambda error:self._failed_start(identity,error));self.cancel_button.setEnabled(True);self.settings.setValue('cadPython',self.worker.text());
        if self.timeout.value()>0:self.timer.start(int(self.timeout.value()*1000))
        process.start();self.status.setText('Running '+request['operation']+'…');return identity
    @staticmethod
    def _body_summary(body):
        topology=body.get('topology',body.get('metadata',{}).get('topology',{}));metadata=body.get('metadata',{})
        lines=[body['name'],f"{topology.get('face_count','?')} faces · {topology.get('edge_count','?')} edges · {topology.get('solid_count','?')} solids",f"Coordinate unit: {metadata.get('units','not declared')}",f"Origin: {body.get('provenance','imported')}"]
        if body.get('provenance')=='midsurface':lines.append('Candidate midsurface. Review omitted regions, thickness groups and junctions before analysis.')
        field=metadata.get('thickness_field')
        if field:
            if field.get('state')=='unavailable':lines.append('Spatial thickness is unavailable; analysis is blocked. '+field.get('reason','Regenerate the field.'))
            elif field.get('state')!='current':lines.append('Spatial thickness must be regenerated after the geometry change.')
            else:
                values=[sample['thickness'] for sample in field.get('samples',[])]+[face['thickness'] for face in field.get('faces',[]) if face.get('value_kind')=='constant']
                if values:lines.append(f"Spatial thickness: {min(values):.6g} to {max(values):.6g} {field.get('length_unit','')}. Variable-face properties are nominal; analysis requires the spatial field.")
        if metadata.get('regions'):lines.append(f"{len(metadata['regions'])} regions require review.")
        return '\n'.join(lines)
    @staticmethod
    def _result_summary(report):
        lines=[str(report.get('operation','CAD operation'))+': '+str(report.get('status','unknown'))]
        if report.get('bodies'):lines.append(f"{len(report['bodies'])} resulting CAD bodies.")
        metadata=report.get('metadata',{})
        if 'holes' in metadata:lines.append(f"{len(metadata['holes'])} circular hole loops found; {len(metadata.get('skipped',[]))} other inner boundaries were not classified as circles.")
        if 'before_count' in metadata:lines.append(f"Circular loops: {metadata['before_count']} before → {metadata['after_count']} after.")
        for body in report.get('bodies',[]):lines.append(CadDocumentDialog._body_summary(body))
        lines.extend(str(value) for value in report.get('warnings',[]))
        for failure in report.get('failures',[]):lines.append('Unresolved: '+str(failure.get('error') or failure.get('status') or failure))
        if report.get('error'):lines.append(str(report['error']))
        return '\n'.join(lines)
    def _collect_log(self,identity,process):
        job=self.jobs.get(identity)
        if job is not None:job['log']=(job.get('log','')+bytes(process.readAllStandardOutput()).decode('utf8','replace'))[-100000:]
    def _failed_start(self,identity,error):
        if error==QProcess.ProcessError.FailedToStart and self.latest_job==identity:self._finished(identity,-1)
    def _finished(self,identity,code):
        job=self.jobs[identity]
        if job['state']!='running':return
        self.timer.stop();process,self.process=self.process,None
        if process is not None:process.deleteLater()
        try:
            path=job['folder']/'report.json';report=json.loads(path.read_text()) if path.exists() else {'status':'failed','error':'CAD worker did not produce a report','adoptable':False}
            if job['cancelled']:report.update(status='cancelled',adoptable=False)
            elif self._stamp()!=job['stamp']:report.update(status='stale',adoptable=False,error='Document changed during CAD operation; result was not adopted')
            elif code!=0 and report.get('status') not in ('failed','cancelled'):report.update(status='failed',adoptable=False,error='CAD worker exited before a complete result')
            job['state']=report['status'];job['report']=report
            if report.get('adoptable') and job['adopt']:
                store_worker_result(self.session,report,job['folder'],mode=job['mode'],replace_uids=job['replace_uids'],expected_revision=job['stamp'][2],source_opacity=job['source_opacity'],thickness_step=job['thickness_step']);job['state']='adopted';self.host.refresh_document(rebuild_viewport=False);self.changed.emit();self.refresh()
            elif job['operation']=='scan_holes' and report['status']=='completed':
                self.scan={'metadata':report['metadata'],'uids':job['replace_uids'],'stamp':job['stamp']};self.holes.setRowCount(len(report['metadata']['holes']))
                for row,hole in enumerate(report['metadata']['holes']):
                    check=QTableWidgetItem();check.setFlags(check.flags()|Qt.ItemFlag.ItemIsUserCheckable);check.setCheckState(Qt.CheckState.Checked);check.setData(Qt.ItemDataRole.UserRole,hole['id']);self.holes.setItem(row,0,check)
                    for col,value in enumerate((hole['face_index'],f"{hole['diameter']:.8g}",', '.join(f'{x:.6g}' for x in hole['center'])),1):self.holes.setItem(row,col,QTableWidgetItem(str(value)))
            self.face_selection.finished(identity,report)
            self.status.setText(report.get('error') or f"{job['operation']}: {job['state']}");self.details.setPlainText(self._result_summary(report))
        except Exception as exc:job['state']='failed';job['error']=str(exc);self._error(exc)
        self.cancel_button.setEnabled(False)
        if self._closing:super().reject()
    def cancel(self,*,reason='user'):
        if self.process is None:return False
        job=self.jobs[self.latest_job];job['cancelled']=True;job['cancel'].touch();job['cancel_reason']=reason;process=self.process;process.terminate();QTimer.singleShot(2000,lambda:process.kill() if self.process is process else None);self.status.setText('Stopping CAD operation; source bodies are unchanged.');return True
    def job_status(self,identity=None):
        job=self.jobs.get(identity or self.latest_job)
        if job is None:return {'state':'idle'}
        report=job.get('report',{});return {'job_id':job['id'],'state':job['state'],'operation':job['operation'],'body_count':len(report.get('bodies',[])),'adopted':job['state']=='adopted','error':job.get('error') or report.get('error'),'cancel_reason':job.get('cancel_reason')}
    def apply_quality(self):
        try:
            paths,bodies=self._inputs();self.start_job({'operation':'tessellate','input_files':paths,'body_metadata':bodies,'quality':self.quality.currentText()},mode='replace',replace_uids=self.selected_uids())
        except Exception as exc:self._error(exc)
    def import_files(self,paths,**options):
        return self.start_job({'operation':'import','input_files':[str(path) for path in paths],'parameters':options,'quality':self.quality.currentText()})
    def import_dialog(self):
        paths=QFileDialog.getOpenFileNames(self,'Import CAD files','','CAD (*.step *.stp *.iges *.igs *.brep *.brp)')[0]
        if paths:
            try:self.import_files(paths,sewing=self.sewing.isChecked(),sewing_tolerance=self.sew_tolerance.value(),general_fuse=self.imprint.isChecked(),brep_unit=self.brep_unit.currentText())
            except Exception as exc:self._error(exc)
    def _inputs(self,uids=None):
        uids=self.selected_uids() if uids is None else uids
        if not uids:raise ValueError('Select at least one CAD body')
        rows=[materialize(self.session,self.root/'inputs',uid)[0] for uid in uids];return [str(path) for body,path in rows],[body for body,path in rows]
    @staticmethod
    def _vector(text):
        values=[float(x.strip()) for x in text.split(',')]
        if len(values)!=3 or not all(np.isfinite(values)):raise ValueError('Enter three finite coordinates separated by commas')
        return values
    def run_selected(self):
        try:
            paths,bodies=self._inputs();operation=self.operation.currentData();params={}
            if operation=='midsurface':params={'thickness_step':self.step.value(),'time_limit_seconds':self.timeout.value() or None}
            elif operation=='sew':params={'tolerance':self.geometry_tolerance.value()}
            elif operation=='imprint':params={'tolerance':self.geometry_tolerance.value(),'glue':self.glue.currentText()}
            elif operation=='boolean':params={'mode':self.boolean_mode.currentText()}
            elif operation=='offset':params={'distance':self.distance.value()}
            elif operation in ('fillet','chamfer'):params={'edge_indices':[int(x.strip()) for x in self.edges.text().split(',')],('radius' if operation=='fillet' else 'distance'):self.distance.value()}
            elif operation=='trim':
                params={'keep':self.keep.currentText()}
                if self.face.value()>=0:params['face_index']=self.face.value()
                elif self.points.text().strip():params['points']=[self._vector(x) for x in self.points.text().split(';')]
                else:params.update(origin=self._vector(self.origin.text()),normal=self._vector(self.normal.text()))
            elif operation=='heal':params={'threshold':self.threshold.value(),'fragment_overlaps':self.overlaps.isChecked(),'provenance':bodies[0].get('provenance','imported')}
            self.start_job({'operation':operation,'input_files':paths,'parameters':params,'body_metadata':bodies,'quality':self.quality.currentText()},mode=self.mode.currentData(),replace_uids=self.selected_uids())
        except Exception as exc:self._error(exc)
    def scan_holes(self):
        try:
            paths,bodies=self._inputs()
            if len(paths)!=1:raise ValueError('Select one CAD body for a hole scan')
            self.start_job({'operation':'scan_holes','input_files':paths,'parameters':{'minimum_diameter':self.minimum.value(),'maximum_diameter':self.maximum.value()}},replace_uids=self.selected_uids(),adopt=False)
        except Exception as exc:self._error(exc)
    def edit_holes(self,operation):
        try:
            if self.scan is None or self.scan['stamp']!=self._stamp() or self.scan['uids']!=self.selected_uids():raise ValueError('Scan the current body and diameter range before editing holes')
            ids=[self.holes.item(row,0).data(Qt.ItemDataRole.UserRole) for row in range(self.holes.rowCount()) if self.holes.item(row,0).checkState()==Qt.CheckState.Checked]
            paths,bodies=self._inputs();params={'minimum_diameter':self.minimum.value(),'maximum_diameter':self.maximum.value(),'source_fingerprint':self.scan['metadata']['source_fingerprint'],'hole_ids':ids}
            if operation=='washers':params['width']=self.washer_width.value()
            if operation=='single':operation='remove_holes';params['single']=True
            self.start_job({'operation':operation,'input_files':paths,'parameters':params,'body_metadata':bodies,'quality':self.quality.currentText()},mode='replace',replace_uids=self.selected_uids())
        except Exception as exc:self._error(exc)
    def choose_color(self):
        color=QColorDialog.getColor(QColor.fromRgbF(*self.color),self)
        if color.isValid():self.color=(color.redF(),color.greenF(),color.blueF())
    def save_properties(self):
        try:self._guard();update_properties(self.session,self.uid.text(),expected_revision=self._stamp()[2],name=self.name.text(),color=self.color,visible=self.visible.isChecked(),style=self.style.currentText(),opacity=self.body_opacity.value());self.host.refresh_document();self.refresh()
        except Exception as exc:self._error(exc)
    def promote(self):
        try:self._guard();promote_body(self.session,self.uid.text(),expected_revision=self._stamp()[2]);self.host.refresh_document();self.refresh()
        except Exception as exc:self._error(exc)
    def export_selected(self):
        path=QFileDialog.getSaveFileName(self,'Export CAD','','STEP (*.step);;IGES (*.iges);;BREP (*.brep)')[0]
        if path:
            try:
                paths,bodies=self._inputs();self.start_job({'operation':'export','input_files':paths,'body_metadata':bodies,'export_file':path},adopt=False)
            except Exception as exc:self._error(exc)
    def mesh_body(self,uid):
        from .reconstruction_cad_mesh import CadMeshingDialog
        body,path=materialize(self.session,self.root/'mesh-inputs',uid)[0];dialog=CadMeshingDialog(self.host,source=path,cad_metadata=body.get('metadata',{}),cad_uid=body['uid']);dialog._cad_source_workspace=self.workspace;dialog.unit.setCurrentText(body.get('metadata',{}).get('units','mm'));self.host.reconstruction_cad_mesh_dialog=dialog;dialog.show();return dialog
    def mesh_bodies(self,uids):
        if len(uids)==1:return self.mesh_body(uids[0])
        from .reconstruction_cad_mesh import CadMeshingDialog
        path,unit=materialize_combined(self.session,self.root/'mesh-inputs',uids);dialog=CadMeshingDialog(self.host,source=path);dialog._cad_source_workspace=self.workspace;dialog.unit.setCurrentText(unit);self.host.reconstruction_cad_mesh_dialog=dialog;dialog.show();return dialog
    def mesh_selected(self):
        try:
            selected=self.selected_uids()
            if not selected:raise ValueError('Select CAD bodies to mesh')
            return self.mesh_bodies(selected)
        except Exception as exc:self._error(exc)


def install_cad_document_action(host):
    host.reconstruction_cad_document_dialog=None
    def show():
        dialog=host.reconstruction_cad_document_dialog
        if dialog is None:
            dialog=CadDocumentDialog(host);host.reconstruction_cad_document_dialog=dialog
            dialog.finished.connect(lambda:setattr(host,'reconstruction_cad_document_dialog',None));dialog.finished.connect(dialog.deleteLater)
        else:dialog.refresh()
        dialog.show();dialog.raise_();return dialog
    menu=next((host.command_menus[key] for key in ('Model','Mesh','Edit') if key in host.command_menus),None)
    if menu is None:
        menu=host.menuBar().addMenu('Geometry');host.command_menus['Geometry']=menu
    action=QAction('CAD bodies · import / edit / holes…',host);action.triggered.connect(show);menu.addAction(action);host.reconstruction_cad_document_action=action
