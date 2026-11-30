"""Document and mesh-preview quality inspection with lazy, unbounded rows."""

from __future__ import annotations

from threading import Event
import numpy as np
from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QObject,
    QRunnable,
    QThreadPool,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtGui import QAction, QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)
from .native_lifecycle import NativeDialog
from .viewport import MeshViewport, ViewportInspectionBar
from ..reconstruction.quality import (
    BANDS,
    COLORS,
    LABELS,
    SURFACE_LIMITS,
    VOLUME_LIMITS,
    FallbackMaterial,
    capture_quality,
    evaluate_quality,
    summary,
)


class LazyRowsModel(QAbstractTableModel):
    """Allocate row references, never one Qt item per cell; sorting is stable."""

    def __init__(self, headers, rows=(), parent=None):
        super().__init__(parent)
        self.headers = tuple(headers)
        self.rows = rows
        self.order = np.arange(len(rows))

    def reset_rows(self, rows, order=None):
        self.beginResetModel()
        self.rows = rows
        self.order = (
            np.arange(len(rows)) if order is None else np.asarray(order, dtype=np.int64)
        )
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.order)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return (
                self.headers[section]
                if orientation == Qt.Horizontal
                else str(section + 1)
            )

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            value = self.rows[int(self.order[index.row()])][index.column()]
            if isinstance(value, (float, np.floating)):
                return f"{value:.8g}" if np.isfinite(value) else "Undefined"
            return str(value)

    def sort(self, column, order=Qt.AscendingOrder):
        self.layoutAboutToBeChanged.emit()
        values = [self.rows[int(i)][column] for i in self.order]
        permutation = sorted(
            range(len(values)),
            key=lambda i: (
                (0, float(values[i]))
                if isinstance(values[i], (int, float, np.number))
                and np.isfinite(values[i])
                else (1, str(values[i]))
            ),
            reverse=order == Qt.DescendingOrder,
        )
        self.order = self.order[permutation]
        self.layoutChanged.emit()


class QualityRows:
    def __init__(self, result, key, target):
        self.result = result
        self.key = key
        self.bands = result.metric_band(key, target)

    def __len__(self):
        return len(self.result.cells)

    def __getitem__(self, row):
        cell = self.result.cells[row]
        band = int(self.bands[row])
        value = (
            int(self.result.overall[row])
            if self.key == "overall"
            else self.result.values[self.key][row]
        )
        return (
            cell["id"],
            cell["type"],
            cell.get("part_id") or "—",
            value,
            BANDS[band] if band < 6 else "Not applicable",
            self.result.material_notes[row],
            cell.get("resource_id", ""),
        )


class Histogram(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.counts = np.zeros(6, np.int64)
        self.setMinimumHeight(130)

    def set_counts(self, counts):
        self.counts = np.asarray(counts)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        width = self.width() / 6
        maximum = max(1, int(self.counts.max()))
        total = int(self.counts.sum())
        for i, count in enumerate(self.counts):
            height = int((self.height() - 48) * count / maximum)
            x = int(i * width + 5)
            painter.fillRect(
                x,
                self.height() - height - 38,
                max(1, int(width - 10)),
                height,
                QColor(*map(int, COLORS[i])),
            )
            painter.setPen(self.palette().text().color())
            painter.drawText(x, self.height() - 23, f"{BANDS[i]} {int(count):,}")
            painter.drawText(
                x, self.height() - 7, f"{100*count/total:.1f}%" if total else "0%"
            )


class QualityViewport(MeshViewport):
    def __init__(self, *args, **kwargs):
        self.quality_colors = None
        super().__init__(*args, **kwargs)

    def _compute_active_colors(self):
        if self.quality_colors is not None and self._buffers is not None:
            rows = self._buffers.get("cell_indices")
            if rows is not None:
                return np.ascontiguousarray(self.quality_colors[rows])
            return np.ascontiguousarray(self.quality_colors)
        return super()._compute_active_colors()


class _Signals(QObject):
    finished = Signal(object, object)
    progress = Signal(int, int)


class _Task(QRunnable):
    def __init__(self, snapshot):
        super().__init__()
        self.snapshot = snapshot
        self.signals = _Signals()
        self.cancelled = Event()
        self.completed = Event()

    def run(self):
        try:
            result = evaluate_quality(
                self.snapshot,
                cancelled=self.cancelled.is_set,
                progress=self.signals.progress.emit,
            )
            self.signals.finished.emit(self, result)
        except Exception as exc:
            self.signals.finished.emit(self, exc)
        finally:
            self.completed.set()


class QualityDialog(NativeDialog):
    sessionEvent = Signal(object)

    def __init__(self, host, *, enable_preview=True, auto_start=True):
        super().__init__(host)
        self.host = host
        self.session = host.session
        self.result = None
        self._jobs = []
        self._tag = 0
        self._display_revision = 0
        self._cad_hidden = []
        self._fallback = FallbackMaterial()
        self._changing = False
        self.setWindowTitle("Mesh quality")
        self.setObjectName("reconstructionQualityDialog")
        self.resize(1250, 900)
        outer = QVBoxLayout(self)
        controls = QHBoxLayout()
        outer.addLayout(controls)
        self.dimension = QComboBox()
        self.dimension.addItem("2D · live after edits", 2)
        self.dimension.addItem("3D · manual refresh", 3)
        self.metric_combo = QComboBox()
        self.refresh_button = QPushButton("Refresh")
        self.cancel_button = QPushButton("Cancel computation")
        self.cancel_button.setEnabled(False)
        for w in (
            self.dimension,
            self.metric_combo,
            self.refresh_button,
            self.cancel_button,
        ):
            controls.addWidget(w)
        self.source_label = QLabel()
        self.source_label.setWordWrap(True)
        outer.addWidget(self.source_label)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        outer.addWidget(self.summary)
        self.histogram = Histogram()
        outer.addWidget(self.histogram)
        splitter = QSplitter()
        outer.addWidget(splitter, 1)
        left = QWidget()
        layout = QVBoxLayout(left)
        splitter.addWidget(left)
        self.viewport = QualityViewport(self) if enable_preview else None
        if self.viewport is not None:
            inspection = ViewportInspectionBar(self.viewport, self)
            # This view owns a metric palette; part/family palette buttons would
            # misrepresent what is displayed. Keep the real section controls.
            inspection.color_label.hide()
            inspection._divider.hide()
            for button in inspection.color_buttons.values():
                button.hide()
            layout.addWidget(inspection)
            layout.addWidget(self.viewport, 1)
        self.table = QTableView()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setSortingEnabled(True)
        self.model = LazyRowsModel(
            [
                "Element",
                "Family",
                "Part",
                "Value",
                "Band",
                "Material / estimate",
                "Source",
            ],
            parent=self.table,
        )
        self.table.setModel(self.model)
        layout.addWidget(self.table, 1)
        panel = QWidget()
        form = QFormLayout(panel)
        splitter.addWidget(panel)
        panel.setMaximumWidth(360)
        self.filter_enabled = QCheckBox("Show only values within range")
        form.addRow(self.filter_enabled)
        self.range_low = QLineEdit()
        self.range_high = QLineEdit()
        self.low_slider = QSlider(Qt.Horizontal)
        self.high_slider = QSlider(Qt.Horizontal)
        for slider in (self.low_slider, self.high_slider):
            slider.setRange(0, 10000)
        form.addRow("Minimum (inclusive)", self.range_low)
        form.addRow(self.low_slider)
        form.addRow("Maximum (inclusive)", self.range_high)
        form.addRow(self.high_slider)
        self.worst_button = QPushButton("Focus worst element")
        self.top_button = QPushButton("Focus 10 smallest timesteps")
        form.addRow(self.worst_button)
        form.addRow(self.top_button)
        self.target = QLineEdit()
        self.target.setPlaceholderText("Unset")
        self.target_label = QLabel("Target timestep")
        form.addRow(self.target_label, self.target)
        self.mass = QLabel()
        self.mass.setWordWrap(True)
        form.addRow(self.mass)
        fallback = QGroupBox("Panel fallback · no model cards created")
        f = QFormLayout(fallback)
        self.fallback_fields = {}
        for name, label, value in [
            ("density", "Density (kg/m³)", 7850),
            ("modulus", "Young modulus (MPa)", 210000),
            ("poisson", "Poisson ratio", 0.3),
            ("thickness", "Shell thickness (mm)", 1),
        ]:
            edit = QLineEdit(str(value))
            self.fallback_fields[name] = edit
            f.addRow(label, edit)
            edit.editingFinished.connect(self._fallback_changed)
        form.addRow(fallback)
        self.unit_note = QLabel()
        self.unit_note.setWordWrap(True)
        form.addRow(self.unit_note)
        self.status = QLabel()
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self.refresh)
        self.dimension.currentIndexChanged.connect(self._dimension_changed)
        self.metric_combo.currentIndexChanged.connect(self._metric_changed)
        self.refresh_button.clicked.connect(self.refresh)
        self.cancel_button.clicked.connect(self.cancel)
        self.filter_enabled.toggled.connect(self._display)
        self.range_low.editingFinished.connect(self._display)
        self.range_high.editingFinished.connect(self._display)
        self.low_slider.valueChanged.connect(lambda: self._slider_changed(True))
        self.high_slider.valueChanged.connect(lambda: self._slider_changed(False))
        self.target.editingFinished.connect(self._display)
        self.worst_button.clicked.connect(self.focus_worst)
        self.top_button.clicked.connect(self.focus_top_ten)
        self.table.selectionModel().selectionChanged.connect(self._table_selection)
        self.sessionEvent.connect(self._session_event)
        self._unsubscribe = self.session.subscribe(self.sessionEvent.emit)
        self.finished.connect(self._release)
        self._populate_metrics()
        self._hide_cad()
        candidate = getattr(
            getattr(host, "native_meshing_dialog", None), "candidate", None
        )
        if candidate is not None and any(
            k in candidate.blocks for k in ("tetra", "tetra10", "pyramid", "pyramid5")
        ):
            self.dimension.setCurrentIndex(1)
        if auto_start:
            QTimer.singleShot(0, self.refresh)

    def _hide_cad(self):
        dialog = getattr(self.host, "reconstruction_cad_document_dialog", None)
        viewport = getattr(dialog, "viewport", None)
        if viewport is not None:
            actors = viewport._renderer.GetActors()
            actors.InitTraversal()
            for _ in range(actors.GetNumberOfItems()):
                actor = actors.GetNextActor()
                self._cad_hidden.append((viewport, actor, bool(actor.GetVisibility())))
                actor.SetVisibility(False)
            viewport.render()

    def _release(self, *args):
        self._unsubscribe()
        self._debounce.stop()
        for viewport, actor, visible in self._cad_hidden:
            try:
                if viewport._renderer.HasViewProp(actor):
                    actor.SetVisibility(visible)
                    viewport.render()
            except RuntimeError:
                pass
        self._cad_hidden = []

    def _stamp(self):
        v = self.session.mesh_view()
        return (
            self.session.document.id,
            self.session.document.revision,
            v["projection_revision"],
        )

    def _populate_metrics(self):
        self._changing = True
        self.metric_combo.clear()
        keys = (
            ["overall"] + list(SURFACE_LIMITS) + ["min_edge", "dt"]
            if self.dimension.currentData() == 2
            else ["overall", "volume"] + list(VOLUME_LIMITS) + ["dt"]
        )
        for key in keys:
            self.metric_combo.addItem(LABELS[key], key)
        self._changing = False

    def _dimension_changed(self, *args):
        self._populate_metrics()
        self.refresh()

    def _snapshot(self):
        preview = None
        material_id = property_id = None
        if self.dimension.currentData() == 3:
            candidate = getattr(
                getattr(self.host, "native_meshing_dialog", None), "candidate", None
            )
            if candidate is not None and any(
                k in candidate.blocks
                for k in ("tetra", "tetra10", "pyramid", "pyramid5")
            ):
                current = self.session.describe()
                if getattr(candidate, "stamp", None) != (
                    current["document_id"],
                    current["revision"],
                    current["document_epoch"],
                ):
                    raise ValueError(
                        "Volume preview is stale. Generate it again before quality inspection."
                    )
                preview = candidate
                dialog = getattr(self.host, "native_meshing_dialog", None)
                material = getattr(dialog, "material", None)
                prop = getattr(dialog, "property", None)
                material_id = material.currentData() if material is not None else None
                property_id = prop.currentData() if prop is not None else None
        return capture_quality(
            self.session,
            self.dimension.currentData(),
            fallback=self._fallback,
            preview=preview,
            preview_material_id=material_id,
            preview_property_id=property_id,
        )

    def refresh(self):
        if getattr(self, "_native_close_requested", False):
            return
        self.cancel()
        self._tag += 1
        try:
            snapshot = self._snapshot()
        except Exception as exc:
            self._fail(str(exc))
            return
        task = _Task(snapshot)
        task.tag = self._tag
        self._jobs.append(task)
        task.signals.finished.connect(self._ready)
        task.signals.progress.connect(
            lambda done, total, owner=task: self._progress(owner, done, total)
        )
        self.cancel_button.setEnabled(True)
        self.status.setText("Computing quality…")
        QThreadPool.globalInstance().start(task)

    def refresh_sync(self):
        self.cancel()
        self._tag += 1
        snapshot = self._snapshot()
        result = evaluate_quality(snapshot)
        self._accept(result)
        return result

    def cancel(self):
        self._tag += 1
        if self._jobs:
            self.status.setText("Quality computation cancelled.")
        for task in self._jobs:
            task.cancelled.set()

    def _progress(self, task, done, total):
        if (
            task.tag == self._tag
            and not task.cancelled.is_set()
            and not getattr(self, "_native_close_requested", False)
        ):
            self.status.setText(f"Computing quality: {done:,} / {total:,}")

    def _ready(self, task, result):
        if task in self._jobs:
            self._jobs.remove(task)
        self.cancel_button.setEnabled(bool(self._jobs))
        if (
            task.cancelled.is_set()
            or task.tag != self._tag
            or getattr(self, "_native_close_requested", False)
        ):
            return
        if isinstance(result, Exception):
            self._fail(str(result))
            return
        if result.snapshot.stamp != self._stamp():
            self.status.setText(
                "Model changed during computation. Refresh the quality result."
            )
            return
        self._accept(result)

    def _fail(self, message):
        self.result = None
        self.model.reset_rows(())
        self.histogram.set_counts(np.zeros(6, dtype=int))
        self.summary.setText("No valid quality result.")
        self.source_label.setText("Not evaluated")
        self.mass.clear()
        self.status.setText(message)
        if self.viewport is not None:
            self._display_revision += 1
            self.viewport.quality_colors = np.empty((0, 3), dtype=np.uint8)
            self.viewport.set_mesh(
                dict(
                    document_id="quality-empty",
                    document_epoch=self._display_revision,
                    projection_revision=self._display_revision,
                    points=[],
                    node_ids=[],
                    cells=[],
                    node_resources={},
                ),
                reset_camera=False,
            )

    def _accept(self, result):
        if (
            self.result is not None
            and self.result.snapshot.units.time_name != result.snapshot.units.time_name
        ):
            self.target.clear()
        self.result = result
        for key, label in (
            ("dt", f"Element timestep ({result.snapshot.units.time_name})"),
            ("volume", f"Signed volume ({result.snapshot.units.length_name}³)"),
        ):
            index = self.metric_combo.findData(key)
            if index >= 0:
                self.metric_combo.setItemText(index, label)

        self.source_label.setText(
            f"{result.snapshot.source} · {result.snapshot.dimension}D · {len(result.cells):,} elements"
            + (
                " · omitted unsupported families: " + str(result.excluded)
                if result.excluded
                else ""
            )
        )
        self.unit_note.setText(
            "Input units: "
            + result.snapshot.units.label()
            + ".\n"
            + "\n".join(result.snapshot.notes)
            + "\nElement timestep estimates can differ with shell formulation or Engine controls. Target mass uses element timestep; nodal mass scaling can differ."
        )
        self.target_label.setText(
            f"Target timestep ({result.snapshot.units.time_name})"
        )
        self._metric_changed()
        self.status.setText(
            "2D refreshes after model edits."
            if result.snapshot.dimension == 2
            else "3D result captured. Press Refresh after mesh edits."
        )

    def _session_event(self, event):
        if event.get("kind") in ("selection", "active_object"):
            return
        if self.dimension.currentData() == 2:
            self._debounce.start()
        else:
            self.status.setText(
                "Model changed: 3D quality is out of date. Press Refresh."
            )

    def _fallback_changed(self):
        try:
            material = FallbackMaterial(
                **{k: float(v.text()) for k, v in self.fallback_fields.items()}
            )
        except Exception as exc:
            self.status.setText(f"{exc} Previous panel values retained.")
            for key, edit in self.fallback_fields.items():
                edit.setText(str(getattr(self._fallback, key)))
            return
        if material != self._fallback:
            self._fallback = material
            self.refresh()

    def _target(self):
        text = self.target.text().strip()
        if not text:
            return None
        value = float(text)
        if not np.isfinite(value) or value <= 0:
            raise ValueError("Target timestep must be positive and finite, or blank.")
        return value

    def _metric_changed(self, *args):
        if self._changing or self.result is None:
            return
        key = self.metric_combo.currentData()
        values = self.result.overall if key == "overall" else self.result.values[key]
        finite = values[np.isfinite(values)]
        self._extent = (
            (float(finite.min()), float(finite.max())) if len(finite) else (0.0, 1.0)
        )
        self._changing = True
        self.range_low.setText(f"{self._extent[0]:.16g}")
        self.range_high.setText(f"{self._extent[1]:.16g}")
        self.low_slider.setValue(0)
        self.high_slider.setValue(10000)
        self._changing = False
        self._display()

    def _slider_changed(self, low):
        if self._changing or self.result is None:
            return
        a, b = self._extent
        slider = self.low_slider if low else self.high_slider
        edit = self.range_low if low else self.range_high
        edit.setText(f"{a+(b-a)*slider.value()/10000:.16g}")
        self._display()

    def _display(self, *args):
        if self._changing or self.result is None:
            return
        result = self.result
        key = self.metric_combo.currentData()
        try:
            target = self._target()
            lo = hi = None
            if self.filter_enabled.isChecked():
                lo, hi = float(self.range_low.text()), float(self.range_high.text())
                if not np.isfinite([lo, hi]).all() or lo > hi:
                    raise ValueError(
                        "Range endpoints must be finite and minimum <= maximum."
                    )
            order = result.rows(key, lo, hi)
            bands = result.metric_band(key, target)
            self.model.reset_rows(QualityRows(result, key, target), order)
            self.histogram.set_counts(result.histogram(key, target))
            info = summary(result.overall)
            self.summary.setText(
                f"QI {info['quality_index']:.2f} · pass {info['pass_rate']:.1f}% · fails {info['fails']:,} · {info['status']} · shown {len(order):,}/{len(result.cells):,}"
            )
            mass = (
                result.target_report(target) if result.snapshot.dimension == 3 else None
            )
            if mass and target is not None:
                self.mass.setText(
                    f"Below target: {mass['count']:,}\nMinimum timestep element: {result.cells[mass['minimum_row']]['id'] if mass['minimum_row'] is not None else 'none'}\nEstimated added mass: {mass['extra_mass']:.8g} {mass['mass_unit']} ({mass['mass_added_percent']:.3g}%)\nInvalid volumes excluded: {mass['excluded_mass_count']:,}"
                )
            else:
                self.mass.setText(
                    "No target set; no timestep pass/fail bands."
                    if result.snapshot.dimension == 3
                    else "Shortest edge is informational. Timestep is excluded from geometric QI."
                )
            if self.viewport is not None:
                self._display_revision += 1
                view = dict(result.snapshot.view)
                view["cells"] = [result.cells[int(i)] for i in order]
                view["projection_revision"] = self._display_revision
                view["document_id"] = "quality-" + str(result.snapshot.stamp[0])
                self._view = view
                self.viewport.quality_colors = COLORS[bands[order]]
                self.viewport.set_mesh(view, reset_camera=self._display_revision == 1)
        except Exception as exc:
            self.status.setText(str(exc))

    def _focus(self, rows):
        rows = list(rows)
        if not rows:
            self.status.setText("No applicable elements.")
            return
        # Navigation reveals its explicit target by clearing a previous range.
        visible = set(map(int, self.model.order))
        if any(int(row) not in visible for row in rows):
            self.filter_enabled.setChecked(False)
        if self.viewport is not None:
            cells = [self.result.cells[int(i)] for i in rows]
            selection = {
                k: self._view.get(k)
                for k in (
                    "document_id",
                    "document_epoch",
                    "revision",
                    "projection_revision",
                    "resource_revisions",
                )
            }
            selection.update(
                kind="element",
                ids=[c["id"] for c in cells],
                refs=[
                    {
                        "resource_id": c.get("resource_id"),
                        "native_scope": c.get("native_scope"),
                        "local_id": c["id"],
                        "entity_kind": "element",
                        "formulation": c.get("formulation"),
                    }
                    for c in cells
                ],
            )
            self.viewport.set_selection(selection)
            self.viewport.fit_selection(selection)
        self.status.setText(
            "Focused elements: "
            + ", ".join(str(self.result.cells[int(i)]["id"]) for i in rows)
        )

    def focus_worst(self):
        if self.result is None:
            return
        key = self.metric_combo.currentData()
        rows = self.result.rows(key)
        app = (
            np.ones(len(self.result.cells), bool)
            if key == "overall"
            else self.result.applicable[key]
        )
        self._focus([i for i in rows if app[i]][:1])

    def focus_top_ten(self):
        if self.result is None:
            return
        v = self.result.values["dt"]
        rows = self.result.rows("dt")
        self._focus(
            [
                i
                for i in rows
                if self.result.applicable["dt"][i] and np.isfinite(v[i]) and v[i] > 0
            ][:10]
        )

    def _table_selection(self, *args):
        if self.result is None:
            return
        self._focus(
            [
                int(self.model.order[i.row()])
                for i in self.table.selectionModel().selectedRows()
            ]
        )


def install_quality_action(host):
    host.reconstruction_quality_dialog = None

    def show():
        dialog = host.reconstruction_quality_dialog
        if dialog is None:
            dialog = QualityDialog(host)
            host.reconstruction_quality_dialog = dialog
            dialog.finished.connect(
                lambda: setattr(host, "reconstruction_quality_dialog", None)
            )
            dialog.finished.connect(dialog.deleteLater)
        dialog.show()
        dialog.raise_()
        return dialog

    menu = host.command_menus.get("Mesh")
    if menu is None:
        menu = host.menuBar().addMenu("Mesh")
        host.command_menus["Mesh"] = menu
    action = QAction("Mesh quality…", host)
    action.triggered.connect(show)
    menu.addAction(action)
    host.reconstruction_quality_action = action
    return action
