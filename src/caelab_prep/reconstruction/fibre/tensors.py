"""Validated orientation tensors, deterministic principal axes and display glyphs."""

from dataclasses import dataclass
import numpy as np

MOLDFLOW_COMPONENTS = ((0, 0), (1, 1), (2, 2), (0, 1), (0, 2), (1, 2))


def matrices_from_moldflow(components):
    c = np.asarray(components, float)
    if c.shape[-1:] != (6,):
        raise ValueError("Moldflow tensors require xx yy zz xy xz yz components")
    a = np.empty(c.shape[:-1] + (3, 3))
    for k, (i, j) in enumerate(MOLDFLOW_COMPONENTS):
        a[..., i, j] = a[..., j, i] = c[..., k]
    return a


def validate_orientation(tensors, *, trace_tolerance=0.02, psd_tolerance=1e-7):
    a = np.asarray(tensors, float)
    if a.shape[-2:] != (3, 3):
        raise ValueError("orientation tensors must end in (3, 3)")
    finite = np.isfinite(a).all(axis=(-2, -1))
    symmetric = np.max(np.abs(a - np.swapaxes(a, -1, -2)), axis=(-2, -1)) <= 1e-8
    trace = np.trace(a, axis1=-2, axis2=-1)
    eigenvalues = np.linalg.eigvalsh(np.where(finite[..., None, None], a, np.eye(3)))
    positive = eigenvalues[..., 0] >= -psd_tolerance
    unit_trace = np.abs(trace - 1) <= trace_tolerance
    valid = finite & symmetric & positive & unit_trace
    reason = np.full(finite.shape, "accepted", dtype="U20")
    for mask, label in (
        (~unit_trace, "trace"),
        (~positive, "not_psd"),
        (~symmetric, "asymmetric"),
        (~finite, "nonfinite"),
    ):
        reason[mask] = label
    return valid, reason


@dataclass(frozen=True)
class PrincipalAxes:
    values: np.ndarray
    axes: np.ndarray
    valid: np.ndarray
    degenerate: np.ndarray


def principal_axes(tensors, *, degeneracy_tolerance=0.001):
    a = np.asarray(tensors, float)
    if a.ndim != 3:
        raise ValueError("principal axes require (n, 3, 3) tensors")
    valid, _ = validate_orientation(a)
    values = np.full((len(a), 3), np.nan)
    axes = np.full_like(a, np.nan)
    degenerate = np.ones((len(a), 3), bool)
    if valid.any():
        w, q = np.linalg.eigh(a[valid])
        w, q = w[:, ::-1], q[:, :, ::-1]
        pivot = np.argmax(np.abs(q), axis=1)
        signs = np.take_along_axis(q, pivot[:, None, :], axis=1)[:, 0, :]
        q *= np.where(signs < 0, -1.0, 1.0)[:, None, :]
        # A fibre direction is an unoriented line. Fix handedness using the
        # third axis, leaving the largest-component convention on axes 1/2.
        q[:, :, 2] = np.cross(q[:, :, 0], q[:, :, 1])
        scale = np.maximum(np.max(np.abs(w), axis=1), np.finfo(float).tiny)
        d12, d23 = np.diff(-w, axis=1).T / scale < degeneracy_tolerance
        values[valid], axes[valid] = w, q
        degenerate[valid] = np.c_[d12, d12 | d23, d23]
    return PrincipalAxes(values, axes, valid, degenerate)


def fibre_segments(
    centres, tensors, lengths, *, scale=1.0, density=1.0, show_degenerate=False
):
    centres = np.asarray(centres, float)
    if centres.shape != (len(tensors), 3) or not np.isfinite(centres).all():
        raise ValueError("one finite centre is required per tensor")
    if not 1 <= scale <= 8 or not 0.05 <= density <= 1:
        raise ValueError("line scale must be 1..8 and density 1/20..1")
    sizes = np.broadcast_to(np.asarray(lengths, float), (len(centres),))
    if np.any(sizes <= 0) or not np.isfinite(sizes).all():
        raise ValueError("line lengths must be finite and positive")
    result = principal_axes(tensors)
    usable = result.valid & (show_degenerate | ~result.degenerate[:, 0])
    selected = np.flatnonzero(usable)[:: max(1, round(1 / density))]
    delta = result.axes[selected, :, 0] * (sizes[selected] * scale / 2)[:, None]
    return selected, np.stack(
        [centres[selected] - delta, centres[selected] + delta], axis=1
    )


def profile_average(z, tensors, lower, upper):
    """Exact integral of a piecewise-linear orientation profile on [-1, 1]."""
    z, a = np.asarray(z, float), np.asarray(tensors, float)
    if (
        z.ndim != 1
        or len(z) < 2
        or np.any(np.diff(z) <= 0)
        or a.shape != (len(z), 3, 3)
    ):
        raise ValueError(
            "layer positions must strictly increase and match the tensor profile"
        )
    if z[0] < -1 or z[-1] > 1 or not validate_orientation(a)[0].all():
        raise ValueError("invalid normalized thickness or layer tensor")
    lo, hi = np.clip(sorted((float(lower), float(upper))), -1, 1)
    knots = np.r_[lo, z[(z > lo) & (z < hi)], hi]
    values = np.array(
        [
            [np.interp(t, z, a[:, i, j]) for i in range(3) for j in range(3)]
            for t in knots
        ]
    ).reshape(-1, 3, 3)
    if hi - lo < 1e-12:
        mean = values[0]
    else:
        mean = np.sum(
            (values[:-1] + values[1:]) * np.diff(knots)[:, None, None] / 2, axis=0
        ) / (hi - lo)
    return mean / np.trace(mean)
