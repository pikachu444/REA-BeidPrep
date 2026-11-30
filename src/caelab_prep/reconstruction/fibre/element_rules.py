"""Element-local yield transfer, grouping and equivalent failure conversion.

The assumptions are explicit: yield follows directional elastic stiffness;
measured specimen corrections transfer with anisotropy. A beneficial correction
is retained only within five percent of the specimen anisotropy. These are
constitutive modelling choices, not a new physical material measurement.
"""

from __future__ import annotations
import numpy as np
from .mechanics import HillYield, Orthotropy


def transfer_yield(
    material,
    eigenvalues,
    *,
    predicted_moduli,
    yield_ratios,
    specimen_anisotropy,
    offaxis_factor=1.0,
):
    if not np.isfinite(offaxis_factor) or not 0 < offaxis_factor <= 1:
        raise ValueError("Off-axis yield factor must lie in (0, 1].")
    if not np.isfinite(specimen_anisotropy) or specimen_anisotropy < 0:
        raise ValueError("Specimen anisotropy must be finite and nonnegative.")
    try:
        declared = [
            float(values[angle])
            for values in (predicted_moduli, yield_ratios)
            for angle in (0, 45, 90)
        ]
    except (KeyError, TypeError, ValueError):
        raise ValueError(
            "Positive specimen moduli and yield ratios at 0, 45 and 90 degrees are required."
        ) from None
    if not np.isfinite(declared).all() or min(declared) <= 0:
        raise ValueError(
            "Positive specimen moduli and yield ratios at 0, 45 and 90 degrees are required."
        )
    lam = np.asarray(eigenvalues, float)
    if lam.shape != (3,) or not np.isfinite(lam).all():
        raise ValueError("Three finite ordered orientation eigenvalues required.")
    if (
        np.any(np.diff(lam) > 1e-10)
        or lam.min() < -1e-10
        or not np.isclose(lam.sum(), 1)
    ):
        raise ValueError(
            "Orientation eigenvalues must be descending, nonnegative and sum to one."
        )
    relative = (
        (lam[0] - lam[1]) / specimen_anisotropy if specimen_anisotropy > 0 else 0.0
    )
    weight = float(np.clip(relative, 0, 1))
    same = specimen_anisotropy > 0 and abs(relative - 1) <= 0.05
    virtual = {0: float(material.young[0])}
    for angle in (45, 90):
        reference = (
            float(predicted_moduli[angle]) / predicted_moduli[0] * offaxis_factor
        )
        deviation = float(yield_ratios[angle]) / reference
        correction = offaxis_factor * (1 + weight * (deviation - 1))
        if not same:
            correction = min(correction, offaxis_factor)
        direction = [np.cos(np.deg2rad(angle)), np.sin(np.deg2rad(angle)), 0]
        virtual[angle] = material.directional_modulus(direction) * correction
    return (
        HillYield.from_directional_yields(virtual[0], virtual[90], virtual[45]),
        weight,
    )


def equivalent_failure_curve(
    breaks,
    material,
    hill,
    *,
    master_peak_stress,
    master_modulus,
    measured_45_factor=0.696,
):
    """Seven equally spaced angles; convert total to Hill-equivalent plastic strain.

    The 45-degree factor is an explicit conservative reference-model parameter.
    With no measured 45-degree curve, use the smaller endpoint; no supplier or
    family lookup is silently substituted. The 1e-3 lower bound is reported by
    the caller as part of this model, not interpreted as a measured strain.
    """
    e0 = float(breaks[0])
    e90 = float(breaks.get(90, e0))
    mean = 0.5 * (e0 + e90)
    if 45 in breaks and (not np.isfinite(breaks[45]) or breaks[45] <= 0):
        raise ValueError(
            "Measured 45-degree failure strain must be positive and finite."
        )
    if (
        not np.isfinite(
            [e0, e90, master_peak_stress, master_modulus, measured_45_factor]
        ).all()
        or min(e0, e90, master_peak_stress, master_modulus, measured_45_factor) <= 0
    ):
        raise ValueError(
            "Positive finite failure data and reference properties required."
        )
    bump = (
        measured_45_factor * float(breaks[45]) if 45 in breaks else min(e0, e90)
    ) / mean
    angles = np.arange(0.0, 91.0, 15.0)
    radians = np.deg2rad(angles)
    total = (e0 * np.cos(radians) ** 2 + e90 * np.sin(radians) ** 2) * (
        1 + (bump - 1) * np.sin(2 * radians) ** 2
    )
    scale = material.young[0] / master_modulus
    equivalent = []
    for angle, limit in zip(angles, total):
        ratio = hill.yield_at(angle, 1.0)
        modulus = material.directional_modulus(
            [np.cos(np.deg2rad(angle)), np.sin(np.deg2rad(angle)), 0]
        )
        equivalent.append(
            max(ratio * (limit - ratio * scale * master_peak_stress / modulus), 0.001)
        )
    return np.asarray(equivalent)


def alignment_groups(eigenvalues, quantum=0.02):
    lam = np.asarray(eigenvalues, float)
    if lam.ndim != 2 or lam.shape[1] != 3 or not np.isfinite(lam).all():
        raise ValueError("Orientation eigenvalues need finite N by 3 values.")
    if not np.isfinite(quantum) or not 0 <= quantum <= 0.2:
        raise ValueError("Alignment grouping increment must lie in [0, .2].")
    keys = lam[:, :2].copy()
    if quantum:
        # Below one representable step the component is already resolved more
        # coarsely than the requested bin. Preserve it exactly; division by a
        # subnormal quantum would overflow and integer bin IDs would overflow
        # long before that. Represent meaningful rounded bins in value units.
        rounded = quantum >= np.spacing(np.abs(keys))
        keys[rounded] = np.rint(keys[rounded] / quantum) * quantum
    _, inverse = np.unique(keys, axis=0, return_inverse=True)
    if not len(inverse):
        return ()
    order = np.argsort(inverse, kind="stable")
    boundaries = np.flatnonzero(np.diff(inverse[order])) + 1
    return tuple(np.split(order, boundaries))


def average_group(materials, hills):
    """Average stiffness and Hill quadratic forms, then recover card constants."""
    if not materials or len(materials) != len(hills):
        raise ValueError(
            "A material group requires matching nonempty elastic and yield members."
        )
    stiffness = np.array([m.stiffness() for m in materials])
    mean = stiffness.mean(0)
    compliance = np.linalg.inv(mean)
    e = 1 / np.diag(compliance)[:3]
    nu = -compliance[(0, 0, 1), (1, 2, 2)] / np.diag(compliance)[[0, 0, 1]]
    shear = 1 / np.diag(compliance)[[3, 5, 4]]
    material = Orthotropy(tuple(e), tuple(nu), tuple(shear), materials[0].density)
    quadratic = np.mean([h.flow_matrix() for h in hills], axis=0)
    ratios = np.r_[
        1 / np.sqrt(np.diag(quadratic)[:3]), np.sqrt(3 / np.diag(quadratic)[[3, 5, 4]])
    ]
    spread = float(np.max(np.abs(stiffness - mean)) / mean[0, 0])
    coupling = float(
        max(
            np.max(np.abs(mean[:3, 3:])),
            abs(mean[3, 4]),
            abs(mean[3, 5]),
            abs(mean[4, 5]),
        )
    )
    return material, HillYield(tuple(ratios)), spread, coupling
