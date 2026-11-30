"""Native mesh generation, candidate inspection, adoption and mesh export."""

from __future__ import annotations
from dataclasses import dataclass
from collections import Counter
from uuid import uuid4
import numpy as np
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from ..reconstruction.native.quad import (
    QuadOptions,
    quad_face,
    smooth_mesh,
    element_metrics,
)
from ..reconstruction.native.tetra import quality_values as tetra_quality_values
from ..reconstruction.adoption import PROPERTY_FAMILIES_BY_DIMENSION
from .viewport import MeshViewport, ViewportInspectionBar, cell_part_key

_TRI = {"triangle", "triangle3", "tri3", "triangle 3"}
_QUAD = {"quad", "quad4", "shell4", "quadrilateral 4"}


@dataclass
class MeshCandidate:
    points: np.ndarray
    blocks: dict[str, np.ndarray]
    qualities: list[tuple[int, str, float]]
    stamp: tuple
    name: str
    diagnostic: str


def vertex_normals(points, triangles):
    normals = np.zeros_like(points)
    for t in triangles:
        a, b, c = points[t]
        cross = np.cross(b - a, c - a)
        for v in t:
            normals[v] += cross
    lengths = np.linalg.norm(normals, axis=1)
    normals /= np.maximum(lengths[:, None], 1e-300)
    normals[lengths <= 1e-300] = [0, 0, 1]
    return normals


def prepare_surface(view, *, part=None, selection=None):
    """Compact an explicit shell selection; never silently discard other types."""
    cells = list(view["cells"])
    if part is not None:
        cells = [c for c in cells if cell_part_key(c) == part]
    if selection is not None:
        refs = {
            (r["resource_id"], int(r.get("local_id", r.get("id"))))
            for r in selection.get("refs", [])
            if r.get("resource_id") is not None
        }
        ids = set(selection.get("ids", ()))
        cells = [
            c
            for c in cells
            if ((c.get("resource_id"), c["id"]) in refs if refs else c["id"] in ids)
        ]
    if not cells:
        raise ValueError("Choose a part or select shell elements first.")
    unsupported = [c for c in cells if c["type"].lower() not in _TRI | _QUAD]
    if unsupported:
        raise ValueError(
            "The source includes non-shell or higher-order elements. Choose a linear shell part."
        )
    used = sorted({v for c in cells for v in c["nodes"]})
    index = {v: i for i, v in enumerate(used)}
    coordinates = dict(zip(view["node_ids"], view["points"]))
    if any(len(view.get("node_resources", {}).get(v, ())) > 1 for v in used):
        raise ValueError("Source nodes have ambiguous definitions in multiple files.")
    xyz = np.array([coordinates[v] for v in used], np.float64)
    tri = []
    quads = []
    for c in cells:
        row = [index[v] for v in c["nodes"]]
        (tri if c["type"].lower() in _TRI else quads).append(row)
    return (
        xyz,
        np.asarray(tri, np.int32).reshape(-1, 3),
        np.asarray(quads, np.int32).reshape(-1, 4),
        used,
    )


def generate_candidate(
    source,
    mode,
    options,
    *,
    stamp,
    name,
    fixed_ids=(),
    locked_ids=(),
    node_sizes=None,
    tetra_options=None,
    tetra_surface=None,
):
    xyz, tri, quads, ids = source
    mapping = {v: i for i, v in enumerate(ids)}
    missing = set(fixed_ids) - mapping.keys()
    if missing:
        raise ValueError(
            f"Fixed node IDs are outside the source: {sorted(missing)[:8]}"
        )
    fixed = np.array([v in fixed_ids for v in ids], np.uint8)
    split = np.vstack((tri, quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]))
    normals = vertex_normals(xyz, split)
    edges = []
    for a, b in locked_ids:
        if a not in mapping or b not in mapping:
            raise ValueError("A preserved edge contains a node outside the source.")
        edges.append([mapping[a], mapping[b]])
    if mode == "tetra":
        from ..reconstruction.netgen_fill import fill_with_fallback

        fill_options = dict(tetra_options or {})
        if len(quads):
            fill_options["fast_enabled"] = False
        if tetra_surface is not None:
            split, masks = tetra_surface
            fill_options["masks"] = masks
        result = fill_with_fallback(xyz, split, **fill_options).require_success()
        points = result.points
        blocks = {"tetra": result.tetrahedra}
        diagnostic = result.message
        if result.diagnostics.get("fallback"):
            diagnostic = f"Fast fill refused: {result.diagnostics['fast_message']}. {diagnostic}"
        elif result.diagnostics.get("selection_reason"):
            diagnostic += f" Selection: {result.diagnostics['selection_reason']}."
        if result.diagnostics.get("engine") == "netgen":
            diagnostic += " Standard fill reports its resulting quality; the Fast fill gate does not apply."
        quality = [
            (i + 1, "tetra", float(value))
            for i, value in enumerate(tetra_quality_values(points, result.tetrahedra))
        ]
    elif mode == "smooth":
        counts = Counter(
            tuple(sorted((int(c[i]), int(c[(i + 1) % len(c)]))))
            for c in [*tri, *quads]
            for i in range(len(c))
        )
        for edge, count in counts.items():
            if count == 1:
                for v in edge:
                    fixed[v] = 1
        for edge in edges:
            if tuple(sorted(edge)) not in counts:
                raise ValueError("A preserved edge is absent from the source.")
            fixed[edge] = 1
        points = smooth_mesh(xyz, normals, tri, quads, fixed, options=options)
        blocks = {"triangle": tri, "quad": quads}
        diagnostic = "Mixed mesh smoothed; boundary and fixed nodes preserved."
        quality = []
    else:
        sizes = None
        if node_sizes is not None:
            sizes = np.full(len(xyz), options.target_size)
            if options.target_size <= 0:
                raise ValueError(
                    "Set a positive target size before adding local sizes."
                )
            for node, value in node_sizes.items():
                if node not in mapping:
                    raise ValueError(f"Local-size node {node} is outside the source.")
                sizes[mapping[node]] = value
        result = quad_face(
            xyz,
            normals,
            split,
            fixed,
            options=options,
            locked_edges=np.asarray(edges, np.int32).reshape(-1, 2),
            node_sizes=sizes,
        )
        points = result.xyz
        blocks = {"triangle": result.triangles, "quad": result.quads}
        diagnostic = result.diagnostic
        quality = []
    if mode != "tetra":
        faces = np.vstack(
            (
                blocks["triangle"],
                blocks["quad"][:, [0, 1, 2]],
                blocks["quad"][:, [0, 2, 3]],
            )
        )
        actual_normals = vertex_normals(points, faces)
        identifier = 1
        for family, cells in blocks.items():
            for cell in cells:
                quality.append(
                    (
                        identifier,
                        family,
                        float(
                            element_metrics(points[cell], actual_normals[cell])[
                                "quality"
                            ]
                        ),
                    )
                )
                identifier += 1
    if not quality:
        raise ValueError("The operation produced no elements.")
    return MeshCandidate(
        np.array(points, copy=True),
        {k: np.array(v, copy=True) for k, v in blocks.items() if len(v)},
        quality,
        stamp,
        name,
        diagnostic,
    )


class _TaskSignals(QObject):
    done = Signal(int, object, object)


class _GenerateTask(QRunnable):
    def __init__(self, token, function):
        super().__init__()
        self.token = token
        self.function = function
        self.signals = _TaskSignals()
        self.completed = __import__("threading").Event()

    def run(self):
        try:
            self.signals.done.emit(self.token, self.function(), None)
        except Exception as exc:
            self.signals.done.emit(self.token, None, str(exc))
        finally:
            self.completed.set()


from .native_lifecycle import NativeDialog

class MeshingDialog(NativeDialog):
    candidateReady = Signal(object)
    adopted = Signal(object)

    def __init__(self, host, *, enable_preview=True):
        super().__init__(host)
        self.host = host
        self.session = host.session
        self.candidate = None
        self._task = None
        self._jobs = set()
        self._token = 0
        self.setObjectName("nativeMeshingDialog")
        self.setWindowTitle("Native meshing")
        self.resize(1120, 780)
        self.length_unit = (
            self.session._model_resource(None).unit_context()["global"] or {}
        ).get("length", "mm")
        outer = QVBoxLayout(self)
        splitter = QSplitter()
        outer.addWidget(splitter, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        panel = QWidget()
        form = QFormLayout(panel)
        scroll.setWidget(panel)
        scroll.setMinimumWidth(330)
        splitter.addWidget(scroll)
        self.parameter_panel = panel
        self.source = QComboBox()
        self.source.addItem("All shell parts", None)
        self.source.addItem("Selected elements", "selection")
        view = self.session.mesh_view()
        parts = sorted(
            {cell_part_key(c) for c in view["cells"] if cell_part_key(c) is not None}
        )
        for part in parts:
            self.source.addItem(f"{part[1]} · {str(part[0])[:8]}", part)
        self.mode = QComboBox()
        self.mode.addItem("Generate quad surface", "quad")
        self.mode.addItem("Smooth existing tri / quad mesh", "smooth")
        self.mode.addItem("Fill closed surface with tetrahedra", "tetra")
        self.name = QLineEdit("Generated mesh")
        form.addRow("Source", self.source)
        form.addRow("Operation", self.mode)
        form.addRow("New part name", self.name)
        self.target_size = self._double(0, 1e12, 0, 6)
        form.addRow(f"Target size ({self.length_unit})", self.target_size)
        self.iterations = QSpinBox()
        self.iterations.setRange(0, 1000)
        self.iterations.setValue(8)
        form.addRow("Smoothing passes", self.iterations)
        self.front = QCheckBox("Advancing front")
        form.addRow("Quad construction", self.front)
        self.pair_angle = self._double(0, 90, 30)
        form.addRow("Minimum pair angle (°)", self.pair_angle)
        self.square_weight = self._double(0, 100, 2)
        form.addRow("Square preference", self.square_weight)
        self.relax_floor = self._double(-10, 2, 0.55)
        form.addRow("Relaxation floor", self.relax_floor)
        self.maxmin = self._double(0, 2, 0.55)
        form.addRow("Improve below quality", self.maxmin)
        self.resplit = self._double(0, 60, 35)
        form.addRow("Recut below angle (°)", self.resplit)
        self.recut = QCheckBox("Smooth after local recut")
        self.recut.setChecked(True)
        form.addRow(self.recut)
        self.fixed = QLineEdit()
        self.fixed.setPlaceholderText("Node IDs: 12, 24, 31")
        form.addRow("Fixed nodes", self.fixed)
        self.edges = QLineEdit()
        self.edges.setPlaceholderText("Node pairs: 12-24, 24-31")
        form.addRow("Preserved edges", self.edges)
        self.local_sizes = QLineEdit()
        self.local_sizes.setPlaceholderText("Node:size, e.g. 12:0.5, 24:1.2")
        form.addRow("Local target sizes", self.local_sizes)
        self.tetra_fast = QCheckBox("Try Fast fill; use Standard on refusal")
        self.tetra_fast.setChecked(True)
        self.tetra_fast.setToolTip("A positive interior size or a quad surface selects Standard fill directly.")
        form.addRow(self.tetra_fast)
        self.tetra_growth = self._double(1.05, 2., 1.3)
        form.addRow("Interior growth", self.tetra_growth)
        self.tetra_improve = QCheckBox("Improve interior tetrahedra")
        self.tetra_improve.setChecked(True)
        form.addRow(self.tetra_improve)
        self.tetra_fewer = QCheckBox("Fewer Standard improvement passes (3 instead of 10)")
        form.addRow(self.tetra_fewer)
        self.tetra_gate = QCheckBox("Apply Fast fill quality gate")
        self.tetra_gate.setChecked(True)
        form.addRow(self.tetra_gate)
        self.tetra_min = self._double(0, 1, 0.2)
        form.addRow("Fast fill minimum quality", self.tetra_min)
        self.material = QComboBox()
        self.property = QComboBox()
        form.addRow("Material for new part", self.material)
        form.addRow("Property for new part", self.property)
        self._native_ids = {}
        self._fill_references()
        right = QWidget()
        right_layout = QVBoxLayout(right)
        splitter.addWidget(right)
        splitter.setSizes([350, 770])
        self.preview_splitter = QSplitter(Qt.Vertical, right)
        self.preview_splitter.setChildrenCollapsible(False)
        right_layout.addWidget(self.preview_splitter, 1)
        preview_panel = QWidget(self.preview_splitter)
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        self.preview_splitter.addWidget(preview_panel)
        self.viewport = MeshViewport(preview_panel) if enable_preview else None
        if self.viewport is not None:
            self.viewport.setMinimumHeight(160)
            preview_layout.addWidget(ViewportInspectionBar(self.viewport, preview_panel))
            preview_layout.addWidget(self.viewport, 1)
        else:
            preview_layout.addWidget(QLabel("3D preview disabled for this host."))
        self.summary = QLabel(
            "Generate a candidate, inspect its quality, then adopt it as a new part."
        )
        self.summary.setWordWrap(True)
        preview_layout.addWidget(self.summary)
        from .reconstruction_quality import LazyRowsModel
        self.quality_table = QTableView()
        self.quality_model = LazyRowsModel(["Element", "Family", "Quality"], parent=self.quality_table)
        self.quality_table.setModel(self.quality_model)
        self.quality_table.setSortingEnabled(True)
        self.quality_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.quality_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.quality_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        from .reconstruction_tetra_diagnostics import TetraDiagnosticsPanel
        self.diagnostics = TetraDiagnosticsPanel(self)
        self.diagnostic_scroll = QScrollArea()
        self.diagnostic_scroll.setWidgetResizable(True)
        self.diagnostic_scroll.setWidget(self.diagnostics)
        self.details_tabs = QTabWidget()
        self.details_tabs.addTab(self.diagnostic_scroll, "Surface diagnostics")
        self.details_tabs.addTab(self.quality_table, "Generated mesh quality")
        self.details_tabs.currentChanged.connect(self._details_changed)
        self.preview_splitter.addWidget(self.details_tabs)
        self.preview_splitter.setSizes([320, 380])
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        outer.addWidget(self.progress)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        row = QHBoxLayout()
        outer.addLayout(row)
        self.generate_button = QPushButton("Generate candidate")
        self.discard_button = QPushButton("Discard candidate")
        self.export_button = QPushButton("Export mesh INCLUDE…")
        self.adopt_button = QPushButton("Adopt as new part")
        close = QPushButton("Close")
        for b in (
            self.generate_button,
            self.discard_button,
            self.export_button,
            self.adopt_button,
            close,
        ):
            row.addWidget(b)
        self.generate_button.clicked.connect(self.generate)
        self.discard_button.clicked.connect(self.discard)
        self.export_button.clicked.connect(self.export_dialog)
        self.adopt_button.clicked.connect(self.adopt)
        close.clicked.connect(self.close)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        for edit in (
            self.target_size,
            self.iterations,
            self.pair_angle,
            self.square_weight,
            self.relax_floor,
            self.maxmin,
            self.resplit,
            self.tetra_min,
        ):
            edit.valueChanged.connect(self._invalidate)
        self.tetra_growth.valueChanged.connect(self._invalidate)
        for edit in (self.front, self.recut, self.tetra_gate, self.tetra_fast, self.tetra_improve, self.tetra_fewer):
            edit.toggled.connect(self._invalidate)
        for edit in (self.fixed, self.edges, self.local_sizes, self.name):
            edit.textChanged.connect(self._invalidate)
        self.material.currentIndexChanged.connect(self._buttons)
        self.property.currentIndexChanged.connect(self._buttons)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.quality_table.selectionModel().selectionChanged.connect(self._highlight)
        if hasattr(host, "_sessionEvent"):
            host._sessionEvent.connect(self._model_changed)
        self._mode_changed()
        self._buttons()

    @staticmethod
    def _double(minimum, maximum, value, decimals=3):
        w = QDoubleSpinBox()
        w.setRange(minimum, maximum)
        w.setDecimals(decimals)
        w.setValue(value)
        return w

    def _fill_references(self):
        previous = (self.material.currentData(), self.property.currentData())
        self.material.clear()
        self.property.clear()
        solid = self.mode.currentData() == "tetra"
        for card in self.session.list_cards():
            words = card["keyword"].strip("/").split("/")
            label = f"{card['title'] or words[0]} [{card['keyword']}]"
            if not words[-1].isdigit():
                continue
            if words[0] == "MAT":
                self.material.addItem(label, card["id"])
                self._native_ids[card["id"]] = int(words[-1])
            if words[0] == "PROP" and words[1] in PROPERTY_FAMILIES_BY_DIMENSION[3 if solid else 2]:
                self.property.addItem(label, card["id"])
                self._native_ids[card["id"]] = int(words[-1])
        for box, old in zip((self.material, self.property), previous):
            index = box.findData(old)
            if index >= 0:
                box.setCurrentIndex(index)

    def _mode_changed(self, *_):
        solid = self.mode.currentData() == "tetra"
        smooth = self.mode.currentData() == "smooth"
        for widget in (
            self.front,
            self.pair_angle,
            self.resplit,
            self.recut,
            self.local_sizes,
        ):
            widget.setEnabled(not solid and not smooth)
        for widget in (
            self.square_weight,
            self.relax_floor,
            self.maxmin,
            self.fixed,
            self.edges,
        ):
            widget.setEnabled(not solid)
        for widget in (self.tetra_gate, self.tetra_min, self.tetra_fast, self.tetra_growth, self.tetra_improve, self.tetra_fewer):
            widget.setEnabled(solid)
        self._fill_references()
        self.details_tabs.setTabVisible(0, solid)
        self.details_tabs.setCurrentIndex(0 if solid else 1)
        self._source_changed()

    def _stamp(self):
        state = self.session.describe()
        return state["document_id"], state["revision"], state["document_epoch"]

    def _ready(self):
        if (
            getattr(self.host, "_busy", False)
            or self.host.file_edits.has_draft()
            or self.host.modeling.active
        ):
            raise ValueError("Finish the active model operation first.")

    def _options(self):
        return QuadOptions(
            use_qmorph=self.front.isChecked(),
            smooth_iters=self.iterations.value(),
            target_size=self.target_size.value(),
            sq_weight=self.square_weight.value(),
            relax_floor=self.relax_floor.value(),
            maxmin_below=self.maxmin.value(),
            pair_min_angle=self.pair_angle.value(),
            resplit_deg=self.resplit.value(),
            recut_smooth=self.recut.isChecked(),
        )

    def _details_changed(self, index):
        if index == 0 and self.diagnostics.current():
            self.diagnostics._show_source()
            self.diagnostics.show_location()
        elif index == 1 and self.candidate is not None:
            self._display()

    def _diagnostic_source_signature(self):
        source = self.source.currentData()
        selection = self.session.selection() if source == "selection" else {}
        refs = tuple(sorted(((r.get("resource_id"), r.get("local_id", r.get("id")), r.get("formulation")) for r in selection.get("refs", ())), key=str))
        return (source, selection.get("kind"), refs, tuple(selection.get("ids", ())))

    def _diagnostic_snapshot(self):
        from ..reconstruction.tetra_diagnostic_session import capture_surface
        source = self.source.currentData()
        selection = self.session.selection() if source == "selection" else None
        return capture_surface(self.session, part=None if source in (None, "selection") else source,
                               selection=selection, source_signature=self._diagnostic_source_signature())

    def _source_changed(self, *_):
        self.diagnostics.invalidate()
        self._invalidate()

    def _request(self):
        self._ready()
        source = self.source.currentData()
        selection = self.session.selection() if source == "selection" else None
        if selection is not None and selection["kind"] != "element":
            raise ValueError("Select elements in the model view first.")
        diagnostic_snapshot = None
        if self.mode.currentData() == "tetra":
            if not self.diagnostics.current():
                raise ValueError("Recheck the current source before volume meshing.")
            if not self.diagnostics.report.ready:
                raise ValueError("Resolve every blocking surface diagnostic before volume meshing.")
            diagnostic_snapshot = self.diagnostics.snapshot
            data = diagnostic_snapshot.source
        else:
            data = prepare_surface(
                self.session.mesh_view(),
                part=None if source in (None, "selection") else source,
                selection=selection,
            )
        fixed = {int(v) for v in self.fixed.text().replace(",", " ").split()}
        edges = [
            tuple(map(int, e.strip().split("-")))
            for e in self.edges.text().split(",")
            if e.strip()
        ]
        if any(len(e) != 2 for e in edges):
            raise ValueError("Preserved edges require two node IDs per pair.")
        sizes = {
            int(pair.split(":")[0]): float(pair.split(":")[1])
            for pair in self.local_sizes.text().split(",")
            if pair.strip()
        }
        mode = self.mode.currentData()
        options = self._options()
        stamp = self._stamp()
        name = self.name.text().strip() or "Generated mesh"
        tetra_options = dict(
            fast_enabled=self.tetra_fast.isChecked(),
            growth=self.tetra_growth.value(),
            improve=self.tetra_improve.isChecked(),
            fewer_passes=self.tetra_fewer.isChecked(),
            refine_h=self.target_size.value(),
            quality_passes=self.iterations.value() if self.tetra_improve.isChecked() else 0,
            minimum_quality=self.tetra_min.value(),
            quality_gate=self.tetra_gate.isChecked(),
        )
        return lambda: generate_candidate(
            data,
            mode,
            options,
            stamp=stamp,
            name=name,
            fixed_ids=fixed,
            locked_ids=edges,
            node_sizes=sizes or None,
            tetra_options=tetra_options,
            tetra_surface=diagnostic_snapshot.fill_boundary() if diagnostic_snapshot is not None else None,
        )

    def generate(self):
        if self._task is not None or self._jobs:
            return
        if self.mode.currentData() == "tetra" and not self.diagnostics.current():
            self.details_tabs.setCurrentIndex(0)
            self.diagnostics.recheck(continue_generate=True)
            return
        try:
            function = self._request()
        except Exception as exc:
            self.status.setText(str(exc))
            return
        self._invalidate()
        self._token += 1
        task = _GenerateTask(self._token, function)
        self._task = task
        task.signals.done.connect(self._generated)
        self.progress.show()
        self.parameter_panel.setEnabled(False)
        self.status.setText("Generating candidate…")
        self._buttons()
        QThreadPool.globalInstance().start(task)

    def generate_sync(self):
        """Same request path for automation and deterministic native Qt testing."""
        if self._task is not None or self._jobs:
            raise ValueError("Wait for or cancel the active operation before synchronous generation.")
        if self.mode.currentData() == "tetra" and not self.diagnostics.current():
            self.diagnostics.recheck_sync()
        candidate = self._request()()
        self._generated(self._token, candidate, None)
        return candidate

    def _generated(self, token, candidate, error):
        task = self._task
        if task is not None:
            if task.token != token:
                return
            if not task.completed.is_set():
                QTimer.singleShot(10, lambda: self._generated(token, candidate, error))
                return
        self._task = None
        self.progress.hide()
        self.parameter_panel.setEnabled(True)
        if token != self._token:
            self._buttons()
            return
        if error:
            self.status.setText(error)
            if self.mode.currentData() == "tetra":
                self.details_tabs.setCurrentIndex(0)
            self._buttons()
            return
        if candidate.stamp != self._stamp() or (self.mode.currentData() == "tetra" and not self.diagnostics.current()):
            self.status.setText(
                "The model changed during generation. Generate a fresh candidate."
            )
            self._buttons()
            return
        self.candidate = candidate
        self._candidate_uuid = str(uuid4())
        self._display()
        self.status.setText(
            "Candidate ready. Adoption adds a new part and one Undo entry."
        )
        self._buttons()
        self.candidateReady.emit(candidate)

    def _display(self):
        c = self.candidate
        assert c is not None
        minimum = min(q for _, _, q in c.qualities)
        counts = " · ".join(f"{len(v):,} {k}" for k, v in c.blocks.items())
        self.summary.setText(
            f"{len(c.points):,} nodes · {counts}\nMinimum quality {minimum:.6g}. Boundary and fixed nodes were retained. All elements are available in the sortable table.\n{c.diagnostic}"
        )
        self.quality_model.reset_rows(c.qualities, np.argsort([row[2] for row in c.qualities], kind="stable"))
        self.diagnostics.clear_markers()
        self.diagnostics._source_displayed = False
        blocked_signals = self.details_tabs.blockSignals(True)
        self.details_tabs.setCurrentIndex(1)
        self.details_tabs.blockSignals(blocked_signals)
        if self.viewport is not None:
            cells = []
            i = 1
            for family, block in c.blocks.items():
                for connectivity in block:
                    cells.append(
                        {
                            "id": i,
                            "type": family,
                            "nodes": [int(v) + 1 for v in connectivity],
                            "part_id": 1,
                            "resource_id": "candidate",
                        }
                    )
                    i += 1
            self.viewport.set_mesh(
                {
                    "document_id": self._candidate_uuid,
                    "document_epoch": 0,
                    "revision": 0,
                    "projection_revision": 0,
                    "points": c.points.tolist(),
                    "node_ids": list(range(1, len(c.points) + 1)),
                    "cells": cells,
                    "node_resources": {},
                    "resource_revisions": {"candidate": 0},
                }
            )

    def _highlight(self, *_):
        if self.viewport is None or self.candidate is None:
            return
        ids = [
            int(self.quality_model.rows[int(self.quality_model.order[row.row()])][0])
            for row in self.quality_table.selectionModel().selectedRows()
        ]
        self.viewport.set_selection(
            {
                "document_id": self._candidate_uuid,
                "document_epoch": 0,
                "revision": 0,
                "projection_revision": 0,
                "kind": "element",
                "ids": ids,
                "refs": [
                    {
                        "resource_id": "candidate",
                        "local_id": v,
                        "entity_kind": "element",
                    }
                    for v in ids
                ],
                "resource_revisions": {"candidate": 0},
            }
        )

    def _buttons(self):
        ready = (
            self.candidate is not None
            and self.candidate.stamp == self._stamp()
            and self._task is None and not self._jobs
            and (self.mode.currentData() != "tetra" or self.diagnostics.current())
        )
        blocked = self.mode.currentData() == "tetra" and self.diagnostics.current() and not self.diagnostics.report.ready
        self.generate_button.setEnabled(self._task is None and not self._jobs and not blocked)
        self.adopt_button.setEnabled(
            ready
            and bool(self.material.currentData())
            and bool(self.property.currentData())
        )
        self.export_button.setEnabled(
            ready
            and bool(self.material.currentData())
            and bool(self.property.currentData())
        )
        self.discard_button.setEnabled(
            self.candidate is not None or self._task is not None
        )
        self.diagnostics._buttons()

    def _invalidate(self, *_):
        self.candidate = None
        self.quality_model.reset_rows(())
        self.summary.setText(
            "Parameters changed. Generate a candidate to inspect the result."
        )
        self._buttons()

    def discard(self):
        self._token += 1
        self._invalidate()
        self.status.setText("Candidate discarded; the document is unchanged.")
        if self.viewport is not None:
            self.viewport.set_mesh(
                {
                    "document_id": str(uuid4()),
                    "document_epoch": 0,
                    "revision": 0,
                    "projection_revision": 0,
                    "points": [],
                    "node_ids": [],
                    "cells": [],
                }
            )

    def _model_changed(self, *_):
        if self.diagnostics.snapshot is not None and (self.diagnostics.snapshot.stamp != self._stamp() or self.diagnostics.snapshot.source_signature != self._diagnostic_source_signature()):
            self.diagnostics.invalidate()
            self._invalidate()
        if self.candidate is not None and self.candidate.stamp != self._stamp():
            self.status.setText(
                "The model changed. Regenerate before adoption or export."
            )
        self._buttons()

    def adopt(self):
        try:
            self._ready()
            c = self.candidate
            if c is None or c.stamp != self._stamp():
                raise ValueError("Generate a current candidate first.")
            from ..reconstruction.adoption import adopt_generated_mesh

            result = adopt_generated_mesh(
                self.session,
                c.points,
                c.blocks,
                length_unit=self.length_unit,
                material_id=self.material.currentData(),
                property_id=self.property.currentData(),
                name=c.name,
                expected_revision=c.stamp[1],
            )
            self.candidate = None
            self._buttons()
            self.host.refresh_document(rebuild_viewport=True)
            self.status.setText(
                f'Adopted part {result["part_id"]}. Undo restores the previous document.'
            )
            self.adopted.emit(result)
            return result
        except Exception as exc:
            self.status.setText(str(exc))
            return None

    def export_to(self, path):
        c = self.candidate
        if c is None or c.stamp != self._stamp():
            raise ValueError("Generate a current candidate first.")
        from ..reconstruction.adoption import write_generated_rad

        result = write_generated_rad(
            path,
            c.points,
            c.blocks,
            material_id=self._native_ids[self.material.currentData()],
            property_id=self._native_ids[self.property.currentData()],
            name=c.name,
        )
        self.status.setText(
            f"Exported mesh INCLUDE: {result}. Material and property definitions remain in the parent deck."
        )
        return result

    def export_dialog(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export mesh INCLUDE", "", "Radioss mesh (*.rad)"
        )
        if path:
            try:
                self.export_to(path)
            except Exception as exc:
                self.status.setText(str(exc))

    def closeEvent(self, event):
        self._token += 1
        super().closeEvent(event)


def install_meshing_action(host):
    host.native_meshing_dialog = None

    def open_dialog():
        if not host.session.describe().get("document_id"):
            return
        if host.native_meshing_dialog is None:
            dialog = MeshingDialog(host)
            host.native_meshing_dialog = dialog
            dialog.finished.connect(
                lambda: setattr(host, "native_meshing_dialog", None)
            )
            dialog.finished.connect(dialog.deleteLater)
            dialog.show()
        host.native_meshing_dialog.raise_()
        host.native_meshing_dialog.activateWindow()

    action = QAction("Native surface / tetra meshing…", host)
    action.setObjectName("reconstruction.meshing")
    action.triggered.connect(open_dialog)
    host.command_menus["Mesh"].addAction(action)
    host.native_meshing_action = action
