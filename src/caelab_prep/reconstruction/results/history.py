"""Numerical time-history operations, with explicit sample and unit semantics."""
from __future__ import annotations

import csv
from dataclasses import replace
from pathlib import Path
import numpy as np

from .contracts import HistoryCurve, ResultError


def _dims(curve, key, power):
    dims = dict(curve.dimensions)
    dims[key] = dims.get(key, 0) + power
    return {k: v for k, v in dims.items() if v}


def derivative(curve: HistoryCurve):
    if len(curve.time) < 2:
        raise ResultError("SAMPLES", "derivative requires at least two samples")
    # First-order endpoint differences and second-order nonuniform interior
    # differences match the independently executed original helper fixtures.
    values = np.gradient(curve.values, curve.time)
    return replace(curve, name=f"d({curve.display_name})/dt", values=values,
                   dimensions=_dims(curve, "T", -1), unit=f"({curve.unit})/({curve.time_unit})",
                   quantity="derived", measure="derivative", operations=curve.operations + ("derivative",))


def integral(curve: HistoryCurve, initial=0.0):
    if not np.isfinite(initial):
        raise ResultError("VALUE", "finite integration constant required")
    increments = .5 * (curve.values[:-1] + curve.values[1:]) * np.diff(curve.time)
    values = np.r_[float(initial), float(initial) + np.cumsum(increments)]
    return replace(curve, name=f"integral({curve.display_name})", values=values,
                   dimensions=_dims(curve, "T", 1), unit=f"({curve.unit})*({curve.time_unit})",
                   quantity="derived", measure="integral", operations=curve.operations + ("trapezoid integral",))


def impulse_to_force(curve: HistoryCurve, *, output_unit=None):
    if curve.measure not in {"impulse", "angular_impulse"}:
        raise ResultError("MEASURE", "only declared impulse channels can become force/moment")
    result = derivative(curve)
    quantity="force" if curve.measure=="impulse" else "moment"
    unit=output_unit or curve.unit_context.get(quantity)
    if unit=="unknown":unit=None
    if curve.unit=="unknown" or curve.time_unit=="unknown":
        if unit and unit!="unknown":raise ResultError("UNITS","impulse and time units must be known before assigning a force unit")
        unit="unknown"
    else:
        from .units import conversion_factor
        unit=unit or ("N" if quantity=="force" else "N*m")
        result=replace(result,values=result.values*conversion_factor(f"({curve.unit})/({curve.time_unit})",unit))
    return replace(result, name=f"{curve.display_name} rate", unit=unit,quantity=quantity,measure="instantaneous")


def scale_offset(curve: HistoryCurve, scale=1.0, offset=0.0):
    if not np.isfinite([scale, offset]).all():
        raise ResultError("VALUE", "finite scale and offset required")
    return replace(curve, name=f"{scale:g} × {curve.display_name} + {offset:g}", values=curve.values * scale + offset,
                   operations=curve.operations + (f"scale {scale}; offset {offset}",))


def convert_units(curve: HistoryCurve, *, value_factor=1.0, time_factor=1.0,
                  unit=None, time_unit=None):
    """Apply caller-declared conversion factors, never infer units from magnitude."""
    if not np.isfinite([value_factor, time_factor]).all() or value_factor <= 0 or time_factor <= 0:
        raise ResultError("UNITS", "positive finite unit factors required")
    return replace(curve, values=curve.values * value_factor, time=curve.time * time_factor,
                   unit=unit or curve.unit, time_unit=time_unit or curve.time_unit,
                   operations=curve.operations + (f"units {value_factor}; time {time_factor}",))


def resample(curve: HistoryCurve, coordinates):
    t = np.asarray(coordinates, dtype=float)
    if t.ndim != 1 or not len(t) or not np.isfinite(t).all() or np.any(np.diff(t) <= 0):
        raise ResultError("TIME", "resampling coordinates must be finite and increasing")
    if t[0] < curve.time[0] or t[-1] > curve.time[-1]:
        raise ResultError("COVERAGE", "extrapolation is not implicit")
    return replace(curve, time=t, values=np.interp(t, curve.time, curve.values),
                   operations=curve.operations + ("linear resampling",))


def align(curves):
    curves = tuple(curves)
    if not curves:
        raise ResultError("SAMPLES", "at least one curve required")
    if len({c.time_unit for c in curves}) != 1:
        raise ResultError("UNITS", "convert time units before combining curves")
    low, high = max(c.time[0] for c in curves), min(c.time[-1] for c in curves)
    if low > high:
        raise ResultError("COVERAGE", "curves have no common time interval")
    t = np.unique(np.concatenate([c.time[(c.time >= low) & (c.time <= high)] for c in curves]))
    return tuple(resample(c, t) for c in curves)


def combine(curves, operation="sum", *, name=None):
    curves = align(curves)
    same = operation in {"sum", "difference", "mean", "magnitude", "minimum", "maximum"}
    if same and any(dict(c.dimensions) != dict(curves[0].dimensions) or c.unit != curves[0].unit for c in curves):
        raise ResultError("UNITS", "arithmetic operands need equal dimensions and units")
    matrix = np.stack([c.values for c in curves])
    dims, unit = dict(curves[0].dimensions), curves[0].unit
    if operation == "sum": values = matrix.sum(axis=0)
    elif operation == "difference": values = matrix[0] - matrix[1:].sum(axis=0)
    elif operation == "mean": values = matrix.mean(axis=0)
    elif operation == "magnitude": values = np.linalg.norm(matrix, axis=0)
    elif operation == "minimum": values = matrix.min(axis=0)
    elif operation == "maximum": values = matrix.max(axis=0)
    elif operation in {"product", "ratio"}:
        if operation == "ratio" and len(curves) != 2:
            raise ResultError("OPERANDS", "ratio requires exactly two curves")
        if operation == "ratio" and np.any(matrix[1] == 0):
            raise ResultError("DIVISION", "zero denominator in the selected interval")
        values = matrix.prod(axis=0) if operation == "product" else matrix[0] / matrix[1]
        for c in curves[1:]:
            sign = 1 if operation == "product" else -1
            for key, power in c.dimensions.items(): dims[key] = dims.get(key, 0) + sign * power
        unit = ("*" if operation == "product" else "/").join(f"({c.unit})" for c in curves)
    else: raise ResultError("OPERATION", operation)
    return replace(curves[0], name=name or operation, values=values, dimensions=dims, unit=unit,
                   entity_id=None, entity_kind=None, group_id=None, variable_code=None,
                   quantity="derived", measure="derived", provenance=tuple(dict.fromkeys(p for c in curves for p in c.provenance)),
                   operations=tuple(op for c in curves for op in c.operations) + (operation,))


def xy(x: HistoryCurve, y: HistoryCurve):
    """Aligned X-versus-Y samples. X need not be monotone; it is not time."""
    x, y = align((x, y))
    return {"time": x.time, "x": x.values, "y": y.values, "x_unit": x.unit, "y_unit": y.unit}


def value_at(curve, coordinate):
    if not np.isfinite(coordinate) or coordinate < curve.time[0] or coordinate > curve.time[-1]:
        raise ResultError("COVERAGE", "query is outside sampled coordinates")
    return float(np.interp(coordinate, curve.time, curve.values))


def statistics(curve, interval=None):
    if interval is not None:
        lo, hi = map(float, interval)
        if lo >= hi: raise ResultError("INTERVAL", "increasing interval required")
        t = np.unique(np.r_[lo, curve.time[(curve.time > lo) & (curve.time < hi)], hi])
        curve = resample(curve, t)
    t, y = curve.time, curve.values
    duration = t[-1] - t[0]
    integral_value = float(np.sum(.5 * (y[1:] + y[:-1]) * np.diff(t)))
    square_integral = float(np.sum((y[:-1]**2 + y[:-1]*y[1:] + y[1:]**2) * np.diff(t) / 3))
    return {"count": len(t), "minimum": float(y.min()), "minimum_time": float(t[y.argmin()]),
            "maximum": float(y.max()), "maximum_time": float(t[y.argmax()]),
            "sample_mean": float(y.mean()), "sample_rms": float(np.sqrt(np.mean(y*y))),
            "time_mean": integral_value/duration if duration else float(y[0]),
            "time_rms_piecewise_linear": np.sqrt(square_integral/duration) if duration else abs(float(y[0])),
            "integral": integral_value, "delta": float(y[-1]-y[0]), "duration": float(duration)}


def export_csv(curves, path):
    curves = align(curves)
    with Path(path).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([f"time [{curves[0].time_unit}]"] + [f"{c.display_name} [{c.unit}]" for c in curves])
        writer.writerows(zip(curves[0].time, *(c.values for c in curves)))


def validate_log_axis(values):
    a = np.asarray(values)
    if not np.isfinite(a).all() or np.any(a <= 0):
        raise ResultError("LOG_AXIS", "logarithmic axes require positive finite values")
