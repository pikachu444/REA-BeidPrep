"""Modeless native coordinate editing and exact point construction."""
from __future__ import annotations

from .native_lifecycle import deferred_delete
import re
import numpy as np
from PySide6.QtWidgets import (QComboBox,QDialog,QDoubleSpinBox,QFormLayout,
    QHBoxLayout,QLabel,QLineEdit,QPushButton,QSpinBox,QVBoxLayout)
from ..reconstruction.editing import CoordinateEdit,create_nodes,circle_center,intermediate_nodes


class GeometryEditDialog(QDialog):
    def __init__(self,host):
        super().__init__(host);self.host=host;self.edit=None;self.created=None;self.marker=None;self.stamp=None
        self.setWindowTitle("Node construction and transformations")
        layout=QVBoxLayout(self);form=QFormLayout();layout.addLayout(form)
        self.mode=QComboBox()
        for label,key in (("Translate","translate"),("Rotate","rotate"),("Scale","scale"),("Mirror","reflect"),
                          ("Align to line","line"),("Project to plane","plane"),("Create XYZ node","xyz"),
                          ("Create between points","between"),("Create circle centre","circle")):
            self.mode.addItem(label,key)
        form.addRow("Operation",self.mode)
        self.identifiers=QLineEdit();self.identifiers.setPlaceholderText("Native node IDs, separated by spaces or commas")
        form.addRow("Nodes",self.identifiers)
        use=QPushButton("Use current selection");use.clicked.connect(self.use_selection);form.addRow(use)
        self.vectors=[];self.labels=[]
        for label in ("A","B","C"):
            row=QHBoxLayout();fields=[]
            for axis in "XYZ":
                field=QDoubleSpinBox();field.setDecimals(10);field.setRange(-1e15,1e15)
                field.setAccessibleName(label+" "+axis);row.addWidget(field);fields.append(field)
            self.vectors.append(fields);name=QLabel(label);self.labels.append(name);form.addRow(name,row)
        self.vectors[1][2].setValue(1)
        self.angle=QDoubleSpinBox();self.angle.setRange(-360000,360000);self.angle.setDecimals(6);self.angle.setValue(90)
        form.addRow("Angle (degrees)",self.angle)
        self.count=QSpinBox();self.count.setRange(1,2147483647);self.count.setValue(1);form.addRow("Interior nodes",self.count)
        self.capture=QPushButton("Capture A / B / C from listed nodes")
        self.capture.clicked.connect(self.capture_points);layout.addWidget(self.capture)
        row=QHBoxLayout();self.preview_button=QPushButton("Preview");self.apply_button=QPushButton("Apply")
        cancel=QPushButton("Cancel preview")
        for b in (self.preview_button,self.apply_button,cancel):row.addWidget(b)
        layout.addLayout(row);self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status)
        self.preview_button.clicked.connect(self.preview);self.apply_button.clicked.connect(self.apply);cancel.clicked.connect(self.cancel)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        for fields in self.vectors:
            for widget in fields:widget.valueChanged.connect(self.cancel)
        self.identifiers.textChanged.connect(self.cancel);self.angle.valueChanged.connect(self.cancel);self.count.valueChanged.connect(self.cancel)
        self.finished.connect(self.cancel);self._mode_changed()

    def ids(self):
        tokens=re.split(r"[\s,;]+",self.identifiers.text().strip())
        if not tokens or any(not t.isascii() or not t.isdecimal() or int(t)<1 for t in tokens):
            raise ValueError("Enter positive native node IDs.")
        return list(dict.fromkeys(map(int,tokens)))

    def use_selection(self):
        s=self.host.session.selection();view=self.host.session.mesh_view()
        ids=s['ids'] if s['kind']=='node' else sorted({n for c in view['cells'] if c['id'] in s['ids'] for n in c['nodes']})
        self.identifiers.setText(" ".join(map(str,ids)))

    def capture_points(self):
        try:
            ids=self.ids()
            if not 1<=len(ids)<=3:raise ValueError("List one, two or three reference nodes.")
            view=self.host.session.mesh_view();points=dict(zip(view['node_ids'],view['points']))
            values=[points[n] for n in ids]
            for fields,point in zip(self.vectors,values):
                for field,value in zip(fields,point):field.setValue(value)
        except Exception as exc:self.status.setText(str(exc))

    def _mode_changed(self,*_):
        self.cancel();key=self.mode.currentData()
        labels={"translate":("Displacement","—","—"),"rotate":("Centre","Axis","—"),
                "scale":("Centre","Scale X / Y / Z","—"),"reflect":("Plane origin","Plane normal","—"),
                "line":("Line start","Line end","—"),"plane":("Plane origin","Plane normal","—"),
                "xyz":("Coordinates","—","—"),"between":("First point","Second point","—"),
                "circle":("First point","Second point","Third point")}[key]
        for label,fields,text in zip(self.labels,self.vectors,labels):
            label.setText(text)
            for field in fields:field.setEnabled(text!="—")
        self.angle.setEnabled(key=='rotate');self.count.setEnabled(key=='between')

    def _ready(self):
        if self.host._busy or self.host.file_edits.has_draft() or self.host.modeling.active:
            raise ValueError("Finish the active model operation first.")

    def _show_new_points(self,points):
        viewport=self.host.viewport
        if viewport is None:return
        vtk=viewport.vtk;data=vtk.vtkPolyData();p=vtk.vtkPoints()
        for xyz in points:p.InsertNextPoint(*xyz)
        data.SetPoints(p);glyph=vtk.vtkVertexGlyphFilter();glyph.SetInputData(data)
        mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(glyph.GetOutputPort())
        self.marker=vtk.vtkActor();self.marker.SetMapper(mapper);self.marker.GetProperty().SetColor(1,.4,.1);self.marker.GetProperty().SetPointSize(9)
        viewport._renderer.AddActor(self.marker);viewport.render()

    def preview(self):
        self.cancel()
        try:
            self._ready();s=self.host.session
            self.stamp=(s.document.id,s.document.revision,s._document_epoch)
            a,b,c=[np.array([f.value() for f in fields]) for fields in self.vectors]
            key=self.mode.currentData()
            if key in ('xyz','between','circle'):
                self.created=np.asarray([a]) if key=='xyz' else intermediate_nodes(a,b,self.count.value()) if key=='between' else np.asarray([circle_center(a,b,c)])
                self._show_new_points(self.created);count=len(self.created)
            else:
                self.edit=CoordinateEdit(s,self.ids())
                parameters={"translate":dict(delta=a),"line":dict(a=a,b=b),"plane":dict(origin=a,normal=b),
                    "rotate":dict(origin=a,axis=b,angle_degrees=self.angle.value()),"reflect":dict(origin=a,normal=b),"scale":dict(origin=a,factors=b)}[key]
                result=self.edit.preview(key,**parameters);count=len(result)
                if self.host.viewport:self.host.viewport.preview_node_positions(result)
            self.status.setText(f"Preview: {count} nodes. Coordinates use the model length unit.")
            self.apply_button.setEnabled(True)
        except Exception as exc:self.cancel();self.status.setText(str(exc))

    def apply(self):
        try:
            self._ready();s=self.host.session
            if self.stamp!=(s.document.id,s.document.revision,s._document_epoch):raise ValueError("The model changed. Prepare a fresh preview.")
            if self.edit is not None:self.edit.commit();self.edit=None
            elif self.created is not None:create_nodes(s,self.created,expected_revision=self.stamp[1])
            else:return
            self.created=None;self.status.setText("Applied. One Undo restores the complete operation.")
        except Exception as exc:self.status.setText(str(exc))
        finally:
            self.cancel()
            if self.host.viewport:self.host.viewport._geometry_stamp=None
            self.host.refresh_document(rebuild_viewport=True)

    def cancel(self,*_):
        if self.edit is not None:
            if self.host.viewport:self.host.viewport.preview_node_positions(self.edit.gesture.points)
            self.edit.cancel();self.edit=None
        if self.marker is not None and self.host.viewport:
            self.host.viewport._renderer.RemoveActor(self.marker);self.host.viewport.render()
        self.marker=None;self.created=None;self.stamp=None
        self.apply_button.setEnabled(False)


def install_editing_action(host):
    from PySide6.QtGui import QAction
    host.geometry_edit_dialog=None
    def show():
        if not host.session.describe().get('document_id'):return
        if host.geometry_edit_dialog is None:
            d=GeometryEditDialog(host);host.geometry_edit_dialog=d
            d.finished.connect(lambda:setattr(host,'geometry_edit_dialog',None));d.finished.connect(lambda: deferred_delete(d));d.show()
        host.geometry_edit_dialog.raise_();host.geometry_edit_dialog.activateWindow()
    action=QAction("Node construction / transformations…",host);action.triggered.connect(show)
    host.command_menus['Mesh'].addAction(action);host.geometry_edit_action=action
