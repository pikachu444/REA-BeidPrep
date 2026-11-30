import json
import threading

import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow

pytestmark = pytest.mark.usefixtures('qt_widgets')


def host(tmp_path):
    session = PrepSession()
    session.new_document('Notes own model', {'mass': 'kg', 'length': 'mm', 'time': 's'})
    settings = QSettings(str(tmp_path / 'notes.ini'), QSettings.Format.IniFormat)
    window = MainWindow(session, enable_viewport=False, settings=settings)
    window._allow_close = True
    window.show()
    QApplication.processEvents()
    return window


def reply(button, *, hide=False, seen=None):
    def answer():
        box = QApplication.activeModalWidget()
        assert isinstance(box, QMessageBox)
        if seen is not None:
            seen.append(box.checkBox() is not None)
        if hide:
            assert box.checkBox() is not None
            box.checkBox().setChecked(True)
        box.button(button).click()
    QTimer.singleShot(0, answer)


def test_status_and_diagnostics_flow_into_nonmodal_300_note_list_readonly(tmp_path):
    window = host(tmp_path)
    try:
        before = window.session.document.tokens()
        for index in range(301):
            window.statusBar().showMessage(f'Own status {index}')
        notes = window.notifications
        assert len(notes.notes.records) == 300 and notes.notes.unread == 300
        assert notes.notes.records[0].text == 'Own status 1'
        assert notes.button.text() == 'Notes: 300 new'
        window.notes_action.trigger()
        QApplication.processEvents()
        dialog = notes.dialog
        assert dialog.isVisible() and not dialog.isModal()
        assert dialog.table.rowCount() == 300 and notes.notes.unread == 0
        window._append_message('An actual model diagnostic', 'Mesh import')
        window.statusBar().showMessage('An actual model diagnostic')
        assert notes.notes.records[-1].source == 'Mesh import'
        assert notes.notes.records[-2].text == 'Own status 300'  # No duplicate status row.
        assert dialog.table.item(299, 2).text() == 'An actual model diagnostic'
        assert notes.notes.unread == 0
        dialog.close()
        QApplication.processEvents()
        window.statusBar().showMessage('After notes closed')
        assert notes.notes.unread == 1
        notes.button.click()
        QApplication.processEvents()
        assert notes.dialog.isVisible() and notes.notes.unread == 0
        assert window.session.document.tokens() == before
    finally:
        window.close()


def test_actual_information_checkbox_persists_only_choice_and_reset_reshows(tmp_path):
    window = host(tmp_path)
    try:
        notes = window.notifications
        reply(QMessageBox.StandardButton.Ok, hide=True)
        assert notes.information('tutorial.missing', 'Tutorial files', 'Own missing local folder') == QMessageBox.StandardButton.Ok
        assert notes.notes.hidden_count == 1
        # No modal event or timer is supplied for the remembered path.
        assert notes.information('tutorial.missing', 'Tutorial files', 'Own changed folder name') == QMessageBox.StandardButton.Ok
        assert notes.notes.records[-1].suppressed and notes.notes.records[-1].answer == 'Ok'
        saved = json.loads(window._settings.value(notes.settings_key))
        assert 'folder' not in json.dumps(saved)
        dialog = notes.open()
        dialog.restore_button.click()
        assert notes.notes.hidden_count == 0 and '1 message types restored' in dialog.restore_status.text()
        reply(QMessageBox.StandardButton.Ok)
        notes.information('tutorial.missing', 'Tutorial files', 'Shown again')
        assert not notes.notes.records[-1].suppressed
        reply(QMessageBox.StandardButton.Ok, hide=True)
        notes.information('tutorial.missing', 'Tutorial files', 'Remember across restart')
    finally:
        window.close()
    second = host(tmp_path)
    try:
        count = len(second.notifications.notes.records)
        second.notifications.information('tutorial.missing', 'Tutorial files', 'New session')
        assert second.notifications.notes.records[-1].suppressed
        assert len(second.notifications.notes.records) == count + 1
        assert not any(note.text == 'Remember across restart' for note in second.notifications.notes.records)
    finally:
        second.close()


def test_question_remembers_explicit_answer_but_required_question_cannot_be_hidden(tmp_path):
    window = host(tmp_path)
    try:
        notes = window.notifications
        buttons = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        reply(QMessageBox.StandardButton.No, hide=True)
        answer = notes.question('preview.wait', 'Preview running', 'Stop this preview?', buttons,
                                QMessageBox.StandardButton.No, suppressible=True)
        assert answer == QMessageBox.StandardButton.No
        assert notes.question('preview.wait', 'Preview running', 'Stop this preview?', buttons,
                              QMessageBox.StandardButton.No, suppressible=True) == answer
        assert notes.notes.records[-1].suppressed and notes.notes.records[-1].answer == 'No'
        observed = []
        reply(QMessageBox.StandardButton.Yes, seen=observed)
        # Even reusing an existing suppression key cannot hide a required box.
        assert notes.question('preview.wait', 'Required confirmation', 'A separate required decision', buttons,
                              QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes
        assert observed == [False] and not notes.notes.records[-1].suppressed
        reply(QMessageBox.StandardButton.Cancel)
        assert notes.question('preview.wait', 'Changed choices', 'New decision choices', buttons | QMessageBox.StandardButton.Cancel,
                              QMessageBox.StandardButton.Cancel, suppressible=True) == QMessageBox.StandardButton.Cancel
    finally:
        window.close()


def test_failure_boxes_are_never_suppressed_and_corrupt_settings_are_reported(tmp_path):
    settings = QSettings(str(tmp_path / 'notes.ini'), QSettings.Format.IniFormat)
    settings.setValue('messages/suppression-v1', '{broken')
    settings.sync()
    window = host(tmp_path)
    try:
        notes = window.notifications
        assert any('could not be read' in note.text for note in notes.notes.records)
        assert notes.notes.hidden_count == 0
        for method in (notes.warning, notes.critical):
            observed = []
            reply(QMessageBox.StandardButton.Ok, seen=observed)
            method('Actual failure', '<failure> stays literal')
            assert observed == [False] and not notes.notes.records[-1].suppressed
    finally:
        window.close()


def test_queued_worker_note_arrives_on_gui_without_model_changes(tmp_path):
    window = host(tmp_path)
    try:
        before = window.session.document.tokens()
        task = threading.Thread(target=lambda: window.notifications.requested.emit('Own worker', 'Worker finished'))
        task.start()
        task.join()
        QApplication.processEvents()
        assert window.notifications.notes.records[-1].source == 'Own worker'
        assert window.statusBar().currentMessage() == 'Worker finished'
        assert window.session.document.tokens() == before
    finally:
        window.close()


def test_closing_without_a_clicked_answer_does_not_remember_and_invalid_key_never_opens(tmp_path):
    window = host(tmp_path)
    try:
        notes = window.notifications
        with pytest.raises(ValueError, match='stable'):
            notes.information('', 'No stable identity', 'Do not open a box')
        def close_without_answer():
            box = QApplication.activeModalWidget()
            box.checkBox().setChecked(True)
            box.reject()
        QTimer.singleShot(0, close_without_answer)
        notes.question('own.close', 'Close test', 'Own unresolved question',
                       QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                       QMessageBox.StandardButton.No, suppressible=True)
        assert notes.notes.hidden_count == 0
    finally:
        window.close()
