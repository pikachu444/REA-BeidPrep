"""Complete surface-fill issue navigation, source preview and explicit repair."""
from __future__ import annotations
from threading import Event
import numpy as np
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QTableView, QVBoxLayout
from ..reconstruction.tetra_diagnostics import collect_surface_diagnostics
from ..reconstruction.tetra_diagnostic_session import (apply_orientation_repair, apply_topology_repair,
    element_key, element_reference, surface_timesteps)


class _Rows(QAbstractTableModel):
    def __init__(self, headers, parent=None):
        super().__init__(parent); self.headers = headers; self.rows = (); self.reader = lambda row: row; self.tooltip_reader = self.reader
    def reset(self, rows, reader, tooltip_reader=None):
        self.beginResetModel(); self.rows = rows; self.reader = reader; self.tooltip_reader = tooltip_reader or reader; self.endResetModel()
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)
    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)
    def data(self, index, role=Qt.DisplayRole):
        if index.isValid() and role in (Qt.DisplayRole, Qt.ToolTipRole):
            reader = self.tooltip_reader if role == Qt.ToolTipRole else self.reader
            return str(reader(self.rows[index.row()])[index.column()])
        return None
    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return self.headers[section] if orientation == Qt.Horizontal else str(section + 1)
        return None


class _Signals(QObject):
    done = Signal(object, object, object, object)


class _Scan(QRunnable):
    def __init__(self, snapshot):
        super().__init__(); self.snapshot = snapshot; self.cancelled = Event(); self.completed = Event(); self.signals = _Signals()
    def run(self):
        try:
            s = self.snapshot
            report = collect_surface_diagnostics(s.points, s.bodies, node_ids=s.node_keys, cancel=self.cancelled.is_set)
            dt = surface_timesteps(s, self.cancelled.is_set)
            self.signals.done.emit(self, report, dt, None)
        except Exception as exc:
            self.signals.done.emit(self, None, None, str(exc))
        finally:
            self.completed.set()


class TetraDiagnosticsPanel(QGroupBox):
    checked = Signal(object)
    def __init__(self, owner):
        super().__init__("Surface diagnostics", owner)
        self.owner = owner; self.report = None; self.snapshot = None; self.timesteps = {}; self._job = None
        self._stale = True; self._continue = False; self._actors = []; self._source_displayed = False; self._marker_key = None
        layout = QVBoxLayout(self)
        self.state = QLabel("Recheck the selected source before volume meshing."); self.state.setWordWrap(True); layout.addWidget(self.state)
        row = QHBoxLayout(); layout.addLayout(row)
        self.recheck_button = QPushButton("Recheck all issues"); self.cancel_button = QPushButton("Cancel check"); self.repair_button = QPushButton("Apply body winding repair · one Undo")
        for button in (self.recheck_button, self.cancel_button, self.repair_button): row.addWidget(button)
        split_row = QHBoxLayout(); layout.addLayout(split_row)
        self.split_button = QPushButton('Split selected quad · one Undo')
        self.split_node_button = QPushButton('Split at node · one Undo')
        split_row.addWidget(self.split_button); split_row.addWidget(self.split_node_button)
        self.issue_table = QTableView(); self.issue_model = _Rows(("Body / bodies", "Issue", "Severity", "Count", "Locations"), self)
        self.issue_table.setModel(self.issue_model); self.issue_table.setSelectionBehavior(QAbstractItemView.SelectRows); self.issue_table.setSelectionMode(QAbstractItemView.SingleSelection); self.issue_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.issue_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.issue_table.setMinimumHeight(120); layout.addWidget(self.issue_table)
        self.details = QLabel(""); self.details.setWordWrap(True); layout.addWidget(self.details)
        navigation = QHBoxLayout(); layout.addLayout(navigation)
        self.previous_button = QPushButton("Previous"); self.next_button = QPushButton("Next"); self.place = QLineEdit(); self.place.setPlaceholderText("Location number"); self.go_button = QPushButton("Go"); self.zoom_button = QPushButton("Zoom to location")
        for w in (self.previous_button, self.place, self.go_button, self.next_button, self.zoom_button): navigation.addWidget(w)
        self.location_table = QTableView(); self.location_model = _Rows(("X", "Y", "Z", "Native elements", "Native nodes", "Reason"), self)
        self.location_table.setModel(self.location_model); self.location_table.setSelectionBehavior(QAbstractItemView.SelectRows); self.location_table.setSelectionMode(QAbstractItemView.SingleSelection); self.location_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.location_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.location_table.setMinimumHeight(100); layout.addWidget(self.location_table)
        self.recheck_button.clicked.connect(self.recheck); self.cancel_button.clicked.connect(self.cancel); self.repair_button.clicked.connect(self.repair)
        self.split_button.clicked.connect(lambda: self.split())
        self.split_node_button.clicked.connect(lambda: self.split(at_node=True))
        self.previous_button.clicked.connect(lambda: self.navigate(self.location_index() - 1)); self.next_button.clicked.connect(lambda: self.navigate(self.location_index() + 1)); self.go_button.clicked.connect(self.go); self.place.returnPressed.connect(self.go); self.zoom_button.clicked.connect(lambda: self.show_location(zoom=True))
        self.issue_table.selectionModel().currentRowChanged.connect(self._issue_changed)
        self.location_table.selectionModel().currentRowChanged.connect(lambda *_: self.show_location())
        self._buttons()

    def current(self):
        return self.report is not None and not self._stale and self._job is None and self.snapshot.stamp == self.owner._stamp() and self.snapshot.source_tokens == self.owner.session.document.tokens() and self.snapshot.source_signature == self.owner._diagnostic_source_signature()

    def _buttons(self):
        active = self._job is not None; current = self.current(); issue = self.issue()
        self.recheck_button.setEnabled(not active and self.owner._task is None); self.cancel_button.setEnabled(active)
        self.repair_button.setEnabled(current and self.owner._task is None and issue is not None and issue.kind in {"orientation", "inward"} and issue.details.get("repairable", False) and bool(issue.details.get("flipped_element_ids")))
        width = None
        if current and self.owner._task is None and issue is not None and 0 <= self.location_index() < len(issue.locations):
            # Navigation must not search every source face merely to enable a
            # button. The actual command revalidates the complete source key.
            if issue.kind == 'poor_quad' and len(issue.locations[self.location_index()].element_ids) == 1:
                width = 4
            elif issue.kind == 't_junction':
                targets = issue.details.get('repair_targets', ())
                if self.location_index() < len(targets):
                    target = targets[self.location_index()]
                    if len(target['owners']) == 1 and len(target.get('owner_widths', ())) == 1:
                        width = target['owner_widths'][0]
        self.split_button.setEnabled(width == 4)
        self.split_node_button.setEnabled(width == 3 and issue.kind == 't_junction')
        n = len(issue.locations) if issue else 0; at = self.location_index()
        self.previous_button.setEnabled(current and at > 0); self.next_button.setEnabled(current and at + 1 < n)
        self.go_button.setEnabled(current and n > 0); self.place.setEnabled(current and n > 0); self.zoom_button.setEnabled(current and issue is not None)
        self.issue_table.setEnabled(current); self.location_table.setEnabled(current)

    def invalidate(self, reason="Source changed. Recheck before meshing or repairing."):
        self._stale = True; self._continue = False
        if self._job is not None: self._job.cancelled.set()
        self.state.setText(reason); self.clear_markers(); self._source_displayed = False; self._buttons()

    def cancel(self):
        if self._job is not None:
            self._job.cancelled.set(); self._continue = False; self.state.setText("Cancelling diagnostic scan…")

    def recheck(self, *_args, continue_generate=False):
        if self._job is not None: return
        if self.owner._task is not None:
            self.state.setText("Wait for the current meshing operation before rechecking."); return
        try:
            self.owner._ready(); snapshot = self.owner._diagnostic_snapshot()
        except Exception as exc:
            self.invalidate(str(exc)); return
        self.invalidate("Checking every surface issue…")
        self.snapshot = snapshot; self._continue = continue_generate
        task = _Scan(snapshot); self._job = task; self.owner._jobs.add(task)
        task.signals.done.connect(self._finished); self._buttons(); self.owner._buttons()
        QThreadPool.globalInstance().start(task)

    def recheck_sync(self):
        if self._job is not None: raise ValueError("Wait for or cancel the active diagnostic scan")
        self.owner._ready(); snapshot = self.owner._diagnostic_snapshot()
        report = collect_surface_diagnostics(snapshot.points, snapshot.bodies, node_ids=snapshot.node_keys)
        self.snapshot = snapshot; self._publish(report, surface_timesteps(snapshot)); return report

    def _finished(self, task, report, timesteps, error):
        # Signal delivery can precede the worker's finally block. Retain both
        # owners and defer publication/generation until the runnable has ended.
        if not task.completed.is_set():
            QTimer.singleShot(10, lambda: self._finished(task, report, timesteps, error))
            return
        self.owner._jobs.discard(task)
        if self._job is not task: return
        self._job = None
        if getattr(self.owner, "_native_close_requested", False):
            self._continue = False; return
        proceed = self._continue; self._continue = False
        if task.cancelled.is_set():
            self.invalidate("Diagnostic scan cancelled. Recheck before meshing.")
        elif task.snapshot.stamp != self.owner._stamp() or task.snapshot.source_tokens != self.owner.session.document.tokens() or task.snapshot.source_signature != self.owner._diagnostic_source_signature():
            self.invalidate("Source changed during the scan. Results were discarded; recheck.")
        elif error:
            self.invalidate("Diagnostic scan failed: " + error)
        else:
            self._publish(report, timesteps)
            if proceed and report.ready: self.owner.generate()
        self._buttons(); self.owner._buttons()

    def _publish(self, report, timesteps):
        self.report = report; self.timesteps = timesteps; self._stale = False
        face_count = sum(len(b.element_ids) for b in self.snapshot.bodies)
        self.owner.summary.setText(f"Source surface: {len(self.snapshot.points):,} nodes · {face_count:,} shells · {len(self.snapshot.bodies):,} bodies")
        errors = [i for i in report.issues if i.blocking]
        extra = "\n" + "\n".join(report.admission_blockers) if report.admission_blockers else ""
        self.state.setText((f"{len(errors)} blocking issue class(es). Every recorded location is available below." if not report.ready else "No blocking surface diagnostics. The chosen mesher still applies its admission and generated-mesh checks.") + extra)
        self.issue_model.reset(report.issues, lambda i: (" ↔ ".join(i.bodies), i.title, "Blocks" if i.blocking else "Information", i.display_count, len(i.locations)))
        self.location_model.reset((), lambda p: ())
        self.details.setText(""); self._source_displayed = False; self._show_source()
        if report.issues: self.issue_table.selectRow(0)
        else: self.clear_markers()
        self._buttons(); self.owner._buttons(); self.checked.emit(report)

    def issue(self):
        row = self.issue_table.currentIndex().row()
        return self.report.issues[row] if self.report is not None and 0 <= row < len(self.report.issues) else None

    def location_index(self):
        return self.location_table.currentIndex().row()

    def _issue_changed(self, *_):
        issue = self.issue()
        if issue is None: return
        self.location_model.reset(issue.locations,
            lambda p: (*[f"{v:.12g}" for v in p.xyz], ", ".join(f"{family or 'element'} {identifier} [{resource[:8]}]" for resource, identifier, family in p.element_ids), ", ".join(f"{identifier} [{resource[:8]}]" for resource, identifier in p.node_ids), p.reason),
            lambda p: (*[f"{v:.17g}" for v in p.xyz], ", ".join(map(str, p.element_ids)), ", ".join(map(str, p.node_ids)), p.reason))
        text = f"Raw diagnostic count: {issue.count}; displayed count: {issue.display_count}; locations: {len(issue.locations)}."
        if issue.kind in {"orientation", "inward"}: text += " Only Apply body winding repair changes the source. Ctrl+Z undoes the entire repair. Material directions and directional loads must be reviewed."
        if issue.kind == 'poor_quad': text += '\nSplit selected quad creates two native triangles using the same diagonal as volume fill. Only the explicit button changes the source; Ctrl+Z restores it.'
        if issue.kind == 't_junction': text += '\nSplit at node divides the edge-owning triangle through the existing node, preserving its winding and native family. For a quad, first Split selected quad and recheck. Each explicit split is one Undo.'
        if issue.kind == "poor_surface": text += "\n" + "\n".join(self.timesteps.get(body, "Timestep unavailable") for body in issue.bodies)
        self.details.setText(text)
        if issue.locations: self.location_table.selectRow(0)
        else: self.place.setText(""); self.show_location()
        self._draw_markers(); self._buttons()

    def navigate(self, index):
        issue = self.issue()
        if self.current() and issue and 0 <= index < len(issue.locations):
            self.location_table.selectRow(index); self.location_table.scrollTo(self.location_model.index(index, 0)); self.show_location(zoom=True)

    def go(self):
        try: index = int(self.place.text()) - 1
        except ValueError: self.details.setText("Enter an existing location number."); return
        self.navigate(index)

    def _show_source(self):
        viewport = self.owner.viewport
        if viewport is not None and not self._source_displayed and self.snapshot is not None:
            viewport.set_mesh(self.snapshot.view); self._source_displayed = True

    def selection(self):
        issue = self.issue(); index = self.location_index()
        if issue is None or self.snapshot is None: return None
        place = issue.locations[index] if 0 <= index < len(issue.locations) else None
        if place is not None and place.element_ids:
            kind = "element"; refs = [element_reference(key) for key in place.element_ids]
        elif place is not None and place.node_ids:
            kind = "node"; refs = [{"resource_id": r, "local_id": n, "entity_kind": "node"} for r, n in place.node_ids]
        else:
            kind = "element"; refs = [element_reference(key) for body in self.snapshot.bodies if body.name in issue.bodies for key in body.element_ids]
        return {**{key: self.snapshot.view.get(key) for key in ("document_id", "revision", "document_epoch", "projection_revision", "resource_revisions")}, "kind": kind, "refs": refs, "ids": [r["local_id"] for r in refs]}

    def show_location(self, *_args, zoom=False):
        issue = self.issue(); index = self.location_index()
        if issue is None or not self.current(): return
        self.place.setText(str(index + 1) if 0 <= index < len(issue.locations) else "")
        self._show_source(); viewport = self.owner.viewport; selection = self.selection()
        if viewport is not None and selection is not None:
            viewport.set_selection(selection)
            if zoom: viewport.fit_selection(selection)
        self._draw_markers(); self._buttons()

    def clear_markers(self):
        viewport = self.owner.viewport
        if viewport is not None:
            for actor in self._actors: viewport._renderer.RemoveActor(actor)
            if self._actors: viewport.render()
        self._actors = []; self._marker_key = None

    def _draw_markers(self):
        viewport = self.owner.viewport; issue = self.issue()
        if viewport is None or issue is None or not self.current() or not issue.locations: return
        from ..application.storage import require_memory
        marker_key = (self.report.fingerprint, issue.kind, issue.bodies)
        # Navigation updates only the current marker. The complete marker cloud
        # is reused rather than rebuilding every point on Previous/Next.
        if self._marker_key == marker_key and self._actors:
            at = self.location_index()
            if len(self._actors) > 1 and 0 <= at < len(issue.locations):
                poly = self._actors[1].GetMapper().GetInput()
                poly.GetPoints().SetPoint(0, issue.locations[at].xyz)
                poly.GetPoints().Modified(); poly.Modified(); viewport.render()
            return
        self.clear_markers()
        try:
            require_memory(len(issue.locations) * 128, label="Surface diagnostic marker rendering")
            from vtkmodules.vtkCommonCore import vtkPoints
            from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
            from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
            from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
            def actor(points, color, size):
                p = vtkPoints(); p.SetData(numpy_to_vtk(np.asarray(points, float), deep=True))
                cells = vtkCellArray(); n = len(points); cells.SetData(numpy_to_vtkIdTypeArray(np.arange(n + 1), deep=True), numpy_to_vtkIdTypeArray(np.arange(n), deep=True))
                poly = vtkPolyData(); poly.SetPoints(p); poly.SetVerts(cells)
                mapper = vtkPolyDataMapper(); mapper.SetInputData(poly)
                value = vtkActor(); value.SetMapper(mapper); value.GetProperty().SetColor(*color); value.GetProperty().SetPointSize(size); value.GetProperty().RenderPointsAsSpheresOn()
                viewport._renderer.AddActor(value); self._actors.append(value)
            actor([p.xyz for p in issue.locations], (1., .35, .15), 6)
            at = self.location_index()
            if 0 <= at < len(issue.locations): actor([issue.locations[at].xyz], (.1, 1., .4), 12)
            self._marker_key = marker_key
            viewport.render()
        except Exception as exc:
            self.clear_markers(); self.details.setText(self.details.text() + "\nMarker rendering unavailable; all locations remain navigable: " + str(exc))

    def repair(self):
        try:
            self.owner._ready()
            if not self.current(): raise ValueError("Recheck the current source before repairing")
            result = apply_orientation_repair(self.owner.session, self.snapshot, self.issue())
            self.owner.status.setText("Body winding repaired in one Undo operation. Rechecking the edited source…")
            self.recheck()
            return result
        except Exception as exc:
            self.owner.status.setText(str(exc)); return None

    def split(self, *, at_node=False):
        try:
            self.owner._ready()
            if not self.current(): raise ValueError('Recheck the current source before splitting')
            snapshot = self.snapshot
            selection_mode = self.owner.source.currentData() == 'selection'
            selected = tuple(element_key(cell) for cell in snapshot.view['cells'])
            result = apply_topology_repair(self.owner.session, snapshot, self.issue(), self.location_index(), at_node=at_node)
            if selection_mode:
                source = result['source_element']; new_ids = set(result['new_ids'])
                cells = self.owner.session.mesh_view()['cells']
                keys = set(selected) - {source}
                refs = [element_reference(element_key(cell)) for cell in cells
                        if element_key(cell) in keys or cell['id'] in new_ids]
                self.owner.session.select_references('element', refs)
            self.owner.status.setText('Source split in one Undo operation. Native dependency mappings retained; rechecking…')
            self.recheck()
            return result
        except Exception as exc:
            self.owner.status.setText(str(exc)); return None
