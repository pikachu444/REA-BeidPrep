"""Measured engineering stress/strain curves and explicit data preparation."""

from dataclasses import dataclass
from pathlib import Path
import csv
import io
import numpy as np

STRESS_TO_MPA = {"MPa": 1.0, "GPa": 1000.0, "Pa": 1e-6, "psi": 0.006894757293168}


@dataclass(frozen=True)
class StressStrain:
    strain: np.ndarray
    stress: np.ndarray
    name: str = "measured"

    def __post_init__(self):
        x, y = np.array(self.strain, float, copy=True), np.array(
            self.stress, float, copy=True
        )
        if (
            x.ndim != 1
            or y.shape != x.shape
            or len(x) < 2
            or not np.isfinite(x).all()
            or not np.isfinite(y).all()
        ):
            raise ValueError("a curve requires at least two finite strain/stress pairs")
        if np.any(np.diff(x) <= 0) or np.any(x < 0) or np.any(y < 0):
            raise ValueError(
                "strain must strictly increase; tensile strain/stress cannot be negative"
            )
        if x[0] != 0 or y[0] != 0:
            raise ValueError("a tensile curve must begin at (0, 0)")
        x.flags.writeable = y.flags.writeable = False
        object.__setattr__(self, "strain", x)
        object.__setattr__(self, "stress", y)

    @classmethod
    def import_values(
        cls,
        strain,
        stress,
        *,
        strain_unit,
        stress_unit="MPa",
        measure="engineering",
        name="measured",
    ):
        if strain_unit not in ("fraction", "%"):
            raise ValueError("strain unit must be explicitly fraction or %")
        if stress_unit not in STRESS_TO_MPA:
            raise ValueError("unsupported stress unit")
        if measure not in ("engineering", "true"):
            raise ValueError("stress measure must be engineering or true")
        x = np.asarray(strain, float) * (0.01 if strain_unit == "%" else 1)
        y = np.asarray(stress, float) * STRESS_TO_MPA[stress_unit]
        if measure == "true":
            y = y * np.exp(-x)
            x = np.expm1(x)
        if x.ndim == 1 and len(x) and x[0] > 0:
            x, y = np.r_[0, x], np.r_[0, y]
        return cls(x, y, name)

    @classmethod
    def read_csv(cls, path, **kwargs):
        text = Path(path).read_text(encoding="utf-8-sig")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t ")
        except csv.Error:
            dialect = csv.excel
        rows = []
        for line, row in enumerate(csv.reader(io.StringIO(text), dialect), 1):
            row = [c.strip() for c in row if c.strip()]
            if not row or row[0].startswith("#"):
                continue
            try:
                pair = [float(c) for c in row[:2]]
            except ValueError:
                if not rows and line == 1:
                    continue
                raise ValueError(f"non-numeric curve row {line}") from None
            if len(pair) != 2:
                raise ValueError(f"curve row {line} needs strain and stress")
            rows.append(pair)
        if not rows:
            raise ValueError("curve file contains no values")
        return cls.import_values(*np.array(rows).T, **kwargs)

    def at(self, strain):
        return np.interp(
            strain, self.strain, self.stress, left=0, right=self.stress[-1]
        )

    def modulus(self, lower=0.0005, upper=0.0025):
        if not 0 <= lower < upper <= self.strain[-1]:
            raise ValueError(
                "curve does not cover the requested chord modulus interval"
            )
        return float((self.at(upper) - self.at(lower)) / (upper - lower))

    def offset_yield(self, modulus=None, offset=0.002):
        e = self.modulus() if modulus is None else float(modulus)
        if e <= 0 or offset <= 0 or not np.isfinite([e, offset]).all():
            raise ValueError("modulus and offset must be positive")
        gap = self.stress - e * (self.strain - offset)
        crossing = np.flatnonzero((gap <= 0) & (self.strain > offset))
        if not len(crossing):
            return float("nan")
        j = int(crossing[0])
        if j == 0:
            return float(self.stress[0])
        fraction = gap[j - 1] / (gap[j - 1] - gap[j])
        return float(
            self.stress[j - 1] + fraction * (self.stress[j] - self.stress[j - 1])
        )

    def compliance_corrected(self, compliance):
        if not np.isfinite(compliance):
            raise ValueError("machine compliance must be finite")
        return StressStrain(
            self.strain - compliance * self.stress, self.stress, self.name
        )

    def to_record(self):
        return {
            "strain": self.strain.tolist(),
            "stress": self.stress.tolist(),
            "name": self.name,
        }


@dataclass(frozen=True)
class ElasticLineCheck:
    curve: StressStrain
    corrected: bool
    points_above: int
    dropped_points: int
    maximum_relative_excess: float
    first_slope: float
    elastic_limit: tuple[float, float] | None
    tolerance: float = 0.02

    def reason(self, angle, modulus):
        if not self.points_above:
            return ""
        detail = (
            f"{angle:g}° curve has {self.points_above} points more than {100*self.tolerance:g}% above "
            f"its elastic line (E={modulus:g} MPa; first slope={self.first_slope:g} MPa; "
            f"maximum excess={100*self.maximum_relative_excess:.3g}%). "
        )
        if self.corrected:
            strain, stress = self.elastic_limit
            return detail + (
                f"Kept the modulus, replaced {self.dropped_points} initial points "
                f"by the elastic-line intersection at strain {strain:g}, stress {stress:g} MPa."
            )
        return (
            detail
            + "No later intersection exists; the supplied curve was retained. Check its modulus and units."
        )


def check_elastic_line(curve, modulus, *, tolerance=0.02):
    """Prepare measured data for the linear-elastic/plastic material model.

    Once any point exceeds the relative tolerance, replace the initial branch
    through the last above-line point by the exact intersection with the next
    segment. Later samples and the declared modulus are preserved. If the final
    point is above the line, retain the input and report the unresolved mismatch.
    The original measured curve remains available in CalibrationRequest.
    """
    if not np.isfinite([modulus, tolerance]).all() or modulus <= 0 or tolerance < 0:
        raise ValueError("Elastic modulus must be positive and tolerance nonnegative.")
    x, y = curve.strain, curve.stress
    # Wider intermediates keep finite binary64 data from overflowing during a
    # difference of two opposite signed gaps. Refuse unrepresentable diagnostics
    # rather than returning a silently wrong intersection or infinity.
    xx, yy, ee = (
        x.astype(np.longdouble),
        y.astype(np.longdouble),
        np.longdouble(modulus),
    )
    with np.errstate(over="ignore", under="ignore", divide="ignore", invalid="ignore"):
        denominator = modulus * x[1:]
        ordinary_relative = y[1:] / denominator - 1
    relative = (
        ordinary_relative
        if np.isfinite(ordinary_relative).all()
        and np.isfinite(denominator).all()
        and np.all(denominator > 0)
        else yy[1:] / (ee * xx[1:]) - 1
    )
    first_slope = yy[1] / xx[1]
    if (
        not np.isfinite(relative).all()
        or max(abs(relative.max()), abs(first_slope)) > np.finfo(float).max
    ):
        raise ValueError(
            "Elastic-line diagnostics exceed floating-point range; rescale the input units."
        )
    count = int(np.count_nonzero(relative > tolerance))
    common = dict(
        points_above=count,
        maximum_relative_excess=float(relative.max()),
        first_slope=float(first_slope),
        tolerance=float(tolerance),
    )
    if not count:
        return ElasticLineCheck(
            curve, False, dropped_points=0, elastic_limit=None, **common
        )
    gap = yy - ee * xx
    last = int(np.flatnonzero(gap > 0)[-1])
    if last == len(x) - 1:
        return ElasticLineCheck(
            curve, False, dropped_points=0, elastic_limit=None, **common
        )
    weight = gap[last] / (gap[last] - gap[last + 1])
    crossing = float(xx[last] + weight * (xx[last + 1] - xx[last]))
    tail = last + 1 if x[last + 1] - crossing > 1e-12 else last + 2
    prepared = StressStrain(
        np.r_[0, crossing, x[tail:]], np.r_[0, modulus * crossing, y[tail:]], curve.name
    )
    return ElasticLineCheck(
        prepared,
        True,
        dropped_points=last,
        elastic_limit=(crossing, modulus * crossing),
        **common,
    )


@dataclass(frozen=True)
class NativeHardeningCurve:
    """Solver table retaining measured stress noise at increasing plastic strain.

    The in-process inverse secant solver uses its separately prepared invertible
    law. A native Radioss table may retain a decrease or plateau in stress.
    """

    curve: StressStrain
    modulus: float
    notes: tuple[str, ...] = ()

    def plastic_table(self):
        plastic = self.curve.strain[1:] - self.curve.stress[1:] / self.modulus
        plastic = plastic.copy()
        plastic[0] = 0.0
        if np.any(np.diff(plastic) <= 0):
            raise ValueError("Native hardening plastic strain must strictly increase.")
        return np.column_stack((plastic, self.curve.stress[1:]))

    @classmethod
    def from_measured(cls, curve, modulus):
        if not np.isfinite(modulus) or modulus <= 0:
            raise ValueError("Positive finite native elastic modulus required.")
        peak = int(np.flatnonzero(curve.stress >= curve.stress.max() * (1 - 1e-9))[0])
        x, y = curve.strain[: peak + 1], curve.stress[: peak + 1]
        notes = []
        if peak + 1 < len(curve.strain):
            notes.append(
                f"Dropped {len(curve.strain)-peak-1} samples after peak stress."
            )
        below = np.flatnonzero(y[1:] < 0.98 * modulus * x[1:]) + 1
        if not len(below):
            raise ValueError("Native master curve contains no plastic branch.")
        first = int(below[0])
        if first == 1:
            raise ValueError(
                "The first native-master point is below its elastic line; correct toe or compliance."
            )
        left = first - 1
        slope = (y[first] - y[left]) / (x[first] - x[left])
        knee = float(
            np.clip((y[left] - slope * x[left]) / (modulus - slope), x[left], x[first])
        )
        kept_x = [0.0, knee]
        kept_y = [0.0, modulus * knee]
        previous_plastic = 0.0
        dropped = 0
        for strain, stress in zip(x[first:], y[first:]):
            plastic = strain - stress / modulus
            if strain <= knee + 1e-12:
                continue
            if plastic <= previous_plastic:
                dropped += 1
                continue
            kept_x.append(float(strain))
            kept_y.append(float(stress))
            previous_plastic = plastic
        if dropped:
            notes.append(
                f"Dropped {dropped} samples with non-increasing plastic strain."
            )
        result = cls(
            StressStrain(kept_x, kept_y, curve.name), float(modulus), tuple(notes)
        )
        if len(result.plastic_table()) < 2:
            raise ValueError("Native master needs a yield point and plastic branch.")
        return result


@dataclass(frozen=True)
class HardeningCurve:
    curve: StressStrain
    modulus: float

    def __post_init__(self):
        if not np.isfinite(self.modulus) or self.modulus <= 0:
            raise ValueError("elastic modulus must be positive")
        if len(self.curve.strain) < 3:
            raise ValueError("hardening requires a yield point and a plastic branch")
        if abs(self.curve.stress[1] / self.curve.strain[1] / self.modulus - 1) > 0.02:
            raise ValueError("initial curve slope and elastic modulus disagree")
        if np.any(np.diff(self.curve.stress) <= 0):
            raise ValueError(
                "hardening stress must increase for an invertible secant law"
            )
        if np.any(np.diff(self.plastic_table()[:, 0]) <= 0):
            raise ValueError("hardening plastic strain must increase")

    @classmethod
    def bilinear(cls, modulus, yield_stress, tangent, maximum_strain, segments=2):
        if not 0 < tangent < modulus or yield_stress <= 0:
            raise ValueError(
                "yield must be positive and tangent between zero and elastic modulus"
            )
        onset = yield_stress / modulus
        if maximum_strain <= onset or not isinstance(segments, int) or segments < 1:
            raise ValueError("plastic range must be positive with at least one segment")
        x = np.r_[0.0, np.linspace(onset, maximum_strain, segments + 1)]
        y = np.r_[0.0, yield_stress + tangent * (x[1:] - onset)]
        return cls(StressStrain(x, y, "bilinear"), modulus)

    @classmethod
    def from_measured(cls, curve, modulus=None):
        e = curve.modulus() if modulus is None else float(modulus)
        peak = int(np.flatnonzero(curve.stress >= curve.stress.max() * (1 - 1e-9))[0])
        x, y = curve.strain[: peak + 1], curve.stress[: peak + 1]
        below = np.flatnonzero(y[1:] < 0.98 * e * x[1:]) + 1
        if not len(below):
            raise ValueError("measured curve contains no plastic branch")
        i = int(below[0])
        if i == 1:
            raise ValueError(
                "first measured point is below its elastic line; correct toe or machine compliance"
            )
        slope = (y[i] - y[i - 1]) / (x[i] - x[i - 1])
        knee = float(
            np.clip((y[i - 1] - slope * x[i - 1]) / (e - slope), x[i - 1], x[i])
        )
        points = [[0.0, 0.0], [knee, e * knee]]
        for xx, yy in zip(x[i:], y[i:]):
            if (
                xx > knee + 1e-12
                and xx - yy / e > points[-1][0] - points[-1][1] / e
                and yy > points[-1][1]
            ):
                points.append([float(xx), float(yy)])
        return cls(StressStrain(*np.asarray(points).T, curve.name), e)

    def plastic_table(self):
        return np.c_[
            np.maximum(self.curve.strain[1:] - self.curve.stress[1:] / self.modulus, 0),
            self.curve.stress[1:],
        ]

    def stress_at(self, strain):
        return self.curve.at(strain)

    def secant_modulus(self, strain):
        x = np.asarray(strain, float)
        return np.divide(
            self.stress_at(x), x, out=np.full(x.shape, self.modulus), where=x > 1e-12
        )

    def tangent_modulus(self, strain):
        x = np.asarray(strain, float)
        q = self.curve
        slopes = np.diff(q.stress) / np.diff(q.strain)
        indices = np.clip(
            np.searchsorted(q.strain, x, side="right") - 1, 0, len(slopes) - 1
        )
        return np.where(x > q.strain[-1], 0.0, slopes[indices])

    def plastic_at_stress(self, stress):
        p = self.plastic_table()
        return np.interp(stress, p[:, 1], p[:, 0], left=0.0, right=p[-1, 0])

    def past_table(self, stress):
        return np.asarray(stress) > self.curve.stress[-1] * (1 + 1e-12)

    def directional_curve(self, modulus, yield_ratio):
        if modulus <= 0 or yield_ratio <= 0:
            raise ValueError("directional modulus and yield ratio must be positive")
        plastic = np.maximum.accumulate(
            np.maximum(self.curve.strain - self.curve.stress / self.modulus, 0)
        )
        stress = yield_ratio * self.curve.stress
        return StressStrain(
            stress / modulus + plastic / yield_ratio,
            stress,
            "estimated directional curve",
        )
