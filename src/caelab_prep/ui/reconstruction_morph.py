"""Interactive native Qt/VTK morphing with one transaction per release."""
from __future__ import annotations

from .native_lifecycle import deferred_delete

import numpy as np
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFormLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout)

from ..cae_core import PrepError
from ..reconstruction.morph_gesture import SessionMorph
from ..reconstruction.drag_geometry import selection_plane, ray_plane, ray_axis_parameter
from .viewport_gestures import register,unregister,conflict


class MorphDialog(QDialog):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.service = SessionMorph(host.session)
        self.gesture = None
        self.delta = np.zeros(3)
        self._dragging = False
        self.setWindowTitle("Morph nodes")
        self.setObjectName("interactiveMorphDialog")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.fade = QDoubleSpinBox(); self.fade.setRange(1.01,10); self.fade.setDecimals(2); self.fade.setSingleStep(.05); self.fade.setValue(1.25)
        self.rings = QSpinBox(); self.rings.setRange(1,30); self.rings.setValue(5)
        self.shape = QComboBox(); self.shape.addItem("Dome", "smoothstep"); self.shape.addItem("Cone", "exponential")
        self.metric = QComboBox(); self.metric.addItem("Distance", "distance"); self.metric.addItem("Rings", "ring")
        self.constraint = QComboBox()
        for name in ("Mesh plane", "Normal", "View plane", "X", "Y", "Z", "XY", "YZ", "XZ"):
            self.constraint.addItem(name)
        for name,widget in (("Fade",self.fade),("Rings",self.rings),("Shape",self.shape),("Measured by",self.metric),("Drag direction",self.constraint)):
            form.addRow(name,widget)
        self.drag = QCheckBox("Drag a node in the model view"); self.drag.setChecked(True)
        layout.addWidget(self.drag); layout.addLayout(form)
        self.offsets = []
        row = QHBoxLayout()
        for axis in "XYZ":
            row.addWidget(QLabel("Δ"+axis))
            edit = QDoubleSpinBox(); edit.setRange(-1e15,1e15); edit.setDecimals(8)
            self.offsets.append(edit); row.addWidget(edit)
        layout.addLayout(row)
        self.preview_button = QPushButton("Preview selected nodes")
        self.apply_button = QPushButton("Apply")
        self.cancel_button = QPushButton("Cancel preview")
        for button in (self.preview_button,self.apply_button,self.cancel_button):
            layout.addWidget(button)
        self.status = QLabel("Select nodes for numeric movement, or drag a node. Escape cancels the current preview.")
        self.status.setWordWrap(True); layout.addWidget(self.status)
        self.preview_button.clicked.connect(self.preview_selected)
        self.apply_button.clicked.connect(self.commit)
        self.cancel_button.clicked.connect(self.cancel_preview)
        self.apply_button.setEnabled(False)
        self.viewport = host.viewport
        if self.viewport is not None:
            self.viewport._widget.installEventFilter(self)
            register(self,self.viewport,'Morph drag',lambda:self.drag.isChecked() or self.gesture is not None)
        self.finished.connect(self._finished)
        for widget in (self.fade,self.rings): widget.valueChanged.connect(self.cancel_preview)
        for widget in (self.shape,self.metric,self.constraint): widget.currentIndexChanged.connect(self.cancel_preview)

    def options(self):
        return dict(fade=self.fade.value(),rings=self.rings.value(),shape=self.shape.currentData(),metric=self.metric.currentData())

    def _selected(self):
        selected = self.host.session.selection()
        return selected["ids"] if selected["kind"] == "node" else ()

    def _ready(self):
        if self.host._busy or self.host.file_edits.has_draft() or self.host.modeling.active:
            raise PrepError("model_busy", "Finish the active model operation first.")
        other=conflict(self,self.viewport)
        if other:raise PrepError('model_busy',f'Finish or disable {other} before morphing nodes.')

    def _begin(self, *, pressed=None, seeds=None):
        self.cancel_preview()
        self._ready()
        self.gesture = self.service.begin(seeds,pressed=pressed,selected=self._selected(),**self.options())
        self.delta = np.zeros(3)
        self.apply_button.setEnabled(True)

    def _display(self):
        positions = self.gesture.positions(self.delta)
        if self.viewport is not None:
            self.viewport.preview_node_positions(positions)
        self.status.setText(f"{len(self.gesture.seeds)} seeds · {len(self.gesture.field)} following nodes")

    def preview_selected(self):
        try:
            self._begin(seeds=self._selected())
            self.delta = np.array([widget.value() for widget in self.offsets])
            self._display()
        except (PrepError,ValueError) as exc:
            self.status.setText(str(exc))

    def commit(self):
        if self.gesture is None: return
        gesture,self.gesture = self.gesture,None
        self._dragging = False
        self.apply_button.setEnabled(False)
        try:
            self.service.commit(gesture,self.delta)
            self.status.setText("Morph applied. Undo restores all moved nodes together.")
        except (PrepError,ValueError) as exc:
            self.status.setText(str(exc))
        finally:
            # Refresh even a rejected stale gesture, retaining current camera.
            if self.viewport is not None:
                self.viewport._geometry_stamp = None
            self.host.refresh_document(rebuild_viewport=True)

    def cancel_preview(self, *_):
        gesture,self.gesture = self.gesture,None
        self._dragging = False
        if gesture is not None:
            if self.viewport is not None:
                self.viewport.preview_node_positions(gesture.points)
            gesture.cancel()
        self.apply_button.setEnabled(False)

    def _finished(self,*_):
        self.cancel_preview()
        unregister(self)
        if self.viewport is not None:
            self.viewport._widget.removeEventFilter(self)

    def keyPressEvent(self,event):
        if event.key() == Qt.Key.Key_Escape and self.gesture is not None:
            self.cancel_preview(); event.accept(); return
        super().keyPressEvent(event)

    def _screen(self,event):
        widget = self.viewport._widget
        width,height = widget.GetRenderWindow().GetSize()
        p = event.position()
        return p.x()*width/max(widget.width(),1), (widget.height()-p.y()-1)*height/max(widget.height(),1)

    def _world(self,x,y,depth):
        renderer = self.viewport._renderer
        renderer.SetDisplayPoint(x,y,depth); renderer.DisplayToWorld()
        world = renderer.GetWorldPoint()
        return np.asarray(world[:3])/world[3]

    def _constraint_position(self,x,y):
        start,end=self._world(x,y,0),self._world(x,y,1)
        mode=self.constraint.currentText()
        if mode in ("Normal","X","Y","Z"):
            axis=self._normal if mode=="Normal" else np.eye(3)["XYZ".index(mode)]
            value=ray_axis_parameter(start,end,self._origin,axis)
            return None if value is None else self._origin+value*axis
        normal=self._normal
        if mode=="View plane":normal=self._view_normal
        elif mode in ("XY","YZ","XZ"):
            normal=np.eye(3)[next(i for i,axis in enumerate("XYZ") if axis not in mode)]
        return ray_plane(start,end,self._origin,normal)

    def eventFilter(self,obj,event):
        if self.viewport is None or obj is not self.viewport._widget: return False
        if not self.isVisible():return False
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            if self.gesture is not None:
                self.cancel_preview(); return True
        if not self.drag.isChecked(): return False
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            x,y = self._screen(event)
            picker = self.viewport.vtk.vtkPointPicker(); picker.SetTolerance(.02)
            picker.AddPickList(self.viewport._actor); picker.PickFromListOn()
            if not picker.Pick(x,y,0,self.viewport._renderer): return False
            data = picker.GetDataSet(); index = picker.GetPointId()
            ids = data.GetPointData().GetArray("ProjectionPointIndex") if data else None
            if ids is None or index < 0: return False
            node = self.viewport._node_ids[int(ids.GetValue(index))]
            try:
                self._begin(pressed=node)
                renderer = self.viewport._renderer
                renderer.SetWorldPoint(*self.gesture.points[node],1); renderer.WorldToDisplay()
                self._depth = renderer.GetDisplayPoint()[2]
                self._origin=np.asarray(self.gesture.points[node])
                self._view_normal=np.asarray(renderer.GetActiveCamera().GetDirectionOfProjection())
                view=self.host.session.mesh_view()
                self._normal,fallback=selection_plane(dict(zip(view["node_ids"],view["points"])),
                    [cell["nodes"] for cell in view["cells"]],self.gesture.seeds,self._view_normal)
                self._anchor = self._constraint_position(x,y)
                if self._anchor is None:
                    self.cancel_preview()
                    self.status.setText("The drag constraint is edge-on. Rotate the view and try again.")
                    return True
                if fallback:self.status.setText("No common mesh normal; using the view plane.")
                self._dragging = True
            except (PrepError,ValueError) as exc:
                self.status.setText(str(exc))
            return True
        if event.type() == QEvent.Type.MouseMove and self._dragging:
            x,y = self._screen(event)
            position=self._constraint_position(x,y)
            if position is None:return True
            self.delta = position-self._anchor
            self._display()
            return True
        if event.type() == QEvent.Type.MouseButtonRelease and self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self.commit(); return True
        return False

    def hideEvent(self,event):
        self.cancel_preview();super().hideEvent(event)


def install_morph_action(host):
    from PySide6.QtGui import QAction
    host.interactive_morph_dialog = None
    def open_dialog():
        if not host.session.describe().get("document_id"): return
        if host.interactive_morph_dialog is None:
            dialog = MorphDialog(host)
            host.interactive_morph_dialog = dialog
            dialog.finished.connect(lambda: setattr(host,"interactive_morph_dialog",None))
            dialog.finished.connect(lambda: deferred_delete(dialog))
            dialog.show()
        host.interactive_morph_dialog.raise_()
        host.interactive_morph_dialog.activateWindow()
    action = QAction("Morph nodes · drag / displacement…",host)
    action.setObjectName("reconstruction.morph")
    action.triggered.connect(open_dialog)
    host.command_menus["Mesh"].addAction(action)
    host.interactive_morph_action = action
