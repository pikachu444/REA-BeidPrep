"""External CAD interpreter selection; a frozen GUI is not a Python runtime."""

from pathlib import Path
import os
import sys


def cad_python(explicit=None, saved=None):
    from ..reconstruction.geometry_runtime import cad_interpreter
    value = cad_interpreter(explicit, saved)
    if not value and not getattr(sys, "frozen", False):
        value = sys.executable
    if (
        value
        and getattr(sys, "frozen", False)
        and Path(value).expanduser().resolve() == Path(sys.executable).resolve()
    ):
        return ""
    return value


def require_cad_python(value):
    resolved = cad_python(value)
    if not resolved:
        raise ValueError(
            "Configure an external CAD Python runtime with Open CASCADE, or set CAELAB_CAD_PYTHON. The packaged GUI executable cannot run CAD worker modules."
        )
    return resolved


def cad_process_environment(value):
    from PySide6.QtCore import QProcessEnvironment
    from ..reconstruction.geometry_runtime import interpreter_environment
    environment = QProcessEnvironment()
    for key, text in interpreter_environment(require_cad_python(value)).items():
        environment.insert(key, text)
    return environment
