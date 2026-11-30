"""Directional biquadratic failure surface and stress-based reserve factors."""

import numpy as np
from .mechanics import stress_tensor


class BiquadraticFailure:
    """Plastic failure strain by loading direction and stress triaxiality.

    The input columns span 0..90 degrees. C1/C2/C4 scale each directional
    tensile break strain; C5 scales the smallest directional value. Anchor
    rounding follows the solver's decimal card convention.
    """

    def __init__(self, break_strains, factors=(1.0, 0.6, 0.5, 0.5)):
        b = np.atleast_2d(np.array(break_strains, float, copy=True))
        if (
            b.ndim != 2
            or not 2 <= b.shape[1] <= 10
            or np.any(b <= 0)
            or not np.isfinite(b).all()
        ):
            raise ValueError(
                "failure strain needs 2..10 positive directional values per element"
            )
        f = np.asarray(factors, float)
        if f.shape != (4,) or np.any(f <= 0) or not np.isfinite(f).all():
            raise ValueError("four positive failure factors are required")
        self.break_strains, self.factors = b, tuple(f)
        self.angles = np.linspace(0.0, 90.0, b.shape[1])
        knots = np.array([[-0.33333333, 0.11111111], [0.33333333, 0.11111111]])
        low = np.empty(b.shape + (3,))
        low[..., 0] = b * f[1]
        low[..., 1:] = np.linalg.solve(
            knots, np.stack([b * f[0] - low[..., 0], b - low[..., 0]], -1)[..., None]
        )[..., 0]
        high_knots = np.array(
            [
                [1.0, 0.33333333, 0.11111111],
                [1.0, 0.577350269, 0.33333333],
                [1.0, 0.66666667, 0.44444444],
            ]
        )
        high_values = np.stack(
            [b, b * f[2], np.broadcast_to(f[3] * b.min(1)[:, None], b.shape)], -1
        )
        high = np.linalg.solve(high_knots, high_values[..., None])[..., 0]
        cheb = np.polynomial.chebyshev.chebvander(
            np.cos(np.deg2rad(2 * self.angles)), b.shape[1] - 1
        )
        self.low = np.linalg.solve(cheb, low)
        self.high = np.linalg.solve(cheb, high)

    @staticmethod
    def triaxiality(stress):
        s = np.atleast_2d(np.asarray(stress, float))
        stress_tensor(s)
        pressure = s[:, :3].mean(1)
        dev = s[:, :3] - pressure[:, None]
        vm = np.sqrt(1.5 * np.sum(dev**2, axis=1) + 3 * np.sum(s[:, 3:] ** 2, axis=1))
        return np.clip(pressure / np.maximum(vm, 1e-20), -2 / 3, 2 / 3)

    @staticmethod
    def loading_cos2(stress):
        s = np.atleast_2d(np.asarray(stress, float))
        stress_tensor(s)
        halfdiff = (s[:, 0] - s[:, 1]) / 2
        radius = np.hypot(halfdiff, s[:, 3])
        centre = (s[:, 0] + s[:, 1]) / 2
        cos2 = np.divide(
            halfdiff, radius, out=np.ones_like(radius), where=radius > 1e-20
        )
        large, small = centre + radius, centre - radius
        return np.where((large < 0) | ((small < 0) & (small < -large)), -cos2, cos2)

    def strain(self, stress):
        s = np.atleast_2d(np.asarray(stress, float))
        if len(self.break_strains) not in (1, len(s)):
            raise ValueError("failure surface element count does not match stress")
        c = self.loading_cos2(s)
        basis = np.polynomial.chebyshev.chebvander(c, len(self.angles) - 1)
        low = np.einsum(
            "na,nak->nk",
            basis,
            np.broadcast_to(self.low, (len(s),) + self.low.shape[1:]),
        )
        high = np.einsum(
            "na,nak->nk",
            basis,
            np.broadcast_to(self.high, (len(s),) + self.high.shape[1:]),
        )
        t = self.triaxiality(s)

        def evaluate(coeff, at):
            return coeff[:, 0] + at * (coeff[:, 1] + at * coeff[:, 2])

        pivot = 1 / np.sqrt(3)
        at_pivot = evaluate(high, pivot)
        anchor = np.where(t <= pivot, 1 / 3, 2 / 3)
        anchor_value = np.where(t <= pivot, evaluate(low, 1 / 3), evaluate(high, 2 / 3))
        continuation = (
            at_pivot + (anchor_value - at_pivot) * ((t - pivot) / (anchor - pivot)) ** 2
        )
        return np.where(t <= 1 / 3, evaluate(low, t), continuation)

    def group_minimum(self, indices):
        return self.break_strains[np.asarray(indices, int)].min(0)


def tsai_hill(stress, tensile, compressive, shear):
    """3D homogeneous quadratic interaction using sign-specific allowables."""
    s = np.asarray(stress, float)
    stress_tensor(s)
    t, c, sh = (np.asarray(x, float) for x in (tensile, compressive, shear))
    if any(
        x.shape != (3,) or not np.isfinite(x).all() or np.any(x <= 0)
        for x in (t, c, sh)
    ):
        raise ValueError(
            "three positive tensile, compression and shear allowables are required"
        )
    normal = np.where(s[..., :3] >= 0, t, c)
    n = s[..., :3] / normal
    value = np.sum(n * n, -1) - (
        n[..., 0] * n[..., 1] + n[..., 1] * n[..., 2] + n[..., 2] * n[..., 0]
    )
    value += np.sum((s[..., 3:] / sh[[0, 2, 1]]) ** 2, -1)
    return np.maximum(value, 0.0)


def reserve_factor(index):
    value = np.asarray(index, float)
    if not np.isfinite(value).all() or np.any(value < 0):
        raise ValueError("failure index must be finite and nonnegative")
    return np.divide(
        1.0, np.sqrt(value), out=np.full(value.shape, np.inf), where=value > 0
    )
