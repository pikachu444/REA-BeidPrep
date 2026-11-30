"""Particle generation with a separate preview and one document transaction."""
from __future__ import annotations
import math
import threading
from pathlib import Path
import numpy as np
from PySide6.QtCore import QObject,QRunnable,QThreadPool,Qt,Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QDoubleSpinBox,QFileDialog,QFormLayout,
    QHBoxLayout,QLabel,QLineEdit,QPushButton,QScrollArea,QSplitter,QTabWidget,QVBoxLayout,QWidget)
from ..cae_core import PrepError
from ..reconstruction.sph import geometry,bird
from ..reconstruction.sph.model import make_cloud,fill_cloud
from ..reconstruction.sph.cases import NASA_CASES,nasa_cloud,write_nasa_decks
from ..reconstruction.sph.export import document_units,adopt_cloud,write_include
from ..reconstruction.sph.units import Units


def vector_text(text):
    value=np.array([float(x) for x in text.replace(',',' ').split()])
    return geometry.vector(value)


def shell_surface(view,part=None):
    points=dict(zip(view['node_ids'],view['points']));faces=[];parts=[]
    for cell in view['cells']:
        if part is not None and cell.get('part_id')!=part:continue
        kind=cell['type'].lower()
        if kind not in ('triangle','triangle3','tri3','quad','quad4','shell4'):
            if part is not None:raise ValueError('Choose a part containing only linear shell elements')
            continue
        ids=cell['nodes']
        if any(len(view.get('node_resources',{}).get(n,()))>1 for n in ids):raise ValueError('Ambiguous node coordinates across files')
        tris=[ids] if len(ids)==3 else [[ids[0],ids[1],ids[2]],[ids[0],ids[2],ids[3]]]
        for tri in tris:faces.append([points[n] for n in tri]);parts.append(cell.get('part_id'))
    if not faces:raise ValueError('No linear shell surface is available')
    return np.asarray(faces,float),np.asarray(parts,int)


def generate_parameters(p):
    units=p['units'];mode=p['mode'];spacing=p['spacing'];packing=p['packing'];meta={}
    if mode=='NASA':return nasa_cloud(p['case'])
    if mode=='Box':points,volume=geometry.box(p['origin'],p['corner'],p['axis'],spacing,packing,check_cancelled=p.get('check_cancelled'))
    elif mode=='Sphere':points,volume=geometry.sphere(p['origin'],p['radius'],spacing,packing,check_cancelled=p.get('check_cancelled'))
    elif mode in ('Shell fill','CAD fill'):
        if mode=='CAD fill':
            from ..reconstruction.sph.cad import load_cad_surface
            surface=load_cad_surface(p['cad_path'],spacing/5)
        else:surface=p['surface']
        return fill_cloud(surface,spacing,packing,units,direction=p['axis'],solve_for=p['solve_for'],
            mass_kg=p['mass'],density_kg_m3=p['density'],fraction=p['fraction'],velocity_m_s=p['velocity'],check_cancelled=p.get('check_cancelled'))
    elif mode=='Bird':
        D,L=bird.bird_dimensions(p['mass'],p['density'],p['aspect'])
        D,L=bird.stretched(D*1000,L*1000,p['factor']);D=units.length(D/1000);L=units.length(L/1000)
        placement=bird.place_bird(p['origin'],p['axis'],p['surface'],p['surface_parts'],p['target_part'],D,p['gap'])
        points=bird.bird_cloud(placement,D,L,spacing,packing,check_cancelled=p.get('check_cancelled'));volume=bird.bird_shape_volume(D,L)
        meta.update({'material':'bird','placement':placement,'diameter':D,'length':L})
        p={**p,'mass_mode':'Total mass','velocity':p['speed']*geometry.unit(p['axis'])}
    else:raise ValueError('Unknown particle shape')
    density=None if mode in ('Box','Sphere') and p['mass_mode']=='Total mass' else p['density']
    return make_cloud(points,spacing,packing,units,density_kg_m3=density,mass_kg=p['mass'] if p['mass_mode']=='Total mass' else None,
        geometric_volume=volume,velocity_m_s=p['velocity'],metadata=meta)


class _Signals(QObject):
    done=Signal(object,object)
    failed=Signal(object,str)


class _Generate(QRunnable):
    def __init__(self,tag,parameters):
        super().__init__();self.tag=tag;self.parameters=parameters;self.signals=_Signals();self.cancelled=threading.Event();self.completed=threading.Event()
        self.parameters['check_cancelled']=self.check_cancelled
    def check_cancelled(self):
        if self.cancelled.is_set():raise RuntimeError('Particle generation cancelled')
    def run(self):
        try:
            self.check_cancelled();result=generate_parameters(self.parameters);self.check_cancelled()
            self.signals.done.emit(self.tag,result)
        except Exception as e:self.signals.failed.emit(self.tag,str(e))
        finally:self.completed.set()


class ParticlePreview(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        import vtk
        from .reconstruction_results import _vtk_interactor
        self.vtk=vtk;self.widget=_vtk_interactor(self)
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.addWidget(self.widget)
        self.renderer=vtk.vtkRenderer();self.renderer.SetBackground(.08,.10,.14)
        self.widget.GetRenderWindow().AddRenderer(self.renderer)
        self.widget.Initialize();self.actor=None
    def display(self,points):
        from vtkmodules.util.numpy_support import numpy_to_vtk
        vtk=self.vtk;self.renderer.RemoveAllViewProps()
        if points is not None:
            data=vtk.vtkPolyData();p=vtk.vtkPoints();p.SetData(numpy_to_vtk(np.ascontiguousarray(points),deep=True));data.SetPoints(p)
            glyph=vtk.vtkVertexGlyphFilter();glyph.SetInputData(data);glyph.Update()
            mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(glyph.GetOutputPort())
            self.actor=vtk.vtkActor();self.actor.SetMapper(mapper);self.actor.GetProperty().SetColor(.28,.78,.95)
            self.actor.GetProperty().SetPointSize(5);self.actor.GetProperty().RenderPointsAsSpheresOn()
            self.renderer.AddActor(self.actor)
            camera=self.renderer.GetActiveCamera();camera.SetPosition(1,-1,.7);camera.SetFocalPoint(0,0,0);camera.SetViewUp(0,0,1)
            self.renderer.ResetCamera()
        self.widget.GetRenderWindow().Render()
        self.widget.update()
    def closeEvent(self,event):
        from .native_lifecycle import finalize_vtk
        finalize_vtk(self.widget);super().closeEvent(event)


from .native_lifecycle import NativeDialog

class SPHDialog(NativeDialog):
    def __init__(self,host,*,enable_preview=True):
        super().__init__(host);self.host=host;self.session=host.session;self.candidate=None;self._tag=0;self._revision=None;self._jobs=[]
        self.setObjectName('reconstructionSphDialog');self.setWindowTitle('SPH particles');self.resize(1100,760)
        layout=QVBoxLayout(self);split=QSplitter();layout.addWidget(split)
        scroll=QScrollArea();scroll.setWidgetResizable(True);left=QWidget();form=QFormLayout(left);scroll.setWidget(left);split.addWidget(scroll)
        self.mode=QComboBox();self.mode.addItems(['Box','Sphere','Shell fill','CAD fill','Bird','NASA']);form.addRow('Shape',self.mode)
        self.name=QLineEdit('SPH particles');form.addRow('Part name',self.name)
        self.units=document_units(self.session);self.unit_label=QLabel(self.units.label());form.addRow('Model units',self.unit_label)
        self.origin=QLineEdit('0, 0, 0');self.corner=QLineEdit('10, 10, 10');self.axis=QLineEdit('1, 0, 0')
        for label,widget in [('Corner / centre / aim',self.origin),('Opposite box corner',self.corner),('Box / fill / flight direction',self.axis)]:form.addRow(label,widget)
        self.radius=self.spin(.000001,1e12,5);self.spacing=self.spin(.000001,1e12,1)
        form.addRow('Radius [model length]',self.radius);form.addRow('Spacing [model length]',self.spacing)
        self.packing=QComboBox();self.packing.addItem('Cubic',geometry.CUBIC);self.packing.addItem('Hexagonal close packed',geometry.HCP);form.addRow('Packing',self.packing)
        self.source_part=QLineEdit();self.source_part.setPlaceholderText('Native part ID; blank uses all shell parts');form.addRow('Fill shell part',self.source_part)
        self.cad_path=QLineEdit();browse=QPushButton('Choose STEP / BREP…');browse.clicked.connect(self.choose_cad)
        form.addRow('CAD surface',self.cad_path);form.addRow(browse)
        self.mass_mode=QComboBox();self.mass_mode.addItems(['Density','Total mass']);form.addRow('Mass specification',self.mass_mode)
        self.mass=self.spin(.000000001,1e12,1.8);self.density=self.spin(.000001,1e12,1000)
        form.addRow('Total mass [kg]',self.mass);form.addRow('Density [kg/m³]',self.density)
        self.solve_for=QComboBox();self.solve_for.addItem('Mass','mass_kg');self.solve_for.addItem('Density','density_kg_m3');self.solve_for.addItem('Fill fraction','fraction');form.addRow('For fill, calculate',self.solve_for)
        self.fraction=self.spin(0,100,100);form.addRow('Fill extent [%]',self.fraction)
        self.velocity=QLineEdit('0, 0, 0');form.addRow('Velocity [m/s]',self.velocity)
        self.h=self.spin(0,1e12,0);form.addRow('Smoothing length (0 = default)',self.h)
        self.material=QComboBox();self.material.addItem('New fluid material',None)
        for card in self.session.list_cards():
            if card['keyword'].upper().startswith('/MAT/'):
                self.material.addItem(card['keyword'],card['id'])
        form.addRow('Material',self.material)
        self.contacts=QLineEdit();self.contacts.setPlaceholderText('Optional target part IDs, comma separated');form.addRow('TYPE7 targets',self.contacts)
        self.target=QLineEdit();form.addRow('Bird impact target part',self.target)
        self.aspect=self.spin(.5001,20,2.187);self.factor=self.spin(.5,3,1);self.speed=self.spin(.000001,10000,110);self.gap=self.spin(0,1e12,1)
        for label,widget in [('Bird launch L/D',self.aspect),('In-flight length factor',self.factor),('Bird speed [m/s]',self.speed),('Start gap [model length]',self.gap)]:form.addRow(label,widget)
        self.case=QComboBox()
        for case in NASA_CASES:self.case.addItem(f"{case['id']} · {case['mass_kg']} kg · {case['speed_mps']} m/s",case['id'])
        form.addRow('NASA shot',self.case)
        note=QLabel('NASA presets create a rigid-wall input case in an empty kg–mm–ms model. Force-history validation has not been performed.');note.setWordWrap(True);form.addRow(note)
        right=QWidget();right_layout=QVBoxLayout(right);split.addWidget(right);split.setSizes([420,680])
        self.preview=ParticlePreview(right) if enable_preview else None
        if self.preview:right_layout.addWidget(self.preview,1)
        self.summary=QLabel('Generate a candidate to inspect the particle count and mass.');self.summary.setWordWrap(True);right_layout.addWidget(self.summary)
        self.status=QLabel();self.status.setWordWrap(True);right_layout.addWidget(self.status)
        row=QHBoxLayout();self.generate_button=QPushButton('Generate preview');self.adopt_button=QPushButton('Create in model');self.export_button=QPushButton('Export…');self.clear_button=QPushButton('Clear preview')
        for b in (self.generate_button,self.adopt_button,self.export_button,self.clear_button):row.addWidget(b)
        layout.addLayout(row);self.adopt_button.setEnabled(False);self.export_button.setEnabled(False)
        self.generate_button.clicked.connect(self.generate);self.adopt_button.clicked.connect(self.adopt);self.export_button.clicked.connect(self.export_dialog);self.clear_button.clicked.connect(self.invalidate)
        for widget in left.findChildren(QLineEdit):widget.textChanged.connect(self.invalidate)
        for widget in left.findChildren(QComboBox):widget.currentIndexChanged.connect(self.invalidate)
        for widget in left.findChildren(QDoubleSpinBox):widget.valueChanged.connect(self.invalidate)
        self._form=form
        self._mode_fields={
            self.origin:{'Box','Sphere','Bird'},self.corner:{'Box'},self.axis:{'Box','Shell fill','CAD fill','Bird'},
            self.radius:{'Sphere'},self.source_part:{'Shell fill'},self.cad_path:{'CAD fill'},browse:{'CAD fill'},
            self.mass_mode:{'Box','Sphere'},self.solve_for:{'Shell fill','CAD fill'},self.fraction:{'Shell fill','CAD fill'},
            self.target:{'Bird'},self.aspect:{'Bird'},self.factor:{'Bird'},self.speed:{'Bird'},self.gap:{'Bird'},
            self.case:{'NASA'},note:{'NASA'},self.velocity:{'Box','Sphere','Shell fill','CAD fill'}}
        for widget in (self.mass,self.density,self.spacing,self.packing,self.material,self.contacts,self.h):
            self._mode_fields[widget]={'Box','Sphere','Shell fill','CAD fill','Bird'}
        self.mode.currentTextChanged.connect(self._mode_changed);self._mode_changed(self.mode.currentText())
        self.mass_mode.currentTextChanged.connect(lambda _:self._mode_changed(self.mode.currentText()))
        self.solve_for.currentIndexChanged.connect(lambda _:self._mode_changed(self.mode.currentText()))
        self.finished.connect(self._finished)

    @staticmethod
    def spin(low,high,value):
        widget=QDoubleSpinBox();widget.setDecimals(8);widget.setRange(low,high);widget.setValue(value);return widget
    def _mode_changed(self,mode):
        for widget,modes in self._mode_fields.items():self._form.setRowVisible(widget,mode in modes)
        fill=mode in ('Shell fill','CAD fill')
        self.mass.setEnabled((fill and self.solve_for.currentData()!='mass_kg') or mode=='Bird' or self.mass_mode.currentText()=='Total mass')
        self.density.setEnabled((fill and self.solve_for.currentData()!='density_kg_m3') or mode=='Bird' or (not fill and self.mass_mode.currentText()=='Density'))
        self.fraction.setEnabled(self.solve_for.currentData()!='fraction')
    def choose_cad(self):
        path,_=QFileDialog.getOpenFileName(self,'Closed CAD surface','','CAD (*.step *.stp *.brep *.brp)')
        if path:self.cad_path.setText(path)
    def _ready(self):
        if self.host._busy or self.host.file_edits.has_draft() or self.host.modeling.active:raise PrepError('model_busy','Finish the active model operation first')
    def parameters(self):
        self._ready();mode=self.mode.currentText();units=document_units(self.session)
        p={'mode':mode,'units':units,'origin':vector_text(self.origin.text()),'corner':vector_text(self.corner.text()),'axis':vector_text(self.axis.text()),
           'radius':self.radius.value(),'spacing':self.spacing.value(),'packing':self.packing.currentData(),'mass':self.mass.value(),'density':self.density.value(),
           'mass_mode':self.mass_mode.currentText(),'solve_for':self.solve_for.currentData(),'fraction':self.fraction.value()/100,'velocity':vector_text(self.velocity.text()),
           'cad_path':self.cad_path.text(),'aspect':self.aspect.value(),'factor':self.factor.value(),'speed':self.speed.value(),'gap':self.gap.value(),'case':self.case.currentData()}
        if mode=='NASA':
            if units!=Units():raise ValueError('NASA presets require kg, mm, ms work units')
        elif mode=='Shell fill':
            part=int(self.source_part.text()) if self.source_part.text().strip() else None
            p['surface'],_=shell_surface(self.session.mesh_view(),part)
        elif mode=='Bird':
            p['target_part']=int(self.target.text());p['surface'],p['surface_parts']=shell_surface(self.session.mesh_view())
        return p
    def invalidate(self,*_):
        for job in self._jobs:job.cancelled.set()
        self._tag+=1;self.candidate=None;self.adopt_button.setEnabled(False);self.export_button.setEnabled(False)
        self.generate_button.setEnabled(True)
        if self.preview:self.preview.display(None)
    def _accept(self,tag,cloud):
        self._jobs=[job for job in self._jobs if job.tag!=tag]
        if tag!=self._tag:return
        self.candidate=cloud;self.adopt_button.setEnabled(True);self.export_button.setEnabled(True);self.generate_button.setEnabled(True)
        self.summary.setText(f'{len(cloud.points):,} particles · {cloud.mass_kg:.8g} kg total · {cloud.particle_mass:.8g} model mass per particle\n'
            f'Density {cloud.density_kg_m3:.8g} kg/m³ · sampled effective density {cloud.effective_density_kg_m3:.8g} kg/m³\n'
            f'Spacing {cloud.spacing:g} {cloud.units.length_name} · {cloud.packing}')
        placement=cloud.metadata.get('placement');self.status.setText(placement['message'] if placement else 'Preview is separate from the model. Create applies one Undo command.')
        if placement and placement['blocked_by'] is not None:self.status.setText(self.status.text()+f" · Part {placement['blocked_by']} blocks the selected target.")
        if self.preview:self.preview.display(cloud.points)
    def _failed(self,tag,error):
        self._jobs=[job for job in self._jobs if job.tag!=tag]
        if tag==self._tag:self.generate_button.setEnabled(True);self.status.setText(error)
    def generate_sync(self):
        self.invalidate();parameters=self.parameters();self._revision=self.session.document.revision;self._document_id=self.session.describe()['document_id']
        cloud=generate_parameters(parameters);self._accept(self._tag,cloud);return cloud
    def generate(self):
        try:
            self.invalidate();parameters=self.parameters();self._revision=self.session.document.revision;self._document_id=self.session.describe()['document_id']
            job=_Generate(self._tag,parameters);self._jobs.append(job)
            job.signals.done.connect(self._accept);job.signals.failed.connect(self._failed)
            self.generate_button.setEnabled(False);self.status.setText('Generating particles…');QThreadPool.globalInstance().start(job)
        except Exception as e:self.status.setText(str(e))
    def adopt(self):
        if self.candidate is None:return
        try:
            self._ready();cloud=self.candidate
            parts=[int(v) for v in self.contacts.text().replace(',',' ').split()]
            result=adopt_cloud(self.session,cloud,name=self.name.text(),expected_revision=self._revision,expected_document_id=self._document_id,
                material_id=self.material.currentData(),contact_parts=parts,smoothing_length=self.h.value(),wall_half=cloud.metadata.get('wall_half'))
            self.invalidate();self.host.refresh_document(rebuild_viewport=True)
            self.status.setText(f"Created part {result['part_id']} with {result['particle_count']:,} particles. Undo removes the batch.")
            return result
        except (ValueError,PrepError) as e:self.status.setText(str(e))
    def export_to(self,path):
        if self.candidate is None:raise ValueError('Generate a particle candidate first')
        if self.candidate.metadata.get('nasa_case'):return write_nasa_decks(path,self.candidate.metadata['nasa_case'])
        existing=None
        if self.material.currentData() is not None:existing=self.session._unique_card(self.material.currentData(),'MAT')[2][1]
        parts=[int(v) for v in self.contacts.text().replace(',',' ').split()]
        if (existing is not None or parts) and (self._revision!=self.session.document.revision or self._document_id!=self.session.describe()['document_id']):raise ValueError('Model references changed; generate a new candidate')
        for part in parts:
            if len(self.session._native_matches('PART',part))!=1:raise ValueError(f'Invalid contact target part {part}')
        return write_include(path,self.candidate,name=self.name.text(),smoothing_length=self.h.value(),
            material=self.candidate.metadata.get('material','water'),existing_material_id=existing,contact_parts=parts)
    def export_dialog(self):
        if self.candidate is None:return
        if self.candidate.metadata.get('nasa_case'):path=QFileDialog.getExistingDirectory(self,'Export NASA Starter and Engine')
        else:path,_=QFileDialog.getSaveFileName(self,'Export SPH include','','Radioss (*.rad *.inc)')
        if path:
            try:self.export_to(path);self.status.setText(f'Exported {path}')
            except (ValueError,OSError) as e:self.status.setText(str(e))
    def _finished(self,*_):
        self._tag+=1
        for job in self._jobs:job.cancelled.set()
        if self.preview:self.preview.close()


def install_sph_action(host):
    host.sph_dialog=None
    def open_dialog():
        if not host.session.describe().get('document_id'):return
        if host.sph_dialog is None:
            try:dialog=SPHDialog(host)
            except (ValueError,PrepError) as e:
                host.statusBar().showMessage(str(e),10000);return
            host.sph_dialog=dialog
            dialog.finished.connect(lambda: setattr(host,'sph_dialog',None));dialog.finished.connect(dialog.deleteLater);dialog.show()
        host.sph_dialog.raise_();host.sph_dialog.activateWindow()
    action=QAction('SPH particles…',host);action.setObjectName('reconstruction.sph');action.triggered.connect(open_dialog)
    host.command_menus['Mesh'].addAction(action);host.sph_action=action
