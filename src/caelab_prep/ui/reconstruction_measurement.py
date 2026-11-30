"""Native two-point measurement on borrowed model or CAD viewports."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout
from shiboken6 import isValid

from ..reconstruction.measurement import MILLIMETRES_PER_UNIT, distance_mm, model_length_unit, point3
from .native_lifecycle import NativeDialog
from .viewport_gestures import conflict, register, unregister


class MeasurementDialog(NativeDialog):
    _source_changed = Signal(object)

    def __init__(self, owner, *, viewport=None, coordinate_unit=None):
        super().__init__(owner)
        self.owner = owner
        self.host = getattr(owner, "host", owner)
        self.session = owner.session
        self.viewport = viewport if viewport is not None else owner.viewport
        if self.viewport is None:
            raise ValueError("Open a model or CAD view before measuring.")
        self._unit_source = coordinate_unit
        self.points = []
        self.distance = None
        self._actor = None
        self._pressed = None
        self._cleaned = False
        self._old_bar = None
        self._old_mode = self.viewport._pick_mode
        self._mode_owned = False
        self.setWindowTitle("Measure distance")
        self.resize(420, 260)
        layout = QVBoxLayout(self)
        self.point_mode = QCheckBox("Point — click two model points")
        self.point_mode.setChecked(True)
        layout.addWidget(self.point_mode)
        form = QFormLayout()
        layout.addLayout(form)
        self.units = QComboBox()
        self.units.addItem("Select coordinate unit…", None)
        for unit in MILLIMETRES_PER_UNIT:
            self.units.addItem(unit, unit)
        form.addRow("Coordinate unit", self.units)
        self.first = QLabel("Not picked")
        self.second = QLabel("Not picked")
        self.result = QLabel("—")
        for label, widget in (("Point 1", self.first), ("Point 2", self.second), ("Distance", self.result)):
            widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(label, widget)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.compute_button = QPushButton("Compute")
        self.clear_button = QPushButton("Clear Picks")
        buttons.addWidget(self.compute_button)
        buttons.addWidget(self.clear_button)
        self.status = QLabel("Pick two visible model vertices, then Compute.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.compute_button.clicked.connect(self.compute)
        self.clear_button.clicked.connect(self.clear_picks)
        self.units.currentIndexChanged.connect(lambda: self.clear_picks("Coordinate unit changed; pick two points."))
        self.point_mode.toggled.connect(self._point_mode_changed)
        self._refresh_unit()
        self._seen_stamp = self._stamp()
        self._source_changed.connect(self._sync, Qt.ConnectionType.QueuedConnection)
        self._unsubscribe = self.session.subscribe(self._source_changed.emit)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._sync)
        self.timer.start()
        register(self, self.viewport, "Measure distance", self._active)
        self.viewport._widget.installEventFilter(self)
        self.finished.connect(self._cleanup)
        self._point_mode_changed(True)
        self._update()

    def _active(self):
        return self.point_mode.isChecked() and not self._cleaned

    def _declared_unit(self):
        if callable(self._unit_source):
            return self._unit_source()
        if self._unit_source is not None:
            return self._unit_source
        return model_length_unit(self.session)

    def _refresh_unit(self, *, reset_unknown=False):
        try:
            unit = self._declared_unit()
        except Exception:
            unit = None
        supported = unit in MILLIMETRES_PER_UNIT
        if supported:
            self.units.setCurrentIndex(self.units.findData(unit))
        elif reset_unknown or not self.units.isEnabled():
            self.units.setCurrentIndex(0)
        self.units.setEnabled(not supported)
        self.units.setToolTip("Input coordinate units; solver working units do not change displayed coordinates." if supported else "No supported coordinate unit is declared. Select the source coordinate unit explicitly.")

    def _stamp(self):
        row = self.session.describe()
        projection = self.viewport._projection_stamp
        return tuple(row.get(k) for k in ("document_id", "document_epoch", "revision")) + tuple(projection.get(k) for k in ("document_id", "document_epoch", "revision", "projection_revision"))

    def _sync(self, *_):
        if self._cleaned:
            return
        stamp = self._stamp()
        if stamp != self._seen_stamp:
            self._seen_stamp = stamp
            self._refresh_unit(reset_unknown=True)
            self.clear_picks("Model or CAD display changed; previous picks were cleared.")

    def _point_mode_changed(self, active):
        bar = getattr(self.owner, "pick_mode", None)
        if active:
            if not self._mode_owned:
                self._old_mode = self.viewport._pick_mode
                self._mode_owned = True
            self.viewport.set_pick_mode("node")
            if bar is not None and self._old_bar is None:
                self._old_bar = (bar.currentIndex(), bar.itemText(1))
                bar.setItemText(1, "Point (measure)")
                bar.setCurrentIndex(1)
        else:
            self._pressed = None
            if self._mode_owned:
                self.viewport.set_pick_mode(self._old_mode)
                self._mode_owned = False
            if bar is not None and self._old_bar is not None:
                index, text = self._old_bar
                self._old_bar = None
                bar.setItemText(1, text)
                bar.setCurrentIndex(index)

    def hideEvent(self, event):
        self._point_mode_changed(False)
        super().hideEvent(event)

    def showEvent(self, event):
        if self._active():
            self._point_mode_changed(True)
        super().showEvent(event)

    def _ready(self):
        self._sync()
        other = conflict(self, self.viewport)
        if other:
            raise ValueError(f"Finish or disable {other} before measuring.")
        if getattr(self.host, "_busy", False) or getattr(self.owner, "process", None) is not None:
            raise ValueError("Wait for the active model operation before measuring.")
        if getattr(self.host, "_candidate_preview", None) or getattr(getattr(self.host, "modeling", None), "active", False):
            raise ValueError("Finish the active geometry preview before measuring.")

    def eventFilter(self, obj, event):
        if self._cleaned or obj is not self.viewport._widget or not self.isVisible() or not self._active():
            return False
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.clear_picks()
            return True
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            try:
                self._ready()
                self._pressed = (event.position(), self._stamp())
            except Exception as exc:
                self._pressed = None
                self.status.setText(str(exc))
            return True
        if event.type() == QEvent.Type.MouseMove and self._pressed is not None:
            return True
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            start, self._pressed = self._pressed, None
            if start is not None and (event.position() - start[0]).manhattanLength() <= 5:
                try:
                    if start[1] != self._stamp():
                        self._sync()
                        raise ValueError("Model or CAD display changed during picking; pick again.")
                    self._ready()
                    if len(self.points) == 2:
                        raise ValueError("Two points are already picked. Compute or Clear Picks.")
                    point = self._pick_point(event.position())
                    if point is None:
                        raise ValueError("No model point at this position. Click a visible vertex.")
                    self.add_point(point)
                except Exception as exc:
                    self.status.setText(str(exc))
            return True
        return False

    def _pick_point(self, position):
        widget = self.viewport._widget
        width, height = widget.GetRenderWindow().GetSize()
        x = position.x() * width / max(widget.width(), 1)
        y = (widget.height() - position.y() - 1) * height / max(widget.height(), 1)
        picker = self.viewport.vtk.vtkPointPicker()
        picker.SetTolerance(.02)
        picker.AddPickList(self.viewport._actor)
        edge = getattr(self.owner, "_edge_actor", None)
        if edge is not None:
            picker.AddPickList(edge)
        picker.PickFromListOn()
        if picker.Pick(x, y, 0, self.viewport._renderer) and picker.GetPointId() >= 0:
            return point3(picker.GetPickPosition())
        return None

    def add_point(self, point):
        self._ready()
        if len(self.points) >= 2:
            raise ValueError("Clear Picks before choosing two new points.")
        self.points.append(point3(point))
        self.distance = None
        self._update()
        self._draw()
        self.status.setText("Two points picked. Click Compute." if len(self.points) == 2 else "Point 1 picked. Click the second point.")

    def compute(self):
        try:
            self._ready()
            if len(self.points) != 2:
                raise ValueError("Pick two model points before computing.")
            self.distance = distance_mm(*self.points, coordinate_unit=self.units.currentData())
            message = f"Distance: {self.distance:.12g} mm"
            self.result.setText(f"{self.distance:.12g} mm")
            self.status.setText(message)
            if hasattr(self.host, "statusBar"):
                self.host.statusBar().showMessage(message)
            return self.distance
        except Exception as exc:
            self.distance = None
            self.result.setText("—")
            self.status.setText(str(exc))
            return None

    def clear_picks(self, message=None):
        self.points.clear()
        self.distance = None
        self._pressed = None
        self._update()
        self._draw()
        self.status.setText(message if isinstance(message, str) else "Picks cleared. Click two new model points.")
        if hasattr(self.host, "statusBar") and self.host.statusBar().currentMessage().startswith("Distance:"):
            self.host.statusBar().clearMessage()

    def _update(self):
        for index, label in enumerate((self.first, self.second)):
            label.setText(", ".join(f"{v:.12g}" for v in self.points[index]) if index < len(self.points) else "Not picked")
        self.result.setText("—")
        self.compute_button.setEnabled(len(self.points) == 2)

    def _draw(self):
        if self._actor is not None:
            self.viewport._renderer.RemoveActor(self._actor)
            self._actor = None
        if self.points:
            vtk = self.viewport.vtk
            points, vertices, lines = vtk.vtkPoints(), vtk.vtkCellArray(), vtk.vtkCellArray()
            points.SetDataTypeToDouble()
            for point in self.points:
                index = points.InsertNextPoint(point)
                vertices.InsertNextCell(1)
                vertices.InsertCellPoint(index)
            if len(self.points) == 2:
                lines.InsertNextCell(2)
                lines.InsertCellPoint(0)
                lines.InsertCellPoint(1)
            data = vtk.vtkPolyData()
            data.SetPoints(points)
            data.SetVerts(vertices)
            data.SetLines(lines)
            mapper = vtk.vtkPolyDataMapper()
            mapper.SetInputData(data)
            self._actor = vtk.vtkActor()
            self._actor.SetMapper(mapper)
            self._actor.PickableOff()
            self._actor.GetProperty().SetColor(1, .35, .05)
            self._actor.GetProperty().SetPointSize(12)
            self._actor.GetProperty().SetLineWidth(3)
            self.viewport._renderer.AddActor(self._actor)
        if isValid(self.viewport):
            self.viewport.render()

    def _cleanup(self, *_):
        if self._cleaned:
            return
        self._cleaned = True
        self.timer.stop()
        self._unsubscribe()
        unregister(self)
        self._point_mode_changed(False)
        self.viewport._widget.removeEventFilter(self)
        self.clear_picks()


def open_measurement(owner, *, viewport=None, coordinate_unit=None):
    dialog = getattr(owner, "measurement_dialog", None)
    if dialog is None or not isValid(dialog):
        dialog = MeasurementDialog(owner, viewport=viewport, coordinate_unit=coordinate_unit)
        owner.measurement_dialog = dialog
        dialog.finished.connect(lambda: setattr(owner, "measurement_dialog", None))
        dialog.finished.connect(dialog.deleteLater)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog


def install_measurement_action(host):
    action = QAction("Measure distance…", host)
    action.setObjectName("measureDistanceAction")
    def show():
        if host.session.describe().get("document_id") and host.viewport is not None:
            open_measurement(host)
        else:
            host.statusBar().showMessage("Open a model with a 3D view before measuring.")
    action.triggered.connect(show)
    host.command_menus["View"].addAction(action)
    host.measurement_action = action
