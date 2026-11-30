"""External CAD interpreter selection; a frozen GUI is not a Python runtime."""

from pathlib import Path
import os
import sys


def cad_python(explicit=None, saved=None):
    value = str(explicit or os.environ.get("CAELAB_CAD_PYTHON") or saved or "")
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
