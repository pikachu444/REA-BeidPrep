"""Explicit tensile-test measures and reproducible external-file receipts.

This module contains no tutorial models, supplier database or measured curves.
Original and reconstructed solver runs are observations, not physical tests.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import hashlib
import math
import os
import numpy as np


@dataclass(frozen=True)
class TensileTrace:
    time: np.ndarray
    strain: np.ndarray
    stress: np.ndarray
    measure: str = "engineering"
    source: str = ""

    def __post_init__(self):
        arrays = [
            np.array(v, dtype=float, copy=True)
            for v in (self.time, self.strain, self.stress)
        ]
        if (
            any(v.ndim != 1 for v in arrays)
            or len(arrays[0]) < 2
            or any(v.shape != arrays[0].shape for v in arrays)
        ):
            raise ValueError(
                "A tensile trace needs equal one-dimensional time, strain and stress arrays."
            )
        if not all(np.isfinite(v).all() for v in arrays) or np.any(
            np.diff(arrays[0]) <= 0
        ):
            raise ValueError(
                "Tensile observations must be finite and time must strictly increase."
            )
        if self.measure not in ("engineering", "true"):
            raise ValueError(
                "Declare engineering or true stress/strain; the measures are not interchangeable."
            )
        for name, array in zip(("time", "strain", "stress"), arrays):
            array.flags.writeable = False
            object.__setattr__(self, name, array)

    @classmethod
    def from_force_extension(
        cls,
        time,
        force_N,
        extension_mm,
        *,
        gauge_length_mm,
        initial_area_mm2,
        force_sign=1,
        measure="engineering",
        current_area_mm2=None,
        source="",
    ):
        if (
            not np.isfinite([gauge_length_mm, initial_area_mm2]).all()
            or min(gauge_length_mm, initial_area_mm2) <= 0
        ):
            raise ValueError(
                "The measured initial gauge length and cross-section must be positive."
            )
        if force_sign not in (-1, 1):
            raise ValueError("Force sign must explicitly be +1 or -1.")
        extension = np.asarray(extension_mm, dtype=float)
        force = np.asarray(force_N, dtype=float) * force_sign
        strain = extension / gauge_length_mm
        if measure == "engineering":
            if current_area_mm2 is not None:
                raise ValueError(
                    "Engineering stress uses initial area, not current area."
                )
            stress = force / initial_area_mm2
        elif measure == "true":
            area = np.asarray(current_area_mm2, dtype=float)
            if (
                area.shape != force.shape
                or not np.isfinite(area).all()
                or np.any(area <= 0)
                or np.any(strain <= -1)
            ):
                raise ValueError(
                    "True stress requires measured positive current area at every sample and positive gauge length."
                )
            strain = np.log1p(strain)
            stress = force / area
        else:
            raise ValueError("Declare engineering or true stress/strain.")
        return cls(time, strain, stress, measure, source)

    def window(self, start, stop):
        if not np.isfinite([start, stop]).all() or start >= stop:
            raise ValueError("A time window must be finite and increasing.")
        mask = (self.time >= start) & (self.time <= stop)
        return TensileTrace(
            self.time[mask],
            self.strain[mask],
            self.stress[mask],
            self.measure,
            self.source,
        )


def _first_loading_crossing(trace, strain):
    """Interpolate the first increasing crossing, preserving time order."""
    for i in range(len(trace.time) - 1):
        lo, hi = trace.strain[i : i + 2]
        if hi > lo and lo <= strain <= hi:
            weight = (strain - lo) / (hi - lo)
            return (
                float(trace.time[i] + weight * (trace.time[i + 1] - trace.time[i])),
                float(
                    trace.stress[i] + weight * (trace.stress[i + 1] - trace.stress[i])
                ),
            )
    raise ValueError(f"The recorded loading branch does not cross strain {strain:g}.")


def trace_statistics(trace, *, modulus_interval=(0.0005, 0.0025), failure_time=None):
    lower, upper = map(float, modulus_interval)
    if not np.isfinite([lower, upper]).all() or not 0 <= lower < upper:
        raise ValueError(
            "The chord-modulus interval must be finite, nonnegative and increasing."
        )
    tlo, slo = _first_loading_crossing(trace, lower)
    thi, shi = _first_loading_crossing(trace, upper)
    if thi <= tlo:
        raise ValueError("The two chord strains were not crossed in loading order.")
    peak = int(np.argmax(trace.stress))
    failure = None
    if failure_time is not None:
        failure_time = float(failure_time)
        if (
            not math.isfinite(failure_time)
            or not trace.time[0] <= failure_time <= trace.time[-1]
        ):
            raise ValueError(
                "Failure time must be an observed event inside the supplied time window."
            )
        failure = float(np.interp(failure_time, trace.time, trace.strain))
    return {
        "measure": trace.measure,
        "modulus_MPa": (shi - slo) / (upper - lower),
        "modulus_interval": (lower, upper),
        "modulus_crossing_times_s": (tlo, thi),
        "peak_stress_MPa": float(trace.stress[peak]),
        "peak_time_s": float(trace.time[peak]),
        "strain_at_peak": float(trace.strain[peak]),
        "failure_time_s": failure_time,
        "failure_strain": failure,
        "failure_basis": (
            "explicit observed event"
            if failure is not None
            else "not supplied; no failure inferred from a force threshold"
        ),
        "samples": len(trace.time),
        "time_window_s": (float(trace.time[0]), float(trace.time[-1])),
        "source": trace.source,
    }


def compare_statistics(observed, reference, *, reference_kind):
    """Keep physical measurements distinct from reference-software outputs."""
    if reference_kind not in ("physical_measurement", "reference_software"):
        raise ValueError(
            "Reference kind must identify a physical measurement or reference software."
        )
    if observed.get("measure") != reference.get("measure"):
        raise ValueError("Stress/strain measures must agree before comparing results.")
    fields = {}
    for key in ("modulus_MPa", "peak_stress_MPa", "failure_strain"):
        actual, expected = observed.get(key), reference.get(key)
        if actual is None or expected is None:
            fields[key] = {
                "status": "not_comparable",
                "observed": actual,
                "reference": expected,
            }
            continue
        actual, expected = float(actual), float(expected)
        if not math.isfinite(actual) or not math.isfinite(expected) or expected <= 0:
            raise ValueError(
                f"{key}: reference must be finite and positive, observation finite."
            )
        fields[key] = {
            "status": "compared",
            "observed": actual,
            "reference": expected,
            "difference": actual - expected,
            "relative_difference_percent": 100 * (actual - expected) / expected,
        }
    return {
        "reference_kind": reference_kind,
        "measure": observed["measure"],
        "metrics": fields,
    }


def compare_time_traces(observed, reference):
    """Compare at shared reference times, without shifting or extrapolating.

    A close peak alone does not establish agreement after material failure.
    The error is normalized by the positive reference peak, not by each
    instantaneous value (which can be zero).
    """
    if observed.measure != reference.measure:
        raise ValueError("Stress/strain measures must agree before comparing traces.")
    mask = (reference.time >= observed.time[0]) & (reference.time <= observed.time[-1])
    if np.count_nonzero(mask) < 2:
        raise ValueError("At least two shared reference times are required.")
    actual = np.interp(reference.time[mask], observed.time, observed.stress)
    expected = reference.stress[mask]
    difference = actual - expected
    peak = float(np.max(expected))
    if peak <= 0:
        raise ValueError("A positive reference tensile peak is required.")
    rmse = float(np.sqrt(np.mean(difference**2)))
    return {
        "samples": int(np.count_nonzero(mask)),
        "time_window_s": [
            float(reference.time[mask][0]),
            float(reference.time[mask][-1]),
        ],
        "RMSE_MPa": rmse,
        "max_absolute_difference_MPa": float(np.max(np.abs(difference))),
        "normalized_RMSE_percent_of_reference_peak": 100 * rmse / peak,
        "interpolation": "linear on reference sample times; no extrapolation or time shift",
    }


def file_receipts(paths):
    """Hash caller-selected inputs without materializing their bytes in memory."""
    result = {}
    for label, path in paths.items():
        if not isinstance(label, str) or not label:
            raise ValueError("Each input needs a stable nonempty label.")
        path = Path(path).expanduser().resolve(strict=True)
        before = path.stat()
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                raise OSError(f"{label}: source changed before reading.")
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            after = os.fstat(stream.fileno())
        current = path.stat()
        stamp = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        if stamp(before) != stamp(after) or stamp(before) != stamp(current):
            raise OSError(f"{label}: source changed while reading.")
        result[label] = {"path": str(path), "bytes": before.st_size, "sha256": digest}
    return result


def history_tensile_trace(
    history,
    *,
    force_channel,
    lower_displacement_channel,
    upper_displacement_channel,
    gauge_length_mm,
    initial_area_mm2,
    force_sign,
):
    """Build a trace from explicitly selected, dimensioned native channels.

    Radioss rigid-body force histories store impulses. Their numerical time
    derivative is taken before force conversion; channel labels alone are not
    sufficient to choose that operation. Displacements describe the two gauge
    points, not automatically the grips. No smoothing, absolute value or
    extrapolation is applied.
    """
    from ..results.history import align, impulse_to_force
    from ..results.units import conversion_factor
    from dataclasses import replace

    channels = {}
    for curve in history.curves:
        if curve.name in channels:
            raise ValueError(f"Ambiguous history channel: {curve.name}")
        channels[curve.name] = curve
    names = (force_channel, lower_displacement_channel, upper_displacement_channel)
    if len(set(names)) != 3:
        raise ValueError("Select distinct force and two gauge-displacement channels.")
    try:
        force, lower, upper = (channels[name] for name in names)
    except KeyError as exc:
        raise ValueError(f"Missing selected history channel: {exc.args[0]}") from None
    if force.measure == "impulse" and force.quantity == "impulse":
        force = impulse_to_force(force, output_unit="N")
    elif force.quantity != "force" or force.measure not in ("raw", "instantaneous"):
        raise ValueError(
            "The selected force channel is neither a force nor a declared linear impulse."
        )
    if any(c.quantity != "length" for c in (lower, upper)):
        raise ValueError("The gauge channels must be declared displacements.")
    converted = []
    for curve, unit in ((force, "N"), (lower, "mm"), (upper, "mm")):
        converted.append(
            replace(
                curve,
                values=curve.values * conversion_factor(curve.unit, unit),
                time=curve.time * conversion_factor(curve.time_unit, "s"),
                unit=unit,
                time_unit="s",
            )
        )
    force, lower, upper = align(converted)
    return TensileTrace.from_force_extension(
        force.time,
        force.values,
        upper.values - lower.values,
        gauge_length_mm=gauge_length_mm,
        initial_area_mm2=initial_area_mm2,
        force_sign=force_sign,
        source="; ".join(names)
        + "; impulse channels differentiated before force conversion",
    )
