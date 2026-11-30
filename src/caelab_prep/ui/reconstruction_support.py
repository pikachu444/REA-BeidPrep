"""Native offline help, explicit reference downloads and reviewable report drafts."""

from __future__ import annotations
from importlib.resources import files
from pathlib import Path
from threading import Event
from uuid import uuid4
import hashlib
import json
import os
import sys

from PySide6.QtCore import (
    QObject,
    QRunnable,
    QThreadPool,
    Qt,
    QTimer,
    Signal,
    QUrl,
    QStandardPaths,
)
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
    QAbstractItemView,
)
from shiboken6 import isValid

from ..product_identity import DISPLAY_NAME, data_directory, product_settings
from ..reconstruction.support.assets import (
    catalog,
    install_reference,
    installed_entry,
    HOMEPAGE,
)
from ..reconstruction.support.issues import categories, search_issues
from ..reconstruction.support.notices import NoticeStore, NOTICE_VERSION, notice_text
from ..reconstruction.support.reports import draft_text, mailto, runtime_summary
from .native_lifecycle import NativeDialog, deferred_delete


class _DownloadSignals(QObject):
    progress = Signal(str, object, object)
    finished = Signal(object, object, object)


class _DownloadJob(QRunnable):
    def __init__(self, asset, destination, archive, installer):
        super().__init__()
        self.asset = asset
        self.destination = destination
        self.archive = archive
        self.installer = installer
        self.cancelled = Event()
        self.completed = Event()
        self.signals = _DownloadSignals()

    def run(self):
        result = error = None
        try:
            result = self.installer(
                self.asset,
                self.destination,
                archive=self.archive,
                cancel=self.cancelled,
                progress=self.signals.progress.emit,
            )
        except Exception as exc:
            error = exc
        finally:
            self.signals.finished.emit(self, result, error)
            self.completed.set()


class FirstStartNotice(QDialog):
    """One window-modal open(), no nested event loop or suppressible message."""

    def __init__(self, host, store, text, *, version=NOTICE_VERSION, on_decline=None):
        super().__init__(host)
        self.store = store
        self.text = text
        self.version = version
        self.setObjectName("replicaFirstStartNotice")
        self.setWindowTitle(DISPLAY_NAME + " — product notice")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(730, 570)
        layout = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        self.browser.setMarkdown(text)
        layout.addWidget(self.browser, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.accept_button = QPushButton("Acknowledge and continue")
        self.decline_button = QPushButton("Close application")
        buttons.addWidget(self.accept_button)
        buttons.addWidget(self.decline_button)
        layout.addLayout(buttons)
        self.accept_button.clicked.connect(self._accept_notice)
        self.decline_button.clicked.connect(self.reject)
        self.finished.connect(
            lambda result: (
                QTimer.singleShot(0, on_decline)
                if result != QDialog.DialogCode.Accepted and on_decline is not None
                else None
            )
        )

    def _accept_notice(self):
        try:
            self.store.accept(self.text, self.version)
        except Exception as exc:
            self.status.setText("Acknowledgement was not saved: " + str(exc))
            return
        self.accept()


def show_startup_notice(
    host, *, force=False, store=None, text=None, version=NOTICE_VERSION, on_decline=None
):
    """Installed standalone starts ask; source/dev runs require explicit force."""
    if not force and not getattr(sys, "frozen", False):
        return None
    store = store or NoticeStore(data_directory("support", "notice-acceptance.json"))
    existing = getattr(host, "first_start_notice", None)
    if existing is not None and isValid(existing):
        existing.raise_()
        return existing
    error = None
    try:
        text = notice_text() if text is None else text
    except Exception as exc:
        error = exc
        text = "The independent product notice is unavailable. Repair this installation before continuing."
    if error is None and store.accepted(text, version):
        return None

    def close_unacknowledged():
        # An unsaved-document guard can refuse the parent close. That decision
        # must preserve the model without silently dismissing the notice.
        if host.close() is False and isValid(host):
            QTimer.singleShot(
                0,
                lambda: show_startup_notice(
                    host,
                    force=True,
                    store=store,
                    text=None if error is not None else text,
                    version=version,
                ),
            )

    dialog = FirstStartNotice(
        host,
        store,
        text,
        version=version,
        on_decline=on_decline or close_unacknowledged,
    )
    if error is not None:
        dialog.accept_button.setEnabled(False)
        dialog.status.setText(str(error))
    host.first_start_notice = dialog
    dialog.finished.connect(lambda: setattr(host, "first_start_notice", None))
    dialog.finished.connect(lambda: deferred_delete(dialog))
    dialog.open()
    return dialog


class SupportDialog(NativeDialog):
    def __init__(self, controller):
        super().__init__(controller.host)
        self.controller = controller
        self._jobs = []
        self.setObjectName("replicaSupportDialog")
        self.setWindowTitle(DISPLAY_NAME + " — help and information")
        self.resize(1000, 720)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.pages = {}
        self._manual_page()
        self._references_page()
        self._issues_page()
        self._report_page()
        self._notice_page()
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.close)
        layout.addWidget(self.close_button)

    def _page(self, name):
        page = QWidget()
        box = QVBoxLayout(page)
        self.pages[name] = self.tabs.addTab(page, name)
        return box

    def select_page(self, name):
        self.tabs.setCurrentIndex(self.pages[name])

    def _manual_page(self):
        box = self._page("Manual")
        self.manual_browser = QTextBrowser()
        self.manual_browser.setOpenExternalLinks(False)
        try:
            self.manual_browser.setHtml(self.controller.guide_html())
        except Exception as exc:
            self.manual_browser.setPlainText(
                "The bundled Replica guide is unavailable. Repair this installation.\n"
                + str(exc)
            )
        box.addWidget(self.manual_browser, 1)
        button = QPushButton("Open guide as PDF in the system viewer")
        button.clicked.connect(self.controller.open_manual)
        box.addWidget(button)

    def _references_page(self):
        box = self._page("Tutorials and references")
        note = QLabel(
            "These are original BeidPrep references from the publisher. They are not bundled with Replica and may describe a different UI. Download or import only when you want them."
        )
        note.setWordWrap(True)
        box.addWidget(note)
        form = QFormLayout()
        box.addLayout(form)
        self.asset = QComboBox()
        for asset in catalog():
            self.asset.addItem(asset.title, asset)
        form.addRow("Reference", self.asset)
        documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        default = (
            Path(documents or Path.home() / "Documents") / "BeidPrep Replica Tutorials"
        )
        self.destination = QLineEdit(
            str(
                controller_value(
                    self.controller.settings, "support/reference-parent", default
                )
            )
        )
        self.archive = QLineEdit()
        self.archive.setPlaceholderText(
            "Blank: download from the publisher; select a local file for offline import"
        )
        self._path_row(form, "Install in", self.destination, True)
        self._path_row(form, "Local publisher file", self.archive, False)
        buttons = QHBoxLayout()
        self.install_button = QPushButton("Download / install reference")
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        self.open_reference_button = QPushButton("Open installed reference")
        self.website_button = QPushButton("Open publisher download page")
        for button in (
            self.install_button,
            self.cancel_button,
            self.open_reference_button,
            self.website_button,
        ):
            buttons.addWidget(button)
        box.addLayout(buttons)
        self.install_button.clicked.connect(self.start_download)
        self.cancel_button.clicked.connect(self.cancel_download)
        self.open_reference_button.clicked.connect(self.open_reference)
        self.website_button.clicked.connect(self.open_website)
        self.progress = QProgressBar()
        box.addWidget(self.progress)
        self.receipt = QPlainTextEdit()
        self.receipt.setReadOnly(True)
        self.receipt.setPlaceholderText(
            "The completed installation receipt will appear here."
        )
        box.addWidget(self.receipt, 1)
        select = QPushButton("Choose an existing reference installation…")
        select.clicked.connect(self.select_reference)
        box.addWidget(select)

    def _path_row(self, form, label, edit, directory):
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(edit, 1)
        button = QPushButton("Choose…")
        row.addWidget(button)
        form.addRow(label, widget)

        def choose():
            result = (
                QFileDialog.getExistingDirectory(self, label, edit.text())
                if directory
                else QFileDialog.getOpenFileName(
                    self, label, edit.text(), "Reference (*.zip *.pdf)"
                )[0]
            )
            if result:
                edit.setText(result)

        button.clicked.connect(choose)

    def _issues_page(self):
        box = self._page("Known issues")
        note = QLabel(
            "55 documented upstream issues, with independent review advice. These references do not assert that Replica has reproduced or fixed the same problem."
        )
        note.setWordWrap(True)
        box.addWidget(note)
        row = QHBoxLayout()
        self.issue_search = QLineEdit()
        self.issue_search.setPlaceholderText(
            "Search ID, area, summary or review advice"
        )
        self.issue_area = QComboBox()
        self.issue_area.addItem("All areas", None)
        for area in categories():
            self.issue_area.addItem(area, area)
        row.addWidget(self.issue_search, 1)
        row.addWidget(self.issue_area)
        box.addLayout(row)
        self.issue_count = QLabel()
        box.addWidget(self.issue_count)
        self.issue_table = QTableWidget(0, 5)
        self.issue_table.setHorizontalHeaderLabels(
            ["Reference", "Area", "Summary", "Review advice", "Manual pages"]
        )
        self.issue_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.issue_table.setWordWrap(True)
        self.issue_table.horizontalHeader().setStretchLastSection(True)
        box.addWidget(self.issue_table, 1)
        self.issue_search.textChanged.connect(self.filter_issues)
        self.issue_area.currentIndexChanged.connect(self.filter_issues)
        self.filter_issues()

    def filter_issues(self):
        rows = search_issues(
            self.issue_search.text(), area=self.issue_area.currentData()
        )
        self.issue_count.setText(f"{len(rows)} of 55 reference issues")
        self.issue_table.setRowCount(len(rows))
        for i, item in enumerate(rows):
            for j, value in enumerate(
                (
                    item["id"],
                    item["category"],
                    item["summary"],
                    item["review_advice"],
                    ", ".join(map(str, item["pdf_pages"])),
                )
            ):
                self.issue_table.setItem(i, j, QTableWidgetItem(value))
        self.issue_table.setColumnWidth(0, 75)
        self.issue_table.setColumnWidth(1, 90)
        self.issue_table.setColumnWidth(2, 250)
        self.issue_table.setColumnWidth(3, 360)
        self.issue_table.resizeRowsToContents()

    def _report_page(self):
        box = self._page("Report a problem")
        form = QFormLayout()
        box.addLayout(form)
        self.recipient = QLineEdit(
            str(
                controller_value(
                    self.controller.settings, "support/report-recipient", ""
                )
            )
        )
        self.recipient.setPlaceholderText(
            "Optional: your project maintainer; no vendor address is prefilled"
        )
        self.report_title = QLineEdit()
        self.steps = QPlainTextEdit()
        self.expected = QPlainTextEdit()
        self.observed = QPlainTextEdit()
        for label, widget in [
            ("To (optional)", self.recipient),
            ("Subject", self.report_title),
            ("Steps", self.steps),
            ("Expected", self.expected),
            ("Observed", self.observed),
        ]:
            form.addRow(label, widget)
        for edit in (self.steps, self.expected, self.observed):
            edit.setMaximumHeight(80)
        self.report_preview = QPlainTextEdit()
        self.report_preview.setReadOnly(True)
        box.addWidget(self.report_preview, 1)
        row = QHBoxLayout()
        self.copy_report = QPushButton("Copy draft")
        self.save_report = QPushButton("Save draft…")
        self.email_report = QPushButton("Open draft in email application")
        for b in (self.copy_report, self.save_report, self.email_report):
            row.addWidget(b)
        box.addLayout(row)
        for edit in (self.report_title, self.steps, self.expected, self.observed):
            edit.textChanged.connect(self.update_draft)
        self.copy_report.clicked.connect(
            lambda: QApplication.clipboard().setText(self.report_preview.toPlainText())
        )
        self.save_report.clicked.connect(self.save_draft)
        self.email_report.clicked.connect(self.open_email)
        self.update_draft()

    def update_draft(self):
        self.report_preview.setPlainText(
            draft_text(
                self.report_title.text(),
                self.steps.toPlainText(),
                self.expected.toPlainText(),
                self.observed.toPlainText(),
            )
        )

    def save_draft(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save local problem-report draft",
            "beidprep-replica-report.md",
            "Markdown (*.md);;Text (*.txt)",
        )
        if not path:
            return
        try:
            # QFileDialog supplies the explicit overwrite confirmation. Only the
            # user-selected draft is replaced; no report is sent.
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name("." + target.name + "." + uuid4().hex)
            try:
                temporary.write_text(
                    self.report_preview.toPlainText(), encoding="utf-8"
                )
                os.replace(temporary, target)
            finally:
                if temporary.exists():
                    temporary.unlink()
            self.status.setText("Local draft saved: " + str(target))
        except Exception as exc:
            self.status.setText(str(exc))

    def open_email(self):
        try:
            address = mailto(
                self.recipient.text(),
                self.report_title.text(),
                self.report_preview.toPlainText(),
            )
            if self.controller.open_external(QUrl(address)):
                self.controller.settings.setValue(
                    "support/report-recipient", self.recipient.text().strip()
                )
                self.status.setText(
                    "Draft opened in your email application. Nothing was sent by Replica."
                )
            else:
                self.status.setText(
                    "No email application answered. Copy or save the draft and send it yourself. Nothing was sent."
                )
        except Exception as exc:
            self.status.setText(str(exc))

    def _notice_page(self):
        box = self._page("About and notice")
        from .reconstruction_capabilities import open_capabilities
        capabilities = QPushButton("Capabilities and runtime status…")
        capabilities.clicked.connect(lambda: open_capabilities(self.controller.host))
        box.addWidget(capabilities)
        info = runtime_summary()
        box.addWidget(
            QLabel(
                f"{info['product']} {info['version']} · Python {info['python']}\n{info['platform']}"
            )
        )
        browser = QTextBrowser()
        browser.setOpenExternalLinks(False)
        try:
            browser.setMarkdown(notice_text())
        except Exception as exc:
            browser.setPlainText(
                "The product notice is unavailable. Repair this installation.\n"
                + str(exc)
            )
        box.addWidget(browser, 1)

    def start_download(self):
        if self._jobs:
            return
        if not self.destination.text().strip():
            self.status.setText("Choose a reference installation parent folder.")
            return
        asset = self.asset.currentData()
        archive = self.archive.text().strip() or None
        job = _DownloadJob(
            asset, self.destination.text(), archive, self.controller.installer
        )
        self._jobs.append(job)
        job.signals.progress.connect(self._progress)
        job.signals.finished.connect(self._download_finished)
        self.install_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.asset.setEnabled(False)
        self.status.setText("Reference transfer started. Existing files are preserved.")
        QThreadPool.globalInstance().start(job)

    def _progress(self, phase, current, total):
        if total:
            self.progress.setRange(0, 1000)
            self.progress.setValue(min(1000, int(1000 * current / total)))
        else:
            self.progress.setRange(0, 0)
        self.status.setText(
            f"{phase}: {current:,} bytes"
            + (f" / {total:,}" if total is not None else "")
        )

    def cancel_download(self):
        for job in self._jobs:
            job.cancelled.set()
        self.status.setText(
            "Cancellation requested; waiting for the current read to finish."
        )

    def _download_finished(self, job, result, error):
        if job in self._jobs:
            self._jobs.remove(job)
        self.install_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.asset.setEnabled(True)
        self.progress.setRange(0, 1000)
        if error is not None:
            self.status.setText(str(error))
            self.controller.note(str(error))
            return
        self.progress.setValue(1000)
        self.receipt.setPlainText(json.dumps(result, indent=2))
        key = result["asset"]["key"]
        self.controller.settings.setValue(
            "support/reference/" + key, result["installation"]
        )
        self.controller.settings.setValue("support/reference-parent", job.destination)
        message = (
            "Reference installed. SHA-256 "
            + result["download_sha256"]
            + ". "
            + (
                "Compared with the expected checksum."
                if result["checksum_basis"] == "expected_sha256"
                else "Checksum recorded; no publisher checksum was supplied."
            )
        )
        self.status.setText(message)
        self.controller.note(message)

    def open_reference(self):
        key = self.asset.currentData().key
        folder = self.controller.settings.value("support/reference/" + key)
        try:
            if not folder:
                raise FileNotFoundError(
                    "This reference is not installed. Download it, import a local publisher file, or choose an existing installation."
                )
            entry = installed_entry(folder, key=key)
            if not self.controller.open_external(QUrl.fromLocalFile(str(entry))):
                raise OSError(
                    "No system viewer or file manager opened the reference. Path: "
                    + str(entry)
                )
            self.status.setText("Opened: " + str(entry))
        except Exception as exc:
            self.status.setText(str(exc))
            self.controller.note(str(exc))

    def select_reference(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Choose completed reference installation", self.destination.text()
        )
        if not folder:
            return
        try:
            entry = installed_entry(folder, key=self.asset.currentData().key)
            self.controller.settings.setValue(
                "support/reference/" + self.asset.currentData().key, folder
            )
            self.status.setText("Selected: " + str(entry))
        except Exception as exc:
            self.status.setText(str(exc))

    def open_website(self):
        try:
            if not self.controller.open_external(QUrl(HOMEPAGE)):
                raise OSError("No browser answered. Publisher page: " + HOMEPAGE)
            self.status.setText("Opened publisher page: " + HOMEPAGE)
        except Exception as exc:
            self.status.setText(str(exc))
            self.controller.note(str(exc))


def controller_value(settings, key, default):
    value = settings.value(key)
    return default if value is None else value


class SupportController:
    def __init__(
        self,
        host,
        *,
        settings=None,
        opener=QDesktopServices.openUrl,
        installer=install_reference,
        guide_directory=None,
    ):
        self.host = host
        self.settings = (
            settings
            if settings is not None
            else getattr(host, "_settings", None) or product_settings("main")
        )
        self.open_external = opener
        self.installer = installer
        self.guide_directory = (
            Path(guide_directory)
            if guide_directory is not None
            else data_directory("support", "manual")
        )
        self.dialog = None
        self._guide = None

    def guide_html(self):
        return (
            files("caelab_prep.reconstruction.support")
            .joinpath("manual.html")
            .read_text(encoding="utf-8")
        )

    def note(self, text):
        if getattr(self.host, "notifications", None) is not None:
            self.host.notifications.post("Help", text)
        elif hasattr(self.host, "statusBar"):
            self.host.statusBar().showMessage(text)

    def open(self, page="Manual"):
        if self.dialog is None or not isValid(self.dialog):
            self.dialog = SupportDialog(self)
            self.dialog.finished.connect(lambda: setattr(self, "dialog", None))
            self.dialog.finished.connect(self.dialog.deleteLater)
        self.dialog.select_page(page)
        self.dialog.show()
        self.dialog.raise_()
        return self.dialog

    def _guide_pdf(self):
        from PySide6.QtPrintSupport import QPrinter

        html = self.guide_html()
        digest = hashlib.sha256(html.encode()).hexdigest()
        if self._guide and self._guide[0] == digest and self._guide[1].is_file():
            return self._guide[1]
        self.guide_directory.mkdir(parents=True, exist_ok=True)
        path = self.guide_directory / (
            "replica-guide-" + digest[:12] + "-" + uuid4().hex[:8] + ".pdf"
        )
        document = QTextDocument()
        document.setHtml(html)
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(path))
        document.print_(printer)
        if not path.is_file() or path.stat().st_size == 0:
            raise OSError("The local PDF guide could not be written.")
        self._guide = (digest, path)
        return path

    def open_manual(self):
        try:
            path = self._guide_pdf()
            if not self.open_external(QUrl.fromLocalFile(str(path))):
                raise OSError(
                    "No PDF viewer answered. The guide is open in the support window; PDF path: "
                    + str(path)
                )
            self.note("Opened local Replica guide: " + str(path))
            return True
        except Exception as exc:
            dialog = self.open("Manual")
            dialog.status.setText(str(exc))
            self.note(str(exc))
            return False


def install_support_actions(host):
    controller = SupportController(host)
    host.support = controller
    menus = getattr(host, "command_menus", {})
    menu = menus.get("Help")
    if menu is None:
        menu = host.menuBar().addMenu("&Help")
        menus["Help"] = menu
    actions = {}
    for key, label, callback in [
        ("manual", "Manual", controller.open_manual),
        ("information", "Help and information…", controller.open_manual),
        (
            "tutorials",
            "Tutorial files and references…",
            lambda: controller.open("Tutorials and references"),
        ),
        ("issues", "Known issues…", lambda: controller.open("Known issues")),
        ("report", "Report a problem…", lambda: controller.open("Report a problem")),
        (
            "about",
            "About and product notice…",
            lambda: controller.open("About and notice"),
        ),
    ]:
        action = QAction(label, host)
        action.setObjectName("support." + key)
        action.triggered.connect(callback)
        menu.addAction(action)
        host.addAction(action)
        actions[key] = action
    actions["manual"].setShortcut(QKeySequence(Qt.Key.Key_F1))
    from .reconstruction_capabilities import install_capabilities_action
    actions["capabilities"] = install_capabilities_action(host, menu)
    host.support_actions = actions
    if getattr(sys, "frozen", False):
        QTimer.singleShot(0, lambda: show_startup_notice(host))
    return controller
