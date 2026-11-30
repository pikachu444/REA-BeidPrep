"""Manual 1D/rigid constraints and reviewed fastener batches in one Undo step."""
from __future__ import annotations

from .native_lifecycle import deferred_delete
import dataclasses
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QDoubleSpinBox,QFileDialog,QFormLayout,QHBoxLayout,QLabel,QLineEdit,
    QPushButton,QScrollArea,QSplitter,QTableWidget,QTableWidgetItem,QVBoxLayout,QWidget)
from ..cae_core import PrepError
from ..reconstruction.connectors import geometry
from ..reconstruction.connectors.cards import PROP_TYPES,SECTION_FIELDS
from ..reconstruction.connectors.service import line_plan,rbe2_plan,rbe3_plan,adopt_plan,export_plan,_property_type,_part,_material_type
from ..reconstruction.connectors.bolts import bolt_plan
from ..reconstruction.connectors.cad import BodyMapping,load_mappings,save_mappings,discover_cad_holes
from ..reconstruction.sph.export import document_units
from .reconstruction_sph import ParticlePreview


def parse_ids(text):
    result=[]
    for token in text.replace(',',' ').split():
        if not token.isdigit() or int(token)<1:raise ValueError('Enter positive integer node IDs separated by spaces or commas')
        result.append(int(token))
    return list(dict.fromkeys(result))


class ConnectorPreview(ParticlePreview):
    def display_plan(self,plan):
        ids=list(plan.points);index={n:k for k,n in enumerate(ids)};points=np.asarray([plan.points[n] for n in ids],float)
        self.display(points);vtk=self.vtk;data=vtk.vtkPolyData();p=vtk.vtkPoints()
        for point in points:p.InsertNextPoint(*point)
        lines=vtk.vtkCellArray()
        for a,b in plan.edges:lines.InsertNextCell(2);lines.InsertCellPoint(index[a]);lines.InsertCellPoint(index[b])
        data.SetPoints(p);data.SetLines(lines);mapper=vtk.vtkPolyDataMapper();mapper.SetInputData(data)
        actor=vtk.vtkActor();actor.SetMapper(mapper);actor.GetProperty().SetColor(.95,.55,.14);actor.GetProperty().SetLineWidth(2)
        self.renderer.AddActor(actor);self.renderer.ResetCamera();self.widget.GetRenderWindow().Render();self.widget.update()


class ConnectorsDialog(QDialog):
    def __init__(self,host,*,enable_preview=True):
        super().__init__(host);self.host=host;self.session=host.session;self.plan=None;self.groups=[];self.mappings=[];self._discovery_stamp=None
        self.setWindowTitle('Connectors');self.setObjectName('reconstructionConnectorsDialog');self.resize(1180,800)
        layout=QVBoxLayout(self);split=QSplitter();layout.addWidget(split)
        scroll=QScrollArea();scroll.setWidgetResizable(True);left=QWidget();self.form=QFormLayout(left);scroll.setWidget(left);split.addWidget(scroll)
        self.mode=QComboBox();self.mode.addItems(['Beam','Truss','Axial spring','6DOF spring','RBE2','RBE3','Bolts / rivets']);self.form.addRow('Connector',self.mode)
        self.name=QLineEdit('Connector');self.form.addRow('Name / fastener pattern {bin}',self.name)
        self.units=QLabel(document_units(self.session).label());self.form.addRow('Document units',self.units)
        self.nodes=QLineEdit();self.form.addRow('Nodes / dependent nodes',self.nodes)
        self.use_selection=QPushButton('Use selected model nodes');self.form.addRow(self.use_selection);self.use_selection.clicked.connect(self.selected_nodes)
        self.master=QLineEdit();self.master.setPlaceholderText('RBE2: blank creates the mean node');self.form.addRow('Master / reference node',self.master)
        self.orientation=QLineEdit();self.form.addRow('Beam orientation node (optional)',self.orientation)
        flags=QWidget();flags_row=QHBoxLayout(flags);flags_row.setContentsMargins(0,0,0,0);self.flags=[]
        for name in ('TX','TY','TZ','RX','RY','RZ'):
            widget=QCheckBox(name);widget.setChecked(True);flags_row.addWidget(widget);self.flags.append(widget)
        self.form.addRow('Constrained DOFs',flags);self.flags_widget=flags
        self.sets=QTableWidget(1,3);self.sets.setHorizontalHeaderLabels(['Independent node IDs','Weight','DOFs 1–6']);self.sets.setItem(0,0,QTableWidgetItem(''));self.sets.setItem(0,1,QTableWidgetItem('1'));self.sets.setItem(0,2,QTableWidgetItem('123456'));self.form.addRow(self.sets)
        add_set=QPushButton('Add independent set');self.form.addRow(add_set)
        add_set.clicked.connect(self.add_set);self.add_set_button=add_set
        self.part=QComboBox();self.property=QComboBox();self.material=QComboBox()
        for label,widget in [('Part',self.part),('Property',self.property),('Material',self.material)]:self.form.addRow(label,widget)
        self.section_type=QComboBox();self.section_type.addItem('TYPE3 beam',3);self.section_type.addItem('TYPE2 truss',2);self.section_type.addItem('TYPE4 axial spring',4);self.section_type.addItem('TYPE13 6DOF spring',13);self.form.addRow('New property',self.section_type)
        self.values={}
        for key,label in [('area','Area'),('iyy','Iyy'),('izz','Izz'),('ixx','Ixx torsion'),('mass','Mass'),('inertia','Inertia'),('k','Axial K'),('k_tens','Tension K'),('k_shy','Shear Y K'),('k_shz','Shear Z K'),('k_tors','Torsion K'),('k_beny','Bending Y K'),('k_benz','Bending Z K'),('rho','Density'),('e','Young modulus'),('nu','Poisson ratio')]:
            self.values[key]=QLineEdit();self.values[key].setPlaceholderText('Required physical value');self.form.addRow(label,self.values[key])
        self.discovery=QComboBox();self.discovery.addItems(['Mesh boundary loops','Mapped CAD inner wires']);self.form.addRow('Fastener discovery',self.discovery)
        self.mapping_part=QLineEdit();self.form.addRow('Native part ID for CAD file',self.mapping_part)
        self.mapping_faces=QLineEdit();self.mapping_faces.setPlaceholderText('Optional zero-based face indices');self.form.addRow('CAD face indices',self.mapping_faces)
        self.mapping_unit=QComboBox();self.mapping_unit.addItems(['mm','m','cm']);self.form.addRow('CAD coordinate unit',self.mapping_unit)
        self.mapping_buttons=QWidget();mapping_row=QHBoxLayout(self.mapping_buttons);mapping_row.setContentsMargins(0,0,0,0)
        for label,fn in [('Add CAD…',self.add_mapping),('Load mappings…',self.load_mapping_dialog),('Save mappings…',self.save_mapping_dialog)]:
            b=QPushButton(label);b.clicked.connect(fn);mapping_row.addWidget(b)
        self.form.addRow(self.mapping_buttons)
        self.mapping_info=QLabel('');self.mapping_info.setWordWrap(True);self.form.addRow(self.mapping_info)
        self.rim_tol=self.spin(.000001,100,.1);self.dmin=self.spin(.000001,10000,2);self.dmax=self.spin(.000001,10000,30)
        self.circularity=self.spin(.01,1,.3);self.area_ratio=self.spin(.01,1e8,15);self.axis_angle=self.spin(0,90,10);self.span_min=self.spin(0,1e8,0);self.span_max=self.spin(0,1e8,20)
        for label,widget in [('Rim tolerance [mm]',self.rim_tol),('Minimum diameter [mm]',self.dmin),('Maximum diameter [mm]',self.dmax),('Minimum circularity',self.circularity),('Maximum face / hole area',self.area_ratio),('Axis tolerance [degrees]',self.axis_angle),('Minimum span [mm]',self.span_min),('Maximum span [mm]',self.span_max)]:self.form.addRow(label,widget)
        self.discover_button=QPushButton('Discover holes and groups');self.discover_button.clicked.connect(self.discover);self.form.addRow(self.discover_button)
        self.spider=QComboBox();self.spider.addItems(['RBE2','RBE3']);self.shank=QComboBox();self.shank.addItems(['RBE2','RBE3','BEAM','TRUSS','SPRING'])
        self.form.addRow('Rim spider',self.spider);self.form.addRow('Shank',self.shank)
        self.skip=QCheckBox('Skip groups with an unmeshed rim');self.form.addRow(self.skip)
        self.confirm=QCheckBox('I reviewed the selected batch of more than 50 fasteners');self.form.addRow(self.confirm)
        right=QWidget();right_layout=QVBoxLayout(right);split.addWidget(right);split.setSizes([440,740])
        self.preview=ConnectorPreview(right) if enable_preview else None
        if self.preview:right_layout.addWidget(self.preview,2)
        self.group_table=QTableWidget(0,5);self.group_table.setHorizontalHeaderLabels(['Create','Bin','Holes','Span mm','Mesh status']);right_layout.addWidget(self.group_table)
        buttons=QHBoxLayout()
        for label,state in [('Select all',True),('Select none',False)]:
            b=QPushButton(label);b.clicked.connect(lambda _,s=state:self.select_groups(s));buttons.addWidget(b)
        right_layout.addLayout(buttons)
        self.summary=QLabel('Preview validates the selected nodes and all required physical values.');self.summary.setWordWrap(True);right_layout.addWidget(self.summary)
        self.status=QLabel();self.status.setWordWrap(True);right_layout.addWidget(self.status)
        actions=QHBoxLayout();self.preview_button=QPushButton('Preview');self.create_button=QPushButton('Create');self.export_button=QPushButton('Export include…');self.clear_button=QPushButton('Clear preview')
        for b in (self.preview_button,self.create_button,self.export_button,self.clear_button):actions.addWidget(b)
        layout.addLayout(actions);self.create_button.setEnabled(False);self.export_button.setEnabled(False)
        self.preview_button.clicked.connect(self.preview_safe);self.create_button.clicked.connect(self.adopt);self.export_button.clicked.connect(self.export_dialog);self.clear_button.clicked.connect(self.invalidate)
        for widget in left.findChildren(QLineEdit):widget.textChanged.connect(self.invalidate)
        for widget in left.findChildren(QComboBox):widget.currentIndexChanged.connect(self.invalidate)
        for widget in left.findChildren(QDoubleSpinBox):widget.valueChanged.connect(self._discovery_changed)
        for widget in left.findChildren(QCheckBox):widget.stateChanged.connect(self.invalidate)
        self.sets.itemChanged.connect(self.invalidate);self.group_table.itemChanged.connect(self.invalidate)
        self.discovery.currentIndexChanged.connect(self._discovery_changed);self.mode.currentTextChanged.connect(self._mode_changed);self.section_type.currentIndexChanged.connect(self._fields_changed);self.shank.currentTextChanged.connect(self._fields_changed)
        self.part.currentIndexChanged.connect(self._fields_changed);self.property.currentIndexChanged.connect(self._fields_changed);self.material.currentIndexChanged.connect(self._fields_changed)
        self._mode_changed();self.finished.connect(self._finished)
        try:
            from ..reconstruction.cad_bindings import model_bindings
            keys={f.name for f in dataclasses.fields(BodyMapping)}
            self.mappings=[BodyMapping(**{k:v for k,v in row.items() if k in keys}) for row in model_bindings(self.session)]
            self._mapping_label()
        except ValueError as error:self.status.setText(str(error))

    @staticmethod
    def spin(low,high,value):
        widget=QDoubleSpinBox();widget.setDecimals(6);widget.setRange(low,high);widget.setValue(value);return widget
    def _kind(self):return {'Beam':'BEAM','Truss':'TRUSS','Axial spring':'SPRING','6DOF spring':'SPRING'}.get(self.mode.currentText())
    def _ready(self):
        if self.host._busy or self.host.file_edits.has_draft() or self.host.modeling.active:raise PrepError('model_busy','Finish the active model operation first')
    def _mode_changed(self,*_):
        kind=self._kind();mode=self.mode.currentText();bolt=mode=='Bolts / rivets'
        for widget in (self.part,self.property,self.material):widget.blockSignals(True);widget.clear();widget.addItem('Create new' if widget is not self.material else 'New LAW1 / none for mechanical spring',None)
        for card in self.session.list_cards():
            keyword=card['keyword'].upper()
            if keyword.startswith('/MAT/') and _material_type(keyword) in ('LAW1','LAW2','ELAST','PLAS_JOHNS'):self.material.addItem(keyword,card['id'])
            elif keyword.startswith('/PART/') and kind:
                try:_part(self.session,card['id'],kind)
                except (ValueError,PrepError):continue
                self.part.addItem(keyword,card['id'])
            elif keyword.startswith('/PROP/'):
                _,native,_=self.session._unique_card(card['id'],'PROP')
                if kind and _property_type(native) in PROP_TYPES[kind]:self.property.addItem(keyword,card['id'])
        for widget in (self.part,self.property,self.material):widget.blockSignals(False)
        if kind:self.section_type.setCurrentIndex(self.section_type.findData({'Beam':3,'Truss':2,'Axial spring':4,'6DOF spring':13}[mode]))
        self.form.setRowVisible(self.nodes,not bolt and mode!='RBE3');self.form.setRowVisible(self.use_selection,not bolt)
        self.form.setRowVisible(self.master,mode in ('RBE2','RBE3'));self.form.setRowVisible(self.orientation,kind=='BEAM')
        self.form.setRowVisible(self.flags_widget,mode in ('RBE2','RBE3'))
        for widget in (self.sets,self.add_set_button):self.form.setRowVisible(widget,mode=='RBE3')
        for widget in (self.discovery,self.mapping_part,self.mapping_faces,self.mapping_unit,self.mapping_buttons,self.mapping_info,self.rim_tol,self.dmin,self.dmax,self.circularity,self.area_ratio,self.axis_angle,self.span_min,self.span_max,self.discover_button,self.spider,self.shank,self.skip,self.confirm):self.form.setRowVisible(widget,bolt)
        self.group_table.setVisible(bolt);self._fields_changed()
    def _fields_changed(self,*_):
        kind=self._kind();physical_bolt=self.mode.currentText()=='Bolts / rivets' and self.shank.currentText() in PROP_TYPES
        family=kind or (self.shank.currentText() if physical_bolt else None)
        allowed=PROP_TYPES.get(family,set())
        for index in range(self.section_type.count()):self.section_type.model().item(index).setEnabled(self.section_type.itemData(index) in allowed)
        if family and self.section_type.currentData() not in allowed:
            self.section_type.blockSignals(True);self.section_type.setCurrentIndex(next(i for i in range(self.section_type.count()) if self.section_type.itemData(i) in allowed));self.section_type.blockSignals(False)
        active=bool(kind) or physical_bolt;newpart=self.part.currentData() is None or physical_bolt;newprop=self.property.currentData() is None or physical_bolt
        for widget in (self.part,self.property,self.material):self.form.setRowVisible(widget,active and not physical_bolt)
        self.form.setRowVisible(self.section_type,active and newpart and newprop)
        fields=SECTION_FIELDS[self.section_type.currentData()]
        for key,widget in self.values.items():
            show=active and newpart and ((key in fields and newprop) or (key in ('rho','e','nu') and self.material.currentData() is None))
            self.form.setRowVisible(widget,show)
        self.invalidate()
    def selected_nodes(self):
        selection=self.session.selection()
        if selection['kind']!='node':self.status.setText('Select nodes in the model view');return
        value=', '.join(map(str,selection['ids']))
        if self.mode.currentText()=='RBE3':self.sets.setItem(max(0,self.sets.currentRow()),0,QTableWidgetItem(value))
        else:self.nodes.setText(value)
    def add_set(self):
        row=self.sets.rowCount();self.sets.insertRow(row);self.sets.setItem(row,0,QTableWidgetItem(''));self.sets.setItem(row,1,QTableWidgetItem('1'));self.sets.setItem(row,2,QTableWidgetItem('123456'))
    def invalidate(self,*_):
        self.plan=None;self.create_button.setEnabled(False);self.export_button.setEnabled(False)
        if self.preview:self.preview.display(None)
    def _discovery_changed(self,*_):self._discovery_stamp=None;self.invalidate()
    def _mapping_label(self):self.mapping_info.setText('\n'.join(f'{m.body_id} → part {m.native_part_id}' for m in self.mappings) or 'No CAD mappings')
    def add_mapping(self):
        path,_=QFileDialog.getOpenFileName(self,'Map CAD body','','CAD (*.brep *.brp *.step *.stp)')
        if not path:return
        try:
            faces=[int(x) for x in self.mapping_faces.text().replace(',',' ').split()] or None
            part=int(self.mapping_part.text())
            if len(self.session._native_matches('PART',part))!=1:raise ValueError('Choose an existing unambiguous native part')
            self.mappings.append(BodyMapping.create(path,part,length_unit=self.mapping_unit.currentText(),face_ids=faces));self._mapping_label();self._discovery_changed()
        except (ValueError,OSError) as error:self.status.setText(str(error))
    def load_mapping_dialog(self):
        path,_=QFileDialog.getOpenFileName(self,'Load CAD mappings','','JSON (*.json)')
        if path:
            try:self.mappings=load_mappings(path);self._mapping_label();self._discovery_changed()
            except (ValueError,OSError) as error:self.status.setText(str(error))
    def save_mapping_dialog(self):
        path,_=QFileDialog.getSaveFileName(self,'Save CAD mappings','','JSON (*.json)')
        if path:
            try:save_mappings(path,self.mappings)
            except (ValueError,OSError) as error:self.status.setText(str(error))
    def discover(self):
        try:
            self._ready();self.invalidate();view=self.session.mesh_view();u=document_units(self.session)
            options={'diameter_range':(self.dmin.value(),self.dmax.value()),'circularity':self.circularity.value(),'max_area_ratio':self.area_ratio.value()}
            if self.discovery.currentIndex()==0:holes=geometry.discover_mesh_holes(view,length_to_mm=u.L*1000,**options)
            else:
                if not self.mappings:raise ValueError('Map a CAD body to a native part first')
                holes=discover_cad_holes(self.mappings,view,model_length_unit=u.length_name,rim_tolerance_mm=self.rim_tol.value(),**options)
            self.groups=geometry.group_concentric(holes,axis_parallel_tol_deg=self.axis_angle.value(),max_axial_span_mm=self.span_max.value(),min_axial_span_mm=self.span_min.value())
            self.group_table.blockSignals(True);self.group_table.setRowCount(len(self.groups))
            for row,g in enumerate(self.groups):
                check=QTableWidgetItem(str(row+1));check.setFlags(check.flags()|Qt.ItemFlag.ItemIsUserCheckable);check.setCheckState(Qt.CheckState.Checked if g.all_meshed else Qt.CheckState.Unchecked);self.group_table.setItem(row,0,check)
                for column,text in enumerate((g.bin,str(len(g.holes)),f'{g.span_mm:.6g}','Ready' if g.all_meshed else 'Unmeshed rim'),1):self.group_table.setItem(row,column,QTableWidgetItem(text))
            self.group_table.blockSignals(False);self._discovery_stamp=(self.session.describe()['document_id'],self.session.document.revision)
            self.status.setText(f'{len(holes)} holes · {len(self.groups)} groups · {sum(not g.all_meshed for g in self.groups)} unmeshed groups')
            return self.groups
        except (ValueError,PrepError,OSError,ImportError) as error:self.status.setText(str(error));return []
    def select_groups(self,selected):
        for row in range(self.group_table.rowCount()):self.group_table.item(row,0).setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)
    def _physical_values(self):
        prop={'type':self.section_type.currentData(),**{k:self.values[k].text() for k in SECTION_FIELDS[self.section_type.currentData()]}}
        material={k:self.values[k].text() for k in ('rho','e','nu')}
        if not any(material.values()):material=None
        return prop,material
    def _set_flags(self,row):
        text=self.sets.item(row,2).text().replace(',','').replace(' ','')
        if not text or any(c not in '123456' for c in text):raise ValueError('Independent DOFs must use digits 1 through 6')
        return [str(i) in text for i in range(1,7)]
    def generate_sync(self):
        self._ready();self.invalidate();mode=self.mode.currentText();kind=self._kind();flags=[w.isChecked() for w in self.flags];name=self.name.text();prop,mat=self._physical_values()
        if kind:
            nodes=parse_ids(self.nodes.text())
            if len(nodes)!=2:raise ValueError('Select exactly two endpoint nodes')
            orientation=int(self.orientation.text()) if kind=='BEAM' and self.orientation.text().strip() else None
            plan=line_plan(self.session,*nodes,kind=kind,orientation=orientation,part_id=self.part.currentData(),property_id=self.property.currentData(),material_id=self.material.currentData(),new_property=prop,new_material=mat,name=name)
        elif mode=='RBE2':plan=rbe2_plan(self.session,parse_ids(self.nodes.text()),master=int(self.master.text()) if self.master.text().strip() else None,flags=flags,name=name)
        elif mode=='RBE3':
            sets=[{'nodes':parse_ids(self.sets.item(row,0).text()),'weight':float(self.sets.item(row,1).text()),'flags':self._set_flags(row)} for row in range(self.sets.rowCount())]
            plan=rbe3_plan(self.session,int(self.master.text()),sets,flags=flags,name=name)
        else:
            if self._discovery_stamp!=(self.session.describe()['document_id'],self.session.document.revision):raise ValueError('Discover again after changing the model or tolerances')
            selected=[g for row,g in enumerate(self.groups) if self.group_table.item(row,0).checkState()==Qt.CheckState.Checked]
            if len(selected)>50 and not self.confirm.isChecked():raise ValueError('Review the selected batch and enable the confirmation checkbox')
            if self.discovery.currentIndex()==1:
                for mapping in self.mappings:mapping.validate()
            plan=bolt_plan(self.session,selected,spider=self.spider.currentText(),shank=self.shank.currentText(),new_property=prop,new_material=mat,name=name,skip_unmeshed=self.skip.isChecked())
            plan.metadata['cad_mapping_used']=self.discovery.currentIndex()==1
        self.plan=plan;self.create_button.setEnabled(True);self.export_button.setEnabled(True)
        self.summary.setText(f'{len(plan.points)} preview nodes · {len(plan.edges)} connections · {len(plan.texts)} native card blocks')
        if self.preview:self.preview.display_plan(plan)
        self.status.setText('Preview only. Create applies one Undo command.');return plan
    def preview_safe(self):
        try:self.generate_sync()
        except (ValueError,PrepError,KeyError,TypeError) as error:self.status.setText(str(error))
    def adopt(self):
        if self.plan is None:return
        try:
            self._ready()
            if self.plan.metadata.get('cad_mapping_used'):
                for mapping in self.mappings:mapping.validate()
            result=adopt_plan(self.session,self.plan);self.invalidate();self.host.refresh_document(rebuild_viewport=True);self.status.setText('Connectors created. Undo restores the previous model.');return result
        except (ValueError,PrepError,OSError) as error:self.status.setText(str(error))
    def export_to(self,path):
        if self.plan is None:raise ValueError('Preview a connector plan first')
        return export_plan(path,self.plan)
    def export_dialog(self):
        path,_=QFileDialog.getSaveFileName(self,'Export connector include','','Radioss (*.rad *.inc)')
        if path:
            try:self.export_to(path);self.status.setText('Connector include exported; selected nodes and reused materials/properties belong to the parent deck.')
            except (ValueError,OSError) as error:self.status.setText(str(error))
    def _finished(self,*_):
        if self.preview:self.preview.close()


def install_connectors_action(host):
    host.connectors_dialog=None
    def open_dialog():
        if not host.session.describe().get('document_id'):return
        if host.connectors_dialog is None:
            dialog=ConnectorsDialog(host);host.connectors_dialog=dialog
            dialog.finished.connect(lambda:setattr(host,'connectors_dialog',None));dialog.finished.connect(lambda: deferred_delete(dialog));dialog.show()
        host.connectors_dialog.raise_();host.connectors_dialog.activateWindow()
    action=QAction('1D / rigid / fastener connectors…',host);action.setObjectName('reconstruction.connectors');action.triggered.connect(open_dialog)
    host.command_menus['Mesh'].addAction(action);host.connectors_action=action
