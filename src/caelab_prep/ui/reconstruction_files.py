"""Reviewable native, Beid and LS-DYNA file workflows for the main window."""

from pathlib import Path
from hashlib import sha256
from threading import Event
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QProgressDialog,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from ..reconstruction.files.append import plan_append, apply_append
from ..reconstruction.files.diagnostics import (
    export_diagnostics,
    create_begin,
    create_missing_parts,
)
from ..reconstruction.files.lsdyna import convert_lsdyna, import_lsdyna
from ..reconstruction.files.native import (
    declare_units,
    graph_roots,
    create_engine,
    open_native,
)
from ..radioss.modeling import native_identity


class UnitDialog(QDialog):
    def __init__(self, parent=None, *, missing_begin=False, name="Model"):
        super().__init__(parent)
        self.setWindowTitle("Declare model units")
        layout = QVBoxLayout(self)
        label = QLabel(
            "These units describe the existing numeric values. Coordinates, loads and material values are not scaled."
        )
        label.setWordWrap(True)
        layout.addWidget(label)
        form = QFormLayout()
        layout.addLayout(form)
        self.fields = {}
        self.name = QLineEdit(name)
        self.version = QComboBox()
        for value in (140, *range(2017, 2027)):
            self.version.addItem(str(value), value)
        self.version.setCurrentIndex(self.version.findData(2026))
        if missing_begin:
            form.addRow("Model name", self.name)
            form.addRow("Deck version", self.version)
        else:
            self.name.hide()
            self.version.hide()
        for key, items in [
            ("mass", ["Mg", "kg", "g"]),
            ("length", ["mm", "cm", "m"]),
            ("time", ["s", "ms"]),
        ]:
            combo = QComboBox()
            combo.addItem("Choose…", None)
            for item in items:
                combo.addItem(item, item)
            self.fields[key] = combo
            form.addRow(key.capitalize(), combo)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        layout.addWidget(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.confirm = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.confirm.setEnabled(False)
        for combo in self.fields.values():
            combo.currentIndexChanged.connect(
                lambda: self.confirm.setEnabled(
                    all(c.currentData() for c in self.fields.values())
                )
            )

    def units(self):
        return {key: combo.currentData() for key, combo in self.fields.items()}


class RepairPartsDialog(QDialog):
    def __init__(self, controller):
        super().__init__(controller.host)
        self.controller = controller
        self.stamp = controller.stamp()
        self.setWindowTitle("Assign missing parts")
        layout = QVBoxLayout(self)
        session = controller.host.session
        cards = session.list_cards()
        known = {
            native_identity(c["keyword"])[1]
            for c in cards
            if c["keyword"].upper().startswith("/PART/")
            and native_identity(c["keyword"])
        }
        missing = sorted(
            {
                c["part_id"]
                for c in session.mesh_view()["cells"]
                if c.get("part_id") is not None
            }
            - known
        )
        self.table = QTableWidget(len(missing), 3)
        self.table.setHorizontalHeaderLabels(
            ["Missing part ID", "Existing property", "Existing material"]
        )
        layout.addWidget(self.table)
        self.assignments = {}
        for row, pid in enumerate(missing):
            self.table.setItem(row, 0, QTableWidgetItem(str(pid)))
            combos = []
            for col, ns in ((1, "PROP"), (2, "MAT")):
                combo = QComboBox()
                combo.addItem("Choose…", None)
                for card in cards:
                    identity = native_identity(card["keyword"])
                    if identity and identity[0] == ns:
                        combo.addItem(
                            f'{identity[1]} · {card.get("title") or card["keyword"]}',
                            identity[1],
                        )
                self.table.setCellWidget(row, col, combo)
                combos.append(combo)
            self.assignments[pid] = combos
        self.status = QLabel(
            "Choose existing material and property definitions. Create any missing definition in the Model menu first."
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        layout.addWidget(buttons)
        buttons.accepted.connect(self.commit)
        buttons.rejected.connect(self.reject)
        self.resize(760, 320)

    def commit(self):
        try:
            self.controller.require_stamp(self.stamp)
            if not self.controller.ready():
                return
            create_missing_parts(
                self.controller.host.session,
                {
                    pid: tuple(c.currentData() for c in combos)
                    for pid, combos in self.assignments.items()
                },
            )
            self.controller.host.refresh_document(rebuild_viewport=True)
            self.accept()
        except Exception as exc:
            self.status.setText(str(exc))


class EngineDialog(QDialog):
    def __init__(self, controller):
        super().__init__(controller.host)
        self.controller = controller
        self.stamp = controller.stamp()
        self.setWindowTitle("Create Engine file")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.name = QLineEdit("model")
        self.time = QDoubleSpinBox()
        self.time.setDecimals(10)
        self.time.setRange(1e-10, 1e12)
        self.time.setValue(1.0)
        units = (
            controller.host.session.document.resources[controller.host.session._root_id]
            .unit_context()
            .get("global")
            or {}
        )
        form.addRow("Run name", self.name)
        form.addRow(
            "End time (" + units.get("time", "units undeclared") + ")", self.time
        )
        self.status = QLabel(
            "Creates a separate Engine file. No source file is modified."
        )
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        layout.addWidget(buttons)
        buttons.accepted.connect(self.commit)
        buttons.rejected.connect(self.reject)

    def commit(self):
        try:
            self.controller.require_stamp(self.stamp)
            if not self.controller.ready():
                return
            create_engine(
                self.controller.host.session, self.name.text(), self.time.value()
            )
            self.controller.host.refresh_document(rebuild_viewport=True)
            self.accept()
        except Exception as exc:
            self.status.setText(str(exc))


class AppendDialog(QDialog):
    def __init__(self, controller, path):
        super().__init__(controller.host)
        self.controller = controller
        self.path = path
        self.plan = None
        self.setWindowTitle("Review model append")
        self.resize(760, 500)
        layout = QVBoxLayout(self)
        label = QLabel(str(path))
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(label)
        row = QHBoxLayout()
        self.auto = QCheckBox("Automatic collision-free ID offset")
        self.auto.setChecked(True)
        self.offset = QLineEdit("0")
        self.offset.setEnabled(False)
        row.addWidget(self.auto)
        row.addWidget(self.offset)
        layout.addLayout(row)
        note = QLabel(
            "The same offset is applied to typed definitions and references. Appended source files are preserved in the project archive; copied cards are inserted in this model."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Namespace", "Source ID", "New ID"])
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        controls = QHBoxLayout()
        self.inspect = QPushButton("Preview offset")
        self.apply = QPushButton("Append as one Undo")
        self.apply.setEnabled(False)
        close = QPushButton("Close")
        controls.addWidget(self.inspect)
        controls.addWidget(self.apply)
        controls.addWidget(close)
        layout.addLayout(controls)
        self.auto.toggled.connect(
            lambda value: (self.offset.setEnabled(not value), self.invalidate())
        )
        self.offset.textChanged.connect(self.invalidate)
        self.inspect.clicked.connect(self.preview)
        self.apply.clicked.connect(self.commit)
        close.clicked.connect(self.reject)

    def invalidate(self, *_):
        self.plan = None
        self.apply.setEnabled(False)

    def preview(self):
        self.invalidate()
        try:
            if not self.controller.ready():
                return
            offset = None if self.auto.isChecked() else int(self.offset.text())
            self.plan = plan_append(
                self.controller.host.session, self.path, offset=offset
            )
            self.table.setRowCount(len(self.plan.definitions))
            for i, row in enumerate(self.plan.definitions):
                for j, value in enumerate(row):
                    self.table.setItem(i, j, QTableWidgetItem(str(value)))
            self.status.setText(
                f"{len(self.plan.cards)} cards; {len(self.plan.definitions)} IDs; offset {self.plan.offset}."
            )
            self.apply.setEnabled(True)
        except Exception as exc:
            self.status.setText(str(exc))

    def commit(self):
        try:
            if self.plan is None or not self.controller.ready():
                return
            apply_append(self.controller.host.session, self.plan)
            self.controller.host.refresh_document(rebuild_viewport=True)
            self.accept()
        except Exception as exc:
            self.status.setText(str(exc))
            self.apply.setEnabled(False)


class ConversionDialog(QDialog):
    def __init__(self, controller, path, result, output_path=None):
        super().__init__(controller.host)
        self.controller = controller
        self.path = path
        self.output_path = output_path
        self.source_hash = result.source_sha256
        self.setWindowTitle("Review LS-DYNA conversion")
        self.resize(780, 430)
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                f"{result.nodes} nodes · {result.elements} elements · {result.parts} parts"
            )
        )
        messages = [
            f'Line {row["line"]}: {row["keyword"]} will not be converted'
            for row in result.unsupported
        ] + result.warnings
        self.table = QTableWidget(len(messages), 1)
        self.table.setHorizontalHeaderLabels(["Conversion diagnostic"])
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for i, message in enumerate(messages):
            self.table.setItem(i, 0, QTableWidgetItem(message))
        layout.addWidget(self.table)
        self.partial = QCheckBox(
            "Convert the supported subset and omit the listed unsupported cards"
        )
        self.partial.setVisible(bool(result.unsupported))
        layout.addWidget(self.partial)
        self.status = QLabel(
            "The source file is retained. A converted .rad is written beside it unless another output path is selected. Units must be declared after import."
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        controls = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        layout.addWidget(controls)
        self.convert = controls.button(QDialogButtonBox.StandardButton.Ok)
        self.convert.setText("Convert and open")
        self.convert.setEnabled(not result.unsupported)
        self.partial.toggled.connect(self.convert.setEnabled)
        controls.accepted.connect(self.commit)
        controls.rejected.connect(self.reject)

    def commit(self):
        if sha256(Path(self.path).read_bytes()).hexdigest() != self.source_hash:
            self.status.setText(
                "The source file changed. Inspect the conversion again."
            )
            self.convert.setEnabled(False)
            return
        self.controller.import_dyna(
            self.path,
            allow_unsupported=self.partial.isChecked(),
            output_path=self.output_path,
            review=False,
            expected_source_hash=self.source_hash,
        )
        self.accept()


class ExportReviewDialog(QDialog):
    def __init__(self, controller, filename=None):
        super().__init__(controller.host)
        self.controller = controller
        self.filename = filename
        session = controller.host.session
        self.stamp = (
            session.document.id,
            session.document.revision,
            session._document_epoch,
        )
        self.rows = export_diagnostics(session)
        self.setWindowTitle("Review native export")
        self.resize(900, 480)
        layout = QVBoxLayout(self)
        self.table = QTableWidget(len(self.rows), 5)
        self.table.setHorizontalHeaderLabels(
            ["Severity", "File", "Card", "Line", "Diagnostic"]
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for i, row in enumerate(self.rows):
            for j, key in enumerate(("severity", "path", "keyword", "line", "message")):
                self.table.setItem(i, j, QTableWidgetItem(str(row.get(key, ""))))
        self.table.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.ResizeMode.Stretch
        )
        layout.addWidget(self.table)
        self.status = QLabel(
            "No diagnostic issues found."
            if not self.rows
            else f"{len(self.rows)} diagnostic issues. Review incomplete or unsupported edits before solving."
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.acknowledge = QCheckBox(
            "Export a review copy with the listed errors or unverified edits"
        )
        layout.addWidget(self.acknowledge)
        self.blocked = any(r.get("non_overridable") for r in self.rows)
        self.needs_ack = any(r["severity"] in ("error", "unproven") for r in self.rows)
        self.acknowledge.setVisible(self.needs_ack and not self.blocked)
        repairs = QHBoxLayout()
        if any(row.get("code") == "missing_begin" for row in self.rows):
            button = QPushButton("Create BEGIN and declare units…")
            button.clicked.connect(lambda: (self.controller.units(), self.reject()))
            repairs.addWidget(button)
        if any(
            row.get("code") == "dangling_reference" and row.get("namespace") == "PART"
            for row in self.rows
        ):
            button = QPushButton("Assign missing parts…")
            button.clicked.connect(
                lambda: (
                    self.controller.show(RepairPartsDialog(self.controller)),
                    self.reject(),
                )
            )
            repairs.addWidget(button)
        layout.addLayout(repairs)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        layout.addWidget(buttons)
        self.export = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.export.setText("Export reviewed deck…")
        self.export.setEnabled(not self.blocked and not self.needs_ack)
        self.acknowledge.toggled.connect(
            lambda checked: self.export.setEnabled(checked and not self.blocked)
        )
        buttons.accepted.connect(self.commit)
        buttons.rejected.connect(self.reject)

    def commit(self):
        session = self.controller.host.session
        if self.blocked or self.needs_ack and not self.acknowledge.isChecked():
            return
        if (
            session.document.id,
            session.document.revision,
            session._document_epoch,
        ) != self.stamp:
            self.status.setText(
                "The model changed. Close this review and inspect the current model again."
            )
            self.export.setEnabled(False)
            return
        filename = self.filename
        if not filename:
            base = Path(
                session.document.save_state.path
                or self.controller.host._source_path
                or "model.rad"
            )
            suffix = (
                "_export_0000.rad" if len(graph_roots(session)) > 1 else "_export.rad"
            )
            filename, _ = self.controller.host._file_dialog().getSaveFileName(
                self,
                "Export reviewed native deck",
                str(base.with_name(base.stem + suffix)),
                "Radioss decks (*.rad)",
            )
        if filename:
            self.controller.host.export_rad_file(filename)
            self.accept()


class FilesController(QObject):
    nativeProgress = Signal(object)

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.dialogs = []
        self.native_progress = None
        self.nativeProgress.connect(self._native_progress_changed)
        self.host.operationFinished.connect(self._native_finished)

    def _native_progress_changed(self, report):
        if self.native_progress is not None:
            self.native_progress.setLabelText(
                f'{report.get("phase","Loading").capitalize()}: {report.get("path","")}\n{report.get("files",0)} files · current file {report.get("bytes",0):,} bytes'
            )

    def _native_finished(self, label, success):
        if label == "Open Radioss deck" and self.native_progress is not None:
            self.native_progress.blockSignals(True)
            self.native_progress.close()
            self.native_progress.deleteLater()
            self.native_progress = None

    def open_rad(self, path):
        if not self.ready(document=False):
            return

        def start():
            cancelled = Event()
            dialog = QProgressDialog("Reading native model…", "Cancel", 0, 0, self.host)
            dialog.setWindowTitle("Open Radioss deck")
            dialog.setWindowModality(Qt.WindowModality.WindowModal)
            dialog.setMinimumDuration(0)
            dialog.canceled.connect(cancelled.set)
            self.native_progress = dialog
            dialog.show()
            session = self.host.session
            stamp = (
                {
                    "expected_document": session.document.id,
                    "expected_revision": session.document.revision,
                }
                if session.document
                else {}
            )

            def loaded(_):
                self.host._source_path = Path(path)
                self.host._project_path = None
                self.host._selected_card_id = None
                self.host.refresh_document(rebuild_viewport=True)

            self.host._start_task(
                "Open Radioss deck",
                lambda: open_native(
                    session,
                    path,
                    progress=self.nativeProgress.emit,
                    cancelled=cancelled.is_set,
                    **stamp,
                ),
                loaded,
            )

        return self.host._before_replace(start)

    def ready(self, *, document=True):
        if self.host._busy or document and self.host.session.document is None:
            return False
        return self.host._finish_pending_edits() if document else True

    def stamp(self):
        session = self.host.session
        return session.document.id, session.document.revision, session._document_epoch

    def require_stamp(self, stamp):
        if self.host.session.document is None or self.stamp() != stamp:
            raise ValueError(
                "The model changed. Open this operation again against the current model."
            )

    def show(self, dialog):
        self.dialogs.append(dialog)
        dialog.finished.connect(
            lambda _: self.dialogs.remove(dialog) if dialog in self.dialogs else None
        )
        dialog.setModal(False)
        dialog.show()
        return dialog

    def open_file(self, path=None):
        if not self.ready(document=False):
            return
        if path is None:
            path, _ = self.host._file_dialog().getOpenFileName(
                self.host,
                "Open model",
                "",
                "Supported models (*.beid *.caeprep *.rad *.k *.key *.dyn);;All files (*)",
            )
        if not path:
            return
        suffix = Path(path).suffix.lower()
        if suffix in (".beid", ".caeprep"):
            return self.host.open_project_file(path)
        if suffix == ".rad":
            return self.open_rad(path)
        if suffix in (".k", ".key", ".dyn"):
            return self.import_dyna(path)
        self.host._show_error(
            ValueError("Choose a .beid, .caeprep, .rad, .k, .key or .dyn file.")
        )

    def open_beid(self, path=None):
        if not self.ready(document=False):
            return
        if path is None:
            path, _ = self.host._file_dialog().getOpenFileName(
                self.host, "Open Beid project", "", "Beid projects (*.beid)"
            )
        if path:
            self.host.open_project_file(path)

    def save_beid(self, path=None):
        if not self.ready():
            return
        if path is None:
            base = Path(
                self.host._project_path or self.host._source_path or "model.beid"
            )
            path, _ = self.host._file_dialog().getSaveFileName(
                self.host,
                "Save Beid project",
                str(base.with_suffix(".beid")),
                "Beid projects (*.beid)",
            )
        if path:
            self.host.save_project_file(Path(path).with_suffix(".beid"))

    def import_dyna(
        self,
        path=None,
        *,
        allow_unsupported=False,
        output_path=None,
        review=True,
        expected_source_hash=None,
    ):
        if not self.ready(document=False):
            return
        if path is None:
            path, _ = self.host._file_dialog().getOpenFileName(
                self.host,
                "Convert LS-DYNA model",
                "",
                "LS-DYNA keyword (*.k *.key *.dyn);;All files (*)",
            )
        if not path:
            return
        if review:
            self.host._start_task(
                "Review LS-DYNA conversion",
                lambda: convert_lsdyna(path, allow_unsupported=True),
                lambda result: self.show(
                    ConversionDialog(self, path, result, output_path)
                ),
            )
            return

        def reviewed(result):
            self.host.refresh_document(rebuild_viewport=True)
            text = f"Converted {result.nodes} nodes, {result.elements} elements and {result.parts} parts. Declare the source units before saving or native export."
            self.host._append_message(text, "Warning")
            for row in result.unsupported:
                self.host._append_message(
                    f'Not converted: {row["keyword"]} at source line {row["line"]}',
                    "Warning",
                )
            self.host.messages_dock.show()
            self.units()

        def start():
            session = self.host.session
            stamp = (
                {
                    "expected_document": session.document.id,
                    "expected_revision": session.document.revision,
                }
                if session.document
                else {}
            )
            self.host._start_task(
                "Convert LS-DYNA",
                lambda: import_lsdyna(
                    session,
                    path,
                    allow_unsupported=allow_unsupported,
                    output_path=output_path,
                    expected_source_hash=expected_source_hash,
                    **stamp,
                ),
                reviewed,
            )

        self.host._before_replace(start)

    def append(self, path=None):
        if not self.ready():
            return
        if path is None:
            path, _ = self.host._file_dialog().getOpenFileName(
                self.host,
                "Append Radioss model",
                "",
                "Radioss decks (*.rad);;All files (*)",
            )
        if path:
            return self.show(AppendDialog(self, path))

    def units(self):
        if not self.ready():
            return
        stamp = self.stamp()
        missing = not any(
            c["keyword"].upper() == "/BEGIN" for c in self.host.session.list_cards()
        )
        dialog = UnitDialog(
            self.host, missing_begin=missing, name=self.host.session.document.name
        )

        def apply():
            try:
                self.require_stamp(stamp)
                if not self.ready():
                    return
                if missing:
                    create_begin(
                        self.host.session,
                        dialog.name.text(),
                        dialog.units(),
                        version=dialog.version.currentData(),
                    )
                else:
                    declare_units(self.host.session, **dialog.units())
                self.host.refresh_document(rebuild_viewport=True)
            except Exception as exc:
                self.host._show_error(exc)

        dialog.accepted.connect(apply)
        return self.show(dialog)

    def engine(self):
        if self.ready():
            return self.show(EngineDialog(self))

    def review_export(self, filename=None):
        if not self.ready():
            return
        try:
            return self.show(ExportReviewDialog(self, filename))
        except Exception as exc:
            self.host._show_error(exc)


def install_files_actions(host):
    if getattr(host, "_files_controller", None) is not None:
        return host._files_controller
    controller = FilesController(host)
    host._files_controller = controller
    parent = host.command_menus.get("File") or host.menuBar().addMenu("File")
    menu = parent.addMenu("Native file workflows")
    host.files_actions = {}
    for key, title, method in [
        ("open_file", "Open supported model…", controller.open_file),
        ("open_beid", "Open Beid project…", controller.open_beid),
        ("save_beid", "Save as Beid project…", controller.save_beid),
        ("import_lsdyna", "Convert LS-DYNA…", controller.import_dyna),
        ("append", "Append Radioss model…", controller.append),
        ("engine", "Create Engine file…", controller.engine),
        ("units", "Declare model units…", controller.units),
        ("review_export", "Review and export Radioss…", controller.review_export),
    ]:
        action = QAction(title, host)
        action.setObjectName("files." + key)
        action.triggered.connect(lambda checked=False, fn=method: fn())
        menu.addAction(action)
        host.files_actions[key] = action
    return controller
