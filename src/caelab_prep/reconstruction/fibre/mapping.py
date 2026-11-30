"""Spatial orientation transfer with surface compatibility and connected fill."""

from dataclasses import dataclass, field
from collections import defaultdict
import numpy as np
from scipy.spatial import cKDTree
from .moldflow import MoldflowMesh, OrientationData
from .tensors import validate_orientation, profile_average

FACES = {
    "tetra": ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)),
    "tetra10": ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)),
    "hexahedron": (
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
    ),
}


@dataclass
class SolidGeometry:
    mesh: MoldflowMesh
    points: np.ndarray = field(init=False)
    centres: np.ndarray = field(init=False)
    normals: list[np.ndarray] = field(init=False)
    neighbours: tuple[tuple[int, int], ...] = field(init=False)
    mean_edge: float = field(init=False)
    boundary_faces: list = field(init=False)

    def __post_init__(self):
        if any(f not in FACES for f in self.mesh.families):
            raise ValueError(
                "fibre mapping supports a single solid part of Tet4/Tet10/Hex8; shell and wedge formulations are refused"
            )
        self.points = self.mesh.coordinates("mm")
        self.centres = self.mesh.centres("mm")
        owners = defaultdict(list)
        for i, (family, c) in enumerate(
            zip(self.mesh.families, self.mesh.connectivity)
        ):
            for face in FACES[family]:
                indices = tuple(c[j] for j in face)
                owners[tuple(sorted(indices))].append((i, indices))
        from .cutout import occurrence_mean_edge

        self.mean_edge = occurrence_mean_edge(self.mesh)
        if not np.isfinite(self.mean_edge) or self.mean_edge <= 0:
            raise ValueError("solid mesh has zero size")
        self.normals = [[] for _ in self.centres]
        self.boundary_faces = []
        neighbours = []
        for shared in owners.values():
            if len(shared) > 2:
                raise ValueError("nonmanifold shared solid face")
            if len(shared) == 2:
                neighbours.append((shared[0][0], shared[1][0]))
                continue
            cell, vertices = shared[0]
            p = self.points[list(vertices)]
            relative = p - p[0]
            normal = np.cross(relative, np.roll(relative, -1, axis=0)).sum(axis=0)
            length = np.linalg.norm(normal)
            if length <= self.mean_edge**2 * 1e-12:
                raise ValueError("degenerate solid face")
            normal /= length
            if np.dot(normal, p.mean(0) - self.centres[cell]) < 0:
                normal = -normal
            self.normals[cell].append(normal)
            self.boundary_faces.append((cell, vertices, normal, p.mean(0)))
        self.normals = [np.array(v).reshape(-1, 3) for v in self.normals]
        self.neighbours = tuple(neighbours)


@dataclass(frozen=True)
class OrientationMapping:
    element_ids: np.ndarray
    tensors: np.ndarray
    status: np.ndarray  # accepted, filled, unmatched
    source_ids: (
        np.ndarray
    )  # -1 for filled/unmatched; explicit source for direct transfer
    reasons: np.ndarray
    distance_limit_mm: float
    angle_limit_deg: float
    provenance: dict = field(default_factory=dict)

    def report(self):
        total = len(self.element_ids)
        return {
            "elements": total,
            **{
                s: int(np.count_nonzero(self.status == s))
                for s in ("accepted", "filled", "unmatched")
            },
            "direct_coverage": (
                float(np.mean(self.status == "accepted")) if total else 0.0
            ),
            "distance_limit_mm": self.distance_limit_mm,
            "angle_limit_deg": self.angle_limit_deg,
            "reasons": {
                str(r): int(np.count_nonzero(self.reasons == r))
                for r in np.unique(self.reasons)
            },
            "provenance": self.provenance,
        }


def fill_connected(tensors, status, neighbours, *, max_sweeps=500):
    """Fill only through shared faces, never by spatial proximity across parts."""
    a = np.array(tensors, float, copy=True)
    state = np.array(status, copy=True)
    pairs = np.array(neighbours, dtype=int).reshape(-1, 2)
    for _ in range(max_sweeps):
        empty = state == "unmatched"
        if not empty.any():
            break
        sums = np.zeros_like(a)
        counts = np.zeros(len(a), int)
        # Both directions of each face pair are accumulated from the previous
        # sweep, so a layer's fill is independent of element ordering.
        for direction in (pairs, pairs[:, ::-1]):
            if not len(direction):
                continue
            dst, src = direction.T
            use = empty[dst] & ~empty[src]
            np.add.at(sums, dst[use], a[src[use]])
            np.add.at(counts, dst[use], 1)
        update = empty & (counts > 0)
        if not update.any():
            break
        a[update] = sums[update] / counts[update, None, None]
        a[update] /= np.trace(a[update], axis1=1, axis2=2)[:, None, None]
        state[update] = "filled"
    return a, state


def map_solids(
    target,
    source,
    orientation,
    *,
    distance_factor=1.0,
    angle_limit=30.0,
    fill=True,
    cut_planes=(),
    _geometry=None,
    _cut_faces=(),
):
    if orientation.layer_positions is not None:
        raise ValueError("use the layered wall mapper for DD data")
    if (
        not np.isfinite([distance_factor, angle_limit]).all()
        or distance_factor <= 0
        or not 0 < angle_limit <= 90
    ):
        raise ValueError(
            "mapping distance factor must be positive and angle limit in (0,90]"
        )
    fe, mf = (
        _geometry
        if _geometry is not None
        else (SolidGeometry(target), SolidGeometry(source))
    )
    by_id = {int(v): i for i, v in enumerate(orientation.element_ids)}
    values = np.full((len(source.element_ids), 3, 3), np.nan)
    for i, eid in enumerate(source.element_ids):
        if int(eid) in by_id:
            values[i] = orientation.tensors[by_id[int(eid)]]
    valid, validation = validate_orientation(values)
    n = len(fe.centres)
    chosen = np.full(n, -1, int)
    reason = np.full(n, "too_far", dtype="U32")
    distance = distance_factor * max(fe.mean_edge, mf.mean_edge)
    fe_normals = [norm.copy() for norm in fe.normals]
    if _cut_faces:
        ignored = set(_cut_faces)
        fe_normals = [[] for _ in fe.centres]
        for cell, vertices, normal, centre in fe.boundary_faces:
            if (cell, tuple(sorted(vertices))) not in ignored:
                fe_normals[cell].append(normal)
        fe_normals = [np.asarray(norm).reshape(-1, 3) for norm in fe_normals]
    for normal, offset in cut_planes:
        normal = np.asarray(normal, float)
        if (
            normal.shape != (3,)
            or not np.isfinite(normal).all()
            or not np.isclose(np.linalg.norm(normal), 1)
        ):
            raise ValueError("cut-plane normal must be a finite unit vector")
        valid &= mf.centres @ normal - float(offset) <= 0.05 * fe.mean_edge
        for cell, vertices, face_normal, centre in fe.boundary_faces:
            if (
                abs(centre @ normal - offset) <= 0.05 * fe.mean_edge
                and face_normal @ normal > 0.95
            ):
                fe_normals[cell] = np.array(
                    [v for v in fe_normals[cell] if not np.allclose(v, face_normal)],
                    float,
                ).reshape(-1, 3)
    interior_ids = np.flatnonzero(valid)
    surface_ids = np.flatnonzero(valid & np.array([len(v) > 0 for v in mf.normals]))
    trees = {
        False: (
            interior_ids,
            cKDTree(mf.centres[interior_ids]) if len(interior_ids) else None,
        ),
        True: (
            surface_ids,
            cKDTree(mf.centres[surface_ids]) if len(surface_ids) else None,
        ),
    }
    cosine = np.cos(np.deg2rad(angle_limit))
    for cell, centre in enumerate(fe.centres):
        surface = bool(len(fe_normals[cell]))
        ids, tree = trees[surface]
        if tree is None:
            reason[cell] = "no_valid_source"
            continue
        distances, indices = tree.query(
            centre, k=min(32, len(ids)) if surface else 1, distance_upper_bound=distance
        )
        nearby = [
            int(ids[k])
            for d, k in zip(np.atleast_1d(distances), np.atleast_1d(indices))
            if np.isfinite(d)
        ]
        if nearby and surface:
            reason[cell] = "surface_normal"
        for src in nearby:
            if not surface or np.any(fe_normals[cell] @ mf.normals[src].T > cosine):
                chosen[cell] = src
                reason[cell] = "accepted"
                break
    accepted = chosen >= 0
    out = np.full((n, 3, 3), np.nan)
    out[accepted] = values[chosen[accepted]]
    status = np.where(accepted, "accepted", "unmatched").astype("U12")
    source_ids = np.full(n, -1, np.int64)
    source_ids[accepted] = source.element_ids[chosen[accepted]]
    if fill:
        out, status = fill_connected(out, status, fe.neighbours)
    return OrientationMapping(
        np.asarray(target.element_ids).copy(),
        out,
        status,
        source_ids,
        reason,
        distance,
        angle_limit,
        {
            "source_mesh": source.source,
            "source_orientation": orientation.source,
            "target_unit": target.unit,
            "source_unit": source.unit,
            "source_invalid": int(np.count_nonzero(~validate_orientation(values)[0])),
            "cut_planes": len(cut_planes),
            "filled_from": "shared solid faces; synchronous mean tensor",
        },
    )


def map_part(
    target, source, orientation, *, distance_factor=1.0, angle_limit=30.0, fill=True
):
    """Map a placed solid part, recognizing machined faces and partial models.

    Geometry without a corresponding orientation record is excluded before
    boundary classification. A full-part containment failure is explicit; it is
    not repaired by a nearest-neighbour tensor outside the source geometry.
    """
    from dataclasses import asdict, replace
    from .cutout import inspect_cutout, orientation_asymmetry

    selected = np.flatnonzero(np.isin(source.element_ids, orientation.element_ids))
    if not len(selected):
        raise ValueError("No source elements have corresponding orientation records.")
    if len(selected) != len(source.element_ids):
        source = replace(
            source,
            element_ids=source.element_ids[selected],
            families=tuple(source.families[i] for i in selected),
            connectivity=tuple(source.connectivity[i] for i in selected),
            properties=np.asarray(source.properties)[selected],
        )
    fe, mf = SolidGeometry(target), SolidGeometry(source)
    plan = inspect_cutout(
        target,
        source,
        distance_factor=distance_factor,
        angle_limit=angle_limit,
        target_geometry=fe,
        source_geometry=mf,
    )
    if not plan.overlap.ok:
        raise ValueError(" ".join(plan.diagnostics))
    result = map_solids(
        target,
        source,
        orientation,
        distance_factor=distance_factor,
        angle_limit=angle_limit,
        fill=fill,
        cut_planes=tuple((p.normal, p.offset) for p in plan.planes),
        _geometry=(fe, mf),
        _cut_faces=plan.cut_faces,
    )
    provenance = dict(
        result.provenance,
        cutout={
            "mode": plan.mode,
            "overlap": asdict(plan.overlap),
            "cut_faces": len(plan.cut_faces),
            "planes": [asdict(p) for p in plan.planes],
            "diagnostics": list(plan.diagnostics),
        },
    )
    if plan.planes:
        provenance["orientation_asymmetry"] = orientation_asymmetry(
            source, orientation, plan.planes[0], source_geometry=mf
        )
    return replace(result, provenance=provenance)


def _ray_triangle(origin, direction, vertices, minimum=1e-10):
    a, b, c = vertices
    edge1, edge2 = b - a, c - a
    h = np.cross(direction, edge2)
    det = np.dot(edge1, h)
    if abs(det) <= 1e-12 * np.linalg.norm(edge1) * np.linalg.norm(edge2):
        return None
    s = origin - a
    u = np.dot(s, h) / det
    if u < -1e-7 or u > 1 + 1e-7:
        return None
    q = np.cross(s, edge1)
    v = np.dot(direction, q) / det
    if v < -1e-7 or u + v > 1 + 1e-7:
        return None
    t = float(np.dot(edge2, q) / det)
    return t if t > minimum else None


class LayeredWall:
    """Pair opposite DD surface triangles and integrate each target solid's depth."""

    def __init__(self, mesh, orientation):
        if orientation.layer_positions is None:
            raise ValueError("layered orientation data is required")
        if any(f != "triangle" for f in mesh.families):
            raise ValueError("DD wall input must contain surface triangles only")
        self.mesh, self.orientation = mesh, orientation
        self.points = mesh.coordinates("mm")
        self.triangles = self.points[np.array(mesh.connectivity)]
        self.centres = self.triangles.mean(1)
        cross = np.cross(
            self.triangles[:, 1] - self.triangles[:, 0],
            self.triangles[:, 2] - self.triangles[:, 0],
        )
        lengths = np.linalg.norm(cross, axis=1)
        if np.any(lengths <= 1e-15):
            raise ValueError("DD surface contains degenerate triangles")
        self.normals = cross / lengths[:, None]
        self.height = np.full(len(cross), np.nan)
        self.tree = cKDTree(self.centres)
        lookup = {int(e): i for i, e in enumerate(orientation.element_ids)}
        try:
            self.profiles = np.array(
                [orientation.tensors[lookup[int(e)]] for e in mesh.element_ids]
            )
        except KeyError as e:
            raise ValueError(f"DD triangle {e.args[0]} has no layered result") from None
        if not validate_orientation(self.profiles)[0].all():
            raise ValueError("DD result contains invalid orientation tensors")
        for i, centre in enumerate(self.centres):
            candidates = np.flatnonzero(self.normals @ self.normals[i] < -0.9)
            hits = [
                t
                for j in candidates
                if j != i
                and (t := _ray_triangle(centre, -self.normals[i], self.triangles[j]))
                is not None
            ]
            if hits:
                self.height[i] = min(hits)

    def map_solids(self, target, *, fill=True):
        fe = SolidGeometry(target)
        n = len(fe.centres)
        tensors = np.full((n, 3, 3), np.nan)
        status = np.full(n, "unmatched", dtype="U12")
        reasons = np.full(n, "no_paired_wall", dtype="U32")
        sources = np.full(n, -1, np.int64)
        for i, centre in enumerate(fe.centres):
            _, indices = self.tree.query(centre, k=min(64, len(self.centres)))
            for j in np.atleast_1d(indices):
                h = self.height[j]
                if not np.isfinite(h):
                    continue
                d = float((self.centres[j] - centre) @ self.normals[j])
                if d < -1e-7 * h or d > h * (1 + 1e-7):
                    continue
                hit = _ray_triangle(
                    centre - self.normals[j] * h * 1e-8,
                    self.normals[j],
                    self.triangles[j],
                    minimum=0,
                )
                if hit is None:
                    continue
                corners = fe.points[list(target.connectivity[i])]
                zeta = 1 - 2 * ((self.centres[j] - corners) @ self.normals[j]) / h
                tensors[i] = profile_average(
                    self.orientation.layer_positions,
                    self.profiles[j],
                    zeta.min(),
                    zeta.max(),
                )
                status[i] = "accepted"
                reasons[i] = "paired_wall"
                sources[i] = self.mesh.element_ids[j]
                break
        if fill:
            tensors, status = fill_connected(tensors, status, fe.neighbours)
        return OrientationMapping(
            np.array(target.element_ids),
            tensors,
            status,
            sources,
            reasons,
            0.0,
            30.0,
            {
                "method": "paired DD surfaces; exact piecewise-linear depth integral",
                "paired_triangles": int(np.isfinite(self.height).sum()),
                "source_mesh": self.mesh.source,
                "source_orientation": self.orientation.source,
            },
        )
