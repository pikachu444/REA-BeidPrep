"""CAD face selection and read-only filters bound to exact archived geometry."""
from __future__ import annotations
import hashlib
import numpy as np
from PySide6.QtCore import QEvent,Qt
from PySide6.QtWidgets import QWidget,QFormLayout,QCheckBox,QComboBox,QDoubleSpinBox,QPushButton,QLineEdit,QLabel,QApplication
from ..reconstruction.selection import projected_region,circle_polygon
from ..reconstruction.cad.face_metrics import washer_face_ids,filter_mesh_faces
from ..reconstruction.cad.archive import materialize
from .reconstruction_selection import _RegionOverlay
from .viewport_gestures import register,unregister,conflict


class CadFaceSelection(QWidget):
    def __init__(self,dialog):
        super().__init__(dialog);self.dialog=dialog;self.viewport=dialog.viewport;self.key=None;self.body=None;self.ids=[];self.dragging=False;self.path=[];self.cache={};self.pending=None
        form=QFormLayout(self)
        self.enabled=QCheckBox('Draw a face region in the CAD view');form.addRow(self.enabled)
        self.shape=QComboBox();self.shape.addItems(['Rectangle','Circle','Lasso']);form.addRow('Region',self.shape)
        self.mode=QComboBox();self.mode.addItems(['Replace','Add','Remove','Toggle']);form.addRow('Operation',self.mode)
        self.indices=QLineEdit();self.indices.setPlaceholderText('Zero-based exact face IDs');form.addRow('Selected faces',self.indices)
        apply=QPushButton('Apply face IDs');apply.clicked.connect(self.apply_ids);form.addRow(apply)
        all_faces=QPushButton('Select all current body faces');all_faces.clicked.connect(lambda:self.select(range(self.count)));form.addRow(all_faces)
        self.intent=QComboBox();self.intent.addItems(['Washer Faces','Meshed','Unmeshed']);form.addRow('Filter',self.intent)
        self.mesh_source=QComboBox();self.mesh_source.addItems(['Adopted mesh','Current mesh preview']);self.mesh_source.setEnabled(False);form.addRow('Mesh state source',self.mesh_source)
        self.ratio=QDoubleSpinBox();self.ratio.setDecimals(6);self.ratio.setRange(.000001,1e12);self.ratio.setValue(4);form.addRow('Ring / hole area ≤',self.ratio)
        self.intent.currentIndexChanged.connect(lambda index:(self.ratio.setEnabled(index==0),self.mesh_source.setEnabled(index!=0)))
        run=QPushButton('Filter selected faces');run.clicked.connect(self.filter);form.addRow(run)
        self.measure_button=QPushButton('Measure distance…');self.measure_button.clicked.connect(self.measure);form.addRow(self.measure_button)
        self.message=QLabel('Click a face; Ctrl toggles, Shift adds, Alt removes. Empty filter results preserve the selection.');self.message.setWordWrap(True);form.addRow(self.message)
        self.overlay=_RegionOverlay(self.viewport._widget) if self.viewport else None
        if self.viewport:
            self.viewport._widget.installEventFilter(self);register(self,self.viewport,'CAD face region',lambda:self.enabled.isChecked() or self.dragging)
        self.enabled.toggled.connect(self.cancel)
        for box in (self.shape,self.mode):box.currentIndexChanged.connect(self.cancel)
        dialog.finished.connect(self.cleanup)
        self.count=0

    def display(self,body,snapshot):
        key=(body['uid'],hashlib.sha256(snapshot['files'][body['brep']]).hexdigest())
        if key!=self.key:self.ids=[];self.pending=None;self.cancel()
        self.key=key;self.body=body;self.count=int(body.get('topology',body.get('metadata',{}).get('topology',{})).get('face_count',0));self.paint()

    def clear(self):
        self.key=None;self.body=None;self.ids=[];self.count=0;self.pending=None;self.cancel();self.indices.clear()
        if self.viewport:self.viewport.set_selection({**self.viewport._projection_stamp,'kind':'element','ids':[],'refs':[]})

    def paint(self):
        self.indices.setText(' '.join(map(str,self.ids)))
        v=self.viewport
        if v is None or self.key is None or v._projection_stamp.get('document_id')!=self.key[0]:return
        selected=set(self.ids) if self.body.get('visible',True) else set()
        cells=[c for c in v._cells if c.get('part_id',0)-1 in selected]
        v.set_selection({**v._projection_stamp,'kind':'element','ids':[c['id'] for c in cells],
            'refs':[{'resource_id':self.key[0],'entity_kind':'element','local_id':c['id']} for c in cells]})

    def select(self,ids,mode='replace'):
        values=list(dict.fromkeys(ids))
        if self.key is None or any(type(i) is not int or not 0<=i<self.count for i in values):raise ValueError('Choose face indices in the currently displayed exact body.')
        previous=set(self.ids);incoming=set(values)
        if mode=='add':result=previous|incoming
        elif mode=='remove':result=previous-incoming
        elif mode=='toggle':result=previous^incoming
        else:result=incoming
        self.ids=sorted(result);self.paint();self.message.setText(f'{len(self.ids):,} exact CAD faces selected.');return self.ids

    def picked(self,index):
        self.select([index],self._mode(QApplication.keyboardModifiers()))

    def _mode(self,modifiers):
        if modifiers&Qt.AltModifier:return 'remove'
        if modifiers&Qt.ControlModifier:return 'toggle'
        if modifiers&Qt.ShiftModifier:return 'add'
        return self.mode.currentText().lower()

    def apply_ids(self):
        try:self.select([int(value) for value in self.indices.text().replace(',',' ').split()])
        except Exception as exc:self.message.setText(str(exc))

    def _ready(self):
        self.dialog._guard()
        other=conflict(self,self.viewport)
        if other:raise ValueError(f'Finish or disable {other} before selecting CAD faces.')
        if self.key is None:raise ValueError('Display one current CAD body first.')

    def _mesh_faces(self):
        preview=getattr(self.dialog.host,'reconstruction_cad_mesh_dialog',None)
        if preview is not None and getattr(preview,'mesh',None) is not None:
            mesh=preview.mesh
            if preview.cad_uid==self.key[0] and preview.stamp==preview._stamp() and mesh.report.get('source_sha256')==self.key[1]:
                return set(map(int,np.r_[mesh.face_ids,mesh.quad_face_ids]))
        raise ValueError('No current face-tagged analysis mesh preview is available for this exact body and document revision.')

    def _filter_mesh(self):
        if self.mesh_source.currentIndex()==1:
            result=filter_mesh_faces(self.ids,self._mesh_faces(),meshed=self.intent.currentIndex()==1)
            note='Face state is from the current analysis mesh preview.'
        else:
            from ..reconstruction.cad_mesh_ancestry import face_mesh_status
            status=face_mesh_status(self.dialog.session,self.key[0],self.key[1],self.ids)
            if status['unknown']:
                first=status['unknown'][0];reason=status['faces'][first]['reason']
                raise ValueError(f"Mesh ancestry is unknown for {len(status['unknown']):,} selected faces; selection unchanged. {reason}")
            present=set(status['complete'])|set(status['partial'])
            wanted=present if self.intent.currentIndex()==1 else set(status['absent'])
            result=[index for index in self.ids if index in wanted]
            note=f"Verified adopted mesh ancestry; {len(status['partial']):,} selected faces retain only part of their original elements. This does not certify geometric coverage."
        self._apply_filter(result);self.message.setText(self.message.text()+' '+note)
        return self.ids

    def _apply_filter(self,result):
        if not result:self.message.setText('No selected faces match; selection unchanged.');return self.ids
        return self.select(result)

    def filter(self):
        try:
            self._ready()
            if not self.ids:raise ValueError('Select CAD faces before filtering.')
            if self.intent.currentIndex():return self._filter_mesh()
            if self.key in self.cache:return self._apply_filter(washer_face_ids(self.cache[self.key],self.ids,area_ratio=self.ratio.value()))
            body,path=materialize(self.dialog.session,self.dialog.root/'face-inputs',self.key[0])[0]
            identity=self.dialog.start_job({'operation':'inspect_faces','input_files':[str(path)],'body_metadata':[body]},adopt=False)
            self.pending={'job_id':identity,'key':self.key,'ids':tuple(self.ids),'ratio':self.ratio.value()}
        except Exception as exc:self.message.setText(str(exc))

    def finished(self,identity,report):
        query=self.pending
        if query is None or query['job_id']!=identity:return
        self.pending=None
        if report.get('status')!='completed':self.message.setText(report.get('error','Face inspection failed; selection unchanged.'));return
        if query['key']!=self.key or query['ids']!=tuple(self.ids) or query['ratio']!=self.ratio.value() or self.intent.currentIndex()!=0:
            self.message.setText('Face selection or filter changed during inspection; selection unchanged.');return
        metadata=report['metadata']
        if metadata['source_sha256']!=[self.key[1]]:self.message.setText('Exact CAD geometry changed; selection unchanged.');return
        self.cache[self.key]=metadata['faces'][0]
        self._apply_filter(washer_face_ids(self.cache[self.key],self.ids,area_ratio=query['ratio']))

    def measure(self):
        from .reconstruction_measurement import open_measurement
        try:return open_measurement(self.dialog,viewport=self.viewport,coordinate_unit=lambda:self.body.get('metadata',{}).get('units') if self.body else None)
        except Exception as exc:self.message.setText(str(exc))

    def cancel(self,*_):
        self.dragging=False;self.path=[]
        if self.overlay:self.overlay.hide()

    def _polygon(self):
        a,b=np.asarray(self.path[0]),np.asarray(self.path[-1])
        if self.shape.currentText()=='Lasso':return np.asarray(self.path)
        if self.shape.currentText()=='Circle':return circle_polygon(a,float(np.linalg.norm(b-a)))
        return np.array([a,[b[0],a[1]],b,[a[0],b[1]]])

    def eventFilter(self,obj,event):
        if self.viewport is None or obj is not self.viewport._widget or not self.isVisible() or not self.enabled.isChecked():return False
        if event.type()==QEvent.KeyPress and event.key()==Qt.Key_Escape and self.dragging:self.cancel();return True
        if event.type()==QEvent.MouseButtonPress and event.button()==Qt.LeftButton:
            try:self._ready()
            except Exception as exc:self.message.setText(str(exc));return True
            self.dragging=True;self.path=[(event.position().x(),event.position().y())];self.stamp=self.dialog._stamp();self.start_key=self.key;self.modifiers=event.modifiers();self.overlay.setGeometry(obj.rect());self.overlay.points=self.path;self.overlay.show();self.overlay.raise_();return True
        if event.type()==QEvent.MouseMove and self.dragging:
            point=(event.position().x(),event.position().y())
            if self.shape.currentText()=='Lasso' or len(self.path)==1:self.path.append(point)
            else:self.path[-1]=point
            try:self.overlay.points=self._polygon().tolist();self.overlay.update()
            except ValueError:pass
            return True
        if event.type()==QEvent.MouseButtonRelease and event.button()==Qt.LeftButton and self.dragging:
            self.path.append((event.position().x(),event.position().y()))
            try:
                if self.stamp!=self.dialog._stamp() or self.key!=self.start_key:raise ValueError('CAD document changed; region selection discarded.')
                if len(self.path)<2 or np.linalg.norm(np.asarray(self.path[-1])-self.path[0])<2 and self.shape.currentText()!='Lasso':
                    raise ValueError('Draw a region at least two pixels wide, or turn region mode off to click a face.')
                v=self.viewport
                if not v._actor.GetVisibility():raise ValueError('Show the current CAD body before selecting a region.')
                matrix=v._renderer.GetActiveCamera().GetCompositeProjectionTransformMatrix(v._renderer.GetTiledAspectRatio(),-1,1)
                camera=np.array([[matrix.GetElement(i,j) for j in range(4)] for i in range(4)])
                cells=[c for c in v._cells if (c['resource_id'],f"/PART/{c['part_id']}") not in v._hidden_parts]
                ids={n:i for i,n in enumerate(v._node_ids)};connectivity=[[ids[n] for n in c['nodes']] for c in cells]
                mask=projected_region(v._buffers['points'],connectivity,self._polygon(),camera,obj.width(),obj.height(),criterion='touching')[1]
                self.select([c['part_id']-1 for c,hit in zip(cells,mask) if hit],self._mode(self.modifiers))
            except Exception as exc:self.message.setText(str(exc))
            finally:self.cancel()
            return True
        return False

    def hideEvent(self,event):self.cancel();super().hideEvent(event)

    def cleanup(self,*_):
        self.cancel();unregister(self)
        if self.viewport:self.viewport._widget.removeEventFilter(self)
        if self.overlay:self.overlay.deleteLater()
