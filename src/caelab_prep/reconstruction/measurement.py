"""Read-only point measurements, independent of model and solver units."""

from __future__ import annotations

import math


MILLIMETRES_PER_UNIT = {
    "mm": 1.0, "cm": 10.0, "m": 1000.0, "um": 0.001,
    "nm": 0.000001, "in": 25.4, "ft": 304.8,
}


def point3(point):
    """Copy a finite Cartesian point; no borrowed mutable geometry is retained."""
    try:
        values = tuple(point)
        if len(values) != 3 or any(isinstance(v, (bool, str, bytes)) for v in values):
            raise ValueError
        values = tuple(float(v) for v in values)
        if not all(math.isfinite(v) for v in values):
            raise ValueError
        return values
    except (TypeError, ValueError, OverflowError):
        raise ValueError("A point must contain three finite coordinates.") from None


def distance_mm(first, second, *, coordinate_unit):
    """Euclidean point distance in mm, with explicit input-coordinate units.

    math.dist uses a scaled hypot, avoiding squared-coordinate overflow and
    underflow. The rare shrinking-unit overflow case is evaluated after unit
    conversion. A distance outside finite float64 range is explicitly rejected.
    """
    try:
        factor = MILLIMETRES_PER_UNIT[coordinate_unit]
    except (KeyError, TypeError):
        raise ValueError("Select a supported coordinate length unit.") from None
    first, second = point3(first), point3(second)
    length = math.dist(first, second)
    if not math.isfinite(length) and factor < 1:
        length = math.dist(tuple(v * factor for v in first), tuple(v * factor for v in second))
    else:
        length *= factor
    if not math.isfinite(length):
        raise ValueError("The distance in mm exceeds finite numeric range.")
    if length == 0 and first != second:
        raise ValueError("The distance in mm is below finite numeric precision.")
    return length


def model_length_unit(session):
    """Read the native INPUT unit row, never the solver working-unit row."""
    with session._lock:
        session._require()
        context = session._model_resource(None).unit_context().get("global")
        unit = context.get("length") if context else None
    return unit if unit in MILLIMETRES_PER_UNIT else None
