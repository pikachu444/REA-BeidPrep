"""Compiled surface quad conversion and constrained mixed-mesh smoothing.

Connectivity is compact zero-based indexing. A caller can supply exact CAD
evaluation for constrained smoothing and front splitting. The optional advancing-front path performs edge recovery and cavity conversion;
whole CAD projection and exact native topology ordering are separate contracts.
"""

from __future__ import annotations
import ctypes as C
from dataclasses import dataclass
import numpy as np
from ._loader import load_native


@dataclass(frozen=True)
class QuadOptions:
    use_qmorph: bool = False
    smooth_iters: int = 8
    make_quads: bool = True
    recut_smooth: bool = True
    min_angle: float = 25.0
    max_angle: float = 155.0
    pair_min_angle: float = 30.0
    target_size: float = 0.0
    sq_weight: float = 2.0
    relax_floor: float = 0.55
    resplit_deg: float = 35.0
    maxmin_below: float = 0.55


class _Options(C.Structure):
    _fields_ = [
        (name, C.c_int32)
        for name in ("use_qmorph", "smooth_iters", "make_quads", "recut_smooth")
    ] + [
        (name, C.c_double)
        for name in (
            "min_angle",
            "max_angle",
            "pair_min_angle",
            "target_size",
            "sq_weight",
            "relax_floor",
            "resplit_deg",
            "maxmin_below",
        )
    ]


@dataclass(frozen=True)
class QuadResult:
    xyz: np.ndarray
    triangles: np.ndarray
    quads: np.ndarray
    diagnostic: str


D = C.POINTER(C.c_double)
I = C.POINTER(C.c_int32)
B = C.POINTER(C.c_uint8)
_SurfaceProject = C.CFUNCTYPE(C.c_int, D, D, D, D)


def _arr(value, dtype, shape, name):
    a = np.asarray(value)
    if a.ndim != len(shape) or any(
        w is not None and a.shape[i] != w for i, w in enumerate(shape)
    ):
        raise ValueError(f"{name} must have shape {shape}")
    if np.issubdtype(np.dtype(dtype), np.integer) and (
        not np.issubdtype(a.dtype, np.integer)
        or np.any(a < np.iinfo(dtype).min)
        or np.any(a > np.iinfo(dtype).max)
    ):
        raise ValueError(f"{name} must contain representable integer indices")
    a = np.ascontiguousarray(a, dtype=dtype)
    if not np.all(np.isfinite(a)):
        raise ValueError(f"{name} must contain finite values")
    return a


def _api():
    lib = load_native()
    lib.caelab_quad_run.argtypes = [
        D,
        D,
        C.c_int64,
        I,
        C.c_int64,
        B,
        I,
        C.c_int64,
        D,
        C.POINTER(_Options),
        C.POINTER(C.c_void_p),
        C.c_char_p,
        C.c_int64,
    ]
    lib.caelab_quad_run.restype = C.c_int
    lib.caelab_quad_sizes.argtypes = [C.c_void_p, *([C.POINTER(C.c_int64)] * 3)]
    lib.caelab_quad_copy.argtypes = [C.c_void_p, D, I, I]
    lib.caelab_quad_free.argtypes = [C.c_void_p]
    lib.caelab_quad_diagnostic.argtypes = [C.c_void_p]
    lib.caelab_quad_diagnostic.restype = C.c_char_p
    lib.caelab_quad_metrics.argtypes = [D, D, C.c_int32, D]
    return lib


def _fixed_mask(value, count):
    mask = np.asarray(value)
    if mask.shape != (count,) or mask.dtype.kind not in "biu" or np.any((mask != 0) & (mask != 1)):
        raise ValueError("fixed must contain one boolean or integer 0/1 per node")
    return np.ascontiguousarray(mask, dtype=np.uint8)


def quad_face(
    xyz,
    normals,
    triangles,
    fixed=None,
    *,
    options: QuadOptions | None = None,
    locked_edges=None,
    node_sizes=None,
    surface_project=None,
    adaptive_front=False,
) -> QuadResult:
    """Convert triangles, optionally evaluating nominated trials on a CAD surface.

    ``surface_project(point, origin)`` returns a position and oriented unit
    normal, or ``None`` to reject a trial outside its local surface chart.
    An exception aborts conversion; it never silently disables the constraint.
    With a CAD projector, adaptive_front also tests a fresh matching and
    interior contractions against the measured QMorph quality floors.
    """
    x = _arr(xyz, np.float64, (None, 3), "xyz")
    n = _arr(normals, np.float64, x.shape, "normals")
    t = _arr(triangles, np.int32, (None, 3), "triangles")
    f = (
        np.zeros(len(x), np.uint8)
        if fixed is None
        else _fixed_mask(fixed, len(x))
    )
    edges = (
        np.empty((0, 2), np.int32)
        if locked_edges is None
        else _arr(locked_edges, np.int32, (None, 2), "locked_edges")
    )
    sizes = (
        None
        if node_sizes is None
        else _arr(node_sizes, np.float64, (len(x),), "node_sizes")
    )
    o = options or QuadOptions()
    native = _Options(**vars(o))
    if adaptive_front:
        if not (surface_project is not None and o.use_qmorph and o.make_quads):
            raise ValueError("Adaptive front requires projected quad generation with QMorph.")
        native.use_qmorph = 2  # QuadOptions::adaptive_front, preserving the C ABI
    handle = C.c_void_p()
    error = C.create_string_buffer(2048)
    lib = _api()
    project_errors = []
    if surface_project is not None:
        def project(point, origin, out, normal):
            try:
                value = surface_project(tuple(point[i] for i in range(3)),
                                        tuple(origin[i] for i in range(3)))
                if value is None:
                    return 1
                position, direction = value
                for i in range(3):
                    out[i], normal[i] = position[i], direction[i]
                return 0
            except BaseException as exc:
                # No Python exception may escape a ctypes callback: ctypes
                # would ignore it and leave the C return value undefined.
                project_errors.append(exc)
                return 2
        callback = _SurfaceProject(project)
        run = lib.caelab_quad_run_projected
        run.argtypes = lib.caelab_quad_run.argtypes[:-3] + [_SurfaceProject] + lib.caelab_quad_run.argtypes[-3:]
        run.restype = C.c_int
        extra = (callback,)
    else:
        run, extra = lib.caelab_quad_run, ()
    status = run(
        x.ctypes.data_as(D),
        n.ctypes.data_as(D),
        len(x),
        t.ctypes.data_as(I),
        len(t),
        f.ctypes.data_as(B),
        edges.ctypes.data_as(I),
        len(edges),
        None if sizes is None else sizes.ctypes.data_as(D),
        C.byref(native),
        *extra,
        C.byref(handle),
        error,
        len(error),
    )
    if status:
        if project_errors:
            failure = project_errors[0]
            if not isinstance(failure, Exception):
                raise failure
            raise ValueError("CAD surface evaluation failed") from failure
        raise ValueError(error.value.decode("utf-8", "replace"))
    try:
        nx, nt, nq = C.c_int64(), C.c_int64(), C.c_int64()
        if lib.caelab_quad_sizes(handle, C.byref(nx), C.byref(nt), C.byref(nq)):
            raise RuntimeError("Native output size failed")
        outx = np.empty((nx.value, 3), np.float64)
        outt = np.empty((nt.value, 3), np.int32)
        outq = np.empty((nq.value, 4), np.int32)
        if lib.caelab_quad_copy(
            handle,
            outx.ctypes.data_as(D),
            outt.ctypes.data_as(I),
            outq.ctypes.data_as(I),
        ):
            raise RuntimeError("Native output copy failed")
        return QuadResult(outx, outt, outq, lib.caelab_quad_diagnostic(handle).decode())
    finally:
        lib.caelab_quad_free(handle)


def element_metrics(xyz, normals) -> dict[str, float | bool]:
    x = _arr(xyz, np.float64, (None, 3), "xyz")
    n = _arr(normals, np.float64, x.shape, "normals")
    if len(x) not in (3, 4):
        raise ValueError("Expected one triangle or quad")
    out = np.zeros(6, np.float64)
    if _api().caelab_quad_metrics(
        x.ctypes.data_as(D), n.ctypes.data_as(D), len(x), out.ctypes.data_as(D)
    ):
        raise RuntimeError("Native metrics failed")
    result = {"quality": out[0], "shape_score": out[1], "characteristic_length": out[2]}
    if len(x) == 4:
        result.update(min_angle=out[3], max_angle=out[4], valid=bool(out[5]))
    else:
        result["oriented"] = bool(out[3])
    return result


def smooth_mesh(
    xyz, normals, triangles, quads, fixed, *, options: QuadOptions | None = None
) -> np.ndarray:
    """Smooth a prepared mixed mesh, preserving the explicit fixed-node mask.

    This raw stage expects unit vertex normals. It does not infer boundaries;
    quad_face performs boundary locking before invoking this stage.
    """
    x = _arr(xyz, np.float64, (None, 3), "xyz").copy()
    n = _arr(normals, np.float64, x.shape, "normals")
    t = _arr(triangles, np.int32, (None, 3), "triangles")
    q = _arr(quads, np.int32, (None, 4), "quads")
    f = _fixed_mask(fixed, len(x))
    native = _Options(**vars(options or QuadOptions()))
    error = C.create_string_buffer(2048)
    lib = _api()
    lib.caelab_quad_smooth.argtypes = [
        D,
        D,
        C.c_int64,
        I,
        C.c_int64,
        I,
        C.c_int64,
        B,
        C.POINTER(_Options),
        C.c_char_p,
        C.c_int64,
    ]
    status = lib.caelab_quad_smooth(
        x.ctypes.data_as(D),
        n.ctypes.data_as(D),
        len(x),
        t.ctypes.data_as(I),
        len(t),
        q.ctypes.data_as(I),
        len(q),
        f.ctypes.data_as(B),
        C.byref(native),
        error,
        len(error),
    )
    if status:
        raise ValueError(error.value.decode())
    return x
