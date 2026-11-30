"""Modeless shell editing with native previews, dependency review and one Undo."""

from __future__ import annotations

from .native_lifecycle import deferred_delete
import re
from uuid import uuid4
from PySide6.QtCore import Qt, QEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)
from ..reconstruction.shell_session import ShellEdit
from .viewport import MeshViewport, ViewportInspectionBar


class ShellEditDialog(QDialog):
    def __init__(self, host, *, enable_preview=True):
        super().__init__(host)
        self.host = host
        self.service = None
        self.candidate = None
        self._backface = None
        self._backface_saved = False
        self._backside_actor = None
        self._old_pick_mode = None
        self._connector_drag = None
        self.setWindowTitle("Shell topology and gap fill")
        self.resize(1000, 670)
        layout = QVBoxLayout(self)
        split = QSplitter(Qt.Horizontal, self)
        layout.addWidget(split)
        left = QWidget()
        form = QFormLayout(left)
        split.addWidget(left)
        self.mode = QComboBox()
        for label, key in [
            ("Combine two triangles", "combine"),
            ("Split quads", "split"),
            ("Fill between ordered paths", "fill"),
            ("Align connected shell normals", "normals"),
            ("Reverse selected shell normals", "reverse"),
            ("Delete shells / unused nodes", "delete"),
        ]:
            self.mode.addItem(label, key)
        form.addRow("Operation", self.mode)
        self.elements = QLineEdit()
        self.elements.setPlaceholderText("IDs or family:ID, e.g. SHELL:10 SH3N:10")
        form.addRow("Elements / normal seeds", self.elements)
        use = QPushButton("Use selected elements")
        use.clicked.connect(self.use_elements)
        form.addRow(use)
        self.delete_parts = QLineEdit()
        self.delete_parts.setPlaceholderText("Native part IDs")
        form.addRow("Delete parts", self.delete_parts)
        self.pick_target = QComboBox()
        for label, key in [
            ("Selection only", None),
            ("Append element picks", "elements"),
            ("Pick split corner", "corner"),
            ("Append path 1 picks", "first"),
            ("Append path 2 picks", "second"),
        ]:
            self.pick_target.addItem(label, key)
        form.addRow("Viewport capture", self.pick_target)
        self.pick_target.currentIndexChanged.connect(self._capture_mode)
        if host.viewport:
            host.viewport.entityPicked.connect(self._picked)
        self.corner = QSpinBox()
        self.corner.setRange(0, 2147483647)
        self.corner.setSpecialValueText("Automatic quality diagonal")
        form.addRow("Split corner node", self.corner)
        self.first = QLineEdit()
        self.second = QLineEdit()
        form.addRow("Path 1 / unused node IDs", self.first)
        form.addRow("Path 2 node IDs", self.second)
        row = QHBoxLayout()
        for number in (1, 2):
            b = QPushButton(f"Use selected nodes as path {number}")
            b.clicked.connect(lambda checked=False, n=number: self.use_nodes(n))
            row.addWidget(b)
        form.addRow(row)
        self.path_mode = QCheckBox("Expand anchors along mesh edges")
        form.addRow(self.path_mode)
        self.part = QComboBox()
        parts = sorted(
            {
                int(c["keyword"].split("/")[2])
                for c in host.session.list_cards()
                if c["keyword"].upper().startswith("/PART/")
                and c["keyword"].split("/")[2].isdigit()
            }
        )
        for part in parts:
            self.part.addItem(str(part), part)
        form.addRow("Fill target part", self.part)
        self.size = QDoubleSpinBox()
        self.size.setDecimals(8)
        self.size.setRange(1e-8, 1e12)
        self.size.setValue(1.0)
        units = (
            host.session._model_resource(None).unit_context().get("global") or {}
        ).get("length", "model units")
        form.addRow(f"Element size ({units})", self.size)
        self.connector_a = QSpinBox()
        self.connector_b = QSpinBox()
        for spin in (self.connector_a, self.connector_b):
            spin.setRange(0, 9999)
            spin.setSpecialValueText("Automatic")
        form.addRow("Joining edge A nodes", self.connector_a)
        form.addRow("Joining edge B nodes", self.connector_b)
        self.flip = QComboBox()
        for label, value in [
            ("Choose simple orientation", None),
            ("Keep path 2 order", False),
            ("Reverse path 2 order", True),
        ]:
            self.flip.addItem(label, value)
        form.addRow("Path 2 direction", self.flip)
        self.reverse = QCheckBox("Reverse seed direction")
        form.addRow(self.reverse)
        self.backside = QCheckBox("Show shell back sides in yellow")
        self.backside.setChecked(True)
        form.addRow(self.backside)
        self.orphans = QCheckBox("Delete newly unused nodes")
        self.orphans.setChecked(True)
        form.addRow(self.orphans)
        buttons = QHBoxLayout()
        self.preview_button = QPushButton("Preview")
        self.apply_button = QPushButton("Apply")
        self.cancel_button = QPushButton("Cancel preview")
        for b in (self.preview_button, self.apply_button, self.cancel_button):
            buttons.addWidget(b)
        form.addRow(buttons)
        self.status = QLabel()
        self.status.setWordWrap(True)
        form.addRow(self.status)
        right = QWidget()
        right_layout = QVBoxLayout(right)
        split.addWidget(right)
        self.viewport = MeshViewport(right) if enable_preview else None
        if self.viewport:
            self.viewport._widget.installEventFilter(self)
        if self.viewport:
            right_layout.addWidget(ViewportInspectionBar(self.viewport))
            right_layout.addWidget(self.viewport)
        else:
            right_layout.addWidget(
                QLabel("Preview rendering is disabled for this host.")
            )
        self.preview_button.clicked.connect(self.preview)
        self.apply_button.clicked.connect(self.apply)
        self.cancel_button.clicked.connect(self.cancel)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        for widget in (self.elements, self.first, self.second, self.delete_parts):
            widget.textChanged.connect(self.cancel)
        for widget in (self.corner, self.size, self.connector_a, self.connector_b):
            widget.valueChanged.connect(self.cancel)
        for widget in (self.path_mode, self.reverse, self.orphans):
            widget.toggled.connect(self.cancel)
        self.flip.currentIndexChanged.connect(self.cancel)
        self.part.currentIndexChanged.connect(self.cancel)
        self.backside.toggled.connect(self._show_backfaces)
        self.finished.connect(self._finish)
        self._mode_changed()

    @staticmethod
    def ids(text, *, allow_empty=False):
        tokens = re.split(r"[\s,;]+", text.strip()) if text.strip() else []
        if not tokens and allow_empty:
            return []
        if not tokens or any(
            not x.isascii() or not x.isdecimal() or int(x) <= 0 for x in tokens
        ):
            raise ValueError("Enter positive native IDs separated by spaces or commas.")
        ids = list(map(int, tokens))
        if len(set(ids)) != len(ids):
            raise ValueError("Each selected ID must appear only once.")
        return ids

    def use_elements(self):
        selection = self.host.session.selection()
        if selection["kind"] != "element":
            self.status.setText("Select shell elements in the model first.")
            return
        self.elements.setText(
            " ".join(
                (
                    f"{ref['formulation']}:{ref['local_id']}"
                    if ref.get("formulation")
                    else str(ref["local_id"])
                )
                for ref in selection["refs"]
            )
        )

    @staticmethod
    def element_ids(text, *, allow_empty=False):
        tokens = re.split(r"[\s,;]+", text.strip()) if text.strip() else []
        values = []
        for token in tokens:
            if ":" in token:
                family, number = token.upper().split(":", 1)
                if (
                    family not in ("SHELL", "SH4N", "SH3N", "TRIA", "QUAD")
                    or not number.isascii()
                    or not number.isdecimal()
                    or int(number) < 1
                ):
                    raise ValueError(
                        "Use a native shell/2D family and positive ID, e.g. SHELL:10."
                    )
                values.append(("SHELL" if family == "SH4N" else family, int(number)))
            else:
                values.extend(ShellEditDialog.ids(token))
        if (not values and not allow_empty) or len(set(values)) != len(values):
            raise ValueError(
                "Choose distinct native elements; qualify repeated IDs with their family."
            )
        return values

    def use_nodes(self, number):
        selection = self.host.session.selection()
        if selection["kind"] != "node":
            self.status.setText("Select path nodes in order first.")
            return
        (self.first if number == 1 else self.second).setText(
            " ".join(map(str, selection["ids"]))
        )

    def _ready(self):
        if (
            self.host._busy
            or self.host.file_edits.has_draft()
            or self.host.modeling.active
        ):
            raise ValueError("Finish the active model operation first.")

    def _mode_changed(self, *_):
        self.cancel()
        key = self.mode.currentData()
        fill = key == "fill"
        normals = key in ("normals", "reverse")
        self.elements.setEnabled(not fill)
        self.delete_parts.setEnabled(key == "delete")
        self.corner.setEnabled(key == "split")
        self.first.setEnabled(fill or key == "delete")
        self.second.setEnabled(fill)
        for widget in (
            self.size,
            self.part,
            self.path_mode,
            self.connector_a,
            self.connector_b,
            self.flip,
        ):
            widget.setEnabled(fill)
        self.reverse.setEnabled(key == "normals")
        self.backside.setEnabled(normals)
        self.orphans.setEnabled(key == "delete")
        self._show_backfaces()

    def _capture_mode(self, *_):
        viewport = self.host.viewport
        if viewport is None:
            return
        target = self.pick_target.currentData()
        if target is not None:
            if self._old_pick_mode is None:
                self._old_pick_mode = viewport._pick_mode
            viewport.set_pick_mode("element" if target == "elements" else "node")
        elif self._old_pick_mode is not None:
            viewport.set_pick_mode(self._old_pick_mode)
            self._old_pick_mode = None

    def _picked(self, event):
        target = self.pick_target.currentData()
        if target is None:
            return
        session = self.host.session
        document = session.document
        if (
            document is None
            or event.get("document_id") != document.id
            or event.get("document_epoch") != session._document_epoch
            or event.get("revision") != document.revision
        ):
            return
        expected = "element" if target == "elements" else "node"
        if event.get("kind") != expected:
            return
        identifier = event.get("id")
        if type(identifier) is not int or identifier < 1:
            return
        if target == "corner":
            self.corner.setValue(identifier)
            return
        field = getattr(self, target)
        if target == "elements" and event.get("formulation"):
            token = f"{event['formulation']}:{identifier}"
            tokens = field.text().split()
            if token not in tokens:
                field.setText(" ".join((*tokens, token)))
            return
        values = self.ids(field.text(), allow_empty=True)
        if identifier not in values:
            field.setText(" ".join(map(str, (*values, identifier))))

    def _show_backfaces(self, *_):
        enabled = (
            self.mode.currentData() in ("normals", "reverse")
            and self.backside.isChecked()
        )
        viewport = self.host.viewport
        if viewport:
            if self._backside_actor is not None:
                viewport._renderer.RemoveActor(self._backside_actor)
                self._backside_actor = None
            if enabled:
                projection = self.host.session.mesh_view()
                lookup = {n: i for i, n in enumerate(projection["node_ids"])}
                vtk = viewport.vtk
                points = vtk.vtkPoints()
                for xyz in projection["points"]:
                    points.InsertNextPoint(*xyz)
                polygons = vtk.vtkCellArray()
                for cell in projection["cells"]:
                    if cell.get("formulation") not in ("SH3N", "SHELL", "SH4N"):
                        continue
                    nodes = tuple(dict.fromkeys(cell["nodes"]))
                    polygons.InsertNextCell(len(nodes))
                    for node in nodes:
                        polygons.InsertCellPoint(lookup[node])
                data = vtk.vtkPolyData()
                data.SetPoints(points)
                data.SetPolys(polygons)
                mapper = vtk.vtkPolyDataMapper()
                mapper.SetInputData(data)
                mapper.ScalarVisibilityOff()
                mapper.SetResolveCoincidentTopologyToPolygonOffset()
                mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(-1.0, -1.0)
                actor = vtk.vtkActor()
                actor.SetMapper(mapper)
                actor.GetProperty().SetColor(1.0, 0.85, 0.05)
                actor.GetProperty().LightingOff()
                actor.GetProperty().FrontfaceCullingOn()
                viewport._renderer.AddActor(actor)
                self._backside_actor = actor
            viewport.render()
        if self.viewport:
            if enabled:
                prop = self.viewport.vtk.vtkProperty()
                prop.SetColor(1.0, 0.85, 0.05)
                prop.SetAmbient(0.3)
                self.viewport._actor.SetBackfaceProperty(prop)
            else:
                self.viewport._actor.SetBackfaceProperty(None)
            self.viewport.render()

    def _connector_screen_segments(self):
        if self.candidate is None or self.viewport is None:
            return []
        renderer = self.viewport._renderer
        widget = self.viewport._widget
        width, height = widget.GetRenderWindow().GetSize()
        sx = widget.width() / max(width, 1)
        sy = widget.height() / max(height, 1)
        result = []
        for pair in self.candidate.geometry_info.get("connector_edges", ()):
            segment = []
            for node in pair:
                renderer.SetWorldPoint(*self.candidate.points[node], 1.0)
                renderer.WorldToDisplay()
                x, y, _ = renderer.GetDisplayPoint()
                segment.append((x * sx, (height - y) * sy))
            result.append(segment)
        return result

    def eventFilter(self, obj, event):
        if (
            self.viewport is None
            or obj is not self.viewport._widget
            or self.mode.currentData() != "fill"
        ):
            return super().eventFilter(obj, event)
        kind = event.type()
        if self._connector_drag is not None and kind in (
            QEvent.MouseMove,
            QEvent.MouseButtonRelease,
        ):
            index, x, y, initial, button = self._connector_drag
            point = event.position()
            dx, dy = point.x() - x, point.y() - y
            steps = round((dx - dy) / 16)
            if kind == QEvent.MouseButtonRelease and dx * dx + dy * dy < 36:
                steps = 1 if button == Qt.LeftButton else -1
            control = (self.connector_a, self.connector_b)[index]
            control.setValue(max(2, min(9999, initial + steps)))
            if kind == QEvent.MouseButtonRelease:
                self._connector_drag = None
                self.preview()
            return True
        if kind == QEvent.MouseButtonPress and event.button() in (
            Qt.LeftButton,
            Qt.RightButton,
        ):
            point = event.position()
            for index, ((ax, ay), (bx, by)) in enumerate(
                self._connector_screen_segments()
            ):
                dx, dy = bx - ax, by - ay
                length2 = dx * dx + dy * dy
                if not length2:
                    continue
                t = ((point.x() - ax) * dx + (point.y() - ay) * dy) / length2
                distance2 = (point.x() - ax - t * dx) ** 2 + (
                    point.y() - ay - t * dy
                ) ** 2
                if 0.08 < t < 0.92 and distance2 <= 144:
                    count = self.candidate.geometry_info["connector_counts"][index]
                    self._connector_drag = (
                        index,
                        point.x(),
                        point.y(),
                        count,
                        event.button(),
                    )
                    return True
        return super().eventFilter(obj, event)

    def preview(self):
        self.cancel()
        try:
            self._ready()
            self.service = ShellEdit(self.host.session)
            key = self.mode.currentData()
            if key == "combine":
                candidate = self.service.prepare_combine(
                    self.element_ids(self.elements.text())
                )
            elif key == "split":
                candidate = self.service.prepare_split(
                    self.element_ids(self.elements.text()),
                    corner=self.corner.value() or None,
                )
            elif key == "normals":
                candidate = self.service.prepare_normals(
                    self.element_ids(self.elements.text()),
                    reverse=self.reverse.isChecked(),
                )
            elif key == "reverse":
                candidate = self.service.prepare_normals(
                    self.element_ids(self.elements.text()), propagate=False
                )
            elif key == "delete":
                candidate = self.service.prepare_delete(
                    self.element_ids(self.elements.text(), allow_empty=True),
                    part_ids=self.ids(self.delete_parts.text(), allow_empty=True),
                    node_ids=self.ids(self.first.text(), allow_empty=True),
                    delete_orphans=self.orphans.isChecked(),
                )
            else:
                candidate = self.service.prepare_fill(
                    self.ids(self.first.text()),
                    self.ids(self.second.text()),
                    part_id=self.part.currentData(),
                    size=self.size.value(),
                    path_mode=self.path_mode.isChecked(),
                    connector_a=self.connector_a.value() or None,
                    connector_b=self.connector_b.value() or None,
                    flip_second=self.flip.currentData(),
                )
            self.candidate = candidate
            if self.viewport:
                node_ids = list(candidate.points)
                cells = []
                for eid, nodes in candidate.cells.items():
                    source = self.service.records.get(eid)
                    if (
                        key in ("normals", "reverse")
                        and source
                        and source.family in ("TRIA", "QUAD")
                    ):
                        continue
                    cells.append(
                        {
                            "id": source.id if source else eid,
                            "formulation": (
                                source.family
                                if source
                                else ("SH3N" if len(nodes) == 3 else "SHELL")
                            ),
                            "type": "triangle" if len(nodes) == 3 else "quad",
                            "nodes": list(nodes),
                            "part_id": (
                                source.part if source else self.part.currentData() or 1
                            ),
                            "resource_id": "candidate",
                        }
                    )
                self.viewport.set_mesh(
                    {
                        "document_id": str(uuid4()),
                        "document_epoch": 0,
                        "revision": 0,
                        "projection_revision": 0,
                        "node_ids": node_ids,
                        "points": [candidate.points[n] for n in node_ids],
                        "cells": cells,
                        "node_resources": {},
                        "resource_revisions": {"candidate": 0},
                    }
                )
                self._show_backfaces()
            lines = [
                f"{len(candidate.removed_ids)} elements removed; {len(candidate.new_ids)} created.",
                *candidate.diagnostics,
            ]
            lines.extend(
                f'{x.get("keyword",x.get("resource_id","Dependency"))}: {x["reason"]}'
                for x in candidate.blocked
            )
            self.status.setText("\n".join(lines))
            self.apply_button.setEnabled(candidate.admissible)
            return candidate
        except Exception as exc:
            self.status.setText(str(exc))
            self.apply_button.setEnabled(False)
            return None

    def apply(self):
        try:
            self._ready()
            if self.candidate is None:
                raise ValueError("Prepare a current preview first.")
            result = self.service.commit(self.candidate)
            self.candidate = None
            self.apply_button.setEnabled(False)
            self.host.refresh_document(rebuild_viewport=True)
            self._show_backfaces()
            self.status.setText(
                "Applied. One Undo restores every changed source and reference."
            )
            return result
        except Exception as exc:
            self.status.setText(str(exc))
            return None

    def cancel(self, *_):
        had_candidate = self.candidate is not None
        if self.candidate:
            self.candidate.cancel()
        self.candidate = None
        self.apply_button.setEnabled(False)
        if had_candidate and self.viewport:
            self.viewport.set_mesh(self.host.session.mesh_view())

    def _finish(self, *_):
        if getattr(self, "_shell_finished", False):
            return
        self._shell_finished = True
        self.cancel()
        if self.viewport:
            self.viewport._widget.removeEventFilter(self)
            self.viewport.shutdown()
        if self.host.viewport:
            if self._backside_actor is not None:
                self.host.viewport._renderer.RemoveActor(self._backside_actor)
                self._backside_actor = None
            if self._old_pick_mode is not None:
                self.host.viewport.set_pick_mode(self._old_pick_mode)
                self._old_pick_mode = None
            try:
                self.host.viewport.entityPicked.disconnect(self._picked)
            except RuntimeError:
                pass
            self.host.viewport.render()


def install_shell_action(host):
    from PySide6.QtGui import QAction

    host.shell_edit_dialog = None

    def show():
        if not host.session.describe().get("document_id"):
            return
        if host.shell_edit_dialog is None:
            dialog = ShellEditDialog(host)
            host.shell_edit_dialog = dialog
            dialog.finished.connect(lambda: setattr(host, "shell_edit_dialog", None))
            dialog.finished.connect(lambda: deferred_delete(dialog))
            dialog.show()
        host.shell_edit_dialog.raise_()
        host.shell_edit_dialog.activateWindow()

    action = QAction("Shell topology / gap fill…", host)
    action.triggered.connect(show)
    host.command_menus["Mesh"].addAction(action)
    host.shell_edit_action = action
