"""Reviewed native-node equivalence and mesh-size-based drag merging."""
from __future__ import annotations

from .native_lifecycle import deferred_delete

from uuid import uuid4
import numpy as np
from PySide6.QtCore import QEvent,Qt,Signal
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QDoubleSpinBox,QFormLayout,
    QHBoxLayout,QLabel,QListWidget,QListWidgetItem,QPushButton,QSpinBox,QSplitter,QVBoxLayout,QWidget)

from ..reconstruction.equivalence import EquivalenceEdit,snap_target
from ..reconstruction.sph.export import document_units
from .viewport import MeshViewport,ViewportInspectionBar
from .viewport_gestures import register,unregister,conflict


class EquivalenceDialog(QDialog):
    sessionChanged=Signal(object)

    def __init__(self,host,*,enable_preview=True):
        super().__init__(host);self.host=host;self.service=None;self.candidate=None
        self.viewport=host.viewport;self._dragging=False;self._scope_press=None
        self.setWindowTitle('Node equivalence and drag merge');self.resize(1050,750)
        layout=QVBoxLayout(self);split=QSplitter(Qt.Horizontal);layout.addWidget(split)
        left=QWidget();form=QFormLayout(left);split.addWidget(left)
        self.parts=QListWidget();form.addRow('Checked parts',self.parts)
        for part in sorted({c.get('part_id') for c in host.session.mesh_view()['cells'] if c.get('part_id')}):
            item=QListWidgetItem(f'PART {part}');item.setData(Qt.UserRole,part)
            item.setFlags(item.flags()|Qt.ItemIsUserCheckable);item.setCheckState(Qt.Unchecked);self.parts.addItem(item)
        row=QHBoxLayout()
        for text,state in [('All',Qt.Checked),('None',Qt.Unchecked)]:
            button=QPushButton(text);button.clicked.connect(lambda checked=False,s=state:self.check_all(s));row.addWidget(button)
        form.addRow(row)
        self.scope_pick=QCheckBox('Pick scope in model: left add / right remove / box');form.addRow(self.scope_pick)
        units=document_units(host.session);self.unit_name=units.length_name
        self.tolerance=self.spin(units.length(.00001));form.addRow(f'Merge tolerance ({self.unit_name})',self.tolerance)
        self.survivor=QComboBox();self.survivor.addItem('Lowest ID at cluster centroid','centroid');self.survivor.addItem('Lowest ID keeps position','keep');form.addRow('Survivor',self.survivor)
        self.thin=QCheckBox('Protect thin-wall thickness');self.thin.setChecked(True);form.addRow(self.thin)
        self.protect_unchecked=QCheckBox('Keep nodes shared with unchecked parts fixed');form.addRow(self.protect_unchecked)
        self.remove_short=QCheckBox('Collapse short connectivity edges');form.addRow(self.remove_short)
        self.mesh_size=self.spin(0.);self.mesh_size.setMinimum(0.);self.mesh_size.setValue(0.);self.mesh_size.setSpecialValueText('No size set — 5 mm fallback')
        form.addRow(f'Global element size ({self.unit_name})',self.mesh_size)
        self.short=self.spin(units.length(.005));form.addRow(f'Short-edge threshold ({self.unit_name})',self.short)
        self.mesh_size.valueChanged.connect(lambda size:self.short.setValue(.1*size if size>0 else units.length(.005)))
        self.cascade=QCheckBox('Cascade newly short edges (travel limit 2 × threshold)');form.addRow(self.cascade)
        self.drag=QCheckBox('Drag one node in the model view');form.addRow(self.drag)
        self.merge=QCheckBox('M: merge into a nearby target on release');self.merge.setChecked(True);form.addRow(self.merge)
        self.midpoint=QCheckBox('C: place the retained target at the midpoint');form.addRow(self.midpoint)
        self.source=QSpinBox();self.target=QSpinBox()
        for box in (self.source,self.target):box.setRange(1,2147483647)
        form.addRow('Manual source node',self.source);form.addRow('Manual retained target',self.target)
        pair=QPushButton('Preview manual pair');pair.clicked.connect(self.preview_pair);form.addRow(pair)
        right=QWidget();rl=QVBoxLayout(right);split.addWidget(right)
        self.preview_view=MeshViewport(right) if enable_preview else None
        if self.preview_view:rl.addWidget(ViewportInspectionBar(self.preview_view));rl.addWidget(self.preview_view)
        self.status=QLabel('Choose the part scope, then Preview. No model change occurs until Apply.');self.status.setWordWrap(True);rl.addWidget(self.status)
        buttons=QHBoxLayout();self.preview_button=QPushButton('Preview scope');self.apply_button=QPushButton('Apply once');self.cancel_button=QPushButton('Cancel preview')
        for button in (self.preview_button,self.apply_button,self.cancel_button):buttons.addWidget(button)
        layout.addLayout(buttons);self.apply_button.setEnabled(False)
        self.preview_button.clicked.connect(self.preview);self.apply_button.clicked.connect(self.apply);self.cancel_button.clicked.connect(self.cancel)
        self.parts.itemChanged.connect(self.cancel)
        for box in (self.thin,self.protect_unchecked,self.remove_short,self.cascade):box.toggled.connect(self.cancel)
        self.midpoint.toggled.connect(lambda *_:self.cancel() if not self._dragging else None)
        for box in (self.tolerance,self.short,self.source,self.target):box.valueChanged.connect(self.cancel)
        self.survivor.currentIndexChanged.connect(self.cancel)
        self.scope_pick.toggled.connect(lambda value:self.drag.setChecked(False) if value else None)
        self.scope_pick.toggled.connect(self.cancel)
        self.drag.toggled.connect(lambda value:self.scope_pick.setChecked(False) if value else None)
        self.drag.toggled.connect(self.cancel)
        self.sessionChanged.connect(self._model_changed,Qt.QueuedConnection)
        self._unsubscribe=host.session.subscribe(self.sessionChanged.emit)
        if self.viewport:
            self.viewport._widget.installEventFilter(self)
            register(self,self.viewport,'Equivalence picking',lambda:self.drag.isChecked() or self.scope_pick.isChecked() or self._dragging or self._scope_press is not None)
        self.finished.connect(self._finished)

    @staticmethod
    def spin(value):
        box=QDoubleSpinBox();box.setDecimals(9);box.setRange(1e-9,1e12);box.setValue(value);return box

    def check_all(self,state):
        for i in range(self.parts.count()):self.parts.item(i).setCheckState(state)

    def checked_parts(self):
        return [self.parts.item(i).data(Qt.UserRole) for i in range(self.parts.count()) if self.parts.item(i).checkState()==Qt.Checked]

    def _ready(self):
        if self.host._busy or self.host.file_edits.has_draft() or self.host.modeling.active:
            raise ValueError('Finish the active model operation first.')
        other=conflict(self,self.viewport)
        if other:raise ValueError(f'Finish or disable {other} before node equivalence.')

    def preview(self):
        self.cancel()
        try:
            self._ready();self.service=EquivalenceEdit(self.host.session)
            candidate=self.service.prepare(self.checked_parts(),tolerance=self.tolerance.value(),
                short_threshold=self.short.value() if self.remove_short.isChecked() else None,
                cascade=self.cascade.isChecked(),thin_wall=self.thin.isChecked(),survivor=self.survivor.currentData(),
                protect_unchecked=self.protect_unchecked.isChecked())
            self._display(candidate);return candidate
        except Exception as exc:self.status.setText(str(exc));return None

    def preview_pair(self):
        self.cancel()
        try:
            self._ready();self.service=EquivalenceEdit(self.host.session)
            candidate=self.service.prepare_drag_merge(self.source.value(),self.target.value(),midpoint=self.midpoint.isChecked())
            self._display(candidate);return candidate
        except Exception as exc:self.status.setText(str(exc));return None

    def _display(self,candidate):
        self.candidate=candidate
        if self.preview_view:
            ids=list(candidate.points);cells=[]
            for eid,nodes in candidate.cells.items():
                nodes=tuple(dict.fromkeys(nodes));source=self.service.base.records[eid]
                cells.append({'id':source.id,'type':{1:'vertex',2:'line',3:'triangle',4:'quad'}[len(nodes)],
                              'formulation':source.family,'nodes':list(nodes),'part_id':source.part,'resource_id':'candidate'})
            cells.extend({**cell,'resource_id':'candidate'} for cell in candidate.other_cells)
            self.preview_view.set_mesh({'document_id':str(uuid4()),'document_epoch':0,'revision':0,'projection_revision':0,
                'node_ids':ids,'points':[candidate.points[n] for n in ids],'cells':cells,'node_resources':{},'resource_revisions':{'candidate':0}})
            self.preview_view.fit_view()
        lines=list(candidate.diagnostics)
        lines.extend(f"{row.get('keyword',row.get('element_id','Dependency'))}: {row['reason']}" for row in candidate.blocked)
        if not candidate._states:lines.append('No changes in this scope.')
        self.status.setText('\n'.join(lines));self.apply_button.setEnabled(candidate.admissible)

    def apply(self):
        try:
            self._ready()
            if self.candidate is None:raise ValueError('Prepare a current preview first.')
            candidate,self.candidate=self.candidate,None
            result=self.service.commit(candidate);self.apply_button.setEnabled(False)
            self.host.refresh_document(rebuild_viewport=True);self.status.setText('Applied. One Undo restores nodes, elements and references.');return result
        except Exception as exc:self.status.setText(str(exc));return None

    def cancel(self,*_):
        self._scope_press=None
        if self.candidate:self.candidate.cancel()
        self.candidate=None;self.apply_button.setEnabled(False)
        if self._dragging and self.viewport and self.service:self.viewport.preview_node_positions(self.service.base.points)
        self._dragging=False

    def _model_changed(self,*_):
        self.cancel()

    def _screen(self,event):
        widget=self.viewport._widget;width,height=widget.GetRenderWindow().GetSize();p=event.position()
        return p.x()*width/max(widget.width(),1),(widget.height()-p.y()-1)*height/max(widget.height(),1)

    def _world(self,x,y,depth):
        r=self.viewport._renderer;r.SetDisplayPoint(x,y,depth);r.DisplayToWorld();p=r.GetWorldPoint()
        return np.array(p[:3])/p[3]

    def _pick(self,x,y,kind):
        v=self.viewport;picker=v.vtk.vtkPointPicker() if kind=='node' else v.vtk.vtkCellPicker()
        picker.SetTolerance(.02 if kind=='node' else .005);picker.AddPickList(v._actor);picker.PickFromListOn()
        if not picker.Pick(x,y,0,v._renderer):return None
        data=picker.GetDataSet();index=picker.GetPointId() if kind=='node' else picker.GetCellId()
        values=(data.GetPointData() if kind=='node' else data.GetCellData()).GetArray('ProjectionPointIndex' if kind=='node' else 'ProjectionCellIndex')
        if values is None or index<0:return None
        return v._node_ids[int(values.GetValue(index))] if kind=='node' else v._cells[int(values.GetValue(index))].get('part_id')

    def _scope_release(self,x,y):
        x0,y0,add=self._scope_press;self._scope_press=None;parts=set()
        if max(abs(x-x0),abs(y-y0))<5:
            part=self._pick(x,y,'part')
            if part is not None:parts.add(part)
        else:
            view=self.host.session.mesh_view();points=dict(zip(view['node_ids'],view['points']));renderer=self.viewport._renderer
            inside=set()
            for node,p in points.items():
                renderer.SetWorldPoint(*p,1);renderer.WorldToDisplay();sx,sy,sz=renderer.GetDisplayPoint()
                if min(x,x0)<=sx<=max(x,x0) and min(y,y0)<=sy<=max(y,y0) and 0<=sz<=1:inside.add(node)
            for cell in view['cells']:
                if (cell.get('resource_id'),f"/PART/{cell.get('part_id')}") not in self.viewport._hidden_parts and set(cell['nodes'])&inside:parts.add(cell.get('part_id'))
        for i in range(self.parts.count()):
            item=self.parts.item(i)
            if item.data(Qt.UserRole) in parts:item.setCheckState(Qt.Checked if add else Qt.Unchecked)

    def begin_drag(self,node):
        self.cancel();self._ready();self.service=EquivalenceEdit(self.host.session)
        self._drag_node=node;self._release=np.asarray(self.service.base.points[node]);self._radius=self.service.capture_distance(node)
        self._dragging=True

    def _target_at(self,position):
        if self.viewport is None:return None
        renderer=self.viewport._renderer
        def project(point):
            renderer.SetWorldPoint(*point,1);renderer.WorldToDisplay();x,y,z=renderer.GetDisplayPoint()
            return np.array((x,y)) if 0<=z<=1 else None
        screen=project(position)
        if screen is None:return None
        depth=renderer.GetDisplayPoint()[2]
        world_per_pixel=float(np.linalg.norm(self._world(screen[0]+1,screen[1],depth)-position))
        target,_=snap_target(self.service.base.points,position,project,world_per_pixel,self._radius/.3,excluded=(self._drag_node,))
        return target

    def finish_drag(self,position):
        if not self._dragging:return None
        self._dragging=False
        try:
            source=self._drag_node;position=np.asarray(position,float)
            target=self._target_at(position) if self.merge.isChecked() else None
            if target is not None:
                candidate=self.service.prepare_drag_merge(source,target,midpoint=self.midpoint.isChecked(),
                    max_distance=max(self._radius,float(np.linalg.norm(position-self.service.base.points[target]))+1e-12),release_position=position)
            else:candidate=self.service.prepare_move(source,position)
            self._display(candidate);return self.apply()
        except Exception as exc:self.status.setText(str(exc));return None
        finally:
            if self.viewport:self.viewport._geometry_stamp=None
            self.host.refresh_document(rebuild_viewport=True)

    def eventFilter(self,obj,event):
        if self.viewport is None or obj is not self.viewport._widget:return False
        if not self.isVisible():return False
        if event.type()==QEvent.KeyPress:
            if event.key()==Qt.Key_Escape:self.cancel();return True
            if event.key()==Qt.Key_M:self.merge.toggle();return True
            if event.key()==Qt.Key_C:self.midpoint.toggle();return True
        if self.scope_pick.isChecked():
            if event.type()==QEvent.MouseButtonPress and event.button() in (Qt.LeftButton,Qt.RightButton):
                try:self._ready()
                except Exception as exc:self.status.setText(str(exc));return True
                self._scope_press=(*self._screen(event),event.button()==Qt.LeftButton);return True
            if self._scope_press and event.type()==QEvent.MouseMove:return True
            if self._scope_press and event.type()==QEvent.MouseButtonRelease:self._scope_release(*self._screen(event));return True
        if not self.drag.isChecked():return False
        if event.type()==QEvent.MouseButtonPress and event.button()==Qt.LeftButton:
            x,y=self._screen(event);node=self._pick(x,y,'node')
            if node is None:return False
            try:
                self.begin_drag(node);r=self.viewport._renderer;r.SetWorldPoint(*self._release,1);r.WorldToDisplay();self._depth=r.GetDisplayPoint()[2]
                self._anchor=self._world(x,y,self._depth);self._origin=self._release.copy()
            except Exception as exc:self.status.setText(str(exc));self.cancel()
            return True
        if self._dragging and event.type()==QEvent.MouseMove:
            self._release=self._origin+self._world(*self._screen(event),self._depth)-self._anchor
            target=self._target_at(self._release) if self.merge.isChecked() else None
            shown=self._release if target is None else np.asarray(self.service.base.points[target])
            if target is not None and self.midpoint.isChecked():shown=(np.asarray(self.service.base.points[self._drag_node])+shown)*.5
            positions={**self.service.base.points,self._drag_node:tuple(shown)}
            if target is not None and self.midpoint.isChecked():positions[target]=tuple(shown)
            self.viewport.preview_node_positions(positions)
            self.status.setText(f'Release to retain node {target}.' if target is not None else 'No merge target within the current mesh-relative screen radius.')
            return True
        if self._dragging and event.type()==QEvent.MouseButtonRelease and event.button()==Qt.LeftButton:
            self.finish_drag(self._release);return True
        return False

    def hideEvent(self,event):
        self.cancel();super().hideEvent(event)

    def keyPressEvent(self,event):
        if event.key()==Qt.Key_M:self.merge.toggle();event.accept();return
        if event.key()==Qt.Key_C:self.midpoint.toggle();event.accept();return
        if event.key()==Qt.Key_Escape:self.cancel();event.accept();return
        super().keyPressEvent(event)

    def _finished(self,*_):
        self.cancel();self._unsubscribe();unregister(self)
        if self.viewport:self.viewport._widget.removeEventFilter(self)


def install_equivalence_action(host):
    from PySide6.QtGui import QAction
    host.reconstruction_equivalence_dialog=None
    def open_dialog():
        if not host.session.describe().get('document_id'):return
        if host.reconstruction_equivalence_dialog is None:
            dialog=EquivalenceDialog(host);host.reconstruction_equivalence_dialog=dialog
            dialog.finished.connect(lambda:setattr(host,'reconstruction_equivalence_dialog',None));dialog.finished.connect(lambda: deferred_delete(dialog));dialog.show()
        host.reconstruction_equivalence_dialog.raise_();host.reconstruction_equivalence_dialog.activateWindow()
    action=QAction('Node equivalence / drag merge…',host);action.setObjectName('reconstruction.equivalence');action.triggered.connect(open_dialog)
    host.command_menus['Mesh'].addAction(action);host.reconstruction_equivalence_action=action
