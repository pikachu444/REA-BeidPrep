"""Product-owned identity and paths, independent of the base Prep application.

No preference lookup or automatic migration from the original application's
stores is performed. Native document/protocol formats remain explicit imports.
"""

from __future__ import annotations
from pathlib import Path
import sys
import tempfile

PRODUCT_SLUG = "beidprep-replica"
DISPLAY_NAME = "BeidPrep Replica"
ORGANIZATION = "CAELab"
SETTINGS_PREFIX = "BeidPrepReplica"
WINDOWS_APP_ID = "CAELab.BeidPrepReplica"
PORTABLE_DIRECTORY = "BeidPrep-Replica"


def settings_application(role="main", profile=None):
    if role not in {"main", "gallery", "cad", "runtime"}:
        raise ValueError("Unknown preference scope")
    suffix = "-" + str(profile) if profile else ""
    if any(c in suffix for c in "/\\\x00"):
        raise ValueError("Invalid preference profile")
    return SETTINGS_PREFIX + "-" + role + suffix


def product_settings(role="main", profile=None, *, factory=None):
    if factory is None:
        from PySide6.QtCore import QSettings

        factory = QSettings
    settings = factory(ORGANIZATION, settings_application(role, profile))
    settings.setFallbacksEnabled(False)
    return settings


def data_directory(*parts):
    from PySide6.QtCore import QStandardPaths

    base = Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation))
    return base / ORGANIZATION / SETTINGS_PREFIX / Path(*parts)


def temporary_directory(*parts):
    return Path(tempfile.gettempdir()) / PRODUCT_SLUG / Path(*parts)


def configure_application(app, *, gallery=False):
    app.setOrganizationName(ORGANIZATION)
    app.setApplicationName(DISPLAY_NAME + (" Gallery" if gallery else ""))
    app.setApplicationDisplayName(DISPLAY_NAME + (" Gallery" if gallery else ""))
    app.setDesktopFileName(PRODUCT_SLUG)
    if sys.platform == "win32":
        import ctypes

        setter = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        setter.argtypes = [ctypes.c_wchar_p]
        setter.restype = ctypes.c_long
        code = setter(WINDOWS_APP_ID)
        if code:
            raise RuntimeError(
                f"Cannot establish the distinct Windows application identity: HRESULT {code}"
            )
