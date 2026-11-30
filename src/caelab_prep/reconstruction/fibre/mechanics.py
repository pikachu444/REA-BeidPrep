"""Orthotropic continuum mechanics in engineering Voigt order xx, yy, zz, xy, yz, zx.

Moduli and stresses use MPa. Density uses kg/m³. Rotation matrices have local
axes in their columns. These conventions are independent of any solver card.
"""

from dataclasses import dataclass
import numpy as np

PAIRS = ((0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (2, 0))


def finite_array(value, shape, label):
    a = np.asarray(value, dtype=float)
    if a.shape != shape or not np.isfinite(a).all():
        raise ValueError(f"{label} must be finite with shape {shape}")
    return a


def basis_matrix(value):
    q = finite_array(value, (3, 3), "basis")
    if not np.allclose(q.T @ q, np.eye(3), atol=1e-8, rtol=0) or np.linalg.det(q) < 0:
        raise ValueError("basis must be an orthonormal right-handed frame")
    return q


def z_rotation(angle):
    angle = float(angle)
    if not np.isfinite(angle):
        raise ValueError("angle must be finite")
    c, s = np.cos(np.deg2rad(angle)), np.sin(np.deg2rad(angle))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def stress_tensor(stress):
    s = np.asarray(stress, float)
    if s.shape[-1:] != (6,) or not np.isfinite(s).all():
        raise ValueError("stress must be finite (..., 6)")
    out = np.empty(s.shape[:-1] + (3, 3))
    for k, (i, j) in enumerate(PAIRS):
        out[..., i, j] = out[..., j, i] = s[..., k]
    return out


def tensor_stress(tensor):
    return np.stack([tensor[..., i, j] for i, j in PAIRS], axis=-1)


def rotate_stress(stress, basis, *, to_local=True):
    q = basis_matrix(basis)
    t = stress_tensor(stress)
    return tensor_stress(q.T @ t @ q if to_local else q @ t @ q.T)


def rotate_stiffness(stiffness, basis):
    """Rotate local engineering-shear stiffness into the global frame."""
    c = finite_array(stiffness, (6, 6), "stiffness")
    q = basis_matrix(basis)
    t = np.zeros((3, 3, 3, 3))
    for a, (i, j) in enumerate(PAIRS):
        for b, (k, l) in enumerate(PAIRS):
            for ii, jj in ((i, j), (j, i)):
                for kk, ll in ((k, l), (l, k)):
                    t[ii, jj, kk, ll] = c[a, b]
    rotated = np.einsum("ia,jb,kc,ld,abcd->ijkl", q, q, q, q, t, optimize=True)
    return np.array([[rotated[i, j, k, l] for k, l in PAIRS] for i, j in PAIRS])


@dataclass(frozen=True)
class Orthotropy:
    young: tuple[float, float, float]
    poisson: tuple[float, float, float]  # nu12, nu13, nu23
    shear: tuple[float, float, float]  # G12, G13, G23
    density: float = 1400.0

    def __post_init__(self):
        e = finite_array(self.young, (3,), "Young moduli")
        g = finite_array(self.shear, (3,), "shear moduli")
        finite_array(self.poisson, (3,), "Poisson ratios")
        if (
            np.any(e <= 0)
            or np.any(g <= 0)
            or not np.isfinite(self.density)
            or self.density <= 0
        ):
            raise ValueError("moduli and density must be positive")
        if np.linalg.eigvalsh(self.compliance())[0] <= 0:
            raise ValueError(
                "engineering constants give a non-positive-definite compliance"
            )

    @classmethod
    def isotropic(cls, young, poisson, density=1400.0):
        if not -1 < poisson < 0.5:
            raise ValueError(
                "isotropic Poisson ratio must lie strictly between -1 and 0.5"
            )
        return cls(
            (young,) * 3, (poisson,) * 3, (young / (2 * (1 + poisson)),) * 3, density
        )

    def compliance(self):
        e = np.asarray(self.young)
        n = np.asarray(self.poisson)
        g = np.asarray(self.shear)
        s = np.diag(np.r_[1 / e, 1 / g[[0, 2, 1]]])
        for (i, j), val in zip(((0, 1), (0, 2), (1, 2)), -n / e[[0, 0, 1]]):
            s[i, j] = s[j, i] = val
        return s

    def stiffness(self):
        return np.linalg.inv(self.compliance())

    def directional_modulus(self, direction):
        v = finite_array(direction, (3,), "direction")
        if np.linalg.norm(v) == 0:
            raise ValueError("direction cannot be zero")
        v = v / np.linalg.norm(v)
        traction = tensor_stress(np.outer(v, v))
        return float(1 / (traction @ self.compliance() @ traction))

    def scaled(self, factor):
        if not np.isfinite(factor) or factor <= 0:
            raise ValueError("stiffness scale must be positive")
        return Orthotropy(
            tuple(np.asarray(self.young) * factor),
            self.poisson,
            tuple(np.asarray(self.shear) * factor),
            self.density,
        )


@dataclass(frozen=True)
class HillYield:
    ratios: tuple[float, float, float, float, float, float] = (1.0,) * 6

    def __post_init__(self):
        ratios = finite_array(self.ratios, (6,), "Hill ratios")
        if np.any(ratios <= 0):
            raise ValueError("Hill ratios must be positive")
        # The sole zero eigenvalue is hydrostatic stress; the deviatoric surface
        # must be strictly convex. A materially indefinite surface is refused.
        eig = np.linalg.eigvalsh(self.flow_matrix())
        if eig[0] < -1e-10 * eig[-1] or eig[1] <= 1e-12 * eig[-1]:
            raise ValueError(
                "Hill ratios do not define a closed deviatoric yield surface"
            )

    def flow_matrix(self):
        r = 1 / np.square(self.ratios)
        f, g, h = 0.5 * np.array(
            [r[1] + r[2] - r[0], r[2] + r[0] - r[1], r[0] + r[1] - r[2]]
        )
        p = np.zeros((6, 6))
        p[:3, :3] = [[g + h, -h, -g], [-h, f + h, -f], [-g, -f, f + g]]
        p[3:, 3:] = np.diag(3 * r[[3, 5, 4]])
        return p

    def equivalent(self, stress):
        s = np.array(stress, float, copy=True)
        stress_tensor(s)  # validates the convention and finite values
        s[..., :3] -= s[..., :3].mean(axis=-1, keepdims=True)
        return np.sqrt(
            np.maximum(np.einsum("...i,ij,...j->...", s, self.flow_matrix(), s), 0)
        )

    def yield_at(self, angle, reference_yield):
        if not np.isfinite(reference_yield) or reference_yield <= 0:
            raise ValueError("reference yield must be positive")
        local = rotate_stress([1, 0, 0, 0, 0, 0], z_rotation(angle))
        return float(reference_yield / self.equivalent(local))

    @classmethod
    def from_directional_yields(cls, yield0, yield90, yield45):
        values = finite_array([yield0, yield90, yield45], (3,), "directional yields")
        if np.any(values <= 0):
            raise ValueError("directional yields must be positive")
        transverse = yield90 / yield0
        shear_inverse = ((2 * yield0 / yield45) ** 2 - transverse**-2) / 3
        if shear_inverse <= 0:
            raise ValueError("45-degree yield is incompatible with transverse isotropy")
        shear = float(shear_inverse**-0.5)
        return cls((1, transverse, transverse, shear, shear, transverse))


def secant_stiffness(material, equivalent_stress, plastic_strain, hill=None):
    """Add associated incompressible plastic compliance to elastic compliance."""
    if (
        not np.isfinite([equivalent_stress, plastic_strain]).all()
        or plastic_strain < 0
        or equivalent_stress < 0
    ):
        raise ValueError("stress and plastic strain must be finite and nonnegative")
    if plastic_strain == 0 or equivalent_stress <= 1e-9:
        return material.stiffness()
    flow = (hill or HillYield()).flow_matrix()
    return np.linalg.inv(
        material.compliance() + plastic_strain / equivalent_stress * flow
    )
