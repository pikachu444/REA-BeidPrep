# Qt deferred deletion ownership regression

On Linux, CPython 3.12.14 and PySide6 6.12.0, a minimal `QDialog`
subclass with a Python reference back to its `QMainWindow` parent crashed
during deferred deletion after the caller released its local references.
No worker, VTK, OCC, product model or event polling timer was required.
Replacing the Python back-reference with an external owner kept the same
native deletion path alive and prevented the crash.

The independently reproduced support case completed its cancellation
assertions, then crashed at the next `QApplication.processEvents()` during
test teardown. Retaining the QRunnable, disabling its automatic deletion,
parenting its signal object and disconnecting the close timer did not fix it.
Retaining the dialog or its parent through the native destructor did.

`ui.native_lifecycle.deferred_delete(widget)` now keeps an external Python
root until the widget's native destruction has completed. Its `destroyed`
callback queues release on the next Qt event. It does not release the last
parent reference while the child destructor is still active. There is no
elapsed-time grace period, polling limit or permanently retained window.
Repeated scheduling is idempotent. `NativeDialog.deleteLater()` uses this
helper; the plain-dialog retirement hooks for cards, curves, shells, morph,
connectors, region selection, equivalence and coordinate editing use it too.
The first-start notice uses the same helper.

Qt's [QObject documentation](https://doc.qt.io/qt-6/qobject.html) establishes
that deferred deletion runs through the event loop, parent destruction
deletes children, and `destroyed` is emitted before child destruction.
The queued release therefore occurs after the entire native destructor,
rather than inside its notification.

Validation:

- The new subprocess regression exercises direct and controller-mediated
  back-references, a plain QDialog, parent-first deletion and repeated
  scheduling: 25 cycles per mode, 100 cycles total. Every cycle verifies
  exactly one parent and child destruction, an empty pending registry and
  collectible Python wrappers after event delivery.
- Removing the NativeDialog override from the same minimal regression
  reproduces exit `-11`; the corrected path completes all 25 cycles.
- The original support cancellation test passes in three fresh processes.
- The new regressions, complete support suite and existing native lifecycle
  suite pass together: 193 tests, no skips.

This is evidence for a specific reproducible Qt ownership defect. It does
not establish that the earlier frozen full-suite SIGSEGV or separate SIGKILL
had the same cause. Windows lifetime behavior has not been tested here.
