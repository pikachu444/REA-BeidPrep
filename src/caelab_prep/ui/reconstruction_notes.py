"""Nonmodal session notes and explicitly eligible remembered message answers."""
from __future__ import annotations

import json

from PySide6.QtCore import QObject, Qt, Signal, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QAbstractItemView)
from shiboken6 import isValid

from ..reconstruction.notifications import Notes
from .native_lifecycle import NativeDialog


class NotesDialog(NativeDialog):
    def __init__(self, controller):
        super().__init__(controller.host)
        self.controller = controller
        self.setWindowTitle('Session notes')
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(900, 420)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Latest 300 notes for this application session. Model data is unchanged.'))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(['Time', 'Source', 'Note / remembered answer'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        self.restore_button = QPushButton()
        self.restore_button.clicked.connect(self.restore)
        self.restore_status = QLabel()
        buttons.addWidget(self.restore_button)
        buttons.addWidget(self.restore_status, 1)
        layout.addLayout(buttons)
        self.controller.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        if not isValid(self) or getattr(self, '_native_done_emitted', False):
            return
        records = self.controller.notes.records
        self.table.setRowCount(len(records))
        for row, note in enumerate(records):
            text = note.text
            if note.answer is not None:
                text += '\n' + ('Remembered answer: ' if note.suppressed else 'Answer: ') + note.answer
            elif note.suppressed:
                text += '\nHidden informational message.'
            for column, value in enumerate((note.time, note.source, text)):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        self.table.resizeRowsToContents()
        self.table.scrollToBottom()
        count = self.controller.notes.hidden_count
        self.restore_button.setText(f'Show all hidden messages again ({count})')
        self.restore_button.setEnabled(bool(count))
        if self.isVisible():
            self.controller.mark_read()

    def restore(self):
        count = self.controller.show_all()
        self.restore_status.setText(f'{count} message types restored.')

    def showEvent(self, event):
        super().showEvent(event)
        self.controller.mark_read()


class NotesController(QObject):
    changed = Signal()
    requested = Signal(str, str)
    settings_key = 'messages/suppression-v1'

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.dialog = None
        self._forwarding = False
        self._pending_status = None
        problem = None
        try:
            raw = host._settings.value(self.settings_key)
            self.notes = Notes(json.loads(raw) if raw else None)
        except (ValueError, TypeError):
            self.notes = Notes()
            problem = 'Saved message preferences could not be read. No message types are hidden.'
        self.button = QPushButton('Notes')
        self.button.clicked.connect(self.open)
        host.statusBar().addPermanentWidget(self.button)
        host.statusBar().messageChanged.connect(self._status_changed)
        self.requested.connect(self.post, Qt.ConnectionType.QueuedConnection)
        self._update_button()
        if problem:
            self.post('Preferences', problem, show_status=False)

    def _update_button(self):
        count = self.notes.unread
        self.button.setText(f'Notes: {count} new' if count else 'Notes')

    def _notify(self):
        self._update_button()
        self.changed.emit()

    def _status_changed(self, text):
        if not text or self._forwarding:
            return
        if self._pending_status == text:
            self._pending_status = None
            return
        self.notes.add('Status', text)
        self._notify()

    def post(self, source, text, *, show_status=True):
        text = str(text)
        if not text.strip():
            return None
        note = self.notes.add(str(source), text)
        if show_status:
            self._forwarding = True
            try:
                self.host.statusBar().showMessage(text, 8000)
            finally:
                self._forwarding = False
        else:
            # Controller diagnostic paths often display this same message on
            # the status bar immediately after adding their diagnostic row.
            self._pending_status = text
            QTimer.singleShot(0, self._clear_pending)
        self._notify()
        return note

    def _clear_pending(self):
        self._pending_status = None

    def mark_read(self):
        self.notes.mark_read()
        self._update_button()

    def _save(self):
        self.host._settings.setValue(self.settings_key, json.dumps(self.notes.preferences(), ensure_ascii=True))
        self.host._settings.sync()

    def show_all(self):
        count = self.notes.show_all()
        self._save()
        self._notify()
        return count

    def open(self):
        if self.dialog is None or not isValid(self.dialog) or getattr(self.dialog, '_native_done_emitted', False):
            self.dialog = NotesDialog(self)
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
        self.mark_read()
        return self.dialog

    def _message(self, key, title, text, buttons, default_button, icon, *, suppressible):
        choices = {button.name: button for button in QMessageBox.StandardButton
                   if button != QMessageBox.StandardButton.NoButton and button & buttons}
        if not choices or default_button not in choices.values():
            raise ValueError('A message requires an explicit valid default answer.')
        if suppressible:
            self.notes._choice(key, default_button.name, choices)
        previous = self.notes.answer(key, choices) if suppressible else None
        if previous is not None:
            self.notes.add(title, text, answer=previous, suppressed=True)
            self._forwarding = True
            try:
                self.host.statusBar().showMessage(text.replace('\n', ' ') + ' (remembered answer: ' + previous + ')', 8000)
            finally:
                self._forwarding = False
            self._notify()
            return choices[previous]
        box = QMessageBox(icon, title, text, buttons, self.host)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setDefaultButton(default_button)
        checkbox = None
        if suppressible:
            checkbox = QCheckBox("Don't show this again")
            box.setCheckBox(checkbox)
        answer = QMessageBox.StandardButton(box.exec())
        name = answer.name if answer in choices.values() else None
        self.notes.add(title, text, answer=name)
        if checkbox is not None and checkbox.isChecked() and name is not None and box.clickedButton() is not None:
            self.notes.remember(key, name, choices)
            self._save()
        self._notify()
        box.deleteLater()
        return answer

    def information(self, key, title, text):
        return self._message(key, title, text, QMessageBox.StandardButton.Ok, QMessageBox.StandardButton.Ok,
                             QMessageBox.Icon.Information, suppressible=True)

    def question(self, key, title, text, buttons, default_button, *, suppressible=False):
        return self._message(key, title, text, buttons, default_button, QMessageBox.Icon.Question,
                             suppressible=suppressible)

    def warning(self, title, text):
        return self._message('', title, text, QMessageBox.StandardButton.Ok, QMessageBox.StandardButton.Ok,
                             QMessageBox.Icon.Warning, suppressible=False)

    def critical(self, title, text):
        return self._message('', title, text, QMessageBox.StandardButton.Ok, QMessageBox.StandardButton.Ok,
                             QMessageBox.Icon.Critical, suppressible=False)


def install_notes_action(host):
    host.notifications = NotesController(host)
    action = QAction('Session notes…', host)
    action.triggered.connect(host.notifications.open)
    host.notes_action = action
    menu = host.command_menus.get('View')
    if menu is not None:
        menu.addAction(action)
    host.addAction(action)
