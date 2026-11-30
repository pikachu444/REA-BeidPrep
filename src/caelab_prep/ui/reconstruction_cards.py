"""Virtualized native-card fields, structural previews, and atomic application."""
from __future__ import annotations

from .native_lifecycle import deferred_delete

import difflib
from dataclasses import replace
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QTableView, QTabWidget, QVBoxLayout, QWidget)

from ..reconstruction.cards import CardDocument, CardError, CardRegistry, create_card
from ..reconstruction.cards import freeform
from ..reconstruction.cards.session import (capture, check_references, commit, commit_type_change,
                                           creation_resource, declared_version)
from ..reconstruction.cards.material_attachment import (attachment_family, prepare_attachment,
                                                       commit_attachment)


class CardFieldsModel(QAbstractTableModel):
    invalid = Signal(str)
    edited = Signal()
    columns = ("Field", "Value", "Default", "Units", "Native reference", "Columns")

    def __init__(self, card, parent=None, *, locked_paths=()):
        super().__init__(parent)
        self.card = card
        self.fields = card.fields
        self.changes = {}
        self.locked_paths = frozenset(locked_paths)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.fields)

    def columnCount(self, parent=QModelIndex()):
        return len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return self.columns[section] if orientation == Qt.Orientation.Horizontal else section + 1

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        bound = self.fields[index.row()]
        value = self.changes.get(bound.path, bound.value)
        if role == Qt.ItemDataRole.ForegroundRole and bound.error and bound.path not in self.changes:
            return QColor("#d34444")
        if role == Qt.ItemDataRole.ToolTipRole:
            details = [bound.path, f"Native {bound.spec.kind}; width {bound.spec.width}"]
            if bound.error: details.append(bound.error)
            if bound.spec.suggested_values: details.append("Flag values: " + ", ".join(map(str, bound.spec.options_at(self.card.version))))
            if bound.spec.solver_ignored: details.append("The solver does not use this stored value.")
            return "\n".join(details)
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return None
        if index.column() == 0: return bound.path
        if index.column() == 1:
            if bound.error and bound.path not in self.changes: return bound.text
            return "" if value is None else str(value)
        if index.column() == 2: return "" if bound.spec.default is None else str(bound.spec.default)
        if index.column() == 3: return bound.spec.unit
        if index.column() == 4: return bound.spec.reference or ""
        return f"{bound.start + 1}–{bound.stop}"

    def flags(self, index):
        value = super().flags(index)
        return value | Qt.ItemFlag.ItemIsEditable if index.isValid() and index.column() == 1 and not self.fields[index.row()].spec.readonly and self.fields[index.row()].path not in self.locked_paths else value

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid() or index.column() != 1 or role != Qt.ItemDataRole.EditRole:
            return False
        bound = self.fields[index.row()]
        if bound.path in self.locked_paths:
            self.invalid.emit("This reviewed operation retains its native ID."); return False
        if bound.spec.readonly:
            self.invalid.emit("Change run-file identities through file management."); return False
        try:
            parsed = bound.spec.parse(str(value))
            if bound.free_index >= 0:
                freeform.render(bound.spec, parsed, self.card.version)
            else:
                bound.spec.format(parsed, version=self.card.version)
        except CardError as exc:
            self.invalid.emit(str(exc)); return False
        self.changes[bound.path] = parsed
        self.dataChanged.emit(index, index)
        self.edited.emit()
        return True


class TypeDecisionsModel(QAbstractTableModel):
    columns = ('Decision', 'Original field', 'New field', 'Value', 'Quantity', 'Reason')

    def __init__(self, draft, candidate, parent=None):
        super().__init__(parent)
        current = {field.path: field for field in candidate.fields}
        rows = []
        seen = set()
        for kind, values in (('Retained', draft.carried), ('Removed', draft.dropped), ('New', draft.new_fields)):
            for decision in values:
                path = decision.target_path
                if kind != 'Removed' and path is not None:
                    if path not in current:
                        if kind == 'Retained':
                            rows.append(('Inactive', replace(decision, reason='The edited target layout no longer reads this field.')))
                        continue
                    seen.add(path)
                    value = current[path].value
                    if value != decision.value:
                        decision = replace(decision, value=value,
                            reason=f'Target input edited after transfer; original proposal was {decision.value!r}.')
                        rows.append(('Edited', decision)); continue
                rows.append((kind, decision))
        from ..reconstruction.cards.type_change import FieldDecision
        for path, field in current.items():
            if path not in seen and not path.startswith('header.') and not (
                    field.spec.kind == 'text' and 'title' in field.spec.name.casefold()):
                rows.append(('New', FieldDecision(None, path, field.value, None,
                    'Target input activated by the edited layout.')))
        self.rows = tuple(rows)

    def rowCount(self, parent=QModelIndex()): return 0 if parent.isValid() else len(self.rows)
    def columnCount(self, parent=QModelIndex()): return len(self.columns)
    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return self.columns[section] if orientation == Qt.Orientation.Horizontal else section + 1

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid(): return None
        kind, value = self.rows[index.row()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return value.reason + ('\n' + '\n'.join(value.sources) if value.sources else '')
        if role == Qt.ItemDataRole.DisplayRole:
            return (kind, value.source_path or '', value.target_path or '',
                    '' if value.value is None else str(value.value), value.quantity or '', value.reason)[index.column()]


class CardsDialog(QDialog):
    def __init__(self, host):
        super().__init__(host)
        self.host, self.session = host, host.session
        self.registry = CardRegistry.builtin()
        self.target = self.card = None
        self.attachment_draft = None
        self.type_draft = None
        self.setObjectName("reconstructionCardsDialog")
        self.setWindowTitle("Native cards")
        self.resize(1120, 760)
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout(); layout.addLayout(toolbar)
        self.cards = QComboBox(); self.cards.setMinimumWidth(350)
        self.reload_button = QPushButton("Load card")
        self.version = QSpinBox(); self.version.setRange(1, 9999)
        self.version.setValue(declared_version(self.session) or 2026)
        toolbar.addWidget(self.cards, 1); toolbar.addWidget(self.reload_button)
        toolbar.addWidget(QLabel("Read version")); toolbar.addWidget(self.version)
        create_row = QHBoxLayout(); layout.addLayout(create_row)
        self.templates = QComboBox(); self.templates.setEditable(True)
        self.templates.addItems(self.registry.keywords())
        self.suffix = QLineEdit(); self.suffix.setPlaceholderText("Keyword suffix, e.g. 1/2")
        self.new_button = QPushButton("New card draft")
        create_row.addWidget(self.templates, 1); create_row.addWidget(self.suffix, 1); create_row.addWidget(self.new_button)
        attach_row = QHBoxLayout(); layout.addLayout(attach_row)
        self.attachment_types = QComboBox()
        self.attachment_types.addItems([k for k in self.registry.keywords() if attachment_family(k)])
        self.attach_button = QPushButton("Attach to selected material…")
        self.attach_button.setEnabled(False)
        self.attachment_roots = QComboBox()
        attach_row.addWidget(QLabel("Material failure / equation of state"))
        attach_row.addWidget(self.attachment_types, 1)
        attach_row.addWidget(self.attachment_roots, 1); attach_row.addWidget(self.attach_button)
        type_row = QHBoxLayout(); layout.addLayout(type_row)
        self.change_types = QComboBox()
        self.change_type_button = QPushButton("Preview type change…")
        self.change_type_button.setEnabled(False)
        type_row.addWidget(QLabel('Material / property type'))
        type_row.addWidget(self.change_types, 1); type_row.addWidget(self.change_type_button)
        target_row = QHBoxLayout(); layout.addLayout(target_row)
        target_row.addWidget(QLabel("Target file for new cards"))
        self.targets = QComboBox(); target_row.addWidget(self.targets, 1)
        self.filter = QLineEdit(); self.filter.setPlaceholderText("Filter field names")
        layout.addWidget(self.filter)
        split = QSplitter(); layout.addWidget(split, 1)
        self.tabs = QTabWidget(); split.addWidget(self.tabs)
        self.table = QTableView(); self.table.setAlternatingRowColors(True)
        self.tabs.addTab(self.table, "Fields")
        self.source = QPlainTextEdit(); self.source.setReadOnly(True)
        self.source.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.tabs.addTab(self.source, "Native text")
        self.diff = QPlainTextEdit(); self.diff.setReadOnly(True)
        self.diff.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.tabs.addTab(self.diff, "Changes")
        self.references = QPlainTextEdit(); self.references.setReadOnly(True)
        self.tabs.addTab(self.references, "Reference check")
        self.type_decisions = QTableView()
        self.type_decisions.setAlternatingRowColors(True)
        self.tabs.addTab(self.type_decisions, 'Type decisions')
        self.arrays = QWidget(); self.array_form = QFormLayout(self.arrays)
        split.addWidget(self.arrays); split.setSizes([900, 220])
        self.status = QLabel("Select an existing card or create a draft from a native format.")
        self.status.setWordWrap(True); layout.addWidget(self.status)
        buttons = QHBoxLayout(); layout.addLayout(buttons)
        self.preview_button = QPushButton("Preview changes")
        self.apply_button = QPushButton("Apply one Undo command")
        self.check_button = QPushButton("Check native references")
        self.reset_button = QPushButton("Discard draft")
        self.curve_button = QPushButton("Edit function curve…")
        self.curve_button.setEnabled(False)
        for button in (self.preview_button, self.apply_button, self.check_button, self.reset_button, self.curve_button): buttons.addWidget(button)
        self.reload_button.clicked.connect(self.load_selected)
        self.new_button.clicked.connect(self.new_draft)
        self.attach_button.clicked.connect(self.new_attachment)
        self.change_type_button.clicked.connect(self.new_type_draft)
        self.preview_button.clicked.connect(self.preview)
        self.apply_button.clicked.connect(self.apply)
        self.check_button.clicked.connect(self.check)
        self.reset_button.clicked.connect(self.discard_draft)
        self.curve_button.clicked.connect(self.open_curve)
        self.filter.textChanged.connect(self._filter)
        self.templates.currentTextChanged.connect(self.refresh_targets)
        self.refresh_cards()
        self.preview_button.setEnabled(False); self.apply_button.setEnabled(False)

    def refresh_cards(self, selected=None):
        self.cards.clear()
        for item in self.session.list_cards():
            self.cards.addItem(f"{item['keyword']} · {item['resource_name']}", item["id"])
        self.refresh_targets()
        if selected is not None:
            self.cards.setCurrentIndex(self.cards.findData(selected))

    def refresh_targets(self, *_):
        from ..reconstruction.files.native import graph_roots
        previous = self.targets.currentData()
        self.targets.clear()
        try:
            schema = self.registry.get(self.templates.currentText().strip(), self.version.value())
        except CardError:
            return
        seen = set()
        for root in graph_roots(self.session):
            if root["role"] != schema.stage: continue
            for resource_id in (root["resource_id"], *root["resources"]):
                if resource_id in seen: continue
                seen.add(resource_id)
                resource = self.session._model_resource(resource_id)
                self.targets.addItem(f"{schema.stage.title()} · {resource.name}", resource_id)
        if previous in seen: self.targets.setCurrentIndex(self.targets.findData(previous))

    def _ready(self):
        if self.host._busy or self.host.file_edits.has_draft() or self.host.modeling.active:
            raise CardError("Finish the active model operation before applying a card.")

    def load_selected(self):
        if self.cards.currentData() is None: return None
        try:
            target = capture(self.session, self.cards.currentData(), version=self.version.value())
            schema = self.registry.get(target.source.splitlines()[0], target.version)
            self.attachment_draft = None
            self.type_draft = None
            self.target = target
            self._present(CardDocument(target.source, schema, target.version))
            self.status.setText("Initial-state include: read-only." if target.readonly else
                "Edit values, then preview active rows. Header changes do not renumber other native references.")
            return self.card
        except Exception as exc:
            self.status.setText(str(exc)); return None

    def discard_draft(self):
        selected = self.cards.currentData()
        current = {item['id'] for item in self.session.list_cards()}
        if selected not in current:
            selected = getattr(self.host, '_selected_card_id', None)
        self.target = self.card = self.attachment_draft = self.type_draft = None
        proxy = self.table.model()
        self.table.setModel(None)
        if proxy is not None:
            model = proxy.sourceModel()
            proxy.deleteLater(); model.deleteLater()
        self.model = self.proxy = None
        decisions = self.type_decisions.model()
        self.type_decisions.setModel(None)
        if decisions is not None: decisions.deleteLater()
        while self.array_form.rowCount(): self.array_form.removeRow(0)
        self.counts = {}; self.optional_rows = {}
        for view in (self.source, self.diff, self.references): view.clear()
        for button in (self.preview_button, self.apply_button, self.curve_button,
                       self.attach_button, self.change_type_button): button.setEnabled(False)
        self.refresh_cards(selected if selected in current else None)
        if self.cards.count(): return self.load_selected()
        self.status.setText('Draft discarded. The current model contains no cards.')

    def new_draft(self):
        try:
            self._ready()
            keyword = self.templates.currentText().strip()
            if attachment_family(keyword):
                raise CardError("Load the material and use Attach to selected material so its native ID is linked correctly.")
            schema = self.registry.get(keyword, self.version.value())
            suffix = self.suffix.text().strip().strip("/")
            header = keyword + ("/" + suffix if suffix else "")
            _, values = schema.split_header(header)
            resource = creation_resource(self.session, schema, self.targets.currentData())
            target = capture(self.session, resource_id=resource.id, version=self.version.value())
            counts = {row.key: 1 for row in schema.rows if row.repeats is None}
            candidate = create_card(schema, {"header." + k: v for k, v in values.items()},
                version=target.version, repeat_counts=counts)
            self.target = target
            self.attachment_draft = None
            self.type_draft = None
            self._present(candidate)
            self.status.setText("New card draft. Fill the native fields and inspect the text before applying.")
            return candidate
        except Exception as exc:
            self.status.setText(str(exc)); return None

    def new_attachment(self):
        try:
            self._ready()
            if self.target is None or self.target.card_id is None or not self.card.schema.keyword.startswith('/MAT/'):
                raise CardError("Load the existing material first.")
            if self.prepare().text != self.target.source:
                raise CardError("Apply or discard the material edits before attaching a card.")
            draft = prepare_attachment(self.session, self.target.card_id,
                                       self.attachment_types.currentText(), version=self.target.version,
                                       resource_id=self.attachment_roots.currentData())
            self.attachment_draft = draft
            self.type_draft = None
            self.target = draft.target
            self._present(draft.candidate)
            self.status.setText(f"Material {draft.material_id}; {len(draft.existing)} existing {draft.family} card(s). "
                                + draft.placement + " Fill and review the draft before applying.")
            return draft.candidate
        except Exception as exc:
            self.status.setText(str(exc)); return None

    def new_type_draft(self):
        try:
            self._ready()
            if self.target is None or self.target.card_id is None or self.type_draft is not None:
                raise CardError('Load an existing material/property, or apply/discard the current replacement first.')
            from ..reconstruction.cards.type_change import prepare_type_change
            draft = prepare_type_change(self.prepare(), self.change_types.currentText(), registry=self.registry)
            self.type_draft = draft
            self._present(draft.candidate)
            self.tabs.setCurrentWidget(self.type_decisions)
            self.status.setText(f'{len(draft.carried)} retained; {len(draft.dropped)} removed; '
                                f'{len(draft.new_fields)} new fields. ' + ' '.join(draft.warnings)
                                + ' Model unchanged. Inspect every removal before applying.')
            return draft
        except Exception as exc:
            self.status.setText(str(exc)); return None

    def _present(self, card):
        self.card = card
        old_proxy = self.table.model()
        locked = tuple(f.path for f in card.fields if f.path.startswith('header.') and
                       (self.type_draft and (f.spec.role == 'identity' or f.spec.reference == 'UNIT') or
                        self.attachment_draft and f.spec.reference == 'MAT'))
        self.model = CardFieldsModel(card, self, locked_paths=locked)
        self.model.invalid.connect(self.status.setText)
        self.model.edited.connect(lambda: self.status.setText("Values changed. Preview updates conditional rows and arrays."))
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setFilterKeyColumn(0)
        self.proxy.setFilterFixedString(self.filter.text())
        self.table.setModel(self.proxy)
        if old_proxy is not None:
            old_model = old_proxy.sourceModel()
            old_proxy.deleteLater(); old_model.deleteLater()
        for index, width in enumerate((250, 150, 110, 90, 140, 90)): self.table.setColumnWidth(index, width)
        while self.array_form.rowCount(): self.array_form.removeRow(0)
        self.counts = {}
        for path, count in card.repeat_counts.items():
            widget = QSpinBox(); widget.setRange(0, 2**31 - 1); widget.setValue(count)
            self.array_form.addRow(path + " rows", widget); self.counts[path] = widget
        self.optional_rows = {}
        for spec in card.schema.rows:
            if spec.version.contains(card.version) and spec.is_optional(card.version):
                widget = QCheckBox("Include")
                widget.setChecked(any(row.path.startswith(spec.key + "[") for row in card.rows))
                names = ", ".join(field.name for field in spec.fields if field.kind != "blank")
                self.array_form.addRow(names or spec.key, widget); self.optional_rows[spec.key] = widget
        self.arrays.setVisible(bool(self.counts or self.optional_rows))
        self.source.setPlainText(card.text)
        self.diff.setPlainText("".join(difflib.unified_diff(self.target.source.splitlines(True), card.text.splitlines(True),
                                                          fromfile="Original", tofile="Draft")))
        writable = not self.target.readonly
        self.preview_button.setEnabled(writable); self.apply_button.setEnabled(writable)
        self.curve_button.setEnabled(writable and self.target.card_id is not None and card.schema.keyword == "/FUNCT")
        self.attach_button.setEnabled(self.target.card_id is not None and card.schema.keyword.startswith('/MAT/'))
        if self.type_draft: self.attach_button.setEnabled(False)
        self.attachment_roots.clear()
        if self.attach_button.isEnabled():
            from ..reconstruction.files.native import graph_roots
            for root in graph_roots(self.session):
                if root['role'] == 'starter' and self.target.resource_id in root['resources']:
                    resource = self.session._model_resource(root['resource_id'])
                    self.attachment_roots.addItem('Add in ' + resource.name, resource.id)
        self.change_types.clear()
        is_typed = card.schema.keyword.startswith(('/MAT/', '/PROP/'))
        if is_typed:
            from ..reconstruction.cards.type_change import type_choices
            self.change_types.addItems(type_choices(card, self.registry))
        self.change_type_button.setEnabled(writable and is_typed and self.target.card_id is not None and self.type_draft is None)
        old = self.type_decisions.model()
        self.type_decisions.setModel(TypeDecisionsModel(self.type_draft, card, self) if self.type_draft else None)
        if old is not None: old.deleteLater()
        for index, width in enumerate((90, 180, 180, 100, 180, 360)): self.type_decisions.setColumnWidth(index, width)
        self.table.setEditTriggers(QTableView.EditTrigger.DoubleClicked | QTableView.EditTrigger.EditKeyPressed
                                  if writable else QTableView.EditTrigger.NoEditTriggers)

    def _filter(self, text):
        if getattr(self, "proxy", None) is not None: self.proxy.setFilterFixedString(text)

    def prepare(self):
        if self.card is None: raise CardError("Load a card first.")
        counts = {path: widget.value() for path, widget in self.counts.items()}
        changed_counts = counts != self.card.repeat_counts
        options = {key: widget.isChecked() for key, widget in self.optional_rows.items()}
        changed_options = any(value != any(row.path.startswith(key + "[") for row in self.card.rows) for key, value in options.items())
        if changed_counts or changed_options:
            candidate = self.card.rebuild(self.model.changes, repeat_counts=counts, optional_rows=options)
        else:
            candidate = self.card.edit(self.model.changes, allow_layout_change=True)
        # The existing document codec stores replaced cards as complete lines.
        # Include the required newline in the reviewable draft before commit.
        if candidate.text != self.target.source and not candidate.text.endswith(("\n", "\r")):
            resource = self.session._model_resource(self.target.resource_id)
            candidate = CardDocument(candidate.text + resource.newline, candidate.schema, candidate.version)
        return candidate

    def preview(self):
        try:
            candidate = self.prepare()
            self._present(candidate)
            self.status.setText(f"Draft: {len(candidate.rows):,} rows, {len(candidate.fields):,} fields. Model unchanged.")
            return candidate
        except Exception as exc:
            self.status.setText(str(exc)); return None

    def apply(self):
        try:
            self._ready()
            candidate = self.prepare()
            allow_unit_loss = False
            if self.type_draft:
                source = CardDocument(self.target.source,
                    self.registry.get(self.target.source.splitlines()[0], self.target.version), self.target.version)
                unit_paths = {field.path for field in source.fields if field.path.startswith('header.')
                              and field.spec.reference == 'UNIT'}
                allow_unit_loss = any(item.source_path in unit_paths for item in self.type_draft.dropped)
            result = (commit_attachment(self.session, self.attachment_draft, candidate)
                      if self.attachment_draft else
                      commit_type_change(self.session, self.target, candidate,
                          allow_unit_loss=allow_unit_loss) if self.type_draft else
                      commit(self.session, self.target, candidate))
            self.host.refresh_document(rebuild_viewport=True)
            self.refresh_cards(result["card_id"])
            self.load_selected()
            self.status.setText("Applied one card command. Undo restores the previous source. Check references after changing IDs.")
            return result
        except Exception as exc:
            self.status.setText(str(exc)); return None

    def check(self):
        try:
            result = check_references(self.session, self.registry, version=self.version.value())
            lines = []
            for group in result["duplicates"]:
                first = group[0]
                lines.append(f"Duplicate {first['namespace']} {first['native_id']}: {len(group)} definitions")
            for item in result["missing"]:
                lines.append(f"Missing {item['namespace']} {item['native_id']} referenced at {item['path']}")
            for item in result["parse_errors"]:
                lines.append(f"Invalid field {item['path']}: {item['message']}")
            for item in result["unmodeled_cards"]:
                lines.append(f"Outside typed check: {item['keyword']} — {item['reason']}")
            if result["unchecked_references"]:
                kinds = sorted({item['namespace'] for item in result["unchecked_references"]})
                lines.append("Reference namespaces not checked: " + ", ".join(kinds))
            self.references.setPlainText("\n".join(lines) or "No duplicate identities or missing references found in the checked native fields.")
            self.tabs.setCurrentWidget(self.references)
            self.status.setText(f"{len(result['duplicates'])} duplicate identities; {len(result['missing'])} missing references; "
                f"{len(result['unmodeled_cards'])} cards outside this typed check. Solver validation remains separate.")
            return result
        except Exception as exc:
            self.status.setText(str(exc)); return None

    def open_curve(self):
        try:
            self._ready()
            if self.card is None or self.card.schema.keyword != "/FUNCT" or self.target.card_id is None:
                raise CardError("Load an existing function card first.")
            if self.prepare().text != self.target.source:
                raise CardError("Apply or discard this card draft before opening its function curve.")
            from .reconstruction_curves import open_function_curve
            return open_function_curve(self.host, self.target.card_id)
        except Exception as exc:
            self.status.setText(str(exc)); return None


def install_cards_action(host):
    host.cards_dialog = None
    def open_dialog(purpose=None):
        summary = host.session.describe()
        if not summary.get("document_id"): return
        selected = getattr(host, '_selected_card_id', None)
        if host.cards_dialog is None:
            dialog = CardsDialog(host)
            host.cards_dialog = dialog
            dialog.finished.connect(lambda: setattr(host, "cards_dialog", None))
            dialog.finished.connect(lambda: deferred_delete(dialog))
            dialog.show()
        dialog = host.cards_dialog
        if selected is not None and (dialog.target is None or dialog.target.card_id != selected
                or dialog.target.document_id != summary['document_id']
                or dialog.target.revision != summary['revision']):
            dirty = dialog.attachment_draft is not None or dialog.type_draft is not None
            if dialog.card is not None and not dirty:
                try: dirty = dialog.prepare().text != dialog.target.source
                except Exception: dirty = True
            if dirty:
                dialog.status.setText('The current card draft is retained. Apply or discard it before loading the selected object.')
            else:
                dialog.refresh_cards(selected)
                if dialog.cards.findData(selected) >= 0:
                    dialog.cards.setCurrentIndex(dialog.cards.findData(selected)); dialog.load_selected()
        dialog.raise_(); dialog.activateWindow()
        if purpose == 'type': dialog.change_types.setFocus()
        elif purpose == 'attachment': dialog.attachment_types.setFocus()
        return dialog
    action = QAction("Native cards…", host)
    action.setObjectName("reconstruction.cards")
    action.triggered.connect(open_dialog)
    menu = host.command_menus.get("Model", host.command_menus.get("Edit"))
    menu.addAction(action)
    host.cards_action = action
    change = QAction('Change material/property type…', host)
    change.setObjectName('reconstruction.cards.type_change')
    change.triggered.connect(lambda: open_dialog('type'))
    attach = QAction('Add material failure / EOS…', host)
    attach.setObjectName('reconstruction.cards.attach')
    attach.triggered.connect(lambda: open_dialog('attachment'))
    host.card_context_actions = (change, attach)
    menu.addActions(host.card_context_actions)

    def refresh(*_):
        selected = getattr(host, '_selected_card_id', None)
        keyword = next((item['keyword'].upper() for item in host.session.list_cards()
                        if item['id'] == selected), '') if selected is not None else ''
        change.setEnabled(keyword.startswith(('/MAT/', '/PROP/')))
        attach.setEnabled(keyword.startswith('/MAT/'))
    host.refresh_native_card_actions = refresh
    host.model_tree.selectedRefsChanged.connect(refresh)
    refresh()
