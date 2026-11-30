"""Destroy real Qt ownership cycles without retaining retired windows forever."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("mode", ["native", "controller", "plain", "parent_first"])
def test_deferred_delete_outlives_cpp_destructor_then_releases_owners(mode):
    # Run the actual destructor in a separate process: a regression here is a
    # native crash, not a Python exception. No fixture owns these local windows.
    script = r'''
import gc, json, sys, weakref
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow
from shiboken6 import isValid
from caelab_prep.ui.native_lifecycle import (
    NativeDialog, deferred_delete, _pending_deletions,
)

app = QApplication([])
mode = sys.argv[1]
destroyed = []

class PlainDialog(QDialog):
    pass

class Controller:
    pass

def make_cycle(index):
    host = QMainWindow()
    dialog = PlainDialog(host) if mode == 'plain' else NativeDialog(host)
    host.destroyed.connect(lambda: destroyed.append(('host', index)))
    dialog.destroyed.connect(lambda: destroyed.append(('dialog', index)))
    if mode == 'controller':
        controller = Controller()
        controller.host = host
        dialog.controller = controller
    else:
        dialog.owner = host
    references = [weakref.ref(host), weakref.ref(dialog)]
    if mode == 'parent_first':
        deferred_delete(host)
    if mode == 'plain':
        deferred_delete(dialog)
        deferred_delete(dialog)
    else:
        dialog.deleteLater()
        dialog.deleteLater()
    return references

for index in range(25):
    references = make_cycle(index)
    assert _pending_deletions
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    # C++ deletion completes before Python ownership roots are released.
    assert references[1]() is None or not isValid(references[1]())
    if mode != 'parent_first':
        assert references[0]() is not None and isValid(references[0]())
    assert len(destroyed) >= 2 * index + 1
    app.processEvents()
    gc.collect()
    assert not _pending_deletions
    assert all(ref() is None for ref in references)
    assert destroyed.count(('host', index)) == 1
    assert destroyed.count(('dialog', index)) == 1
assert not app.topLevelWidgets()
print(json.dumps({'mode': mode, 'cycles': 25, 'destroyed': len(destroyed)}))
'''
    root = Path(__file__).resolve().parents[2]
    environment = {
        **os.environ,
        "PYTHONPATH": str(root / "src"),
        "QT_QPA_PLATFORM": "offscreen",
    }
    result = subprocess.run(
        [sys.executable, "-c", script, mode],
        cwd=root,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout
    assert '"cycles": 25' in result.stdout
    assert '"destroyed": 50' in result.stdout
