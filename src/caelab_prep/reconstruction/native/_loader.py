"""Locate an explicitly built independent native kernel."""

from __future__ import annotations
from functools import lru_cache
import ctypes
import os
from pathlib import Path
import sys


@lru_cache(maxsize=1)
def load_native() -> ctypes.CDLL:
    root = Path(__file__).resolve().parents[4]
    name = (
        "caelab_reconstruction.dll"
        if sys.platform == "win32"
        else (
            "libcaelab_reconstruction.dylib"
            if sys.platform == "darwin"
            else "libcaelab_reconstruction.so"
        )
    )
    explicit = os.environ.get("CAELAB_RECONSTRUCTION_LIBRARY")
    paths = (
        [Path(explicit)]
        if explicit
        else [
            Path(__file__).parent / name,
            root / "native/reconstruction/build" / name,
            root / "native/reconstruction/build/Release" / name,
        ]
    )
    for path in paths:
        if path.is_file():
            return ctypes.CDLL(str(path))
    raise RuntimeError(
        "Native reconstruction library is not built. Run python scripts/reconstruction/build_native.py"
    )
