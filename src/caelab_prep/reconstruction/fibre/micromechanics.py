"""Ellipsoidal inclusion homogenization and maximum-entropy orientation closure.

Public matrices use engineering Voigt order. The inclusion calculation uses
orthonormal Mandel components internally, with the same component order.
"""

from functools import lru_cache
import itertools
import numpy as np
from scipy.optimize import least_squares, brentq
from scipy.special import ive
from .mechanics import Orthotropy, PAIRS, finite_array, tensor_stress
from .tensors import validate_orientation

MANDEL = np.diag([1.0, 1.0, 1.0, np.sqrt(2), np.sqrt(2), np.sqrt(2)])


def volume_fraction(weight, fibre_density, matrix_density):
    if (
        not np.isfinite([weight, fibre_density, matrix_density]).all()
        or not 0 <= weight < 1
        or min(fibre_density, matrix_density) <= 0
    ):
        raise ValueError("weight fraction must be [0,1); densities must be positive")
    return float(
        weight
        / fibre_density
        / (weight / fibre_density + (1 - weight) / matrix_density)
    )


def eshelby_prolate(aspect, poisson):
    """Mandel strain concentration tensor for a prolate spheroid along axis 1."""
    r = float(aspect)
    v = float(poisson)
    if not np.isfinite([r, v]).all() or r < 1 or not -1 < v < 0.5:
        raise ValueError(
            "prolate aspect must be >=1 and matrix Poisson ratio in (-1,.5)"
        )
    s = np.zeros((6, 6))
    if abs(r - 1) < 1e-6:
        s[:3, :3] = (5 * v - 1) / (15 * (1 - v))
        np.fill_diagonal(s[:3, :3], (7 - 5 * v) / (15 * (1 - v)))
        s[3:, 3:] = np.eye(3) * 2 * (4 - 5 * v) / (15 * (1 - v))
        return s
    rr = r * r
    d = rr - 1
    k = 1 / (1 - v)
    g = r * (r * np.sqrt(d) - np.arccosh(r)) / d**1.5
    s[0, 0] = k / 2 * (1 - 2 * v + (3 * rr - 1) / d - (1 - 2 * v + 3 * rr / d) * g)
    s[1, 1] = s[2, 2] = 3 * k * rr / (8 * d) + k / 4 * (1 - 2 * v - 9 / (4 * d)) * g
    s[1, 2] = s[2, 1] = k / 4 * (rr / (2 * d) - (1 - 2 * v + 3 / (4 * d)) * g)
    s[1, 0] = s[2, 0] = -k * rr / (2 * d) + k / 4 * (3 * rr / d - (1 - 2 * v)) * g
    s[0, 1] = s[0, 2] = (
        -k / 2 * (1 - 2 * v + 1 / d) + k / 2 * (1 - 2 * v + 3 / (2 * d)) * g
    )
    s[4, 4] = k / 2 * (rr / (2 * d) + (1 - 2 * v - 3 / (4 * d)) * g)
    s[3, 3] = s[5, 5] = (
        k / 2 * (1 - 2 * v - (rr + 1) / d - 0.5 * (1 - 2 * v - 3 * (rr + 1) / d) * g)
    )
    return s


def mori_tanaka(matrix, fibre, fraction, aspect):
    if not 0 <= fraction < 1:
        raise ValueError("volume fraction must be [0,1)")
    if not np.allclose(matrix.young, matrix.young[0]) or not np.allclose(
        matrix.poisson, matrix.poisson[0]
    ):
        raise ValueError("the spheroid inclusion model requires an isotropic matrix")
    cm = MANDEL @ matrix.stiffness() @ MANDEL
    cf = MANDEL @ fibre.stiffness() @ MANDEL
    contrast = cf - cm
    dilute = np.linalg.inv(
        np.eye(6)
        + eshelby_prolate(aspect, matrix.poisson[0]) @ np.linalg.solve(cm, contrast)
    )
    localization = np.linalg.solve(
        ((1 - fraction) * np.eye(6) + fraction * dilute).T, dilute.T
    ).T
    c = cm + fraction * contrast @ localization
    c = (c + c.T) / 2
    scale = np.diag(1 / np.diag(MANDEL))
    return scale @ c @ scale


def constants_from_stiffness(stiffness, density=1400.0):
    c = finite_array(stiffness, (6, 6), "stiffness")
    s = np.linalg.inv(c)
    return Orthotropy(
        tuple(1 / np.diag(s)[:3]),
        (-s[0, 1] / s[0, 0], -s[0, 2] / s[0, 0], -s[1, 2] / s[1, 1]),
        tuple(1 / np.diag(s)[[3, 5, 4]]),
        density,
    )


def unidirectional(matrix, fibre, fraction, aspect, *, model="mori_tanaka"):
    c = mori_tanaka(matrix, fibre, fraction, aspect)
    if model == "mori_tanaka":
        return c
    if model != "halpin_tsai":
        raise ValueError("model must be mori_tanaka or halpin_tsai")

    def mix(reinforcement, base, shape):
        ratio = reinforcement / base
        eta = (ratio - 1) / (ratio + shape)
        return base * (1 + shape * eta * fraction) / (1 - eta * fraction)

    e1 = mix(fibre.young[0], matrix.young[0], 2 * aspect)
    e2 = mix(fibre.young[1], matrix.young[0], 2)
    g = mix(fibre.shear[0], matrix.shear[0], 1)
    nu12 = fraction * fibre.poisson[0] + (1 - fraction) * matrix.poisson[0]
    nu23 = constants_from_stiffness(c).poisson[2]
    return Orthotropy(
        (e1, e2, e2), (nu12, nu12, nu23), (g, g, e2 / (2 * (1 + nu23)))
    ).stiffness()


@lru_cache(maxsize=1)
def _quadrature():
    # Analytically integrate the azimuth using scaled Bessel functions; only
    # the polar coordinate remains numerical. Panels resolve planar limits.
    knots = np.r_[0.0, np.geomspace(1e-5, 1.0, 13)]
    x, w = np.polynomial.legendre.leggauss(20)
    u = np.concatenate(
        [(x + 1) * (b - a) / 2 + a for a, b in zip(knots[:-1], knots[1:])]
    )
    weights = np.concatenate([w * (b - a) / 2 for a, b in zip(knots[:-1], knots[1:])])
    return u, weights


def _bingham_moments(parameters):
    u, weights = _quadrature()
    u2 = u * u
    plane = 1 - u2
    a, b = parameters
    mean = 0.5 * (a + b) * plane
    contrast = 0.5 * (a - b) * plane
    i0 = ive(0, contrast)
    r1 = ive(1, contrast) / i0
    r2 = ive(2, contrast) / i0
    logweight = mean + np.abs(contrast) + np.log(i0)
    w = weights * np.exp(logweight - logweight.max())
    w /= w.sum()
    moment2 = np.array([w @ (plane * (1 + r1) / 2), w @ (plane * (1 - r1) / 2), w @ u2])
    moment4 = np.empty((3, 3))
    moment4[0, 0] = w @ (plane**2 * (3 + 4 * r1 + r2) / 8)
    moment4[1, 1] = w @ (plane**2 * (3 - 4 * r1 + r2) / 8)
    moment4[2, 2] = w @ (u2 * u2)
    moment4[0, 1] = moment4[1, 0] = w @ (plane**2 * (1 - r2) / 8)
    moment4[0, 2] = moment4[2, 0] = w @ (plane * u2 * (1 + r1) / 2)
    moment4[1, 2] = moment4[2, 1] = w @ (plane * u2 * (1 - r1) / 2)
    return moment2, moment4


def orientation_fourth(tensor):
    a = finite_array(tensor, (3, 3), "orientation")
    if not validate_orientation(a[None], trace_tolerance=0.001, psd_tolerance=1e-9)[0][
        0
    ]:
        raise ValueError("orientation tensor must be symmetric PSD with unit trace")
    a = a / np.trace(a)
    lam, basis = np.linalg.eigh(a)
    lam, basis = lam[::-1], basis[:, ::-1]
    lam = np.maximum(lam, 0)
    lam /= lam.sum()
    if lam[0] > 0.99 + 1e-12:
        raise ValueError("alignment exceeds the resolved 0.99 closure range")
    if lam[2] < 1e-6:
        concentration = (
            0.0
            if abs(lam[0] - 0.5) < 1e-12
            else brentq(
                lambda k: 0.5 + 0.5 * ive(1, k) / ive(0, k) - lam[0], 0.0, 5000.0
            )
        )
        r1 = ive(1, concentration) / ive(0, concentration)
        r2 = ive(2, concentration) / ive(0, concentration)
        moments = np.zeros((3, 3))
        moments[0, 0] = (3 + 4 * r1 + r2) / 8
        moments[1, 1] = (3 - 4 * r1 + r2) / 8
        moments[0, 1] = moments[1, 0] = (1 - r2) / 8
    else:
        guess = 0.5 / lam[2] - 0.5 / lam[:2]

        def residual(z):
            return _bingham_moments(z)[0][:2] - lam[:2]

        def jacobian(z):
            two, four = _bingham_moments(z)
            return four[:2, :2] - np.outer(two[:2], two[:2])

        fit = least_squares(
            residual,
            guess,
            jac=jacobian,
            xtol=1e-13,
            ftol=1e-13,
            gtol=1e-13,
            max_nfev=200,
        )
        if np.max(np.abs(fit.fun)) > 1e-8:
            raise ValueError("orientation closure did not converge")
        moments = _bingham_moments(fit.x)[1]
    fourth = np.zeros((3, 3, 3, 3))
    for i in range(3):
        fourth[i, i, i, i] = moments[i, i]
        for j in range(i + 1, 3):
            for indices in set(itertools.permutations((i, i, j, j))):
                fourth[indices] = moments[i, j]
    return np.einsum(
        "ai,bj,ck,dl,ijkl->abcd", basis, basis, basis, basis, fourth, optimize=True
    )


def oriented_stiffness(unidirectional_stiffness, tensor, *, fourth=None):
    c = finite_array(unidirectional_stiffness, (6, 6), "UD stiffness")
    a = finite_array(tensor, (3, 3), "orientation")
    a4 = (
        orientation_fourth(a)
        if fourth is None
        else finite_array(fourth, (3, 3, 3, 3), "fourth moment")
    )
    axial, transverse, cross, transverse_cross, shear = (
        c[0, 0],
        c[1, 1],
        c[0, 1],
        c[1, 2],
        c[3, 3],
    )
    b1 = axial + transverse - 2 * cross - 4 * shear
    b2 = cross - transverse_cross
    b3 = shear + (transverse_cross - transverse) / 2
    b4 = transverse_cross
    b5 = (transverse - transverse_cross) / 2
    eye = np.eye(3)
    t = np.empty((3, 3, 3, 3))
    for i, j, k, l in itertools.product(range(3), repeat=4):
        t[i, j, k, l] = (
            b1 * a4[i, j, k, l]
            + b2 * (a[i, j] * eye[k, l] + eye[i, j] * a[k, l])
            + b3
            * (
                a[i, k] * eye[j, l]
                + a[i, l] * eye[j, k]
                + eye[i, k] * a[j, l]
                + eye[i, l] * a[j, k]
            )
            + b4 * eye[i, j] * eye[k, l]
            + b5 * (eye[i, k] * eye[j, l] + eye[i, l] * eye[j, k])
        )
    result = np.array([[t[i, j, k, l] for k, l in PAIRS] for i, j in PAIRS])
    if np.linalg.eigvalsh(result)[0] <= 0:
        raise ValueError("orientation average is not positive definite")
    return result


def directional_modulus(stiffness, angle):
    c, s = np.cos(np.deg2rad(angle)), np.sin(np.deg2rad(angle))
    v = tensor_stress(np.outer([c, s, 0], [c, s, 0]))
    return float(1 / (v @ np.linalg.solve(stiffness, v)))


def laminate_modulus(layers, angle):
    if not layers or not np.isclose(sum(w for w, _ in layers), 1):
        raise ValueError("layer fractions must sum to one")
    planar = [0, 1, 3]
    stiffness = sum(
        w * np.linalg.inv(np.linalg.inv(c)[np.ix_(planar, planar)]) for w, c in layers
    )
    c, s = np.cos(np.deg2rad(angle)), np.sin(np.deg2rad(angle))
    v = np.array([c * c, s * s, c * s])
    return float(1 / (v @ np.linalg.solve(stiffness, v)))
