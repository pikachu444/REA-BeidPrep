"""Independent native tetrahedralization and exact-sign geometric predicates.

The independent PLC path preserves requested triangles or returns a refusal.
It is not a claim that element order, general recovery reach, or throughput is
identical to the reference application. Interior refinement uses bounded edge
bisection and quality improvement of added nodes; original nodes stay fixed.
"""
from __future__ import annotations

import ctypes as ct
from dataclasses import dataclass, field
from functools import lru_cache
import json
from typing import Any

import numpy as np

from ._loader import load_native


class _Options(ct.Structure):
    _fields_ = [(name, ct.c_uint32) for name in ("seed", "recovery_passes", "quality_passes", "max_points")] + [
        (name, ct.c_double) for name in ("refine_h", "refine_ratio", "quality_target", "minimum_quality")
    ] + [("quality_gate", ct.c_int), ("allow_star_recovery", ct.c_int)]


@lru_cache(maxsize=1)
def _library():
    lib = load_native()
    double_p = ct.POINTER(ct.c_double)
    u32_p, u64_p = ct.POINTER(ct.c_uint32), ct.POINTER(ct.c_uint64)
    lib.caelab_tetra_orient3d.argtypes = [double_p, ct.c_int]
    lib.caelab_tetra_orient3d.restype = ct.c_int
    lib.caelab_tetra_insphere.argtypes = [double_p, ct.c_int]
    lib.caelab_tetra_insphere.restype = ct.c_int
    lib.caelab_tetra_quality.argtypes = [double_p, ct.c_int, ct.c_double]
    lib.caelab_tetra_quality.restype = ct.c_double
    lib.caelab_tetra_quality_mesh.argtypes = [double_p, ct.c_uint64, u32_p, ct.c_uint64, ct.c_int, ct.c_double, double_p]
    lib.caelab_tetra_quality_mesh.restype = ct.c_int
    lib.caelab_tetra_build.argtypes = [double_p, ct.c_uint64, u32_p, ct.c_uint64, u64_p, ct.POINTER(_Options)]
    lib.caelab_tetra_build.restype = ct.c_void_p
    for name in ("status", "message", "diagnostics", "point_count", "cell_count"):
        function = getattr(lib, "caelab_tetra_" + name)
        function.argtypes = [ct.c_void_p]
        function.restype = ct.c_int if name == "status" else ct.c_char_p if name in ("message", "diagnostics") else ct.c_uint64
    for name, pointer in (("points", double_p), ("cells", u32_p), ("masks", u64_p)):
        function = getattr(lib, "caelab_tetra_copy_" + name)
        function.argtypes = [ct.c_void_p, pointer, ct.c_uint64]
        function.restype = ct.c_int
    lib.caelab_tetra_free.argtypes = [ct.c_void_p]
    lib.caelab_tetra_free.restype = None
    return lib


def _points(value, count=None):
    points = np.ascontiguousarray(value, dtype=np.float64)
    if points.ndim != 2 or points.shape[1] != 3 or (count is not None and len(points) != count):
        raise ValueError(f"coordinates must have shape ({count if count else 'N'}, 3)")
    if not np.isfinite(points).all():
        raise ValueError("coordinates must be finite")
    return points


def _ptr(array, scalar):
    return array.ctypes.data_as(ct.POINTER(scalar))


def orient3d(points, *, exact=False) -> int:
    """Sign of det(a-d,b-d,c-d), exact on represented finite binary64 inputs."""
    value = _library().caelab_tetra_orient3d(_ptr(_points(points, 4), ct.c_double), bool(exact))
    if value == 2:
        raise ValueError("native orientation rejected coordinates")
    return value


def insphere(points, *, exact=False) -> int:
    """Oriented sphere sign; inside has the tetrahedron's orientation sign."""
    value = _library().caelab_tetra_insphere(_ptr(_points(points, 5), ct.c_double), bool(exact))
    if value == 2:
        raise ValueError("native insphere rejected coordinates")
    return value


def quality(points, *, angle_penalty=False, reference_degrees=45.0) -> float:
    """Normalized minimum altitude / longest edge, optionally angle limited."""
    value = _library().caelab_tetra_quality(_ptr(_points(points, 4), ct.c_double), bool(angle_penalty), float(reference_degrees))
    if not np.isfinite(value):
        raise ValueError("invalid quality input or reference angle")
    return value


def quality_values(points, tetrahedra, *, angle_penalty=False, reference_degrees=45.0):
    """Evaluate all tetrahedra in one native call without gathering coordinates."""
    xyz = _points(points)
    raw = np.asarray(tetrahedra)
    if raw.ndim != 2 or raw.shape[1] != 4 or raw.dtype.kind not in "iu" or (raw.size and (raw.min() < 0 or raw.max() >= len(xyz))):
        raise ValueError("tetrahedra must have shape (N, 4) with in-range integer indices")
    cells = np.ascontiguousarray(raw, dtype=np.uint32)
    result = np.empty(len(cells), np.float64)
    if not _library().caelab_tetra_quality_mesh(_ptr(xyz, ct.c_double), len(xyz), _ptr(cells, ct.c_uint32), len(cells), bool(angle_penalty), float(reference_degrees), _ptr(result, ct.c_double)):
        raise ValueError("invalid quality input or reference angle")
    return result


@dataclass(frozen=True)
class TetraResult:
    points: np.ndarray
    tetrahedra: np.ndarray
    body_masks: np.ndarray
    status: int
    message: str
    diagnostics: dict[str, Any] = field(default_factory=dict)

    @property
    def success(self) -> bool:
        return self.status == 0

    def require_success(self) -> "TetraResult":
        if not self.success:
            raise RuntimeError(self.message)
        return self


def tetrahedralize(points, triangles=None, *, masks=None, seed=1, recovery_passes=6,
                   quality_passes=8, max_points=None, refine_h=0.0,
                   refine_ratio=1.3, quality_target=1/3, minimum_quality=0.2,
                   quality_gate=True, allow_star_recovery=True) -> TetraResult:
    """Delaunay points, or preserve a closed triangular PLC and classify bodies.

    An omitted surface requests unconstrained Delaunay. A supplied empty or
    malformed surface is rejected. Masks are positive uint64 bit sets, one per
    triangle, with manifold edge incidence checked separately for each body.
    Refusal returns no tetrahedra and retains its explicit status and reason.
    """
    xyz = _points(points)
    # Four reserved supertet vertices share the uint32 index representation.
    # A lower resource ceiling is opt-in, not an application feature limit.
    if max_points is None:
        max_points = 0xffffffff - 4
    for name, value in (("seed", seed), ("recovery_passes", recovery_passes), ("quality_passes", quality_passes), ("max_points", max_points)):
        if isinstance(value, bool) or int(value) != value or not 0 <= value <= 0xffffffff:
            raise ValueError(f"{name} must be a uint32 integer")
    faces = None
    if triangles is not None:
        raw = np.asarray(triangles)
        if raw.ndim != 2 or raw.shape[1] != 3 or not len(raw):
            raise ValueError("triangles must have nonempty shape (M, 3)")
        if not np.issubdtype(raw.dtype, np.integer) or np.any(raw < 0) or np.any(raw >= len(xyz)):
            raise ValueError("triangle indices must be in-range integers")
        faces = np.ascontiguousarray(raw, dtype=np.uint32)
    mask_array = None
    if masks is not None:
        raw = np.asarray(masks)
        if faces is None or raw.shape != (len(faces),) or not np.issubdtype(raw.dtype, np.integer) or np.any(raw <= 0):
            raise ValueError("masks must be positive integer bit sets, one per triangle")
        mask_array = np.ascontiguousarray(raw, dtype=np.uint64)
    options = _Options(seed, recovery_passes, quality_passes, max_points, refine_h, refine_ratio,
                       quality_target, minimum_quality, bool(quality_gate), bool(allow_star_recovery))
    lib = _library()
    handle = lib.caelab_tetra_build(_ptr(xyz, ct.c_double), len(xyz), None if faces is None else _ptr(faces, ct.c_uint32),
                                   0 if faces is None else len(faces), None if mask_array is None else _ptr(mask_array, ct.c_uint64), ct.byref(options))
    if not handle:
        raise MemoryError("native tetrahedralization could not allocate a result")
    try:
        xyz_out = np.empty((lib.caelab_tetra_point_count(handle), 3), dtype=np.float64)
        cells = np.empty((lib.caelab_tetra_cell_count(handle), 4), dtype=np.uint32)
        body_masks = np.empty(len(cells), dtype=np.uint64)
        for name, array, scalar in (("points", xyz_out, ct.c_double), ("cells", cells, ct.c_uint32), ("masks", body_masks, ct.c_uint64)):
            if not getattr(lib, "caelab_tetra_copy_" + name)(handle, _ptr(array, scalar), len(array)):
                raise RuntimeError("native tetrahedralization result copy failed")
        return TetraResult(xyz_out, cells, body_masks, lib.caelab_tetra_status(handle),
                           lib.caelab_tetra_message(handle).decode(), json.loads(lib.caelab_tetra_diagnostics(handle)))
    finally:
        lib.caelab_tetra_free(handle)
