"""Native Help actions and owned async work; all data authored by the test."""

import json
import time
import zipfile
from pathlib import Path
from threading import Event

import pytest
from PySide6.QtCore import QSettings, Qt, QEvent, QCoreApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMainWindow, QFileDialog
from shiboken6 import isValid

from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reference_profiles import PROFILES
from caelab_prep.ui import reconstruction_support as ui
from caelab_prep.reconstruction.support.notices import NoticeStore

pytestmark = pytest.mark.usefixtures("qt_widgets")


def pump(predicate=lambda: True, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QApplication.processEvents()
        if predicate():
            return
        QTest.qWait(10)
    raise AssertionError("Owned UI work did not settle")


def simple_host(tmp_path, **kwargs):
    host = QMainWindow()
    host._settings = QSettings(
        str(tmp_path / "support.ini"), QSettings.Format.IniFormat
    )
    host.show()
    controller = ui.SupportController(
        host, guide_directory=tmp_path / "guide", **kwargs
    )
    return host, controller


@pytest.mark.parametrize("profile", tuple(PROFILES))
def test_all_profiles_real_help_actions_share_pdf_and_keep_model(profile, tmp_path):
    session = PrepSession()
    session.new_document("Own help model", {"mass": "kg", "length": "mm", "time": "s"})
    settings = QSettings(str(tmp_path / "main.ini"), QSettings.Format.IniFormat)
    host = MainWindow(
        session, enable_viewport=False, presentation=profile, settings=settings
    )
    host._allow_close = True
    host.show()
    controller = host.support
    controller.guide_directory = tmp_path / "guide"
    opened = []
    controller.open_external = lambda url: opened.append(url) or True
    before = session.document.tokens()
    try:
        host.support_actions["manual"].trigger()
        host.support_actions["information"].trigger()
        host.activateWindow()
        host.setFocus()
        pump()
        QTest.keyClick(host, Qt.Key.Key_F1)
        pump()
        assert len(opened) == 3
        assert len({url.toLocalFile() for url in opened}) == 1
        assert Path(opened[0].toLocalFile()).read_bytes().startswith(b"%PDF-")
        host.support_actions["issues"].trigger()
        pump()
        dialog = controller.dialog
        assert dialog.isVisible() and dialog.issue_table.rowCount() == 55
        issue_id = dialog.issue_table.item(0, 0).text()
        dialog.issue_search.setText(issue_id)
        pump()
        assert dialog.issue_table.rowCount() >= 1
        assert dialog.issue_table.item(0, 0).text() == issue_id
        dialog.issue_search.clear()
        dialog.issue_area.setCurrentIndex(1)
        pump()
        assert 0 < dialog.issue_table.rowCount() < 55
        host.support_actions["report"].trigger()
        pump()
        assert dialog.tabs.tabText(dialog.tabs.currentIndex()) == "Report a problem"
        assert not dialog.recipient.text()
        assert session.document.tokens() == before
    finally:
        host.close()


def test_missing_guide_and_system_viewer_failure_keep_offline_help(
    tmp_path, monkeypatch
):
    host, controller = simple_host(tmp_path, opener=lambda _: False)
    notes = []
    host.notifications = type(
        "Notes", (), {"post": lambda _, source, text: notes.append((source, text))}
    )()
    assert controller.open_manual() is False
    assert (
        controller.dialog.isVisible()
        and "No PDF viewer" in controller.dialog.status.text()
    )
    assert notes[-1][0] == "Help"
    controller.guide_html = lambda: (_ for _ in ()).throw(
        FileNotFoundError("manual.html is missing")
    )
    assert controller.open_manual() is False
    assert "manual.html is missing" in controller.dialog.status.text()
    host.close()


def own_zip(path):
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr(
            "BeidPrep_tutorial_files/Own model.rad", "/BEGIN\nOwn synthetic reference\n"
        )
    return path


def test_actual_async_offline_install_progress_and_inner_folder_open(tmp_path):
    opened = []
    host, controller = simple_host(
        tmp_path, opener=lambda url: opened.append(url) or True
    )
    dialog = controller.open("Tutorials and references")
    dialog.destination.setText(str(tmp_path / "references"))
    dialog.archive.setText(str(own_zip(tmp_path / "own.zip")))
    dialog.install_button.click()
    assert dialog._jobs and dialog.cancel_button.isEnabled()
    pump(lambda: not dialog._jobs)
    receipt = json.loads(dialog.receipt.toPlainText())
    assert (
        receipt["transfer"] == "offline_copy"
        and receipt["checksum_basis"] == "recorded_offline_copy"
    )
    assert dialog.progress.value() == 1000 and len(receipt["files"]) == 1
    dialog.open_reference_button.click()
    assert Path(opened[-1].toLocalFile()).name == "BeidPrep_tutorial_files"
    assert (Path(opened[-1].toLocalFile()) / "Own model.rad").exists()
    # A second install is a visible, nondestructive error; the first stays usable.
    dialog.install_button.click()
    pump(lambda: not dialog._jobs)
    assert "already exists" in dialog.status.text()
    dialog.open_reference_button.click()
    assert len(opened) == 2
    host.close()


def test_no_handler_and_missing_references_show_explicit_path_or_install_route(
    tmp_path,
):
    host, controller = simple_host(tmp_path, opener=lambda _: False)
    dialog = controller.open("Tutorials and references")
    dialog.open_reference_button.click()
    assert "not installed" in dialog.status.text()
    dialog.destination.setText(str(tmp_path / "references"))
    dialog.archive.setText(str(own_zip(tmp_path / "own.zip")))
    dialog.install_button.click()
    pump(lambda: not dialog._jobs)
    dialog.open_reference_button.click()
    assert (
        "No system viewer" in dialog.status.text()
        and "BeidPrep_tutorial_files" in dialog.status.text()
    )
    host.close()


def test_close_cancels_and_retains_receiver_until_actual_worker_settles(tmp_path):
    started = Event()
    release = Event()
    seen = []

    def installer(asset, destination, *, archive, cancel, progress):
        started.set()
        progress("download", 1, None)
        assert release.wait(3)
        seen.append(cancel.is_set())
        raise InterruptedError("Own transfer cancelled")

    host, controller = simple_host(tmp_path, installer=installer)
    dialog = controller.open("Tutorials and references")
    dialog.destination.setText(str(tmp_path / "references"))
    dialog.install_button.click()
    pump(started.is_set)
    dialog.close()
    assert isValid(dialog) and dialog._jobs and not dialog.isEnabled()
    release.set()
    pump(lambda: controller.dialog is None)
    assert seen == [True]
    assert not controller.settings.value("support/reference/tutorials")
    host.close()


def test_report_actual_clipboard_local_save_and_mail_draft_only(tmp_path, monkeypatch):
    opened = []
    host, controller = simple_host(
        tmp_path, opener=lambda url: opened.append(url.toString()) or False
    )
    dialog = controller.open("Report a problem")
    dialog.report_title.setText("Own unicode 오류")
    dialog.steps.setPlainText("1. Open own model\n2. Observe")
    dialog.expected.setPlainText("Expected result")
    dialog.observed.setPlainText("Observed result")
    dialog.copy_report.click()
    assert QApplication.clipboard().text() == dialog.report_preview.toPlainText()
    target = tmp_path / "draft.md"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *args: (str(target), "Markdown")
    )
    dialog.save_report.click()
    assert target.read_text() == dialog.report_preview.toPlainText()
    dialog.email_report.click()
    assert (
        opened[-1].startswith("mailto:?") and "Nothing was sent" in dialog.status.text()
    )
    dialog.recipient.setText("owner@example.org")
    dialog.email_report.click()
    assert opened[-1].startswith("mailto:owner@example.org?")
    dialog.recipient.setText("owner@example.org\r\nBcc:bad@example.org")
    before = len(opened)
    dialog.open_email()
    assert len(opened) == before and "single lines" in dialog.status.text()
    host.close()


def test_notice_nonblocking_accept_hash_version_and_decline_paths(tmp_path):
    host = QMainWindow()
    host.show()
    store = NoticeStore(tmp_path / "notice.json")
    closed = []
    assert ui.show_startup_notice(host, store=store, text="Own notice") is None
    dialog = ui.show_startup_notice(
        host,
        force=True,
        store=store,
        text="Own notice",
        version="v1",
        on_decline=lambda: closed.append(True),
    )
    assert (
        dialog.isVisible() and dialog.windowModality() == Qt.WindowModality.WindowModal
    )
    assert not store.path.exists()
    assert (
        ui.show_startup_notice(
            host, force=True, store=store, text="Own notice", version="v1"
        )
        is dialog
    )
    dialog.accept_button.click()
    pump()
    assert store.accepted("Own notice", "v1") and not closed
    assert (
        ui.show_startup_notice(
            host, force=True, store=store, text="Own notice", version="v1"
        )
        is None
    )
    dialog = ui.show_startup_notice(
        host,
        force=True,
        store=store,
        text="Own notice changed",
        version="v1",
        on_decline=lambda: closed.append(True),
    )
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    pump(lambda: bool(closed))
    assert not store.accepted("Own notice changed", "v1")
    dialog = ui.show_startup_notice(
        host,
        force=True,
        store=store,
        text="Own notice",
        version="v2",
        on_decline=lambda: closed.append(True),
    )
    dialog.decline_button.click()
    pump(lambda: len(closed) == 2)
    assert not store.accepted("Own notice", "v2")
    host.close()


def test_notice_write_failure_stays_open_without_false_acceptance(tmp_path):
    host = QMainWindow()
    host.show()
    store = NoticeStore(tmp_path / "notice.json")
    store.accept = lambda *_: (_ for _ in ()).throw(OSError("Own full disk"))
    dialog = ui.show_startup_notice(
        host, force=True, store=store, text="Own notice", on_decline=lambda: None
    )
    dialog.accept_button.click()
    pump()
    assert (
        dialog.isVisible()
        and "Own full disk" in dialog.status.text()
        and not store.path.exists()
    )
    dialog.reject()
    host.close()


def test_missing_startup_notice_cannot_record_acceptance_or_continue(
    tmp_path, monkeypatch
):
    host = QMainWindow()
    host.show()
    store = NoticeStore(tmp_path / "notice.json")
    closed = []
    monkeypatch.setattr(
        ui,
        "notice_text",
        lambda: (_ for _ in ()).throw(FileNotFoundError("Own missing notice")),
    )
    dialog = ui.show_startup_notice(
        host, force=True, store=store, on_decline=lambda: closed.append(True)
    )
    assert dialog.isVisible() and not dialog.accept_button.isEnabled()
    dialog.accept_button.click()
    assert not store.path.exists()
    dialog.decline_button.click()
    pump(lambda: bool(closed))
    host.close()


def test_declining_notice_cannot_bypass_notice_when_host_close_is_cancelled(tmp_path):
    class GuardedHost(QMainWindow):
        refuse = True

        def closeEvent(self, event):
            if self.refuse:
                event.ignore()
            else:
                event.accept()

    host = GuardedHost()
    host.show()
    store = NoticeStore(tmp_path / "notice.json")
    first = ui.show_startup_notice(host, force=True, store=store, text="Own notice")
    first.decline_button.click()
    pump(lambda: getattr(host, "first_start_notice", None) not in (None, first))
    assert (
        host.isVisible()
        and host.first_start_notice.isVisible()
        and not store.path.exists()
    )
    host.refuse = False
    host.first_start_notice.decline_button.click()
    pump(lambda: not host.isVisible())


def test_standalone_install_queues_own_notice_without_external_download(
    tmp_path, monkeypatch
):
    host = QMainWindow()
    host._settings = QSettings(str(tmp_path / "own.ini"), QSettings.IniFormat)
    host.show()
    monkeypatch.setattr(ui.sys, "frozen", True, raising=False)
    monkeypatch.setattr(ui, "data_directory", lambda *parts: tmp_path.joinpath(*parts))
    controller = ui.install_support_actions(host)
    external = []
    controller.open_external = lambda url: external.append(url) or True
    controller.installer = lambda *args, **kw: pytest.fail(
        "Startup must not download references"
    )
    assert getattr(host, "first_start_notice", None) is None
    pump(lambda: getattr(host, "first_start_notice", None) is not None)
    notice = host.first_start_notice
    assert notice.isVisible() and not external
    notice.accept_button.click()
    pump()
    assert (tmp_path / "support/notice-acceptance.json").is_file()
    host.close()


def test_reference_pdf_offline_install_opens_pdf_not_parent_directory(tmp_path):
    opened = []
    host, controller = simple_host(
        tmp_path, opener=lambda url: opened.append(url) or True
    )
    own_pdf = controller._guide_pdf()
    dialog = controller.open("Tutorials and references")
    dialog.asset.setCurrentIndex(1)
    dialog.destination.setText(str(tmp_path / "reference-pdf"))
    dialog.archive.setText(str(own_pdf))
    dialog.install_button.click()
    pump(lambda: not dialog._jobs)
    assert "Reference installed" in dialog.status.text()
    dialog.open_reference_button.click()
    pdf = Path(opened[-1].toLocalFile())
    assert pdf.name == "manual.pdf" and pdf.read_bytes() == own_pdf.read_bytes()
    host.close()


def test_publisher_page_requires_click_and_missing_browser_leaves_copyable_url(
    tmp_path,
):
    opened = []
    host, controller = simple_host(
        tmp_path, opener=lambda url: opened.append(url.toString()) or False
    )
    dialog = controller.open("Tutorials and references")
    assert not opened
    dialog.website_button.click()
    assert opened == [ui.HOMEPAGE]
    assert (
        "No browser answered" in dialog.status.text()
        and ui.HOMEPAGE in dialog.status.text()
    )
    host.close()
