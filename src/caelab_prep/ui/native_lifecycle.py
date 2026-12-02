"""Keep native workers and their Qt receivers alive until owned work finishes."""

from __future__ import annotations

import weakref

from PySide6.QtCore import QObject, QPoint, QTimer
from PySide6.QtWidgets import QDialog, QWidget
from shiboken6 import isValid


_pending_deletions = {}


def deferred_delete(widget):
    """Keep Python owners alive through a Qt deferred widget destructor.

    A Python dialog can refer back to its Qt parent through a controller.  When
    Shiboken clears that wrapper during DeferredDelete, dropping the final
    parent reference can otherwise destroy the parent and re-enter the child's
    destructor.  A root outside that ownership cycle protects both objects.
    ``destroyed`` precedes child destruction, so release on the next event, not
    inside that signal.  This is an event boundary, not a timed grace period.
    """
    if not isValid(widget):
        return
    key = id(widget)
    if key not in _pending_deletions:
        _pending_deletions[key] = widget

        def destroyed():
            QTimer.singleShot(0, lambda: _pending_deletions.pop(key, None))

        widget.destroyed.connect(destroyed)
    QObject.deleteLater(widget)


def _jobs(dialog):
    jobs = list(getattr(dialog, "_jobs", ()) or ())
    for name in ("_task", "task"):
        job = getattr(dialog, name, None)
        if job is not None:
            jobs.append(job)
    return jobs


def _cancel_owned(dialog):
    for child in dialog.findChildren(QDialog):
        if isValid(child):
            _cancel_owned(child)
    if getattr(dialog, "_native_close_requested", False):
        return
    dialog._native_close_requested = True
    dialog._native_wait_jobs = list(_jobs(dialog))
    dialog.setEnabled(False)
    for name in ("_tag", "_token"):
        if hasattr(dialog, name):
            setattr(dialog, name, getattr(dialog, name) + 1)
    for job in dialog._native_wait_jobs:
        cancelled = getattr(job, "cancelled", None)
        if cancelled is not None:
            cancelled.set()
    cancel_event = getattr(dialog, "cancel_event", None)
    if cancel_event is not None:
        cancel_event.set()
    if getattr(dialog, "process", None) is not None:
        dialog.cancel()
    for generation in tuple(getattr(dialog, "_load_jobs", {})):
        dialog.cancel_loading(generation)
    service = getattr(dialog, "service", None)
    if service is not None and hasattr(service, "cancel") and hasattr(service, "close"):
        timer = getattr(dialog, "timer", None)
        if timer is not None:
            timer.stop()
        service.cancel()
    status = getattr(dialog, "status", None)
    if status is not None and hasattr(status, "setText"):
        status.setText(
            "Closing: cancelling owned work and waiting for native workers to finish…"
        )


def _ready(dialog):
    if any(
        not _ready(child) for child in dialog.findChildren(QDialog) if isValid(child)
    ):
        return False
    if _jobs(dialog):
        return False  # Queued result/error delivery must run before deletion.
    for job in getattr(dialog, "_native_wait_jobs", ()):
        completed = getattr(job, "completed", None)
        if completed is not None and not completed.is_set():
            return False
    if getattr(dialog, "process", None) is not None:
        return False  # Its finished/error slot clears the process reference.
    for job in getattr(dialog, "_load_jobs", {}).values():
        thread = job.get("thread")
        if (
            not job["done"].is_set()
            or (thread is not None and thread.is_alive())
            or not job["settled"]
        ):
            return False
    service = getattr(dialog, "service", None)
    if service is not None and hasattr(service, "cancel") and hasattr(service, "close"):
        if not service.close(timeout=0):
            return False
    return True


def finalize_vtk(widget):
    if not getattr(widget, "_native_finalized", False):
        widget._native_finalized = True
        # QVTK's closeEvent calls Finalize again. Keep that later Qt path on the
        # same guard, and honor a replaced public render-window accessor.
        reference = weakref.ref(widget)

        def finalize_once():
            target = reference()
            if target is not None and isValid(target):
                finalize_vtk(target)

        widget.Finalize = finalize_once
        widget.GetRenderWindow().Finalize()


def release_previews(dialog):
    """Finalize child rendering before the owner and QApplication disappear."""
    if not isValid(dialog):
        return
    for widget in dialog.findChildren(QWidget):
        if hasattr(widget, "shutdown") and hasattr(widget, "_grid"):
            widget.shutdown()
    for widget in dialog.findChildren(QWidget):
        if hasattr(widget, "GetRenderWindow") and hasattr(widget, "Finalize"):
            finalize_vtk(widget)


def request_dialog_close(dialog, result=QDialog.Rejected):
    _cancel_owned(dialog)
    dialog._native_close_result = result
    if _ready(dialog):
        timer = getattr(dialog, "_native_close_timer", None)
        if timer is not None:
            timer.stop()
        return True
    if getattr(dialog, "_native_close_timer", None) is None:
        timer = QTimer(dialog)
        timer.setInterval(20)

        def poll():
            if _ready(dialog):
                timer.stop()
                dialog.done(dialog._native_close_result)

        timer.timeout.connect(poll)
        dialog._native_close_timer = timer
    dialog._native_close_timer.start()
    return False


class NativeDialog(QDialog):
    """Escape, reject, accept and window-close share the same worker gate."""

    def fit_to_available_screen(self, margin=20):
        """Opt in after layout/show; preserve the current size if it already fits.

        The caller must make oversized content scrollable. Reducing a dialog's
        requested size cannot override a layout's minimum size. Qt supplies
        logical screen coordinates, including the platform's DPI scaling.
        """
        screen = self.screen()
        if screen is None:
            return False
        area = screen.availableGeometry().adjusted(margin, margin, -margin, -margin)
        if area.isEmpty():
            return False
        frame = self.frameGeometry()
        frame_width = max(0, frame.width() - self.width())
        frame_height = max(0, frame.height() - self.height())
        self.resize(min(self.width(), max(1, area.width() - frame_width)),
                    min(self.height(), max(1, area.height() - frame_height)))
        frame = self.frameGeometry()
        x = max(area.left(), min(frame.left(), area.right() - frame.width() + 1))
        y = max(area.top(), min(frame.top(), area.bottom() - frame.height() + 1))
        self.move(self.pos() + QPoint(x - frame.left(), y - frame.top()))
        return area.contains(self.frameGeometry())

    def deleteLater(self):
        deferred_delete(self)

    def done(self, result):
        if getattr(self, "_native_done_emitted", False):
            return
        if request_dialog_close(self, result):
            for child in reversed(self.findChildren(QDialog)):
                if isValid(child) and not getattr(child, "_native_done_emitted", False):
                    child.reject()
            self._native_done_emitted = True
            super().done(result)
            release_previews(self)

    def reject(self):
        self.done(QDialog.Rejected)

    def accept(self):
        self.done(QDialog.Accepted)

    def closeEvent(self, event):
        if request_dialog_close(self):
            self.done(QDialog.Rejected)
            event.accept()
        else:
            event.ignore()


def prepare_host_close(host):
    """Call only after the host's unsaved-file guard approves this close."""
    dialogs = [d for d in host.findChildren(QDialog) if isValid(d)]
    for dialog in dialogs:
        _cancel_owned(dialog)
    if any(not _ready(dialog) for dialog in dialogs):
        host._native_close_pending = True
        host._allow_close = True  # The original guard already approved it.
        host.setEnabled(False)
        host.statusBar().showMessage("Closing: waiting for owned native workers…")
        if getattr(host, "_native_close_timer", None) is None:
            timer = QTimer(host)
            timer.setInterval(20)

            def retry():
                active = [d for d in host.findChildren(QDialog) if isValid(d)]
                if all(_ready(d) for d in active):
                    timer.stop()
                    host.setEnabled(True)
                    host.close()

            timer.timeout.connect(retry)
            host._native_close_timer = timer
        host._native_close_timer.start()
        return False
    # Nested result dialogs and previews must die before their owner dialogs.
    for dialog in reversed(dialogs):
        if isValid(dialog):
            dialog.reject()
            release_previews(dialog)
    host._native_close_pending = False
    return True
