"""Read-only native capability status with cancellable isolated runtime probes."""
from __future__ import annotations

import json
import math
import os
import time

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QPlainTextEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)
from shiboken6 import isValid

from ..product_identity import DISPLAY_NAME, product_settings
from ..reconstruction.support.capabilities import FEATURES, RUNTIMES, evaluate, probe_command, reference_matrix
from .cad_worker_config import cad_python
from .native_lifecycle import NativeDialog


def runtime_config(host):
    runner = getattr(host, 'reconstruction_runner_dialog', None)
    saved = product_settings('runtime')
    config = {}
    for key, widget in (('solver_root', 'solver_root'), ('starter', 'starter_exe'), ('engine', 'engine_exe')):
        config[key] = getattr(runner, widget).text() if runner is not None and isValid(runner) else str(saved.value('solver/' + widget, '') or '')
    cad = getattr(host, 'reconstruction_cad_document_dialog', None)
    config['cad_python'] = cad.worker.text() if cad is not None and isValid(cad) else cad_python(saved=product_settings('cad').value('cadPython', ''))
    return config


def context_snapshot(host):
    session = getattr(host, 'session', None)
    description = session.describe() if session is not None else {}
    busy = bool(getattr(host, '_busy', False) or getattr(getattr(host, 'modeling', None), 'active', False))
    worker_names = []
    for name in ('reconstruction_cad_document_dialog', 'reconstruction_cad_mesh_dialog', 'native_meshing_dialog', 'sph_dialog', 'fibre_dialog'):
        dialog = getattr(host, name, None)
        if dialog is not None and isValid(dialog) and (getattr(dialog, 'process', None) is not None or getattr(dialog, '_task', None) is not None or getattr(dialog, '_jobs', ())):
            busy = True; worker_names.append(name)
    live = getattr(host, '_live_control', None)
    policy = getattr(live, 'policy', None)
    connected = bool(live is not None and not getattr(live, '_closed', False) and not getattr(live, '_closing', False))
    automation = {'connected': connected}
    if policy is not None:
        automation.update({key: getattr(policy, key, None) for key in ('read_level', 'write_mode', 'run_enabled', 'max_threads', 'max_run_seconds')})
        automation['pending_approvals'] = len(policy.pending)
    return {'document_loaded': description.get('document_id') is not None,
            'document_id': description.get('document_id'), 'revision': description.get('revision'),
            'node_count': description.get('node_count', 0), 'element_count': description.get('element_count', 0),
            'busy': busy, 'active_workers': worker_names, 'automation': automation,
            'captured_at': time.time()}


def _signature(key, config):
    if key == 'cad':
        return config.get('cad_python', '')
    if key == 'solver':
        return tuple(config.get(k, '') for k in ('solver_root', 'starter', 'engine'))
    if key == 'netgen':
        from ..reconstruction.geometry_runtime import netgen_runtime
        try:
            python,_,prefix=netgen_runtime()
            return python,prefix
        except (ValueError,RuntimeError) as exc:return str(exc)
    return ''


class CapabilitiesDialog(NativeDialog):
    def __init__(self, host, *, command_factory=probe_command, probe_timeout_ms=15000):
        super().__init__(host)
        self.host = host; self.command_factory = command_factory; self.probe_timeout_ms = probe_timeout_ms
        self.process = None; self._generation = 0; self._queue = []; self._cancelled = False
        self.probes = {}; self.rows = []; self._config = {}; self._signatures = {}
        self.setObjectName('replicaCapabilitiesDialog'); self.setWindowTitle(DISPLAY_NAME + ' — capabilities and runtimes'); self.resize(1120, 740)
        layout = QVBoxLayout(self)
        note = QLabel('All implemented tools are eligible without edition or expiry limits. These checks describe this installation and document; they do not change files, permissions or feature controls.')
        note.setWordWrap(True); layout.addWidget(note)
        self.tabs = QTabWidget(); layout.addWidget(self.tabs, 1)
        page = QWidget(); box = QVBoxLayout(page); self.tabs.addTab(page, 'Capabilities')
        self.context_label = QLabel(); self.context_label.setWordWrap(True); box.addWidget(self.context_label)
        self.features = self._table(('Workflow', 'Implementation', 'Current conditions', 'Verification scope'))
        box.addWidget(self.features, 1)
        self.feature_detail = QPlainTextEdit(); self.feature_detail.setReadOnly(True); self.feature_detail.setMaximumHeight(130); box.addWidget(self.feature_detail)
        self.navigate_button = QPushButton('Open related workflow / configuration'); box.addWidget(self.navigate_button)
        self.navigate_button.clicked.connect(self.navigate_feature); self.features.itemSelectionChanged.connect(self.feature_selected)
        page = QWidget(); box = QVBoxLayout(page); self.tabs.addTab(page, 'Runtime checks')
        self.runtimes = self._table(('Runtime', 'Check result', 'Observed detail'))
        box.addWidget(self.runtimes, 1)
        self.runtime_detail = QPlainTextEdit(); self.runtime_detail.setReadOnly(True); self.runtime_detail.setMaximumHeight(170); box.addWidget(self.runtime_detail)
        self.runtime_navigation = QPushButton('Open configuration / installation help'); box.addWidget(self.runtime_navigation)
        self.runtime_navigation.clicked.connect(self.navigate_runtime); self.runtimes.itemSelectionChanged.connect(self.runtime_selected)
        from .reconstruction_geometry_runtime import open_geometry_runtime
        self.geometry_setup = QPushButton('Install / select CAD and meshing runtimes…'); box.addWidget(self.geometry_setup)
        self.geometry_setup.clicked.connect(lambda:open_geometry_runtime(self.host))
        page = QWidget(); box = QVBoxLayout(page); self.tabs.addTab(page, 'Original edition reference')
        label = QLabel('Reference comparison only — BeidPrep 2.0.1-beta documentation. This table is not Replica availability or an entitlement setting. Original Windows edition behavior was not executed.')
        label.setWordWrap(True); box.addWidget(label)
        self.reference = self._table(('Documented original workflow', 'Free', 'Pro', 'Pro+', 'Manual section'))
        data = reference_matrix(); self.reference.setRowCount(len(data['rows']))
        for i, row in enumerate(data['rows']):
            for j, value in enumerate((row['feature'].replace('_', ' '), *(row['original_editions'][e].replace('_', ' ') for e in ('Free', 'Pro', 'Pro+')), row['manual_section'])):
                self.reference.setItem(i, j, QTableWidgetItem(value))
        self.reference.resizeColumnsToContents(); box.addWidget(self.reference)
        buttons = QHBoxLayout(); layout.addLayout(buttons)
        self.refresh_button = QPushButton('Check runtimes'); self.context_button = QPushButton('Refresh document / permission status'); self.cancel_button = QPushButton('Cancel checks'); self.close_button = QPushButton('Close')
        for button in (self.refresh_button, self.context_button, self.cancel_button, self.close_button): buttons.addWidget(button)
        self.cancel_button.setEnabled(False)
        self.refresh_button.clicked.connect(self.refresh_checks); self.context_button.clicked.connect(self.refresh_context)
        self.cancel_button.clicked.connect(self.cancel); self.close_button.clicked.connect(self.close)
        self.status = QLabel('Runtime checks have not been run. Availability is not inferred from package names.'); self.status.setWordWrap(True); layout.addWidget(self.status)
        self._deadline = QTimer(self); self._deadline.setSingleShot(True); self._deadline.timeout.connect(self._timeout)
        self._advance = QTimer(self); self._advance.setSingleShot(True)
        self._advance.timeout.connect(lambda: self._next(self._advance_generation))
        self.refresh_context(); self.render_runtimes()

    @staticmethod
    def _table(headers):
        table = QTableWidget(0, len(headers)); table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers); table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.horizontalHeader().setStretchLastSection(True); table.setWordWrap(True)
        return table

    def refresh_context(self):
        try:
            self.context = context_snapshot(self.host)
            current = runtime_config(self.host)
            changed = False
            for key, value in self.probes.items():
                if key in self._signatures and self._signatures[key] != _signature(key, current):
                    value.update(state='not_checked', detail='Configuration changed after this check. Run checks again.')
                    changed = True
            if changed: self.render_runtimes()
            self.rows = evaluate(self.context, self.probes)
            self.context_label.setText(f"Context snapshot: {self.context['node_count']:,} nodes · {self.context['element_count']:,} elements · " + ('native operation active' if self.context['busy'] else 'no active model operation observed') + '. Workflow-specific model/selection validation still applies.')
            selected = self.features.currentRow(); self.features.setRowCount(len(self.rows))
            for i, row in enumerate(self.rows):
                for j, value in enumerate((row['title'], 'Implemented · eligible' if row['implemented'] else 'Not implemented', row['availability'].replace('_', ' '), row['evidence'])):
                    self.features.setItem(i, j, QTableWidgetItem(value))
            self.features.setColumnWidth(0, 260); self.features.setColumnWidth(1, 165); self.features.setColumnWidth(2, 180); self.features.resizeRowsToContents()
            if selected >= 0: self.features.selectRow(selected)
            self.feature_selected()
        except Exception as exc:
            self.status.setText('Could not refresh context: ' + str(exc))

    def render_runtimes(self):
        selected = self.runtimes.currentRow(); self.runtimes.setRowCount(len(RUNTIMES))
        for i, (key, (title, _)) in enumerate(RUNTIMES.items()):
            value = self.probes.get(key, {'state': 'not_checked', 'detail': 'Not checked in this session.'})
            for j, text in enumerate((title, value['state'].replace('_', ' '), value['detail'])):
                self.runtimes.setItem(i, j, QTableWidgetItem(text))
        self.runtimes.setColumnWidth(0, 280); self.runtimes.setColumnWidth(1, 150); self.runtimes.resizeRowsToContents()
        if selected >= 0: self.runtimes.selectRow(selected)
        self.runtime_selected()

    def feature_selected(self):
        index = self.features.currentRow()
        row = self.rows[index] if 0 <= index < len(self.rows) else None
        self.navigate_button.setEnabled(bool(row and row['navigation']))
        self.feature_detail.setPlainText('' if row is None else '\n'.join([row['evidence'], *[r['text'] for r in row['reasons']]]) or 'Entry available. The workflow performs its own input checks.')

    def runtime_selected(self):
        index = self.runtimes.currentRow(); keys = tuple(RUNTIMES)
        self.runtime_navigation.setEnabled(0 <= index < len(keys))
        self.runtime_detail.setPlainText(json.dumps(self.probes.get(keys[index], {'state': 'not_checked'}), indent=2, ensure_ascii=False) if 0 <= index < len(keys) else '')

    def refresh_checks(self, keys=None):
        if self.process is not None or getattr(self, '_native_close_requested', False): return
        keys = tuple(RUNTIMES) if keys is None or isinstance(keys, bool) else tuple(keys)
        if not keys or any(key not in RUNTIMES for key in keys): raise ValueError('Choose known runtime checks.')
        self._advance.stop(); self._generation += 1; self._cancelled = False; self._queue = list(keys); self._config = runtime_config(self.host)
        for key in keys:
            self.probes[key] = {'key': key, 'state': 'not_checked', 'detail': 'Queued for an isolated runtime check.'}
            self._signatures[key] = _signature(key, self._config)
        self.refresh_button.setEnabled(False); self.cancel_button.setEnabled(True); self._next()

    def _schedule_next(self):
        self._advance_generation = self._generation; self._advance.start(0)

    def _next(self, generation=None):
        if self.process is not None or (generation is not None and generation != self._generation): return
        if self._cancelled or getattr(self, '_native_close_requested', False):
            for key in self._queue: self.probes[key] = {'key': key, 'state': 'cancelled', 'detail': 'Cancelled before this check ran.'}
            self._queue.clear()
        if not self._queue:
            self.refresh_button.setEnabled(True); self.cancel_button.setEnabled(False); self.render_runtimes(); self.refresh_context()
            if not getattr(self, '_native_close_requested', False): self.status.setText('Checks cancelled; unfinished checks are not marked available.' if self._cancelled else 'Checks finished. Small smoke checks do not certify complete workflow or original-product equivalence.')
            return
        key = self._queue.pop(0); self._key = key; self._stdout = bytearray(); self._stderr = bytearray(); self._forced_error = None
        try:
            command, environment = self.command_factory(key, self._config)
        except Exception as exc:
            self.probes[key] = {'key': key, 'state': 'unconfigured', 'detail': str(exc)}; self._schedule_next(); return
        process = QProcess(self); self.process = process; token = self._generation
        environment_qt = QProcessEnvironment()
        for name, value in environment.items(): environment_qt.insert(str(name), str(value))
        process.setProcessEnvironment(environment_qt)
        process.readyReadStandardOutput.connect(lambda: self._collect(process))
        process.readyReadStandardError.connect(lambda: self._collect(process))
        process.finished.connect(lambda code, _status: self._finished(token, process, code))
        process.errorOccurred.connect(lambda error: self._process_error(token, process, error))
        self.probes[key] = {'key': key, 'state': 'checking', 'detail': 'Isolated process running.'}; self.render_runtimes()
        self.status.setText('Checking ' + RUNTIMES[key][0] + '…'); process.start(command[0], command[1:]); self._deadline.start(self.probe_timeout_ms)

    def _collect(self, process):
        if process is not self.process: return
        self._stdout.extend(bytes(process.readAllStandardOutput())); self._stderr.extend(bytes(process.readAllStandardError()))
        if len(self._stdout) + len(self._stderr) > 1024 * 1024:
            self._forced_error = 'Probe output exceeded 1 MiB; the check was stopped without declaring availability.'; process.kill()

    def _timeout(self):
        if self.process is not None:
            self._forced_error = 'Runtime check timed out; execution readiness is unknown.'; self.process.kill()

    def _process_error(self, token, process, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._forced_error = process.errorString(); self._finished(token, process, -1)

    def _finished(self, token, process, code):
        if process is not self.process or token != self._generation: return
        self._deadline.stop(); self._collect(process); key = self._key
        try:
            if self._cancelled or getattr(self, '_native_close_requested', False):
                result = {'key': key, 'state': 'cancelled', 'detail': 'Cancelled; no runtime success was accepted.'}
            elif self._forced_error or code != 0:
                result = {'key': key, 'state': 'failed', 'detail': self._forced_error or f'Probe process exited with code {code}. ' + self._stderr.decode('utf-8', 'replace')[-4000:]}
            else:
                result = json.loads(self._stdout)
                if not isinstance(result, dict) or result.get('schema') != 1 or result.get('key') != key or result.get('state') not in ('passed', 'configured', 'unconfigured', 'missing', 'failed') or not isinstance(result.get('detail'), str) or result.get('verified_equivalence') is not False or not isinstance(result.get('facts'), dict) or not isinstance(result.get('seconds'), (int, float)) or not math.isfinite(result['seconds']) or result['seconds'] < 0:
                    raise ValueError('Probe returned an invalid result contract.')
            self.probes[key] = result
        except Exception as exc:
            self.probes[key] = {'key': key, 'state': 'failed', 'detail': 'Runtime check could not be read: ' + str(exc)}
        process.blockSignals(True); self.process = None; process.deleteLater()
        self.render_runtimes(); self.refresh_context(); self._schedule_next()

    def cancel(self):
        self._advance.stop(); self._cancelled = True
        process = self.process
        if process is not None:
            process.terminate()
            QTimer.singleShot(200, lambda: process.kill() if isValid(process) and process.state() != QProcess.ProcessState.NotRunning else None)
        else: self._next()

    def navigate_feature(self):
        index = self.features.currentRow()
        if 0 <= index < len(self.rows): self.navigate(self.rows[index]['navigation'])

    def navigate_runtime(self):
        index = self.runtimes.currentRow()
        if 0 <= index < len(RUNTIMES): self.navigate(RUNTIMES[tuple(RUNTIMES)[index]][1])

    def navigate(self, target):
        if target == 'automation':
            live = getattr(self.host, '_live_control', None)
            if live is not None and not getattr(live, '_closed', False):
                live.automation_dock.show(); live.automation_dock.raise_(); return
            action = getattr(self.host, 'start_live_action', None)
        elif target == 'repair':
            support = getattr(self.host, 'support', None)
            if support is not None: support.open('About and notice')
            self.status.setText('Repair or reinstall the full Replica runtime. For external CAD/Netgen, choose a compatible Python installation in that workflow; rerun checks after changing it.'); return
        else:
            attributes = {'cad': 'reconstruction_cad_document_action', 'meshing': 'reconstruction_meshing_action', 'sph': 'sph_action', 'fibre': 'reconstruction_fibre_action', 'connectors': 'connectors_action', 'quality': 'reconstruction_quality_action'}
            action = getattr(self.host, attributes.get(target, ''), None)
            names = {'solver': 'reconstruction.run', 'results': 'reconstruction.results', 'cards': 'reconstruction.cards', 'curves': 'reconstruction.curves', 'meshing': 'reconstruction.meshing'}
            if action is None and target in names:
                action = next((a for a in self.host.findChildren(QAction) if a.objectName() == names[target]), None)
        if action is not None:
            if action.isEnabled(): action.trigger(); return
            self.status.setText('The existing workflow action is currently disabled by its own model/operation guard. Finish the active operation or open the required document.'); return
        self.host.show(); self.host.raise_()
        self.status.setText('Use File → Open/New for a document, or the existing workflow menu. This status window does not change feature controls or permissions.')


def open_capabilities(host):
    dialog = getattr(host, 'capabilities_dialog', None)
    if dialog is None or not isValid(dialog):
        dialog = CapabilitiesDialog(host); host.capabilities_dialog = dialog
        dialog.finished.connect(lambda: setattr(host, 'capabilities_dialog', None)); dialog.finished.connect(dialog.deleteLater)
    dialog.show(); dialog.raise_(); return dialog


def install_capabilities_action(host, menu=None):
    existing = getattr(host, 'capabilities_action', None)
    if existing is not None and isValid(existing): return existing
    menu = menu or getattr(host, 'command_menus', {}).get('Help') or host.menuBar().addMenu('Help')
    action = QAction('Capabilities and runtime status…', host); action.setObjectName('support.capabilities')
    action.triggered.connect(lambda: open_capabilities(host)); menu.addAction(action); host.capabilities_action = action
    return action
