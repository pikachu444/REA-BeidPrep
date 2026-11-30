"""Rectangle, circle and lasso selection on the actual native mesh view."""
from __future__ import annotations

from .native_lifecycle import deferred_delete
import numpy as np
from PySide6.QtCore import QEvent,Qt,QPointF
from PySide6.QtGui import QAction,QColor,QPainter,QPainterPath,QPen
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QFormLayout,QComboBox,QCheckBox,
    QDoubleSpinBox,QPushButton,QLabel)
from ..reconstruction.selection import projected_region,circle_polygon,grow_shells
from ..cae_core import PrepError
from .viewport_gestures import register,unregister,conflict


class _RegionOverlay(QWidget):
    def __init__(self,parent):
        super().__init__(parent);self.points=[]
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground);self.hide()
    def paintEvent(self,event):
        if len(self.points)<2:return
        path=QPainterPath(QPointF(*self.points[0]))
        for p in self.points[1:]:path.lineTo(QPointF(*p))
        path.closeSubpath();painter=QPainter(self);painter.setPen(QPen(QColor('#1f8ceb'),2));painter.setBrush(QColor(31,140,235,35));painter.drawPath(path)


class RegionSelectionDialog(QDialog):
    def __init__(self,host):
        super().__init__(host);self.host=host;self.viewport=host.viewport;self.dragging=False;self.path=[]
        self.setWindowTitle('Region and connected selection');self.resize(360,340)
        layout=QVBoxLayout(self);form=QFormLayout();layout.addLayout(form)
        self.enabled=QCheckBox('Draw a region in the model view');self.enabled.setChecked(True);form.addRow(self.enabled)
        self.kind=QComboBox();self.kind.addItems(['Elements','Nodes']);form.addRow('Select',self.kind)
        self.shape=QComboBox();self.shape.addItems(['Rectangle','Circle','Lasso','Pick by Face','By Part']);form.addRow('Region',self.shape)
        self.criterion=QComboBox()
        for label,value in [('Element centre inside','centroid'),('Entire element inside','inside'),('Any intersection','touching')]:self.criterion.addItem(label,value)
        form.addRow('Elements',self.criterion)
        self.mode=QComboBox()
        for label,value in [('Replace','replace'),('Add','add'),('Remove','subtract'),('Toggle','toggle')]:self.mode.addItem(label,value)
        form.addRow('Selection operation',self.mode)
        self.angle=QDoubleSpinBox();self.angle.setRange(0,89);self.angle.setValue(35);form.addRow('Smooth-face angle (°)',self.angle)
        for label,action in [('Grow one shell ring',lambda:self.grow(one_ring=True)),('Select connected smooth shells',lambda:self.grow()),('Select entire parts',lambda:self.grow(by_part=True))]:
            button=QPushButton(label);button.clicked.connect(action);layout.addWidget(button)
        self.status=QLabel('Drag in the model view. Ctrl toggles, Shift adds, Alt removes. Esc cancels the region.');self.status.setWordWrap(True);layout.addWidget(self.status)
        scope=QLabel('Regions include displayed parts through depth. Face and part clicks start at the surface under the cursor.');scope.setWordWrap(True);layout.addWidget(scope)
        self.overlay=_RegionOverlay(self.viewport._widget) if self.viewport else None
        if self.viewport:
            self.viewport._widget.installEventFilter(self)
            register(self,self.viewport,'region selection',lambda:self.enabled.isChecked() or self.dragging)
        self.enabled.toggled.connect(self.cancel)
        for combo in (self.kind,self.shape,self.criterion,self.mode):combo.currentIndexChanged.connect(self.cancel)
        self.angle.valueChanged.connect(self.cancel)

    def _stamp(self):
        data=self.host.session.describe();return {k:data[k] for k in ('document_id','document_epoch','revision')}

    def _ready(self):
        if self.viewport is None:raise ValueError('Open a 3D mesh view first.')
        if self.host._busy or self.host.file_edits.has_draft() or self.host.modeling.active or getattr(self.host,'_candidate_preview',None) or getattr(self.host,'_native_close_pending',False):raise ValueError('Finish the active model operation first.')
        other=conflict(self,self.viewport)
        if other:raise ValueError(f'Finish or disable {other} before region selection.')

    def _region(self):
        first,last=np.asarray(self.path[0]),np.asarray(self.path[-1])
        if self.shape.currentText()=='Lasso':return np.asarray(self.path)
        if self.shape.currentText()=='Circle':return circle_polygon(first,float(np.linalg.norm(last-first)))
        return np.array([first,[last[0],first[1]],last,[first[0],last[1]]])

    def cancel(self,*_):
        self.dragging=False;self.path=[]
        if self.overlay:self.overlay.hide()

    def eventFilter(self,obj,event):
        if self.viewport is None or obj is not self.viewport._widget:return False
        if event.type()==QEvent.Type.KeyPress and event.key()==Qt.Key.Key_Escape and self.dragging:self.cancel();return True
        if not self.isVisible() or not self.enabled.isChecked():return False
        if event.type()==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
            try:self._ready()
            except Exception as exc:self.status.setText(str(exc));return True
            self.dragging=True;self.stamp=self._stamp();self.path=[(event.position().x(),event.position().y())];self.modifiers=event.modifiers()
            self.overlay.setGeometry(self.viewport._widget.rect());self.overlay.points=self.path;self.overlay.show();self.overlay.raise_();return True
        if event.type()==QEvent.Type.MouseMove and self.dragging:
            if self.shape.currentText() in ('Pick by Face','By Part'):return True
            point=(event.position().x(),event.position().y())
            if self.shape.currentText()=='Lasso':
                if np.linalg.norm(np.subtract(point,self.path[-1]))>=2:self.path.append(point)
            elif len(self.path)==1:self.path.append(point)
            else:self.path[-1]=point
            if len(self.path)>1:
                try:self.overlay.points=self._region().tolist();self.overlay.update()
                except ValueError:pass
            return True
        if event.type()==QEvent.Type.MouseButtonRelease and event.button()==Qt.MouseButton.LeftButton and self.dragging:
            point=(event.position().x(),event.position().y())
            if self.shape.currentText()=='Lasso':self.path.append(point)
            elif len(self.path)==1:self.path.append(point)
            else:self.path[-1]=point
            try:
                if self.shape.currentText() in ('Pick by Face','By Part') or (np.linalg.norm(np.subtract(self.path[-1],self.path[0]))<2 and self.shape.currentText()!='Lasso'):
                    self.pick(point,stamp=self.stamp,modifiers=self.modifiers)
                else:self.apply_region(self._region(),stamp=self.stamp,modifiers=self.modifiers)
            except Exception as exc:self.status.setText(str(exc))
            finally:self.cancel()
            return True
        return False

    def _visible_cells(self):
        return sorted({int(i) for key,indices in self.viewport._active_part_cells.items() if key not in self.viewport._hidden_parts for i in indices})

    def _part_tags(self,indices):
        owners={int(i):key for key,rows in self.viewport._active_part_cells.items() for i in rows}
        return [owners[i] for i in indices]

    def _publish(self,kind,refs,stamp,modifiers=None):
        mode=self.mode.currentData()
        if modifiers is not None:
            if modifiers&Qt.KeyboardModifier.AltModifier:mode='subtract'
            elif modifiers&Qt.KeyboardModifier.ControlModifier:mode='toggle'
            elif modifiers&Qt.KeyboardModifier.ShiftModifier:mode='add'
        selected=self.host.session.select_references(kind,refs,mode=mode,stamp=stamp)
        self.viewport.set_selection(selected);self.host.selectionChanged.emit(selected)
        self.status.setText(f"{len(selected['refs']):,} {kind}s selected.");return selected

    def apply_region(self,polygon,*,stamp=None,modifiers=None):
        self._ready();stamp=stamp or self._stamp();viewport=self.viewport
        renderer=viewport._renderer;matrix=renderer.GetActiveCamera().GetCompositeProjectionTransformMatrix(renderer.GetTiledAspectRatio(),-1,1)
        array=np.array([[matrix.GetElement(i,j) for j in range(4)] for i in range(4)])
        visible=self._visible_cells();cells=[viewport._cells[i] for i in visible]
        indices={node:i for i,node in enumerate(viewport._node_ids)}
        connectivity=[[indices[n] for n in c['nodes']] for c in cells]
        # Node tests need no cell calculation; touching tests below use displayed
        # faces, avoiding a duplicate pass over the volume connectivity.
        query_cells=[] if self.kind.currentText()=='Nodes' or self.criterion.currentData() in ('touching','inside') else connectivity
        node_mask,cell_mask=projected_region(viewport._buffers['points'],query_cells,polygon,array,viewport._widget.width(),viewport._widget.height(),criterion=self.criterion.currentData())
        if self.kind.currentText()=='Nodes':
            node_mask&=viewport._visible_node_counts>0;refs=[]
            for i in np.flatnonzero(node_mask):
                node=viewport._node_ids[i];owners=viewport._node_resources.get(node,[])
                if len(owners)!=1:raise PrepError('ambiguous_selection','A selected node has multiple source definitions.')
                refs.append({'entity_kind':'node','local_id':node,'resource_id':owners[0]})
            return self._publish('node',refs,stamp,modifiers)
        if self.criterion.currentData() in ('touching','inside'):
            # Intersect the actual displayed faces, not an artificial polygon
            # joining all Tet/Hex volume nodes in connectivity order.
            from vtkmodules.util.numpy_support import vtk_to_numpy
            hit=set();outside=set()
            for key,data in viewport._active_part_data.items():
                if key in viewport._hidden_parts or data is None or not data.GetNumberOfCells():continue
                source=data.GetCellData().GetArray('ProjectionCellIndex')
                if source is None:raise ValueError('Displayed geometry has no source element identities.')
                source=vtk_to_numpy(source);world=vtk_to_numpy(data.GetPoints().GetData());offset=0
                for native in (data.GetVerts(),data.GetLines(),data.GetPolys(),data.GetStrips()):
                    starts=vtk_to_numpy(native.GetOffsetsArray());ids=vtk_to_numpy(native.GetConnectivityArray())
                    faces=[ids[a:b] for a,b in zip(starts[:-1],starts[1:])]
                    if len(faces):
                        chosen=projected_region(world,faces,polygon,array,viewport._widget.width(),viewport._widget.height(),criterion=self.criterion.currentData())[1]
                        native_ids=source[offset:offset+len(faces)]
                        hit.update(int(i) for i in native_ids[chosen]);outside.update(int(i) for i in native_ids[~chosen])
                    offset+=len(faces)
            if self.criterion.currentData()=='inside':hit-=outside
            cell_mask=np.array([i in hit for i in visible],bool)
        refs=[self._reference(c) for c,chosen in zip(cells,cell_mask) if chosen]
        return self._publish('element',refs,stamp,modifiers)

    @staticmethod
    def _reference(cell):
        return {'entity_kind':'element','local_id':cell['id'],'resource_id':cell['resource_id'],'formulation':cell.get('formulation')}

    def pick(self,point,*,stamp=None,modifiers=None):
        self._ready();stamp=stamp or self._stamp();v=self.viewport
        group=self.shape.currentText() in ('Pick by Face','By Part')
        if group and self.kind.currentText()!='Elements':raise ValueError('Face and part picking select elements; choose Elements first.')
        node=self.kind.currentText()=='Nodes';picker=v.vtk.vtkPointPicker() if node else v.vtk.vtkCellPicker()
        picker.SetTolerance(.02 if node else .005);picker.AddPickList(v._actor);picker.PickFromListOn()
        width,height=v._widget.GetRenderWindow().GetSize()
        x=point[0]*width/v._widget.width();y=(v._widget.height()-point[1])*height/v._widget.height()
        if not picker.Pick(x,y,0,v._renderer):return self._publish('node' if node else 'element',[],stamp,modifiers)
        data=picker.GetDataSet();index=picker.GetPointId() if node else picker.GetCellId()
        ids=(data.GetPointData() if node else data.GetCellData()).GetArray('ProjectionPointIndex' if node else 'ProjectionCellIndex')
        if ids is None or not 0<=index<ids.GetNumberOfTuples():raise ValueError('Picked geometry has no source identity.')
        index=int(ids.GetValue(index))
        if node:
            identifier=v._node_ids[index];owners=v._node_resources.get(identifier,[])
            if len(owners)!=1:raise PrepError('ambiguous_selection','A selected node has multiple source definitions.')
            refs=[{'entity_kind':'node','local_id':identifier,'resource_id':owners[0]}]
            return self._publish('node',refs,stamp,modifiers)
        visible=self._visible_cells()
        if index not in visible:raise ValueError('Picked element is no longer visible.')
        if not group:return self._publish('element',[self._reference(v._cells[index])],stamp,modifiers)
        return self._grow_from(visible,[visible.index(index)],stamp,by_part=self.shape.currentText()=='By Part',modifiers=modifiers)

    def _grow_from(self,visible,seeds,stamp,*,one_ring=False,by_part=False,modifiers=None):
        v=self.viewport;cells=[v._cells[i] for i in visible];indices={node:i for i,node in enumerate(v._node_ids)}
        if not by_part and any(cells[i]['type'] not in ('triangle','quad') for i in seeds):raise ValueError('Pick a shell element for smooth-face selection.')
        conns=[[indices[n] for n in c['nodes']] if c['type'] in ('triangle','quad') else [] for c in cells]
        selected=grow_shells(v._buffers['points'],conns,seeds,angle=self.angle.value(),by_part=by_part,parts=self._part_tags(visible),one_ring=one_ring)
        return self._publish('element',[self._reference(cells[i]) for i in selected],stamp,modifiers)

    def grow(self,*,one_ring=False,by_part=False):
        try:
            self._ready();stamp=self._stamp();v=self.viewport;current=self.host.session.selection()
            if current['kind']!='element':raise ValueError('Select seed elements first.')
            visible=self._visible_cells();cells=[v._cells[i] for i in visible];indices={node:i for i,node in enumerate(v._node_ids)}
            keys={(r['resource_id'],r['local_id'],r.get('formulation')) for r in current['refs']}
            seeds=[i for i,c in enumerate(cells) if any(k[:2]==(c['resource_id'],c['id']) and (k[2] is None or k[2]==c.get('formulation')) for k in keys)]
            return self._grow_from(visible,seeds,stamp,one_ring=one_ring,by_part=by_part)
        except Exception as exc:self.status.setText(str(exc));return None

    def hideEvent(self,event):
        self.cancel();super().hideEvent(event)

    def done(self,result):
        self.cancel()
        unregister(self)
        if self.viewport:self.viewport._widget.removeEventFilter(self)
        if self.overlay:self.overlay.deleteLater()
        super().done(result)


def install_selection_actions(host):
    host.region_selection_dialog=None
    def show():
        if host.viewport is None:return
        if host.region_selection_dialog is None:
            d=RegionSelectionDialog(host);host.region_selection_dialog=d
            d.finished.connect(lambda:setattr(host,'region_selection_dialog',None));d.finished.connect(lambda: deferred_delete(d))
        host.region_selection_dialog.show();host.region_selection_dialog.raise_()
    action=QAction('Region / connected selection…',host);action.triggered.connect(show)
    host.command_menus['View'].addAction(action);host.region_selection_action=action
    def copy_selection():
        from PySide6.QtWidgets import QApplication
        from ..reconstruction.selection_clipboard import session_selection_text
        try:
            result=session_selection_text(host.session)
            if result['count']:
                QApplication.clipboard().setText(result['text'])
                host.statusBar().showMessage(f"Copied {result['count']:,} {result['kind']} selections.",8000)
            else:host.statusBar().showMessage('Nothing selected; clipboard unchanged.',8000)
        except Exception as exc:host.statusBar().showMessage(str(exc),8000)
    clipboard=QAction('Save selection to clipboard',host);clipboard.triggered.connect(copy_selection)
    host.command_menus['View'].addAction(clipboard);host.selection_clipboard_action=clipboard
