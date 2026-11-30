"""Independent vectorized geometry metrics. Native tetra order uses positive det."""

from __future__ import annotations
import numpy as np

EPS = 1e-30


def lengths(vectors):
    return np.sqrt(np.sum(vectors * vectors, axis=-1))


def unit(vectors):
    return np.divide(vectors, np.maximum(lengths(vectors)[..., None], EPS))


def angles(first, second):
    return np.degrees(
        np.arccos(np.clip(np.sum(unit(first) * unit(second), axis=-1), -1.0, 1.0))
    )


def triangle_area(a, b, c):
    return lengths(np.cross(b - a, c - a)) * 0.5


def surface_shape(points):
    p = np.asarray(points, dtype=float)
    if p.ndim != 3 or p.shape[-1] != 3 or p.shape[1] not in (3, 4):
        raise ValueError(
            "Expected element corner coordinates with shape Mx3x3 or Mx4x3."
        )
    return p


def corner_angles(p):
    return angles(np.roll(p, -1, axis=1) - p, np.roll(p, 1, axis=1) - p)


def jacobian_ratios(p):
    normal = unit(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])) + unit(
        np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0])
    )
    axis_x = unit(p[:, 1] - p[:, 0])
    axis_y = unit(np.cross(normal, axis_x))
    delta = p - p[:, :1]
    local = np.stack(
        [
            np.sum(delta * axis_x[:, None], axis=2),
            np.sum(delta * axis_y[:, None], axis=2),
        ],
        axis=2,
    )
    signs = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]], float)
    out = []
    for radius in (float(np.float32(1 / np.sqrt(3.0))), 1.0):
        det = []
        for xi, eta in radius * signs:
            dx = 0.25 * signs[:, 0] * (1 + signs[:, 1] * eta)
            dy = 0.25 * signs[:, 1] * (1 + signs[:, 0] * xi)
            a = np.einsum("i,nij->nj", dx, local)
            b = np.einsum("i,nij->nj", dy, local)
            det.append(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])
        det = np.stack(det, axis=1)
        lo = np.min(det, axis=1)
        hi = np.max(det, axis=1)
        out.append(np.divide(lo, hi, out=np.full_like(lo, -1), where=hi > EPS))
    return out


def quad_metrics(points):
    p = surface_shape(points)
    if p.shape[1] != 4:
        raise ValueError("Quad metrics require four corners.")
    edges = lengths(np.roll(p, -1, axis=1) - p)
    interior = corner_angles(p)
    shortest = np.min(edges, axis=1)
    aspect = np.divide(
        np.max(edges, axis=1),
        shortest,
        out=np.full(len(p), np.inf),
        where=shortest > EPS,
    )
    mids = 0.5 * (p + np.roll(p, -1, axis=1))
    skew = np.abs(90 - angles(mids[:, 2] - mids[:, 0], mids[:, 3] - mids[:, 1]))
    n012 = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    n023 = np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0])

    warp = angles(n012, n023)
    area = 0.5 * (lengths(n012) + lengths(n023))
    half = area * 0.5
    corner_areas = 0.5 * lengths(
        np.cross(np.roll(p, -1, axis=1) - p, np.roll(p, 1, axis=1) - p)
    )
    taper = 1 - np.min(corner_areas, axis=1) / np.maximum(half, EPS)
    gauss, corner = jacobian_ratios(p)
    return dict(
        aspect=aspect,
        min_edge=shortest,
        skew=skew,
        min_angle=np.min(interior, axis=1),
        max_angle=np.max(interior, axis=1),
        warpage=warp,
        taper=taper,
        jac_gauss=gauss,
        jac_corner=corner,
        centroid=np.mean(p, axis=1),
    )


def tri_metrics(points):
    p = surface_shape(points)
    if p.shape[1] != 3:
        raise ValueError("Triangle metrics require three corners.")
    edge_vectors = np.roll(p, -1, axis=1) - p
    edges = lengths(edge_vectors)
    shortest = np.min(edges, axis=1)
    interior = corner_angles(p)
    opposite_mid = 0.5 * (np.roll(p, -1, axis=1) + np.roll(p, 1, axis=1))
    opposite_edge = np.roll(p, 1, axis=1) - np.roll(p, -1, axis=1)
    skew = np.abs(90 - np.min(angles(opposite_mid - p, opposite_edge), axis=1))
    aspect = np.divide(
        np.max(edges, axis=1),
        shortest,
        out=np.full(len(p), np.inf),
        where=shortest > EPS,
    )
    jac = (triangle_area(p[:, 0], p[:, 1], p[:, 2]) >= EPS).astype(float)
    result = dict(
        aspect=aspect,
        min_edge=shortest,
        skew=skew,
        min_angle=np.min(interior, axis=1),
        max_angle=np.max(interior, axis=1),
        warpage=np.zeros(len(p)),
        taper=np.zeros(len(p)),
        jac_gauss=jac,
        jac_corner=jac,
        centroid=np.mean(p, axis=1),
    )
    return {key: value.astype(np.float32) for key, value in result.items()}


def quad_length(points):
    p = surface_shape(points)
    edges = lengths(np.roll(p, -1, axis=1) - p)
    doubled = lengths(np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 1]))
    diagonal = np.maximum(lengths(p[:, 2] - p[:, 0]), lengths(p[:, 3] - p[:, 1]))
    height = doubled * 0.5 / np.maximum(diagonal, 1e-300)
    shortest = np.minimum(
        np.min(edges, axis=1),
        np.minimum(lengths(p[:, 2] - p[:, 0]), lengths(p[:, 3] - p[:, 1])),
    )
    return np.maximum(shortest, height)


def tri_length(points):
    p = surface_shape(points)
    edges = lengths(np.roll(p, -1, axis=1) - p)
    doubled = lengths(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]))
    longest = np.max(edges, axis=1)
    return np.divide(doubled, longest, out=np.zeros(len(p)), where=longest > EPS)


def tetra4_metrics(points, *, E=210000.0, nu=0.3, rho=7.85e-9, qb=0.05):
    p = np.asarray(points, float)
    if p.ndim != 3 or p.shape[1:] != (4, 3):
        raise ValueError("Expected Mx4x3 tetra coordinates.")
    volume = (
        np.einsum(
            "ij,ij->i",
            p[:, 1] - p[:, 0],
            np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0]),
        )
        / 6
    )
    faces = ((1, 2, 3), (0, 3, 2), (0, 1, 3), (0, 2, 1))
    normals = np.stack(
        [np.cross(p[:, b] - p[:, a], p[:, c] - p[:, a]) for a, b, c in faces], axis=1
    )
    area = lengths(normals) * 0.5
    maximum = np.max(area, axis=1)
    h = np.divide(
        3 * np.abs(volume), maximum, out=np.zeros(len(p)), where=maximum > EPS
    )
    edge_pairs = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
    longest = np.max(
        np.stack([lengths(p[:, a] - p[:, b]) for a, b in edge_pairs], axis=1), axis=1
    )
    aspect = np.divide(
        longest, h * np.sqrt(1.5), out=np.full(len(p), np.inf), where=h > EPS
    )
    collapse = np.divide(
        h,
        np.sqrt(maximum) * 1.2408064788027995,
        out=np.zeros(len(p)),
        where=maximum > EPS,
    )
    dihedrals = np.stack(
        [180 - angles(normals[:, a], normals[:, b]) for a, b in edge_pairs], axis=1
    )
    c = np.sqrt(
        np.asarray(E)
        * (1 - np.asarray(nu))
        / (np.asarray(rho) * (1 + np.asarray(nu)) * (1 - 2 * np.asarray(nu)))
    )
    dt = h / c * (np.sqrt(1 + np.asarray(qb) ** 2) - np.asarray(qb))
    return dict(
        volume=volume,
        aspect=aspect,
        min_dihedral=np.min(dihedrals, axis=1),
        max_dihedral=np.max(dihedrals, axis=1),
        collapse=collapse,
        char_length=h,
        dt=dt,
    )


# Each threshold includes equality in its better band. These are inspection
# criteria, never a geometry-edit admission policy or solver certification.
BANDS = ("Perfect", "Good", "Fair", "Warn", "Poor", "Fail")
SCORES = np.array([100.0, 85.0, 65.0, 45.0, 25.0, 0.0])
COLORS = np.array(
    [
        [30, 169, 102],
        [112, 190, 72],
        [201, 204, 58],
        [245, 172, 46],
        [237, 111, 44],
        [205, 51, 64],
        [145, 150, 157],
    ],
    np.uint8,
)
SURFACE_LIMITS = {
    "aspect": ([1.5, 2, 3, 5, 20], 1),
    "skew": ([5, 15, 30, 45, 60], 1),
    "warpage": ([2, 5, 10, 15, 30], 1),
    "taper": ([0.1, 0.25, 0.4, 0.5, 0.7], 1),
    "min_ang_q": ([80, 70, 55, 45, 30], -1),
    "max_ang_q": ([100, 110, 125, 135, 150], 1),
    "min_ang_t": ([55, 40, 30, 20, 10], -1),
    "max_ang_t": ([65, 80, 100, 120, 150], 1),
    "jac_gauss": ([0.95, 0.85, 0.75, 0.7, 0.1], -1),
    "jac_corner": ([0.9, 0.75, 0.6, 0.5, 0.1], -1),
}
VOLUME_LIMITS = {
    "aspect": ([1.5, 2, 3, 4, 5], 1),
    "min_dihedral": ([40, 25, 15, 12.5, 10], -1),
    "max_dihedral": ([110, 130, 150, 158, 165], 1),
    "collapse": ([0.6, 0.4, 0.2, 0.15, 0.1], -1),
    "jacobian_ratio": ([0.95, 0.85, 0.75, 0.6, 0.3], -1),
}
LABELS = {
    "overall": "Worst geometric band",
    "aspect": "Aspect ratio",
    "skew": "Skew (°)",
    "warpage": "Warpage (°)",
    "taper": "Taper",
    "min_ang_q": "Quad minimum angle (°)",
    "max_ang_q": "Quad maximum angle (°)",
    "min_ang_t": "Triangle minimum angle (°)",
    "max_ang_t": "Triangle maximum angle (°)",
    "jac_gauss": "Jacobian ratio · Gauss",
    "jac_corner": "Jacobian ratio · corners",
    "min_edge": "Shortest edge (mm) · information",
    "volume": "Signed volume",
    "min_dihedral": "Minimum dihedral (°)",
    "max_dihedral": "Maximum dihedral (°)",
    "collapse": "Tetra collapse",
    "jacobian_ratio": "Tet10 Jacobian ratio",
    "dt": "Element timestep",
}


def metric_bands(values, thresholds, direction=1):
    values = np.asarray(values, float)
    thresholds = np.asarray(thresholds, float)
    if (
        thresholds.shape != (5,)
        or not np.isfinite(thresholds).all()
        or direction not in (-1, 1)
    ):
        raise ValueError(
            "Five finite ordered thresholds and direction +/-1 are required."
        )
    if np.any(np.diff(direction * thresholds) < 0):
        raise ValueError("Band thresholds must follow quality order.")
    result = np.searchsorted(
        direction * thresholds, direction * values, side="left"
    ).astype(np.int8)
    # Unlike the legacy volume shortcut, undefined values cannot pass inspection.
    result[~np.isfinite(values)] = 5
    return result


def status_of(qi, fails=0):
    if not np.isfinite(qi):
        return "Empty"
    if fails and qi >= 45:
        return "Cleanup Required"
    for limit, label in (
        (90, "Excellent"),
        (75, "Good"),
        (60, "Acceptable"),
        (45, "Cleanup Required"),
    ):
        if qi >= limit:
            return label
    return "Major Issues"


def summary(bands):
    bands = np.asarray(bands, np.int8)
    valid = bands[(bands >= 0) & (bands < 6)]
    counts = np.bincount(valid, minlength=6)
    qi = float(SCORES[valid].mean()) if len(valid) else 0.0
    return dict(
        count=len(valid),
        counts=counts,
        quality_index=qi,
        pass_rate=float(np.sum(valid <= 2) * 100 / len(valid)) if len(valid) else 0.0,
        fails=int(counts[5]),
        status=status_of(qi, int(counts[5])) if len(valid) else "Empty",
    )


def shell_speed(law, rho, E, nu):
    """Starter characteristic speed divided by the law's damping factor.

    Laws 1/2 are the confirmed elastic/Johnson-Cook formulas. Other laws
    are explicitly estimates, including low-numbered laws using sqrt(E/rho).
    """
    rho, E, nu = (np.asarray(v, float) for v in (rho, E, nu))
    if (
        not all(np.isfinite(v).all() for v in (rho, E, nu))
        or np.any(rho <= 0)
        or np.any(E <= 0)
        or np.any((nu <= -1) | (nu >= 0.5))
    ):
        raise ValueError(
            "Require finite density and modulus > 0 and -1 < Poisson ratio < 0.5."
        )
    damping = {19: 0.25, 25: 0.05, 27: 0.05}.get(law, 0.0)
    transverse = 1.0 if law is not None and law <= 28 else (1 - nu**2)
    return np.sqrt(E / (rho * transverse)) / (
        np.hypot(1.0, damping) - damping
    ), law in (1, 2)


from dataclasses import dataclass, field
from .sph.units import Units


@dataclass(frozen=True)
class FallbackMaterial:
    """Panel-only physical values; never writes a material or property card."""

    density: float = 7850.0  # kg/m³
    modulus: float = 210000.0  # MPa
    poisson: float = 0.3
    thickness: float = 1.0  # mm

    def __post_init__(self):
        values = np.array(
            [self.density, self.modulus, self.poisson, self.thickness], float
        )
        if (
            not np.isfinite(values).all()
            or min(self.density, self.modulus, self.thickness) <= 0
            or not 0 <= self.poisson < 0.5
        ):
            raise ValueError(
                "Panel density, modulus and thickness must be positive; Poisson ratio must be in [0, 0.5)."
            )

    def in_units(self, units):
        return dict(
            rho=units.density(self.density),
            E=units.pressure(self.modulus * 1e6),
            nu=self.poisson,
            thickness=units.length(self.thickness * 1e-3),
            law=1,
            qb=0.05,
            source="panel",
            void=False,
            note="Panel fallback",
        )


@dataclass
class QualitySnapshot:
    view: dict
    dimension: int
    units: Units
    materials: dict
    stamp: tuple
    source: str = "Model"
    notes: tuple = ()


@dataclass
class QualityResult:
    snapshot: QualitySnapshot
    cells: list
    values: dict
    bands: dict
    overall: np.ndarray
    applicable: dict
    density: np.ndarray
    material_notes: tuple
    excluded: dict = field(default_factory=dict)

    def histogram(self, key="overall", target=None):
        b = self.metric_band(key, target)
        return np.bincount(b[(b >= 0) & (b < 6)], minlength=6)

    def metric_band(self, key, target=None):
        if key == "overall":
            return self.overall
        if key == "dt":
            v = self.values[key]
            valid = self.applicable[key] & np.isfinite(v) & (v > 0)
            result = np.full(len(v), 6, np.int8)
            if self.snapshot.dimension == 3:
                if target is None:
                    return result
                target = float(target)
                if not np.isfinite(target) or target <= 0:
                    raise ValueError("Target timestep must be positive and finite.")
                result[valid] = np.where(v[valid] < target, 5, 0)
            elif valid.any():
                low = np.min(v[valid])
                result[valid] = metric_bands(
                    v[valid], [3 * low, 2 * low, 1.5 * low, 1.1 * low, 0], -1
                )
            result[self.applicable[key] & ~valid] = 5
            return result
        return self.bands.get(key, np.full(len(self.cells), 6, np.int8))

    def rows(self, key="overall", lower=None, upper=None, *, ascending=None):
        v = self.overall.astype(float) if key == "overall" else self.values[key]
        mask = np.ones(len(v), bool)
        if lower is not None:
            mask &= np.isfinite(v) & (v >= lower)
        if upper is not None:
            mask &= np.isfinite(v) & (v <= upper)
        rows = np.flatnonzero(mask)
        if ascending is None:
            ascending = key not in (
                "overall",
                "aspect",
                "skew",
                "warpage",
                "taper",
                "max_ang_q",
                "max_ang_t",
                "max_dihedral",
            )
        sort = np.where(np.isfinite(v[rows]), v[rows], -np.inf if ascending else np.inf)
        return rows[np.argsort(sort if ascending else -sort, kind="stable")]

    def target_report(self, target):
        if target is None:
            return dict(target=None, count=0, extra_mass=0.0, minimum_row=None)
        target = float(target)
        if not np.isfinite(target) or target <= 0:
            raise ValueError("Target timestep must be positive and finite.")
        dt = self.values["dt"]
        valid = self.applicable["dt"] & np.isfinite(dt) & (dt > 0)
        below = valid & (dt < target)
        volume = self.values.get("volume", np.full(len(dt), np.nan))
        physical = (
            below
            & np.isfinite(volume)
            & (volume > 0)
            & np.isfinite(self.density)
            & (self.density > 0)
        )
        extra = np.sum(
            self.density[physical]
            * volume[physical]
            * ((target / dt[physical]) ** 2 - 1)
        )
        mass_mask = (
            np.isfinite(volume)
            & (volume > 0)
            & np.isfinite(self.density)
            & (self.density > 0)
            & self.applicable["dt"]
            & np.isfinite(dt)
            & (dt > 0)
        )
        total_mass = float(np.sum(self.density[mass_mask] * volume[mass_mask]))
        return dict(
            target=target,
            count=int(below.sum()),
            extra_mass=float(extra),
            mass=total_mass,
            mass_added_percent=float(100 * extra / total_mass) if total_mass else 0.0,
            mass_unit=self.snapshot.units.mass_name,
            minimum_row=(
                int(np.flatnonzero(valid)[np.argmin(dt[valid])])
                if valid.any()
                else None
            ),
            excluded_mass_count=int(np.sum(below & ~physical)),
        )


def _card_values(session, card, version, registry, cache=None):
    from .cards.document import CardDocument

    cache = {} if cache is None else cache
    if card.id in cache:
        return cache[card.id]
    owner = session._find_card(card.id)
    lines = cache.get(("lines", owner.id))
    if lines is None:
        lines = owner.render().decode("latin1").splitlines(keepends=True)
        cache[("lines", owner.id)] = lines
    text = "".join(lines[card.start : card.stop])
    doc = CardDocument(text, registry.get(card.keyword, version), version)
    values = {f.spec.name.lower(): f.effective_value for f in doc.fields if not f.error}
    cache[card.id] = values
    return values


def _native_card(session, namespace, identifier):
    if namespace == "UNIT":
        cards = [
            card
            for resource in session._deck_resources()
            for card in resource.cards
            if card.keyword.upper().strip("/") == "UNIT/" + str(identifier)
        ]
        if len(cards) != 1:
            raise ValueError(f"Missing or ambiguous UNIT {identifier}")
        return cards[0]
    matches = session._native_matches(namespace, identifier)
    if len(matches) != 1:
        raise ValueError(f"Missing or ambiguous {namespace} {identifier}")
    return session._unique_card(matches[0]["id"], namespace)[1]


def _read_material(session, mat, units, version, registry, card_cache, label):
    override = session._find_card(mat.id).unit_context(mat)["unit_id"]
    material_units = units
    if override not in (None, "", "0"):
        unit_card = _native_card(session, "UNIT", int(override))
        uv = _card_values(session, unit_card, version, registry, card_cache)
        material_units = Units(
            *(str(uv[key]).strip() for key in ("mass_unit", "length_unit", "time_unit"))
        )
    values = _card_values(session, mat, version, registry, card_cache)
    rho = values.get("rho_i", values.get("rho"))
    E = values.get("e", values.get("e0"))
    nu = values.get("nu")
    law_name = mat.keyword.upper().split("/")[2]
    law = (
        int(law_name[3:])
        if law_name.startswith("LAW")
        else {
            "ELAST": 1,
            "PLAS_ZERIL": 2,
            "HILL_TAB": 43,
            "COWPER": 44,
            "VOID": 0,
            "OGDEN": 42,
            "HYD_JCOOK": 4,
            "HILL": 32,
            "PLAS_JOHNS": 2,
            "PLAS_TAB": 36,
            "COMPSH": 25,
            "FABRI": 19,
            "PLAS_BRIT": 27,
        }.get(law_name)
    )
    if material_units != units:
        rho = float(rho) * units.density(1.0) / material_units.density(1.0)
        E = float(E) * units.pressure(1.0) / material_units.pressure(1.0)
    shell_speed(law, rho, E, nu)
    return dict(
        rho=float(rho),
        E=float(E),
        nu=float(nu),
        law=law,
        source="part",
        note=f"{label} / {law_name}"
        + ("" if law in (1, 2) else " · timestep estimate"),
    )


def capture_quality(
    session,
    dimension=2,
    *,
    fallback=None,
    assumed_units=None,
    preview=None,
    preview_material_id=None,
    preview_property_id=None,
):
    """Capture immutable geometry/material input under the document lock.

    Model input units are used because mesh_view and native material fields
    contain input-deck values, independently of the solver work-unit row.
    """
    from .cards.registry import CardRegistry
    from .cards.session import declared_version

    fallback = fallback or FallbackMaterial()
    if dimension not in (2, 3):
        raise ValueError("Choose 2D or 3D quality.")
    with session._lock:
        document = session._require()
        view = dict(session.mesh_view())
        stamp = (document.id, document.revision, view["projection_revision"])
        if preview is None:
            duplicate = [
                identifier
                for identifier, count in session._raw_node_counts().items()
                if count != 1
            ]
            if duplicate:
                raise ValueError(
                    "Quality cannot resolve duplicate native node IDs: "
                    + ", ".join(map(str, duplicate[:12]))
                )
            broken = [
                item
                for item in session.diagnostics()
                if item.get("unresolved_include")
                or item.get("code")
                in {
                    "duplicate_node_id",
                    "duplicate_global_node_id",
                    "node_display_parse",
                    "element_display_parse",
                    "missing_display_nodes",
                    "display_transform_not_applied",
                }
            ]
            if broken:
                first = broken[0]
                raise ValueError(
                    f"Quality requires complete geometry; {len(broken)} source diagnostic(s): {first.get('code','include')} — {first.get('message','Unresolved source')}"
                )
        if preview is None:
            from ..radioss.assembly import ELEMENT_NAMESPACE

            seen = set()
            for cell in view["cells"]:
                identity = (
                    cell.get("resource_id"),
                    ELEMENT_NAMESPACE.get(
                        cell.get("formulation"),
                        cell.get("formulation") or cell.get("type"),
                    ),
                    cell["id"],
                )
                if identity in seen:
                    raise ValueError(
                        f"Duplicate element identity in one source/formulation: {identity}"
                    )
                seen.add(identity)
        context = session._model_resource(None).unit_context()["global"]
        notes = []
        if context:
            units = Units(context["mass"], context["length"], context["time"])
        else:
            units = assumed_units or Units("Mg", "mm", "s")
            notes.append(
                "Units are not declared: assuming "
                + units.label()
                + ". Values are estimates; this does not change the deck."
            )
        materials = {}
        registry = CardRegistry.builtin()
        version = declared_version(session) or 2026
        card_cache = {}
        part_cards = {}
        for resource in session._deck_resources():
            for card in resource.cards:
                words = card.keyword.strip("/").split("/")
                if words[0].upper() == "PART" and len(words) > 1 and words[1].isdigit():
                    part_cards.setdefault(int(words[1]), []).append(card)
        for pid, matches in part_cards.items():
            material = fallback.in_units(units)
            try:
                if len(matches) != 1:
                    raise ValueError("Ambiguous PART definitions")
                _, _, refs = session._part_native_references(matches[0].id)
                prop = _native_card(session, "PROP", refs["native_property_id"])
                words = prop.keyword.upper().split("/")
                if words[2] in ("VOID", "TYPE0"):
                    material.update(
                        void=True, note="Void property: timestep not applicable"
                    )
                try:
                    pv = _card_values(session, prop, version, registry, card_cache)
                    for key in ("thick", "thickness"):
                        if pv.get(key) is not None and float(pv[key]) > 0:
                            material["thickness"] = float(pv[key])
                            break
                    for formulation_key in ("isolid", "ishell", "ish3n"):
                        if pv.get(formulation_key) is not None:
                            material[formulation_key] = int(pv[formulation_key])
                except (ValueError, KeyError, TypeError):
                    pass
                mat = _native_card(session, "MAT", refs["native_material_id"])
                material.update(
                    _read_material(
                        session,
                        mat,
                        units,
                        version,
                        registry,
                        card_cache,
                        f"PART {pid}",
                    )
                )
            except Exception as exc:
                material["note"] = f"PART {pid}: panel fallback ({exc})"
            materials[pid] = material
        source = "Model"
        materials[None] = fallback.in_units(units)
        if preview is not None:
            points = np.array(preview.points, dtype=float, copy=True)
            points.setflags(write=False)
            cells = []
            identifier = 1
            for family, block in preview.blocks.items():
                for row in block:
                    nodes = [int(v) + 1 for v in row]
                    if family.lower() == "tetra10":
                        nodes = nodes[:8] + [nodes[9], nodes[8]]  # Gmsh -> native
                    cells.append(
                        dict(
                            id=identifier,
                            type=family,
                            nodes=nodes,
                            part_id=None,
                            resource_id="quality-preview",
                        )
                    )
                    identifier += 1
            view = dict(
                document_id="quality-preview",
                document_epoch=stamp[0],
                revision=stamp[1],
                projection_revision=stamp[2],
                points=points,
                node_ids=np.arange(1, len(points) + 1),
                cells=cells,
                node_resources={},
            )
            source = "Volume mesh preview" if dimension == 3 else "Surface mesh preview"
            if preview_material_id is not None:
                try:
                    mat = session._unique_card(preview_material_id, "MAT")[1]
                    materials[None].update(
                        _read_material(
                            session,
                            mat,
                            units,
                            version,
                            registry,
                            card_cache,
                            "Preview selected material",
                        )
                    )
                    if preview_property_id is not None:
                        prop = session._unique_card(preview_property_id, "PROP")[1]
                        pv = _card_values(session, prop, version, registry, card_cache)
                        if pv.get("isolid") is not None:
                            materials[None]["isolid"] = int(pv["isolid"])
                        if prop.keyword.upper().split("/")[2] in ("VOID", "TYPE0"):
                            materials[None]["void"] = True
                    notes.append("Preview uses its selected adoption material.")
                except Exception as exc:
                    materials[None]["note"] = f"Preview panel fallback ({exc})"
                    notes.append(materials[None]["note"])
            else:
                notes.append(
                    "Preview uses panel fallback: no adoption material selected."
                )
        return QualitySnapshot(
            view, dimension, units, materials, stamp, source, tuple(notes)
        )


_FAMILIES = {
    "quad": ("quad", 4, 2),
    "quad4": ("quad", 4, 2),
    "shell4": ("quad", 4, 2),
    "triangle": ("triangle", 3, 2),
    "triangle3": ("triangle", 3, 2),
    "tri3": ("triangle", 3, 2),
    "tetra": ("tetra", 4, 3),
    "tetra4": ("tetra", 4, 3),
    "tetra10": ("tetra10", 10, 3),
    "pyramid": ("pyramid", 5, 3),
    "pyramid5": ("pyramid", 5, 3),
}


def evaluate_quality(snapshot, *, cancelled=lambda: False, progress=None):
    """Chunked numerical inspection. No model/cell count capability limit."""
    from .quality_volumes import tet10_metrics, pyramid_metrics
    from ..application.storage import require_memory
    from collections import Counter

    view = snapshot.view
    cells = []
    groups = {}
    excluded = Counter()
    for cell in view["cells"]:
        spec = _FAMILIES.get(str(cell["type"]).lower())
        if spec is None:
            excluded[str(cell["type"])] += 1
            continue
        family, width, dimension = spec
        if (
            family == "quad"
            and len(cell["nodes"]) == 4
            and cell["nodes"][2] == cell["nodes"][3]
            and len(set(cell["nodes"][:3])) == 3
        ):
            # Native /SHELL permits a triangle by repeating the final corner.
            family, width = "triangle", 3
            cell = {**cell, "type": "triangle", "nodes": tuple(cell["nodes"][:3])}
        if dimension != snapshot.dimension:
            continue
        if len(cell["nodes"]) != width:
            excluded["invalid connectivity"] += 1
            continue
        groups.setdefault(family, []).append(len(cells))
        cells.append(cell)
    n = len(cells)
    require_memory(n * 8 * 42, label="Mesh quality result arrays")
    keys = (
        set(SURFACE_LIMITS) | {"min_edge", "dt"}
        if snapshot.dimension == 2
        else set(VOLUME_LIMITS) | {"volume", "char_length", "dt"}
    )
    values = {key: np.full(n, np.nan) for key in keys}
    applicable = {key: np.zeros(n, bool) for key in keys}
    density = np.full(n, np.nan)
    material_notes = [""] * n
    invalid_geometry = np.zeros(n, bool)
    coordinates = np.asarray(view["points"], float)
    index = {v: i for i, v in enumerate(view["node_ids"])}
    ambiguous = {v for v, r in view.get("node_resources", {}).items() if len(r) > 1}
    total = 0
    # A chunk bounds temporary Jacobian arrays, not the number of accepted cells.
    for family, rows in groups.items():
        for start in range(0, len(rows), 8192):
            if cancelled():
                raise InterruptedError("Quality inspection cancelled.")
            selected = np.asarray(rows[start : start + 8192])
            local = [cells[i] for i in selected]
            if any(any(v in ambiguous for v in c["nodes"]) for c in local):
                raise ValueError(
                    "Quality cannot resolve duplicate global node IDs across source files."
                )
            try:
                p = coordinates[[[index[v] for v in c["nodes"]] for c in local]]
            except KeyError as exc:
                raise ValueError("An element references a missing coordinate.") from exc
            if not np.isfinite(p).all():
                raise ValueError("Quality coordinates must be finite.")
            mats = [
                snapshot.materials.get(c.get("part_id"), snapshot.materials[None])
                for c in local
            ]
            props = {
                key: np.array([m[key] for m in mats])
                for key in ("E", "nu", "rho", "qb")
            }
            if family == "quad":
                computed = quad_metrics(p)
                length = quad_length(p)
            elif family == "triangle":
                computed = tri_metrics(p)
                length = tri_length(p)
            elif family == "tetra":
                computed = tetra4_metrics(p, **props)
            elif family == "tetra10":
                computed = tet10_metrics(p, props)
            else:
                computed = {}
                isolid = np.array([m.get("isolid", 17) for m in mats])
                for formulation in np.unique(isolid):
                    mask = isolid == formulation
                    part = pyramid_metrics(
                        p[mask],
                        {key: v[mask] for key, v in props.items()},
                        isolid=int(formulation),
                    )
                    for key, v in part.items():
                        computed.setdefault(key, np.full(len(p), np.nan))[mask] = v
            if snapshot.dimension == 2:
                angle_suffix = "q" if family == "quad" else "t"
                computed["min_ang_" + angle_suffix] = computed.pop("min_angle")
                computed["max_ang_" + angle_suffix] = computed.pop("max_angle")
                computed["min_edge"] = computed["min_edge"] * snapshot.units.L * 1000
                computed["dt"] = np.array(
                    [
                        length[i] / shell_speed(m["law"], m["rho"], m["E"], m["nu"])[0]
                        for i, m in enumerate(mats)
                    ]
                )
                if family == "triangle":
                    computed.pop("warpage")
                    computed.pop("taper")
            if "undefined_char_length" in computed:
                invalid_geometry[selected] |= computed["undefined_char_length"].astype(
                    bool
                )
            if "jacobian_ratio" in computed:
                invalid_geometry[selected] |= ~np.isfinite(
                    computed["jacobian_ratio"]
                ) | (computed["jacobian_ratio"] <= 0)
            for key, v in computed.items():
                if key in values:
                    values[key][selected] = v
                    applicable[key][selected] = True
            for offset, (row, m) in enumerate(zip(selected, mats)):
                density[row] = m["rho"]
                material_notes[row] = m["note"]
                if family == "quad" and m.get("ishell") not in (1, 2, 3, 4):
                    material_notes[
                        row
                    ] += f" · element dt estimate (Ishell {m.get('ishell','unspecified')}; formulation can differ)"
                if m["void"]:
                    material_notes[row] += " · void property: timestep not applicable"

                    values["dt"][row] = np.nan
                    applicable["dt"][row] = False
            total += len(selected)
            if progress:
                progress(total, n)
    bands = {}
    limits = SURFACE_LIMITS if snapshot.dimension == 2 else VOLUME_LIMITS
    for key, (edges, direction) in limits.items():
        bands[key] = metric_bands(values[key], edges, direction)
        bands[key][~applicable[key]] = 6
    if snapshot.dimension == 3:
        bands["volume"] = np.where(
            np.isfinite(values["volume"]) & (values["volume"] > 0), 0, 5
        ).astype(np.int8)
        bands["volume"][~applicable["volume"]] = 6
    # Tet10's extra Jacobian check is independent from legacy five-check QI.
    overall_keys = (
        list(SURFACE_LIMITS)
        if snapshot.dimension == 2
        else ["volume", "aspect", "min_dihedral", "max_dihedral", "collapse"]
    )
    overall = (
        np.max(
            np.stack([np.where(bands[k] == 6, 0, bands[k]) for k in overall_keys]),
            axis=0,
        )
        if n
        else np.array([], np.int8)
    )
    overall[invalid_geometry] = 5
    return QualityResult(
        snapshot,
        cells,
        values,
        bands,
        overall,
        applicable,
        density,
        tuple(material_notes),
        dict(excluded),
    )
