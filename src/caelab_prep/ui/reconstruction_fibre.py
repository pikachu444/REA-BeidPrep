"""Fibre calibration, spatial mapping, preview and separate solver-copy export."""

from pathlib import Path
from copy import deepcopy
from threading import Event
import json
import tempfile
import numpy as np
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, QAbstractTableModel, QModelIndex, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTableView,
    QVBoxLayout,
    QWidget,
    QPlainTextEdit,
)
from ..reconstruction.fibre import Orthotropy, StressStrain
from ..reconstruction.fibre.calibration import MATRICES, CalibrationRequest, calibrate
from ..reconstruction.fibre.moldflow import read_pat, read_orientation_xml
from ..reconstruction.fibre.mapping import map_part, LayeredWall, SolidGeometry
from ..reconstruction.fibre.tensors import matrices_from_moldflow, fibre_segments
from ..reconstruction.fibre.workflow import solid_part, WorkflowStamp
from ..reconstruction.fibre.storage import (
    MaterialLibrary,
    store_project_workflow,
    load_project_workflow,
)
from ..reconstruction.fibre.export import export_fibre_model
from ..reconstruction.fibre.process import read_analysis_log, read_weld_lines


class MappingTableModel(QAbstractTableModel):
    """All element rows backed directly by the mapping arrays."""
    headers = ("Element", "Status", "Source element", "Reason")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mapping = None

    def set_mapping(self, mapping):
        self.beginResetModel()
        self.mapping = mapping
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() or self.mapping is None else len(self.mapping.element_ids)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 4

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or role != Qt.DisplayRole or self.mapping is None:
            return None
        columns = (self.mapping.element_ids, self.mapping.status,
                   self.mapping.source_ids, self.mapping.reasons)
        return str(columns[index.column()][index.row()])

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return self.headers[section] if orientation == Qt.Horizontal else section + 1


def _combo(items, placeholder=None):
    box = QComboBox()
    if placeholder is not None:
        box.addItem(placeholder, "")
    for item in items:
        box.addItem(str(item), item)
    return box


def _number(value, minimum, maximum, decimals=3):
    box = QDoubleSpinBox()
    box.setDecimals(decimals)
    box.setRange(minimum, maximum)
    box.setValue(value)
    return box


class _Signals(QObject):
    done = Signal(int, str, object)
    failed = Signal(int, str)
    progress = Signal(int, object)


class _Work(QRunnable):
    def __init__(self, tag, kind, function, *, with_job=False):
        super().__init__()
        self.tag = tag
        self.kind = kind
        self.function = function
        self.with_job = with_job
        self.cancelled = Event()
        self.signals = _Signals()
        self.completed = Event()

    def run(self):
        try:
            result = self.function(self) if self.with_job else self.function()
            self.signals.done.emit(self.tag, self.kind, result)
        except Exception as e:
            self.signals.failed.emit(self.tag, str(e))
        finally:
            self.completed.set()


class FibrePreview(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        import vtk
        from .reconstruction_results import _vtk_interactor

        self.vtk = vtk
        self.widget = _vtk_interactor(self)
        self.mesh = None
        self.mapping = None
        self.weld = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.widget)
        self.renderer = vtk.vtkRenderer()
        self.renderer.SetBackground(0.92, 0.95, 0.98)
        self.widget.GetRenderWindow().AddRenderer(self.renderer)
        self.widget.Initialize()

    def _lines(self, segments, color, width=2):
        if not len(segments):
            return
        from vtkmodules.util.numpy_support import numpy_to_vtk

        vtk = self.vtk
        points = vtk.vtkPoints()
        points.SetData(
            numpy_to_vtk(np.ascontiguousarray(segments.reshape(-1, 3)), deep=True)
        )
        cells = vtk.vtkCellArray()
        for i in range(len(segments)):
            cells.InsertNextCell(2)
            cells.InsertCellPoint(2 * i)
            cells.InsertCellPoint(2 * i + 1)
        data = vtk.vtkPolyData()
        data.SetPoints(points)
        data.SetLines(cells)
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputData(data)
        actor = vtk.vtkActor()
        actor.SetMapper(mapper)
        actor.GetProperty().SetColor(*color)
        actor.GetProperty().SetLineWidth(width)
        self.renderer.AddActor(actor)

    def display(self, mesh, mapping=None, *, scale=1.0, density=1.0, weld=None):
        from vtkmodules.util.numpy_support import numpy_to_vtk

        vtk = self.vtk
        self.renderer.RemoveAllViewProps()
        self.mesh = mesh
        self.mapping = mapping
        self.weld = weld
        if mesh is not None:
            points = vtk.vtkPoints()
            points.SetData(numpy_to_vtk(mesh.coordinates("mm"), deep=True))
            grid = vtk.vtkUnstructuredGrid()
            grid.SetPoints(points)
            for family, conn in zip(mesh.families, mesh.connectivity):
                ids = vtk.vtkIdList()
                if family == "tetra10":
                    conn = (*conn[:8], conn[9], conn[8])
                for n in conn:
                    ids.InsertNextId(n)
                grid.InsertNextCell(
                    {"tetra": 10, "tetra10": 24, "hexahedron": 12}[family], ids
                )
            mapper = vtk.vtkDataSetMapper()
            mapper.SetInputData(grid)
            actor = vtk.vtkActor()
            actor.SetMapper(mapper)
            actor.GetProperty().SetColor(0.43, 0.57, 0.68)
            actor.GetProperty().SetOpacity(0.16)
            actor.GetProperty().EdgeVisibilityOn()
            self.renderer.AddActor(actor)
            if mapping is not None:
                # NumPy 2 removed ndarray.ptp; the explicit reduction also
                # makes the glyph length's bounding-box convention visible.
                lengths = [
                    np.linalg.norm(np.ptp(mesh.coordinates("mm")[list(c)], axis=0))
                    for c in mesh.connectivity
                ]
                lookup = {int(e): i for i, e in enumerate(mapping.element_ids)}
                order = [lookup[int(e)] for e in mesh.element_ids]
                _, segments = fibre_segments(
                    mesh.centres("mm"),
                    mapping.tensors[order],
                    lengths,
                    scale=scale,
                    density=density,
                )
                self._lines(segments, (0.04, 0.38, 0.76), 2)
            if weld is not None:
                segments, meld = weld.segments()
                self._lines(segments[~meld], (0.82, 0.12, 0.05), 4)
                self._lines(segments[meld], (0.42, 0.42, 0.42), 4)
            camera = self.renderer.GetActiveCamera()
            camera.SetPosition(1, -1, 0.7)
            camera.SetFocalPoint(0, 0, 0)
            camera.SetViewUp(0, 0, 1)
            self.renderer.ResetCamera()
        self.widget.GetRenderWindow().Render()
        self.widget.update()


from .native_lifecycle import NativeDialog

class FibreDialog(NativeDialog):
    def __init__(self, host, *, enable_preview=True, library_directory=None):
        super().__init__(host)
        self.host = host
        self.session = host.session
        self._document_id = self.session.document.id
        self._source_directory = tempfile.TemporaryDirectory(prefix="caelab-fibre-")
        self.setObjectName("reconstructionFibreDialog")
        self.setWindowTitle("Fibre material and orientation")
        self.resize(1240, 820)
        self.material = None
        self.mapping = None
        self.mesh = None
        self.weld = None
        self.material_reference = None
        self._stamp = None
        self._tag = 0
        self._jobs = []
        self._source_files = {}
        self._process = {}
        self._loaded_curves = {}
        self._loaded_profile = ()
        from ..product_identity import data_directory
        location = library_directory or data_directory("fibre-materials")
        self.library = MaterialLibrary(location)
        layout = QVBoxLayout(self)
        split = QSplitter()
        layout.addWidget(split, 1)
        self.tabs = QTabWidget()
        split.addWidget(self.tabs)
        right = QWidget()
        right_layout = QVBoxLayout(right)
        controls = QHBoxLayout()
        self.line_scale = _number(1, 1, 8)
        self.line_density = _number(100, 5, 100, 0)
        self.show_weld = QCheckBox("Weld / meld lines")
        self.show_weld.setEnabled(False)
        for label, widget in [
            ("Line length ×", self.line_scale),
            ("Density %", self.line_density),
        ]:
            controls.addWidget(QLabel(label))
            controls.addWidget(widget)
        controls.addWidget(self.show_weld)
        right_layout.addLayout(controls)
        self.preview = FibrePreview(self) if enable_preview else None
        if self.preview:
            right_layout.addWidget(self.preview, 1)
        else:
            right_layout.addWidget(QLabel("Preview disabled for this window"), 1)
        self.preview_note = QLabel(
            "Fibre directions are unoriented lines. Isotropic principal directions are omitted."
        )
        self.preview_note.setWordWrap(True)
        right_layout.addWidget(self.preview_note)
        split.addWidget(right)
        split.setSizes([570, 670])
        self._build_part()
        self._build_material()
        self._build_orientation()
        self._build_review()
        self._build_export()
        self.status = QLabel(
            "Choose one solid part. Input curves use engineering stress unless true stress is explicitly selected."
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        nav = QHBoxLayout()
        self.previous = QPushButton("Previous")
        self.next = QPushButton("Next")
        self.save_button = QPushButton("Save workflow in project")
        self.cancel_button = QPushButton("Cancel operation")
        self.close_button = QPushButton("Close")
        for b in (
            self.previous,
            self.next,
            self.save_button,
            self.cancel_button,
            self.close_button,
        ):
            nav.addWidget(b)
        layout.addLayout(nav)
        self.previous.clicked.connect(
            lambda: self.tabs.setCurrentIndex(max(0, self.tabs.currentIndex() - 1))
        )
        self.next.clicked.connect(self.next_step)
        self.save_button.clicked.connect(self.save_project_state)
        self.cancel_button.clicked.connect(self.cancel)
        self.close_button.clicked.connect(self.close)
        for widget in (self.line_scale, self.line_density):
            widget.valueChanged.connect(self.refresh_preview)
        self.show_weld.toggled.connect(self.refresh_preview)
        self._refresh_library()
        self._gates()
        try:
            restored = load_project_workflow(self.session)
            if restored:
                self.restore_state(restored)
        except ValueError as e:
            self.status.setText(str(e))

    def _page(self, title):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        form = QFormLayout(content)
        scroll.setWidget(content)
        self.tabs.addTab(scroll, title)
        return form

    def _path(self, form, label, *, filter="All files (*)"):
        edit = QLineEdit()
        button = QPushButton("Browse…")
        row = QHBoxLayout()
        row.addWidget(edit, 1)
        row.addWidget(button)
        form.addRow(label, row)

        def browse():
            path, _ = QFileDialog.getOpenFileName(self, label, "", filter)
            if path:
                edit.setText(path)

        button.clicked.connect(browse)
        return edit

    def _build_part(self):
        form = self._page("1 · Part")
        self.part = QComboBox()
        self.part.addItem("Select one solid part", None)
        for card in self.session.list_cards():
            if card["keyword"].upper().startswith("/PART/"):
                self.part.addItem(
                    f"{card.get('title') or card['keyword']} · {card['keyword']}",
                    int(card["keyword"].split("/")[2]),
                )
        form.addRow("Target part", self.part)
        self.part_summary = QLabel(
            "Tet4 / Tet10 / Hex8 solids. Mixed shell and wedge parts are refused."
        )
        self.part_summary.setWordWrap(True)
        form.addRow(self.part_summary)
        button = QPushButton("Select part")
        button.clicked.connect(self.select_part)
        form.addRow(button)
        self.part.currentIndexChanged.connect(self._part_changed)

    def _build_material(self):
        form = self._page("2 · Material")
        self.library_combo = QComboBox()
        form.addRow("Shared material library", self.library_combo)
        row = QHBoxLayout()
        load = QPushButton("Load")
        save = QPushButton("Save / replace library entry")
        self.save_library_button = save
        row.addWidget(load)
        row.addWidget(save)
        form.addRow(row)
        load.clicked.connect(self.load_library)
        save.clicked.connect(self.save_library)
        self.material_name = QLineEdit()
        form.addRow("Material name", self.material_name)
        self.matrix_name = _combo(MATRICES, "Select matrix")
        self.fibre_kind = _combo(("glass", "carbon"), "Select short fibre")
        self.weight = _number(30, 10, 50, 1)
        self.moisture = _combo(("dry", "conditioned"), "Select moisture state")
        self.temperature = QLineEdit()
        self.temperature.setPlaceholderText("Required, °C")
        self.specimen = _combo(("plate", "dogbone"), "Select specimen")
        self.strain_method = _combo(
            ("extensometer", "crosshead", "unknown"), "Select measurement"
        )
        for label, widget in [
            ("Matrix", self.matrix_name),
            ("Fibre", self.fibre_kind),
            ("Fibre weight %", self.weight),
            ("Moisture", self.moisture),
            ("Test temperature °C", self.temperature),
            ("Specimen", self.specimen),
            ("Strain measurement", self.strain_method),
        ]:
            form.addRow(label, widget)
        self.strain_unit = _combo(("fraction", "%"))
        self.measure = _combo(("engineering", "true"))
        self.curve_source = _combo(("measured", "datasheet"))
        for label, widget in [
            ("Strain units", self.strain_unit),
            ("Stress-strain measure", self.measure),
            ("Curve provenance", self.curve_source),
        ]:
            form.addRow(label, widget)
        self.curve_paths = {
            angle: self._path(
                form, f"{angle}° curve (MPa)", filter="Curve data (*.csv *.txt)"
            )
            for angle in (0, 45, 90)
        }
        self.curve_enabled = {
            angle: QCheckBox(f"Use {angle}° curve") for angle in (0, 45, 90)
        }
        for angle, box in self.curve_enabled.items():
            box.setChecked(angle == 0)
            box.setEnabled(angle != 0)
            form.addRow(box)
            box.toggled.connect(self.invalidate_material)
            self.curve_paths[angle].textChanged.connect(
                lambda text, a=angle: self.curve_enabled[a].setChecked(
                    bool(text.strip()) or a == 0
                )
            )
        self.matrix_e = QLineEdit()
        self.matrix_nu = QLineEdit()
        self.matrix_rho = QLineEdit()
        self.fibre_e1 = QLineEdit()
        self.fibre_e2 = QLineEdit()
        self.fibre_g = QLineEdit()
        self.fibre_nu12 = QLineEdit()
        self.fibre_nu23 = QLineEdit()
        self.fibre_rho = QLineEdit()
        for label, widget in [
            ("Matrix E (MPa)", self.matrix_e),
            ("Matrix ν", self.matrix_nu),
            ("Matrix density (kg/m³)", self.matrix_rho),
            ("Fibre E1 (MPa)", self.fibre_e1),
            ("Fibre E2 = E3 (MPa)", self.fibre_e2),
            ("Fibre G12 = G13 (MPa)", self.fibre_g),
            ("Fibre ν12 = ν13", self.fibre_nu12),
            ("Fibre ν23", self.fibre_nu23),
            ("Fibre density (kg/m³)", self.fibre_rho),
        ]:
            form.addRow(label, widget)
        self.constituent_source = QLineEdit()
        form.addRow("Constituent data source", self.constituent_source)
        self.profile_path = self._path(
            form, "Specimen profile CSV", filter="Profile (*.csv)"
        )
        self.profile_source = QLineEdit()
        form.addRow("Profile source", self.profile_source)
        hint = QLabel(
            "One-curve calibration requires a specimen profile: fraction, Axx, Ayy, Azz, Axy, Axz, Ayz. No built-in vendor profile table is used."
        )
        hint.setWordWrap(True)
        form.addRow(hint)
        self.failure_reference_enabled = QCheckBox("Use a separate failure-reference orientation")
        form.addRow(self.failure_reference_enabled)
        self.failure_reference_values = [QLineEdit() for _ in range(3)]
        reference_row = QHBoxLayout()
        for number, edit in enumerate(self.failure_reference_values, 1):
            edit.setPlaceholderText(f"a{number}")
            reference_row.addWidget(edit)
        form.addRow("Principal values a1 ≥ a2 ≥ a3", reference_row)
        self.failure_reference_source = QLineEdit()
        self.failure_reference_source.setPlaceholderText("Measurement or validated input source")
        form.addRow("Failure-reference source", self.failure_reference_source)
        reference_hint = QLabel(
            "Optional: three nonnegative principal orientation values with sum 1. "
            "The 0° failure direction follows the first principal axis; 90° follows the second. "
            "Applying these values changes the failure conversion and keeps the elastic fit and mapped fibre directions. "
            "Leave this off to use the existing specimen or fitted reference."
        )
        reference_hint.setWordWrap(True)
        form.addRow(reference_hint)
        self.apply_failure_reference_button = QPushButton("Apply failure reference to current material")
        self.apply_failure_reference_button.clicked.connect(self.apply_failure_reference)
        form.addRow(self.apply_failure_reference_button)
        self._failure_reference_widgets = [self.failure_reference_enabled,
                                           *self.failure_reference_values,
                                           self.failure_reference_source]
        self.failure_reference_enabled.toggled.connect(self._failure_reference_changed)
        for edit in [*self.failure_reference_values, self.failure_reference_source]:
            edit.textChanged.connect(self._failure_reference_changed)
        self._enable_failure_reference_controls()
        self.reference_e = QLineEdit()
        self.reference_source = QLineEdit()
        form.addRow("Reference E (MPa), optional", self.reference_e)
        form.addRow("Reference E source", self.reference_source)
        self.recycled = QCheckBox("Recycled material")
        self.fit_matrix = QCheckBox("Fit matrix E from all three curves")
        form.addRow(self.recycled)
        form.addRow(self.fit_matrix)
        self.calibrate_button = QPushButton("Calibrate material")
        self.calibrate_button.clicked.connect(self.calibrate_async)
        form.addRow(self.calibrate_button)
        self.material_summary = QLabel(
            "0° is required. 45° constrains shear; 90° constrains cross-flow."
        )
        self.material_summary.setWordWrap(True)
        form.addRow(self.material_summary)
        self._material_widgets = [
            self.material_name,
            self.matrix_name,
            self.fibre_kind,
            self.weight,
            self.moisture,
            self.temperature,
            self.specimen,
            self.strain_method,
            self.strain_unit,
            self.measure,
            self.curve_source,
            *self.curve_paths.values(),
            self.matrix_e,
            self.matrix_nu,
            self.matrix_rho,
            self.fibre_e1,
            self.fibre_e2,
            self.fibre_g,
            self.fibre_nu12,
            self.fibre_nu23,
            self.fibre_rho,
            self.constituent_source,
            self.profile_path,
            self.profile_source,
            self.reference_e,
            self.reference_source,
            self.recycled,
            self.fit_matrix,
        ]
        for w in self._material_widgets:
            signal = (
                w.textChanged
                if isinstance(w, QLineEdit)
                else (
                    w.currentIndexChanged
                    if isinstance(w, QComboBox)
                    else w.toggled if isinstance(w, QCheckBox) else w.valueChanged
                )
            )
            signal.connect(self.invalidate_material)

    def _build_orientation(self):
        form = self._page("3 · Orientation")
        self.pat_path = self._path(form, "Moldflow PAT mesh", filter="Mesh (*.pat)")
        self.pat_unit = _combo(("m", "mm", "cm", "in"), "Select source units")
        form.addRow("PAT coordinate unit", self.pat_unit)
        self.xml_path = self._path(
            form, "Orientation XML", filter="Orientation (*.xml)"
        )
        self.log_path = self._path(form, "Analysis log, optional")
        self.weld_path = self._path(
            form, "Weld lines, optional", filter="Weld lines (*.xml *.nod)"
        )
        self.distance_factor = _number(1, 0.01, 10)
        self.normal_angle = _number(30, 1, 90)
        self.fill_neighbours = QCheckBox(
            "Fill refused elements through shared solid faces"
        )
        self.fill_neighbours.setChecked(True)
        form.addRow("Distance / mean edge", self.distance_factor)
        form.addRow("Surface normal limit °", self.normal_angle)
        form.addRow(self.fill_neighbours)
        self.map_button = QPushButton("Map orientation")
        self.map_button.clicked.connect(self.map_async)
        form.addRow(self.map_button)
        note = QLabel(
            "3D and layered Dual Domain exports are detected by dataset ID. Unmatched regions retain the original material. Weld lines are display-only; angles ≥135° are meld lines."
        )
        note.setWordWrap(True)
        form.addRow(note)
        for w in (self.pat_path, self.xml_path, self.log_path, self.weld_path):
            w.textChanged.connect(self.invalidate_mapping)
        self.pat_unit.currentIndexChanged.connect(self.invalidate_mapping)
        for w in (self.distance_factor, self.normal_angle):
            w.valueChanged.connect(self.invalidate_mapping)
        self.fill_neighbours.toggled.connect(self.invalidate_mapping)

    def _build_review(self):
        form = self._page("4 · Review")
        self.mapping_summary = QLabel("No mapping yet")
        self.mapping_summary.setWordWrap(True)
        form.addRow(self.mapping_summary)
        self.mapping_table = QTableView()
        self.mapping_model = MappingTableModel(self.mapping_table)
        self.mapping_table.setModel(self.mapping_model)
        self.mapping_table.setMinimumHeight(250)
        form.addRow(self.mapping_table)
        self.curve_canvas = None
        try:
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

            self.curve_figure = Figure(figsize=(5, 3), tight_layout=True)
            self.curve_canvas = FigureCanvasQTAgg(self.curve_figure)
            self.curve_canvas.setMinimumHeight(250)
            form.addRow(self.curve_canvas)
        except ImportError:
            form.addRow(QLabel("Install matplotlib to display the comparison plot."))

    def _build_export(self):
        form = self._page("5 · Export / check")
        self.group_tolerance = _number(2, 0, 20, 2)
        form.addRow("Alignment grouping increment (%)", self.group_tolerance)
        self.group_tolerance.setToolTip("Similar fibre alignment shares one material. Directions remain per element; zero preserves distinct alignment states.")
        self.export_button = QPushButton("Export separate fibre solver model…")
        self.export_button.clicked.connect(self.export_dialog)
        form.addRow(self.export_button)
        note = QLabel(
            "The exported copy uses LAW93, ORTHBIQUAD and per-element material axes. Unmatched regions keep their original material. NODE and RBODY time histories are preserved. The open model is unchanged."
        )
        note.setWordWrap(True)
        form.addRow(note)
        self.export_summary = QPlainTextEdit()
        self.export_summary.setReadOnly(True)
        self.export_summary.setPlaceholderText('Export details will appear here: written files, material groups and failure-reference profile.')
        self.export_summary.setMaximumHeight(150)
        form.addRow(self.export_summary)
        self.check_constraints = QPlainTextEdit()
        self.check_constraints.setPlaceholderText(
            "Fixed nodes, one per line: node_id ux uy uz\nUse 1 to fix a DOF, 0 to leave it free."
        )
        self.check_constraints.setMaximumHeight(90)
        self.check_loads = QPlainTextEdit()
        self.check_loads.setPlaceholderText("Nodal force, N: node_id Fx Fy Fz")
        self.check_loads.setMaximumHeight(90)
        form.addRow("Design-check constraints", self.check_constraints)
        form.addRow("Design-check loads (N)", self.check_loads)
        self.directional_check=QCheckBox('Use separate measured 0° / 45° / 90° hardening curves')
        self.directional_check.setEnabled(False);form.addRow(self.directional_check)
        self.check_button = QPushButton("Run nonlinear design check")
        self.check_button.clicked.connect(self.design_check)
        form.addRow(self.check_button)
        self.external_solver = _combo(("optistruct", "nastran"))
        form.addRow("External solver", self.external_solver)
        self.external_deck = self._path(
            form,
            "Matching external model",
            filter="Linear static deck (*.fem *.bdf *.nas *.dat)",
        )
        self.external_executable = self._path(form, "Solver executable")
        self.external_directory = QLineEdit()
        self.external_directory.setPlaceholderText(
            "Directory for separate probe decks and solver output"
        )
        form.addRow("Design-check output directory", self.external_directory)
        self.external_level = _number(1, 0.001, 1000)
        form.addRow("External load multiplier", self.external_level)
        self.external_units = QCheckBox(
            "I confirm the external deck uses mm, N, MPa and seconds"
        )
        form.addRow(self.external_units)
        self.external_button = QPushButton(
            "Run external secant design check (up to 15 probes)"
        )
        self.external_button.clicked.connect(self.external_design_check)
        form.addRow(self.external_button)
        self.check_summary = QLabel("No design check has run.")
        self.check_summary.setWordWrap(True)
        form.addRow(self.check_summary)

    def _gates(self):
        if not hasattr(self, "tabs"):
            return
        exporting = any(j.kind == "export" for j in self._jobs)
        reference_pending = self._failure_reference_pending()
        self.tabs.setEnabled(not exporting)
        self.previous.setEnabled(not exporting)
        self.next.setEnabled(not exporting)
        for i, enabled in enumerate(
            (
                True,
                self.mesh is not None,
                self.mesh is not None and self.material is not None,
                self.mapping is not None,
                self.mapping is not None and self.material is not None,
            )
        ):
            self.tabs.setTabEnabled(i, enabled)
        if hasattr(self, "export_button"):
            self.export_button.setEnabled(
                self.mapping is not None and self.material is not None and not exporting
                and not reference_pending
            )
        if hasattr(self, "save_button"):
            self.save_button.setEnabled(self.mesh is not None and not exporting and not reference_pending)
        if hasattr(self, "save_library_button"):
            self.save_library_button.setEnabled(self.material is not None and not exporting and not reference_pending)
        if hasattr(self, "apply_failure_reference_button"):
            self.apply_failure_reference_button.setEnabled(self.material is not None and not self._jobs)

    def _enable_failure_reference_controls(self):
        enabled = self.failure_reference_enabled.isChecked()
        for edit in [*self.failure_reference_values, self.failure_reference_source]:
            edit.setEnabled(enabled)

    def _failure_reference_input(self):
        if not self.failure_reference_enabled.isChecked():
            return None, ""
        try:
            values = tuple(float(edit.text()) for edit in self.failure_reference_values)
        except ValueError:
            raise ValueError("Enter all three principal failure-reference values.") from None
        return values, self.failure_reference_source.text()

    def _failure_reference_pending(self):
        if self.material is None or not hasattr(self, "failure_reference_enabled"):
            return False
        try:
            spectrum, source = self._failure_reference_input()
        except ValueError:
            return True
        request = self.material.request
        previous = None if request.failure_reference_spectrum is None else tuple(request.failure_reference_spectrum)
        return spectrum != previous or source != request.failure_reference_source

    def _require_failure_reference_applied(self):
        if self._failure_reference_pending():
            raise ValueError("Apply the edited failure reference before saving, exporting or running a design check.")

    def _failure_reference_changed(self, *_):
        self._enable_failure_reference_controls()
        if any(job.kind == "material" for job in self._jobs):
            self._tag += 1
        self._gates()
        if self._failure_reference_pending():
            self.status.setText("Failure reference edited. Apply it to the current material before saving or exporting.")

    def apply_failure_reference(self):
        try:
            self._ready()
            if self.material is None:
                raise ValueError("Calibrate or load a material first.")
            if self._jobs:
                raise ValueError("Finish or cancel the active fibre calculation first.")
            spectrum, source = self._failure_reference_input()
            self.material = self.material.with_failure_reference(spectrum, source=source)
            self._show_material_summary()
            self.export_report = None
            self.check_result = None
            self.export_summary.clear()
            self.check_summary.setText("No design check has run for this failure reference.")
            self._gates()
            self.status.setText("Failure reference applied. Elastic fit and orientation mapping retained.")
            return self.material
        except Exception as error:
            self.status.setText(str(error))
            return None

    def invalidate_mapping(self, *_):
        self._tag += 1
        self.mapping = None
        self.weld = None
        self._stamp = None
        if hasattr(self, "show_weld"):
            self.show_weld.setEnabled(False)
        self._gates()

    def invalidate_material(self, *_):
        self.material = None
        self.invalidate_mapping()

    def _part_changed(self, *_):
        self.mesh = None
        self.invalidate_mapping()

    def select_part(self):
        try:
            self._ready()
            self.mesh = solid_part(self.session, self.part.currentData())
            self.invalidate_mapping()
            self.part_summary.setText(
                f"{len(self.mesh.points):,} nodes · {len(self.mesh.element_ids):,} solids · {self.mesh.unit}"
            )
            self._gates()
            self.refresh_preview()
            return self.mesh
        except Exception as e:
            self.mesh = None
            self._gates()
            self.status.setText(str(e))
            return None

    def next_step(self):
        if self.tabs.currentIndex() == 0 and self.select_part() is None:
            return
        index = self.tabs.currentIndex() + 1
        if index < self.tabs.count() and self.tabs.isTabEnabled(index):
            self.tabs.setCurrentIndex(index)

    def request(self):
        curves = {
            angle: StressStrain.read_csv(
                edit.text(),
                strain_unit=self.strain_unit.currentData(),
                measure=self.measure.currentData(),
                name=f"{angle}° measured",
            )
            for angle, edit in self.curve_paths.items()
            if edit.text().strip() and self.curve_enabled[angle].isChecked()
        }
        for angle, curve in self._loaded_curves.items():
            if self.curve_enabled[angle].isChecked():
                curves.setdefault(angle, curve)
        matrix = Orthotropy.isotropic(
            float(self.matrix_e.text()),
            float(self.matrix_nu.text()),
            float(self.matrix_rho.text()),
        )
        e1, e2, g, n12, n23, rho = map(
            float,
            (
                self.fibre_e1.text(),
                self.fibre_e2.text(),
                self.fibre_g.text(),
                self.fibre_nu12.text(),
                self.fibre_nu23.text(),
                self.fibre_rho.text(),
            ),
        )
        fibre = Orthotropy(
            (e1, e2, e2), (n12, n12, n23), (g, g, e2 / (2 * (1 + n23))), rho
        )
        profile = self._loaded_profile
        if self.profile_path.text().strip():
            values = np.loadtxt(self.profile_path.text(), delimiter=",", ndmin=2)
            if values.shape[1] != 7:
                raise ValueError(
                    "profile CSV needs seven columns: fraction and six tensor components"
                )
            profile = tuple(zip(values[:, 0], matrices_from_moldflow(values[:, 1:])))
        failure_spectrum, failure_source = self._failure_reference_input()
        return CalibrationRequest(
            self.material_name.text(),
            self.matrix_name.currentData(),
            self.fibre_kind.currentData(),
            self.weight.value() / 100,
            self.moisture.currentData(),
            float(self.temperature.text()),
            self.specimen.currentData(),
            self.strain_method.currentData(),
            curves,
            matrix,
            fibre,
            self.constituent_source.text(),
            profile,
            self.profile_source.text(),
            float(self.reference_e.text()) if self.reference_e.text().strip() else None,
            self.reference_source.text(),
            self.recycled.isChecked(),
            self.curve_source.currentData(),
            self.fit_matrix.isChecked(),
            failure_reference_spectrum=failure_spectrum,
            failure_reference_source=failure_source,
        )

    def _launch(self, kind, function, *, with_job=False):
        self._ready()
        self._tag += 1
        job = _Work(self._tag, kind, function, with_job=with_job)
        self._jobs.append(job)
        job.signals.done.connect(self._done)
        job.signals.failed.connect(self._failed)
        job.signals.progress.connect(self._export_progress)
        self.status.setText(
            "Calibrating material…"
            if kind == "material"
            else (
                "Mapping orientation…" if kind == "mapping"
                else "Preparing fibre export…" if kind == "export"
                else "Running design check…"
            )
        )
        self._gates()
        QThreadPool.globalInstance().start(job)
        return job

    def calibrate_async(self):
        try:
            request = self.request()
            self.invalidate_material()
            self._launch("material", lambda: calibrate(request))
        except Exception as e:
            self.status.setText(str(e))

    def calibrate_sync(self, request=None):
        result = calibrate(request or self.request())
        self.set_material(result)
        return result

    def set_material(self, material):
        self.material = material
        self.directional_check.setEnabled(set(material.measured)=={0,45,90})
        if set(material.measured)!={0,45,90}:self.directional_check.setChecked(False)
        self._populate_material(material.request)
        self.invalidate_mapping()
        self._show_material_summary()
        self._gates()
        self._plot_curves()
        self.status.setText(
            "Material calibrated. Review the fit and load the orientation result."
        )

    def _show_material_summary(self):
        material = self.material
        c = material.candidate
        self.material_summary.setText(
            f"{material.request.name} · confidence {material.confidence}\nFit maximum error {100*c.worst_relative_error:.3g}% · {c.model}\n"
            + "\n".join(material.reasons)
        )

    def _populate_material(self, request):
        blocked = [
            (w, w.blockSignals(True))
            for w in [*self._material_widgets, *self.curve_enabled.values(),
                      *self._failure_reference_widgets]
        ]
        try:
            self.material_name.setText(request.name)
            for widget, value in (
                (self.matrix_name, request.matrix_name),
                (self.fibre_kind, request.fibre_kind),
                (self.moisture, request.moisture),
                (self.specimen, request.specimen),
                (self.strain_method, request.strain_method),
                (self.curve_source, request.curve_source),
                (self.strain_unit, "fraction"),
                (self.measure, "engineering"),
            ):
                widget.setCurrentIndex(widget.findData(value))
            self.weight.setValue(request.weight_fraction * 100)
            self.temperature.setText(str(request.temperature_c))
            values = (
                request.matrix.young[0],
                request.matrix.poisson[0],
                request.matrix.density,
                request.reinforcement.young[0],
                request.reinforcement.young[1],
                request.reinforcement.shear[0],
                request.reinforcement.poisson[0],
                request.reinforcement.poisson[2],
                request.reinforcement.density,
            )
            for widget, value in zip(
                (
                    self.matrix_e,
                    self.matrix_nu,
                    self.matrix_rho,
                    self.fibre_e1,
                    self.fibre_e2,
                    self.fibre_g,
                    self.fibre_nu12,
                    self.fibre_nu23,
                    self.fibre_rho,
                ),
                values,
            ):
                widget.setText(str(value))
            self.constituent_source.setText(request.constituent_source)
            self.profile_source.setText(request.profile_source)
            self.failure_reference_enabled.setChecked(request.failure_reference_spectrum is not None)
            values = request.failure_reference_spectrum
            for index, edit in enumerate(self.failure_reference_values):
                edit.setText("" if values is None else str(values[index]))
            self.failure_reference_source.setText(request.failure_reference_source)
            self._enable_failure_reference_controls()
            self.reference_e.setText(
                ""
                if request.reference_modulus is None
                else str(request.reference_modulus)
            )
            self.reference_source.setText(request.reference_source)
            self.recycled.setChecked(request.recycled)
            self.fit_matrix.setChecked(request.fit_matrix_modulus)
            for edit in self.curve_paths.values():
                edit.clear()
            for angle, box in self.curve_enabled.items():
                box.setChecked(angle in request.curves)
            self.profile_path.clear()
            self._loaded_curves = dict(request.curves)
            self._loaded_profile = request.profile
        finally:
            for widget, state in blocked:
                widget.blockSignals(state)

    def _mapping_inputs(self):
        self._ready()
        if self.mesh is None or self.material is None:
            raise ValueError("select a solid part and calibrate a material first")
        target = self.mesh
        pat = self.pat_path.text()
        xml = self.xml_path.text()
        unit = self.pat_unit.currentData()
        log = self.log_path.text()
        weld = self.weld_path.text()
        distance = self.distance_factor.value()
        angle = self.normal_angle.value()
        fill = self.fill_neighbours.isChecked()
        stamp = WorkflowStamp.capture(self.session)

        def run():
            source = read_pat(pat, unit=unit)
            data = read_orientation_xml(xml)
            mapping = (
                LayeredWall(source, data).map_solids(target, fill=fill)
                if data.layer_positions is not None
                else map_part(
                    target,
                    source,
                    data,
                    distance_factor=distance,
                    angle_limit=angle,
                    fill=fill,
                )
            )
            weld_lines = read_weld_lines(weld, source) if weld.strip() else None
            process = read_analysis_log(log) if log.strip() else {}
            sources = {
                "source/mesh.pat": Path(pat).read_bytes(),
                "source/orientation.xml": Path(xml).read_bytes(),
            }
            if log.strip():
                sources["source/analysis.log"] = Path(log).read_bytes()
            if weld.strip():
                sources["source/weld" + Path(weld).suffix.lower()] = Path(
                    weld
                ).read_bytes()
            return mapping, weld_lines, process, sources, stamp

        return run

    def map_async(self):
        try:
            run = self._mapping_inputs()
            self.invalidate_mapping()
            self._launch("mapping", run)
        except Exception as e:
            self.status.setText(str(e))

    def map_sync(self):
        result = self._mapping_inputs()()
        self._accept_mapping(result)
        return self.mapping

    def _accept_mapping(self, result):
        mapping, weld, process, sources, stamp = result
        stamp.require_current(self.session)
        self.mapping, self.weld, self._process, self._source_files, self._stamp = (
            mapping,
            weld,
            process,
            sources,
            stamp,
        )
        report = mapping.report()
        self.mapping_summary.setText(
            f"{report['accepted']:,} directly mapped · {report['filled']:,} neighbour-filled · {report['unmatched']:,} unmatched\nDirect coverage {report['direct_coverage']*100:.2f}% · original material retained on unmatched elements\n"
            + "\n".join(mapping.provenance.get("cutout", {}).get("diagnostics", []))
            + ("\n" + json.dumps(mapping.provenance["orientation_asymmetry"],ensure_ascii=False) if "orientation_asymmetry" in mapping.provenance else "")
            + "\n"
            + (
                json.dumps(process, ensure_ascii=False, indent=2)
                if process
                else "No process log supplied."
            )
        )
        self.mapping_model.set_mapping(mapping)
        self.show_weld.setEnabled(weld is not None)
        self.show_weld.setChecked(weld is not None)
        self._gates()
        self.refresh_preview()
        self.tabs.setCurrentIndex(3)
        self.status.setText(
            "Mapping ready. Review source matches, filled regions and retained original material."
        )

    def _done(self, tag, kind, result):
        # Queued signals can arrive before QRunnable.run() reaches its finally.
        # Keep the owner alive until that worker tail has acknowledged completion.
        if any(j.tag == tag and not j.completed.is_set() for j in self._jobs):
            QTimer.singleShot(0, lambda: self._done(tag, kind, result))
            return
        self._jobs = [j for j in self._jobs if j.tag != tag]
        if not getattr(self, "_native_close_requested", False):
            self._gates()
        if tag != self._tag:
            return
        try:
            if kind == "material":
                self.set_material(result)
            elif kind == "mapping":
                self._accept_mapping(result)
            elif kind == "export":
                self._show_export_report(result)
                self.status.setText(
                    f"Exported {result['elements']:,} fibre elements. Lowest material confidence: {result['lowest_confidence']}."
                )
            elif kind == "external":
                self.check_result = result
                self.check_summary.setText(
                    f"{result['status']}: {result['message']}\n{result['solves']} solver probes · output: {result['work_dir']}"
                )
                self.status.setText("External design check completed.")
            else:
                self.check_result = result
                last = result.last
                self.check_summary.setText(
                    f"{result.status}: {result.message}\n{len(result.steps)} load steps · maximum displacement {np.linalg.norm(last.displacement,axis=1).max():.5g} mm · residual {last.residual:.3g} · {np.count_nonzero(last.failed)} failed elements"
                    if last is not None
                    else f"{result.status}: {result.message}"
                )
                self.status.setText("Design check completed.")
        except Exception as e:
            self.status.setText(str(e))

    def _failed(self, tag, message):
        if any(j.tag == tag and not j.completed.is_set() for j in self._jobs):
            QTimer.singleShot(0, lambda: self._failed(tag, message))
            return
        self._jobs = [j for j in self._jobs if j.tag != tag]
        if not getattr(self, "_native_close_requested", False):
            self._gates()
        if tag == self._tag:
            self.status.setText(message)

    def cancel(self):
        exports = [j for j in self._jobs if j.kind == "export"]
        for job in self._jobs:
            job.cancelled.set()
        if exports:
            self.status.setText("Cancelling fibre export… Waiting for the worker to finish.")
            return
        self._tag += 1
        self.status.setText(
            "Calculation cancelled. Any late result will be discarded. The model is unchanged."
        )

    def refresh_preview(self, *_):
        if self.preview:
            self.preview.display(
                self.mesh,
                self.mapping,
                scale=self.line_scale.value(),
                density=self.line_density.value() / 100,
                weld=self.weld if self.show_weld.isChecked() else None,
            )

    def _plot_curves(self):
        if not self.curve_canvas or self.material is None:
            return
        self.curve_figure.clear()
        axes = self.curve_figure.add_subplot(111)
        for angle, color in zip((0, 45, 90), ("tab:blue", "tab:orange", "tab:green")):
            if angle in self.material.measured:
                c = self.material.measured[angle]
                axes.plot(
                    100 * c.strain, c.stress, color=color, label=f"{angle}° measured"
                )
            c = self.material.predicted_curve(angle)
            axes.plot(
                100 * c.strain, c.stress, "--", color=color, label=f"{angle}° model"
            )
        axes.set_xlabel("Engineering strain (%)")
        axes.set_ylabel("Engineering stress (MPa)")
        axes.legend(fontsize=7, ncol=2)
        axes.grid(alpha=0.25)
        self.curve_canvas.draw()

    def _refresh_library(self):
        self.library_combo.clear()
        self.library_combo.addItem("Select saved material", None)
        for row in self.library.entries():
            self.library_combo.addItem(
                f"{row['name']} · {row['confidence']} · revision {row['revision']}",
                row["id"],
            )

    def load_library(self):
        try:
            material, ref = self.library.load(self.library_combo.currentData())
            self.set_material(material)
            self.material_reference = ref
        except Exception as e:
            self.status.setText(str(e))

    def save_library(self):
        try:
            self._require_failure_reference_applied()
            if self.material is None:
                raise ValueError("calibrate a material first")
            ref = self.material_reference or {}
            self.material_reference = self.library.save(
                self.material,
                entry_id=ref.get("id"),
                expected_revision=ref.get("revision"),
            )
            self._refresh_library()
            self.status.setText(
                "Material saved. Existing project snapshots remain unchanged until reloaded."
            )
        except Exception as e:
            self.status.setText(str(e))

    def save_project_state(self):
        try:
            self._ready()
            self._require_failure_reference_applied()
            if self.mesh is None:
                raise ValueError("select a part first")
            if self._stamp:
                self._stamp.require_current(self.session)
            result = store_project_workflow(
                self.session,
                part_id=self.part.currentData(),
                step=self.tabs.currentIndex(),
                material=self.material,
                mapping=self.mapping,
                inputs={
                    "pat_unit": self.pat_unit.currentData(),
                    "process": self._process,
                    "distance_factor": self.distance_factor.value(),
                    "normal_angle": self.normal_angle.value(),
                    "fill_neighbours": self.fill_neighbours.isChecked(),
                },
                view={
                    "scale": self.line_scale.value(),
                    "density": self.line_density.value(),
                    "weld": self.show_weld.isChecked(),
                },
                material_reference=self.material_reference,
                source_files=self._source_files,
                expected_revision=self.session.document.revision,
            )
            if self.mapping is not None:
                self._stamp = WorkflowStamp.capture(self.session)
            self.host.refresh_document(rebuild_viewport=False)
            self.status.setText(
                "Workflow stored in the project with one Undo entry. Save the project file to keep it."
            )
            return result
        except Exception as e:
            self.status.setText(str(e))
            return None

    def restore_state(self, data):
        index = self.part.findData(data["part_id"])
        if index < 0:
            raise ValueError("saved fibre part is missing")
        self.part.setCurrentIndex(index)
        if self.select_part() is None:
            raise ValueError("saved fibre part is no longer supported")
        self.material = data["material"]
        self.material_reference = data.get("material_reference")
        self._source_files = data.get("source_files", {})
        self._process = data.get("inputs", {}).get("process", {})
        if self.material:
            self.set_material(self.material)
        inputs = data.get("inputs", {})
        self.pat_unit.setCurrentIndex(
            self.pat_unit.findData(inputs.get("pat_unit", ""))
        )
        self.distance_factor.setValue(inputs.get("distance_factor", 1))
        self.normal_angle.setValue(inputs.get("normal_angle", 30))
        self.fill_neighbours.setChecked(inputs.get("fill_neighbours", True))
        restored_paths = {}
        for name, raw in self._source_files.items():
            # Archives only provide file bytes; never trust their member names
            # as relative filesystem destinations.
            path = Path(self._source_directory.name) / Path(name).name
            path.write_bytes(raw)
            restored_paths[name] = path
        for name, widget in [
            ("source/mesh.pat", self.pat_path),
            ("source/orientation.xml", self.xml_path),
            ("source/analysis.log", self.log_path),
        ]:
            if name in restored_paths:
                widget.setText(str(restored_paths[name]))
        weld_path = next(
            (
                p
                for name, p in restored_paths.items()
                if name in ("source/weld.xml", "source/weld.nod")
            ),
            None,
        )
        if weld_path:
            self.weld_path.setText(str(weld_path))
        weld = (
            read_weld_lines(
                weld_path,
                read_pat(self.pat_path.text(), unit=self.pat_unit.currentData()),
            )
            if weld_path
            else None
        )
        self.mapping = data.get("mapping")
        self._stamp = WorkflowStamp.capture(self.session) if self.mapping else None
        view = data.get("view", {})
        self.line_scale.setValue(view.get("scale", 1))
        self.line_density.setValue(view.get("density", 100))
        if self.mapping:
            self._accept_mapping(
                (self.mapping, weld, self._process, self._source_files, self._stamp)
            )
        self.show_weld.setChecked(bool(weld is not None and view.get("weld", False)))
        self._gates()
        self.tabs.setCurrentIndex(
            data["step"] if self.tabs.isTabEnabled(data["step"]) else 0
        )

    def _export_arguments(self):
        self._ready()
        self._require_failure_reference_applied()
        if self.material is None or self.mapping is None:
            raise ValueError("calibration and mapping must be ready")
        if self.material_reference:
            _, current = self.library.load(self.material_reference["id"])
            if current["revision"] != self.material_reference["revision"]:
                self.status.setText(
                    "Library material changed. Export uses the explicit material snapshot saved in this project."
                )
        return ({self.part.currentData(): (self.material, self.mapping)},
                self._stamp, self.group_tolerance.value() / 100)

    def export_to(self, path):
        assignments, stamp, tolerance = self._export_arguments()
        report = export_fibre_model(self.session, path, assignments,
                                    expected_stamp=stamp, group_tolerance=tolerance)
        self._show_export_report(report)
        return report

    def export_async(self, path):
        assignments, stamp, tolerance = self._export_arguments()
        if self._jobs:
            raise ValueError("Finish or cancel the active fibre calculation first.")
        # Own the exact selected material/mapping. The worker never reads widgets.
        assignments = deepcopy(assignments)
        session = self.session
        self.export_report = None
        return self._launch(
            "export",
            lambda job: export_fibre_model(
                session, path, assignments, expected_stamp=stamp,
                group_tolerance=tolerance, cancelled=job.cancelled.is_set,
                progress=lambda value: job.signals.progress.emit(job.tag, value),
            ),
            with_job=True,
        )

    def _export_progress(self, tag, value):
        if tag != self._tag or any(j.tag == tag and j.cancelled.is_set() for j in self._jobs):
            return
        phase = value["phase"]
        text = {
            "snapshot": "Capturing native model inputs…",
            "orientations": "Writing element orientation rows…",
            "publishing": "Publishing the complete native file set…",
        }.get(phase)
        if phase in ("materials", "groups"):
            unit = "elements" if phase == "materials" else "material groups"
            text = f"PART {value['part_id']}: {value['completed']:,} / {value['total']:,} {unit} prepared…"
        elif phase == "native_files":
            text = f"Preparing native file {value['file']}…"
        self.status.setText(text or "Exporting fibre model…")

    def _show_export_report(self, report):
        self.export_report = report
        lines = [f"{report['elements']:,} elements; {len(report['files'])} native files written."]
        for part in report['parts']:
            lines.append(f"PART {part['part_id']}: {part['groups']} material groups; "
                         f"{part['capped_elements']} element alignments capped to the specimen range.")
            lines.append('Failure-reference profile: ' + part['failure_reference_source'])
            lines.append('Reference eigenvalues: ' + ', '.join(f'{v:.6g}' for v in part['failure_reference_spectrum']))
        lines.extend(report['files'])
        self.export_summary.setPlainText('\n'.join(lines))

    def export_dialog(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export separate fibre solver model",
            "",
            "Radioss Starter (*_0000.rad)",
        )
        if path:
            try:
                self.export_async(path)
            except Exception as e:
                self.status.setText(str(e))

    def design_check(self):
        try:
            self._ready()
            self._require_failure_reference_applied()
            if self.material is None or self.mapping is None:
                raise ValueError("complete material calibration and mapping first")
            self._stamp.require_current(self.session)
            from ..reconstruction.fibre.solver import solve, FEMMesh, MaterialField

            if "tetra10" in self.mesh.families:
                raise ValueError(
                    "The internal design check currently supports Tet4/Hex8. Use the external solver route for Tet10."
                )
            if np.any(self.mapping.status == "unmatched"):
                raise ValueError(
                    "design check needs valid orientation on every target element; resolve unmatched regions first"
                )
            order = [
                i
                for family in ("tetra", "hexahedron")
                for i, f in enumerate(self.mesh.families)
                if f == family
            ]
            lookup = {int(e): i for i, e in enumerate(self.mapping.element_ids)}
            tensor_rows = [lookup[int(self.mesh.element_ids[i])] for i in order]
            props = self.material.element_properties(self.mapping.tensors[tensor_rows])
            blocks = {
                family: np.array(
                    [
                        c
                        for f, c in zip(self.mesh.families, self.mesh.connectivity)
                        if f == family
                    ],
                    int,
                ).reshape(-1, count)
                for family, count in (("tetra", 4), ("hexahedron", 8))
            }
            mesh = FEMMesh(
                self.mesh.coordinates("mm"),
                tetra=blocks["tetra"],
                hexa=blocks["hexahedron"],
                node_ids=self.mesh.node_ids,
                element_ids=self.mesh.element_ids[order],
            )
            field = self._solver_field(props)
            nodes = {int(n): i for i, n in enumerate(self.mesh.node_ids)}
            constraints = {}
            loads = np.zeros_like(self.mesh.points)
            for line in self.check_constraints.toPlainText().splitlines():
                if not line.strip():
                    continue
                values = line.split()
                if len(values) != 4 or any(v not in ("0", "1") for v in values[1:]):
                    raise ValueError(
                        "constraint rows are node_id followed by three 0/1 fixed flags"
                    )
                node = nodes[int(values[0])]
                for axis, fixed in enumerate(values[1:]):
                    if fixed == "1":
                        constraints[node, axis] = 0.0
            for line in self.check_loads.toPlainText().splitlines():
                if not line.strip():
                    continue
                values = line.split()
                if len(values) != 4:
                    raise ValueError("load rows are node_id Fx Fy Fz in N")
                loads[nodes[int(values[0])]] += np.array(values[1:], float)
            tag = self._tag + 1
            self._launch(
                "check",
                lambda: solve(
                    mesh, field, constraints, loads, cancelled=lambda: self._tag != tag
                ),
            )
        except Exception as e:
            self.status.setText(str(e))

    def external_design_check(self):
        try:
            self._ready()
            self._require_failure_reference_applied()
            if self.material is None or self.mapping is None:
                raise ValueError("complete material calibration and mapping first")
            self._stamp.require_current(self.session)
            if not self.external_units.isChecked():
                raise ValueError(
                    "Confirm the external deck unit system before running the solver."
                )
            if np.any(self.mapping.status == "unmatched"):
                raise ValueError(
                    "external design check requires valid orientation for every target element"
                )
            if not self.external_directory.text().strip():
                raise ValueError(
                    "Choose an output directory for separate solver probe files."
                )
            from ..reconstruction.fibre.solver import MaterialField
            from ..reconstruction.fibre.solver_external import run_external_design_check

            lookup = {int(e): i for i, e in enumerate(self.mapping.element_ids)}
            props = self.material.element_properties(
                self.mapping.tensors[[lookup[int(e)] for e in self.mesh.element_ids]]
            )
            field = self._solver_field(props)
            tag = self._tag + 1
            deck = self.external_deck.text()
            executable = self.external_executable.text()
            directory = self.external_directory.text()
            solver = self.external_solver.currentData()
            level = self.external_level.value()
            ids = self.mesh.element_ids.copy()
            expected = {
                "node_ids": self.mesh.node_ids.copy(),
                "points": self.mesh.coordinates("mm"),
                "element_ids": ids,
                "cells": [
                    tuple((*c[:8], c[9], c[8])) if family == "tetra10" else c
                    for family, c in zip(self.mesh.families, self.mesh.connectivity)
                ],
            }
            self._launch(
                "external",
                lambda: run_external_design_check(
                    deck,
                    ids,
                    field,
                    executable,
                    directory,
                    solver=solver,
                    level=level,
                    expected_mesh=expected,
                    units="mm-N-MPa",
                    cancelled=lambda: self._tag != tag,
                ),
            )
        except Exception as e:
            self.status.setText(str(e))

    def closeEvent(self, event):
        self.cancel()
        super().closeEvent(event)

    def _solver_field(self,props):
        from ..reconstruction.fibre.solver import MaterialField
        law=self.material.directional_hardening() if self.directional_check.isChecked() else None
        if self.directional_check.isChecked() and law is None:raise ValueError('Directional hardening requires all three supplied curves.')
        return MaterialField(materials=props['materials'],hardening=self.material.master,hill=props['hill'],axes=props['axes'],
                             break_strains=None if law is not None else props['break_strains'],directional_hardening=law,
                             anisotropy_weights=props['anisotropy_weights'] if law is not None else None)

    def _ready(self):
        if any(j.kind == "export" for j in self._jobs):
            raise ValueError("Wait for the current fibre export to finish or cancel it.")
        if self.session.document.id != self._document_id:
            raise ValueError(
                "The open model changed. Reopen the fibre workflow for the current model."
            )
        if (
            getattr(self.host, "_busy", False)
            or self.host.file_edits.has_draft()
            or self.host.modeling.active
        ):
            raise ValueError("Finish the active model operation first.")


def install_fibre_action(host):
    action = QAction("Fibre material and orientation…", host)
    action.setObjectName("reconstructionFibreAction")

    def show():
        if not host.session.describe().get("document_id"):
            return
        dialog = getattr(host, "_reconstruction_fibre_dialog", None)
        if (
            dialog is None
            or dialog.session is not host.session
            or dialog._document_id != host.session.document.id
        ):
            if dialog is not None:
                dialog.close()
            dialog = FibreDialog(host)
            host._reconstruction_fibre_dialog = dialog
            def clear_owner():
                if getattr(host, "_reconstruction_fibre_dialog", None) is dialog:
                    host._reconstruction_fibre_dialog = None
            dialog.finished.connect(clear_owner)
            dialog.finished.connect(dialog.deleteLater)
        if getattr(dialog, "_native_close_requested", False):
            host.statusBar().showMessage("The previous fibre workflow is still closing.")
            return
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    action.triggered.connect(show)
    menu = getattr(host, "mesh_menu", None)
    if menu is None:
        menu = next(
            (
                a.menu()
                for a in host.menuBar().actions()
                if a.menu() and a.text().replace("&", "").lower() in ("mesh", "메시")
            ),
            None,
        )
    if menu is None:
        menu = host.menuBar().addMenu("Fibre")
    menu.addAction(action)
    host.reconstruction_fibre_action = action
    return action
