"""Explicit saved Tet4 subdivision, neutral boundary preview and reviewed adoption."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import threading

import numpy as np
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
                              QLabel, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget)

from ..application.tet_hex_conversion import (cancellation_scope, convert_tet4_archive,
                                              load_tet_hex_candidate)
from .native_lifecycle import NativeDialog
from .viewport import MeshViewport


class _Signals(QObject):
    finished = Signal(object, object)


class _Task(QRunnable):
    def __init__(self, operation, call, stamp, cancel):
        super().__init__()
        self.operation, self.call, self.stamp = operation, call, stamp
        self.cancel = cancel
        self.completed = threading.Event()
        self.signals = _Signals()

    def run(self):
        try:
            with cancellation_scope(self.cancel):
                self.signals.finished.emit(self.call(), None)
        except Exception as error:
            self.signals.finished.emit(None, str(error))
        finally:
            self.completed.set()


class _BoundaryCells(Sequence):
    """Produce transient viewport rows without retaining 182k Python dictionaries."""
    def __init__(self, quads, tags):
        self.quads, self.tags = quads, tags

    def __len__(self):
        return len(self.quads)

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(len(self)))]
        return {'id': int(index)+1, 'type': 'quad', 'nodes': self.quads[index]+1,
                'part_id': int(self.tags[index])+1, 'resource_id': 'tet-hex-boundary'}


class TetHexConversionDialog(NativeDialog):
    adopted = Signal(object)

    def __init__(self, host, archive=None, *, parent=None, enable_preview=True):
        super().__init__(parent or host)
        self.host, self.session, self.archive = host, host.session, archive
        self.candidate = None
        self.task = None
        self.cancel_event = threading.Event()
        self._closing = False
        self._candidate_stamp = None
        self._preview_consistent = True
        self.candidate_label = 'Tet4 to Hex8'
        self.adoption_success_text = 'Adopted every reviewed Hex8 as new parts. Undo restores the previous model.'
        self.setWindowTitle('Tet4 to Hex8 · explicit FE subdivision')
        self.resize(1080, 730)
        layout = QVBoxLayout(self)
        note = QLabel('Each Tet4 becomes four Hex8. The existing linear FE boundary is retained; '
                      'the CAD surface is not refitted. Element quality may be poor and node/memory costs increase. '
                      'Adoption creates separate Hex8 parts from this reviewed candidate.')
        note.setWordWrap(True)
        layout.addWidget(note)
        split = QSplitter()
        layout.addWidget(split, 1)
        self.viewport = MeshViewport(self) if enable_preview else None
        if self.viewport is not None:
            split.addWidget(self.viewport)
        panel = QWidget()
        controls = QVBoxLayout(panel)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(390)
        scroll.setWidget(panel)
        split.addWidget(scroll)
        split.setChildrenCollapsible(False)
        if self.viewport is not None:
            split.setStretchFactor(0, 1)
            split.setStretchFactor(1, 0)
            split.setSizes([680, 400])
        self.quality_mode = QComboBox()
        self.quality_mode.addItem('Barycentric split', False)
        self.quality_mode.addItem('Improve low-quality Hex8', True)
        self.quality_mode.setToolTip('Optimize interior vertices, split centers and shared interior Hex8 nodes while fixing CAD-tagged faces.')
        controls.addWidget(self.quality_mode)
        self.convert_button = QPushButton('Convert complete Tet4 candidate…')
        self.open_button = QPushButton('Open saved Tet-to-Hex package…')
        self.save_button = QPushButton('Save complete package elsewhere…')
        for widget in (self.convert_button, self.open_button, self.save_button):
            controls.addWidget(widget)
        self.convert_button.clicked.connect(lambda: self.convert())
        self.open_button.clicked.connect(lambda: self.open_saved())
        self.save_button.clicked.connect(lambda: self.save())
        self.summary = QLabel('No converted candidate. A complete saved Tet4/CAD package is required.')
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        controls.addWidget(self.summary)
        form = QFormLayout()
        controls.addLayout(form)
        self.material, self.property = QComboBox(), QComboBox()
        self.material_label = QLabel('Material')
        form.addRow(self.material_label, self.material)
        self.property_label = QLabel('Solid property · Isolid=1')
        form.addRow(self.property_label, self.property)
        for card in self.session.list_cards():
            family = card['keyword'].strip('/').split('/')
            if family[:1] == ['MAT']:
                self.material.addItem(f"{card['title']} [{card['keyword']}]", card['id'])
            elif family[:2] in (['PROP', 'SOLID'], ['PROP', 'TYPE14']):
                self.property.addItem(f"{card['title']} [{card['keyword']}]", card['id'])
        controls.addStretch()
        row = QHBoxLayout()
        self.adopt_button = QPushButton('Adopt as new Hex8 parts')
        self.cancel_button = QPushButton('Cancel operation')
        row.addStretch()
        row.addWidget(self.adopt_button)
        row.addWidget(self.cancel_button)
        layout.addLayout(row)
        self.adopt_button.clicked.connect(self.adopt)
        self.cancel_button.clicked.connect(self.cancel_event.set)
        self.status = QLabel('Choose an explicit conversion or reopen a complete conversion package.')
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self._buttons()

    def _stamp(self):
        state = self.session.describe()
        return state['document_id'], state['document_epoch'], state['revision']

    def _buttons(self):
        idle = self.task is None
        self.convert_button.setEnabled(idle and self.archive is not None and self.archive.mesh.dimension == 3)
        self.quality_mode.setEnabled(idle)
        self.open_button.setEnabled(idle)
        self.save_button.setEnabled(idle and self.candidate is not None)
        self.cancel_button.setEnabled(not idle)
        self.adopt_button.setEnabled(idle and self.candidate is not None and self.candidate.admissible
                                     and self._candidate_stamp == self._stamp() and self._preview_consistent)

    def _start(self, operation, call):
        if self.task is not None:
            return
        self.cancel_event.clear()
        self.task = _Task(operation, call, self._stamp(), self.cancel_event)
        task = self.task
        task.signals.finished.connect(lambda result, error: self._finished(result, error, task))
        self.status.setText(self._operation_text(operation))
        self._buttons()
        QThreadPool.globalInstance().start(task)

    def _operation_text(self, operation):
        return {'convert': 'Converting the complete FE mesh and preserving its source package…',
            'load': 'Checking every saved Hex8 against the original Tet arrays…',
            'save': 'Saving the complete source and conversion package…',
            'adopt': 'Checking native field precision and preparing all Hex8 parts…'}[operation]

    def convert(self, parent=None):
        if self.archive is None or self.task is not None:
            return
        parent = parent or QFileDialog.getExistingDirectory(self, 'Save complete Tet-to-Hex package')
        if parent:
            adaptive = self.quality_mode.currentData()
            self._start('convert', lambda: convert_tet4_archive(self.archive, parent, cancel=self.cancel_event,
                                                               adaptive_quality=adaptive))

    def open_saved(self, path=None):
        if self.task is not None:
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, 'Open Tet-to-Hex conversion', '', 'Saved conversion (archive.json report.json)')
        if path:
            self._start('load', lambda: load_tet_hex_candidate(path, cancel=self.cancel_event))

    def save(self, parent=None):
        if self.candidate is None or self.task is not None:
            return
        parent = parent or QFileDialog.getExistingDirectory(self, 'Save complete conversion elsewhere')
        if parent:
            candidate = self.candidate
            self._start('save', lambda: candidate.save(parent, self.cancel_event))

    def adopt(self):
        try:
            if self.task is not None or self.candidate is None or self._candidate_stamp != self._stamp():
                raise ValueError('Reopen or convert a current candidate before adoption.')
            if not self._preview_consistent:
                raise ValueError('The preview could not be restored. Reopen the dialog and candidate before adoption.')
            if not self.candidate.admissible:
                # Does not allocate NativeMesh on a rejected candidate.
                self.candidate.to_native_mesh()
            if getattr(self.host, '_busy', False) or self.host.file_edits.has_draft() or self.host.modeling.active:
                raise ValueError('Finish the active model operation before adoption.')
            candidate = self.candidate
            material, prop = self.material.currentData(), self.property.currentData()
            options = self._adoption_options()
            self._start('adopt', lambda: self.session._prepare_mesh_adoption(
                candidate.to_native_mesh(), material_id=material, property_id=prop, name=self.candidate_label, **options))
        except Exception as error:
            self.status.setText(str(error))
            self._buttons()

    def _adoption_options(self):
        return {}

    def _finished(self, result, error, task):
        if not task.completed.is_set():
            QTimer.singleShot(0, lambda: self._finished(result, error, task))
            return
        if task is not self.task:
            return
        self.task = None
        if self._closing:
            super().reject()
            return
        if self.cancel_event.is_set():
            self.status.setText('Operation cancelled. The previous candidate is retained.')
        elif error:
            self.status.setText(error)
        elif task.operation in ('save', 'export'):
            self.status.setText(self._artifact_complete(task.operation, result))
        elif self._stamp() != task.stamp:
            self.status.setText('The model changed during the operation. The previous candidate is retained; reopen before adoption.')
        elif task.operation == 'adopt':
            try:
                result = self.session._publish_mesh_adoption(result, expected_revision=task.stamp[2])
                self.status.setText(self.adoption_success_text)
                self.adopted.emit(result)
            except Exception as failure:
                self.status.setText(str(failure))
        else:
            previous = self.candidate
            self.candidate = result
            self._preview_consistent = False
            try:
                self._display()
                self._preview_consistent = True
                self._candidate_stamp = task.stamp
                self._show_summary()
            except Exception as failure:
                self.candidate = previous
                restored = False
                if previous is not None:
                    try:
                        self._display()
                        restored = True
                    except Exception:
                        pass
                self._preview_consistent = restored
                self.status.setText(str(failure) + (' Previous candidate and preview restored.' if restored else
                    ' Preview restoration failed; adoption is locked. Reopen the dialog and candidate.'))
        self._buttons()

    def _artifact_complete(self, operation, result):
        return f'Saved complete conversion package: {result}'

    def _show_summary(self):
        c = self.candidate
        m = c.report['metrics']
        limit = c.request['settings']['minimum_scaled_jacobian']
        improvement = ''
        if 'original_below_limit' in m:
            improvement = (f"Original minimum {m['original_minimum_scaled_jacobian']:.6g}, "
                           f"originally below limit {m['original_below_limit']:,}. "
                           f"Moved {m['moved_interior_nodes']:,} Tet controls, {m['moved_split_centers']:,} split centers "
                           f"and {m['relaxed_shared_nodes']:,} shared interior nodes.\n")
        self.summary.setText(f"{m['source_tetrahedra']:,} Tet4 → {m['hex8']:,} Hex8 (4× elements)\n"
            f"{m['source_nodes']:,} → {m['nodes']:,} nodes; arrays {m['array_bytes']/1024**2:.1f} MiB\n"
            f"Minimum scaled Jacobian: {m['minimum_scaled_jacobian']:.6g}; limit {limit:g}\n"
            f"Below limit: {m['below_limit']:,}. Original linear FE skin retained; no CAD fitting.\n"
            f"{improvement}Internal CAD interface quads retained: {m.get('internal_cad_quads', 0):,}.\n"
            'Preview shows the complete exterior Quad4 mesh. Every physical Hex8 and CAD interface remains in the saved arrays.')
        self.status.setText(('Candidate ready for explicit adoption. ' if c.admissible else
            'Preview only: quality or source-volume precision blocks adoption. ') + f'Complete package: {c.folder}')

    def _display(self):
        if self.viewport is None:
            return
        c = self.candidate
        quads = c.arrays['boundary_quads']
        used = np.unique(quads)
        identity = c.request['mesh_uuid']
        self.viewport.set_mesh({'document_id': identity, 'document_epoch': identity,
            'revision': 0, 'projection_revision': 0, 'resource_revisions': {'tet-hex-boundary': 0},
            'node_ids': used+1, 'points': c.arrays['points'][used], 'node_resources': {},
            'cells': _BoundaryCells(quads, c.arrays['boundary_tags'])})
        self.viewport.render()
        if self.viewport._render_failed:
            raise ValueError('The complete Tet-to-Hex preview could not be rendered.')

    def reject(self):
        if self.task is not None:
            self._closing = True
            self.cancel_event.set()
            self.status.setText('Closing after the owned operation stops…')
            return
        super().reject()
