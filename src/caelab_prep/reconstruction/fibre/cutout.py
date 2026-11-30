"""Identify mould walls, machined specimen faces and partial-model cut planes.

This module uses geometric evidence, never a guessed clipping box. All distances
are in millimetres. The legacy face sampling convention repeats the last corner
of triangular faces in a four-slot sample; a triangle's sample is consequently
not its area centroid. The convention is retained explicitly for interoperability.
"""
from dataclasses import dataclass
import numpy as np
from scipy.spatial import cKDTree
from ...application.storage import require_memory

# Face order is also a sampling convention: triangles repeat their last corner.
_FACE_CORNERS = {
    "tetra": ((1, 2, 3), (0, 3, 2), (0, 1, 3), (0, 2, 1)),
    "hexahedron": ((0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4),
                   (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)),
    "wedge": ((0, 1, 2), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)),
}
_FACE_CORNERS["tetra10"] = _FACE_CORNERS["tetra"]
_HEX_TETS = ((0, 1, 2, 6), (0, 2, 3, 6), (0, 3, 7, 6),
             (0, 7, 4, 6), (0, 4, 5, 6), (0, 5, 1, 6))
_WEDGE_TETS = ((0, 1, 2, 3), (1, 2, 3, 4), (2, 3, 4, 5))


@dataclass(frozen=True)
class CutPlane:
    normal: tuple[float, float, float]
    offset: float
    n_faces: int
    area: float
    share: float


@dataclass(frozen=True)
class Overlap:
    ok: bool
    fe_covered: float
    mf_covered: float
    tolerance_mm: float


@dataclass(frozen=True)
class CutoutPlan:
    overlap: Overlap
    mode: str  # refused, submodel, partial, complete
    cut_faces: tuple  # (target cell index, sorted compact node indices)
    planes: tuple[CutPlane, ...]
    diagnostics: tuple[str, ...]

    def record(self):
        from dataclasses import asdict
        return asdict(self)


def occurrence_mean_edge(mesh):
    """Mean nonzero edge length with every element-face occurrence counted."""
    xyz = mesh.coordinates("mm")
    total, count = 0.0, 0
    for family in dict.fromkeys(mesh.families):
        if family not in _FACE_CORNERS:
            raise ValueError(f"unsupported solid mapping family {family}")
        rows = [c for f, c in zip(mesh.families, mesh.connectivity) if f == family]
        for begin in range(0, len(rows), 4096):
            cells = np.asarray(rows[begin:begin + 4096], dtype=np.int64)
            for face in _FACE_CORNERS[family]:
                vertices = xyz[cells[:, face]]
                lengths = np.linalg.norm(vertices - np.roll(vertices, 1, axis=1), axis=2)
                positive = lengths[lengths > 0]
                total += float(positive.sum())
                count += len(positive)
    value = total / count if count else float("nan")
    if not np.isfinite(value) or value <= 0:
        raise ValueError("solid mesh has no finite positive edge scale")
    return value


def _used_points(mesh, geometry):
    used = np.unique(np.concatenate([np.asarray(c[:4] if f == "tetra10" else c)
                                    for f, c in zip(mesh.families, mesh.connectivity)]))
    return geometry.points[used]


def _tetrahedra(mesh, geometry):
    parts = []
    for family in dict.fromkeys(mesh.families):
        rows = np.asarray([c for f, c in zip(mesh.families, mesh.connectivity) if f == family], dtype=np.int64)
        if family in ("tetra", "tetra10"):
            parts.append(rows[:, :4])
        elif family in ("hexahedron", "wedge"):
            groups = _HEX_TETS if family == "hexahedron" else _WEDGE_TETS
            parts.extend(rows[:, g] for g in groups)
        else:
            raise ValueError(f"unsupported containment family {family}")
    return geometry.points[np.concatenate(parts)]


def _tet_count(mesh):
    counts = {"tetra": 1, "tetra10": 1, "hexahedron": 6, "wedge": 3}
    try:
        return sum(counts[family] for family in mesh.families)
    except KeyError as error:
        raise ValueError(f"unsupported containment family {error.args[0]}") from None


def _check_geometry(mesh, geometry):
    if geometry is not None and geometry.mesh is not mesh:
        raise ValueError("reused geometry must belong to the supplied mesh")


def contained_mask(points, source, *, source_geometry=None):
    """Test the nearest 48 source tetrahedra with 0.05 barycentric tolerance.

    Hexes/wedges are subdivided along fixed corner diagonals. This is a finite
    candidate test, not an assertion that arbitrary curved/high-order cells are
    represented exactly. Tet10 containment uses its four corners.
    """
    from .mapping import SolidGeometry
    xyz = np.asarray(points, float)
    if xyz.ndim != 2 or xyz.shape[1] != 3 or not np.isfinite(xyz).all():
        raise ValueError("containment points must be finite XYZ rows")
    _check_geometry(source, source_geometry)
    require_memory(_tet_count(source) * 512 + len(xyz) * 32 + 4096 * 48 * 24,
                   label="Fibre cutout containment")
    geometry = source_geometry if source_geometry is not None else SolidGeometry(source)
    corners = _tetrahedra(source, geometry)
    matrices = np.moveaxis(corners[:, 1:] - corners[:, :1], 1, 2)
    usable = np.abs(np.linalg.det(matrices)) > 1e-30
    corners, matrices = corners[usable], matrices[usable]
    result = np.zeros(len(xyz), dtype=bool)
    if not len(corners):
        return result
    inverse = np.linalg.inv(matrices)
    tree = cKDTree(corners.mean(axis=1))
    k = min(48, len(corners))
    for start in range(0, len(xyz), 4096):
        query = xyz[start:start + 4096]
        candidates = np.asarray(tree.query(query, k=k)[1]).reshape(len(query), k)
        found = np.zeros(len(query), bool)
        for column in candidates.T:
            local = np.einsum("nij,nj->ni", inverse[column], query - corners[column, 0])
            found |= (local >= -0.05).all(axis=1) & (local.sum(axis=1) <= 1.05)
        result[start:start + len(query)] = found
    return result


def _boundary_samples(mesh, geometry):
    keys, normals, areas, centres = [], [], [], []
    for cell, vertices, _, _ in geometry.boundary_faces:
        connectivity = mesh.connectivity[cell]
        vertex_set = set(vertices)
        local = next(face for face in _FACE_CORNERS[mesh.families[cell]]
                     if {connectivity[j] for j in face} == vertex_set)
        corner_ids = [connectivity[j] for j in local]
        sample_ids = corner_ids + [corner_ids[-1]] * (4 - len(corner_ids))
        p = geometry.points[sample_ids]
        # Polygon vector area; a repeated vertex contributes zero.
        vector = np.cross(p - p[0], np.roll(p, -1, axis=0) - p[0]).sum(axis=0)
        length = float(np.linalg.norm(vector))
        if not np.isfinite(length) or length <= 0:
            raise ValueError("cutout boundary has a degenerate or overflowing face")
        normal = vector / length
        centre = p.mean(axis=0)
        if np.dot(normal, centre - geometry.centres[cell]) < 0:
            normal = -normal
        keys.append((int(cell), tuple(sorted(vertex_set))))
        normals.append(normal)
        areas.append(length / 2)
        centres.append(centre)
    return (tuple(keys), np.asarray(normals).reshape(-1, 3), np.asarray(areas),
            np.asarray(centres).reshape(-1, 3))


def _candidates(fe, mf, fe_samples, mf_samples, distance, cosine):
    _, normals, _, centres = fe_samples
    _, source_normals, _, source_centres = mf_samples
    result = np.zeros(len(centres), dtype=bool)
    if not len(centres) or not len(source_centres):
        return result
    wall_tree = cKDTree(source_centres)
    material_tree = cKDTree(mf.centres)
    k = min(32, len(source_centres))
    for start in range(0, len(centres), 4096):
        sample = centres[start:start + 4096]
        distances, ids = wall_tree.query(sample, k=k, distance_upper_bound=distance)
        distances, ids = np.asarray(distances).reshape(-1, k), np.asarray(ids).reshape(-1, k)
        finite = np.isfinite(distances)
        safe = np.where(finite, ids, 0)
        aligned = np.einsum("nki,ni->nk", source_normals[safe], normals[start:start + len(sample)]) > cosine
        nearby = material_tree.query(sample, distance_upper_bound=distance)[0] <= distance
        result[start:start + len(sample)] = nearby & ~(finite & aligned).any(axis=1)
    return result


def _planes(samples, candidate, edge):
    _, normals, areas, centres = samples
    total_area = float(areas.sum())
    selected = np.flatnonzero(candidate)
    groups = {}
    for row in selected:
        groups.setdefault(tuple(np.round(normals[row], 2)), []).append(row)
    planes = []
    for key in sorted(groups):
        rows = np.asarray(groups[key])
        if areas[rows].sum() < .02 * total_area:
            continue
        normal = np.sum(normals[rows] * areas[rows, None], axis=0)
        normal /= np.linalg.norm(normal)
        distance = centres[rows] @ normal
        order = np.argsort(distance)
        starts = np.r_[0, np.flatnonzero(np.diff(distance[order]) > .1 * edge) + 1, len(order)]
        for first, last in zip(starts[:-1], starts[1:]):
            positions = order[first:last]
            subset = rows[positions]
            area = float(areas[subset].sum())
            if len(subset) < 10 or area < .02 * total_area:
                continue
            offset = float(np.average(distance[positions], weights=areas[subset]))
            planes.append(CutPlane(tuple(float(v) for v in normal), offset, len(subset), area, area / total_area))
    return tuple(sorted(planes, key=lambda p: -p.area))


def inspect_cutout(target, source, *, distance_factor=1., angle_limit=30.,
                   target_geometry=None, source_geometry=None):
    """Plan transfer boundaries after source-part/dataset filtering.

    Refuse coverage below 98%. Below 10% source-node coverage, every candidate
    machined face is an interior face and no source cells are clipped. Larger
    partial models require at least ten coplanar faces covering 2% of the target
    boundary before a clipping plane is admitted. No input arrays are changed.
    """
    from .mapping import SolidGeometry
    if not np.isfinite([distance_factor, angle_limit]).all() or distance_factor <= 0 or not 0 < angle_limit <= 90:
        raise ValueError("cutout distance must be positive and angle in (0,90]")
    _check_geometry(target, target_geometry)
    _check_geometry(source, source_geometry)
    new_geometry = ((len(target.element_ids) if target_geometry is None else 0)
                    + (len(source.element_ids) if source_geometry is None else 0))
    require_memory(new_geometry * 2500 + _tet_count(source) * 512
                   + (len(target.node_ids) + len(source.node_ids)) * 96,
                   label="Fibre cutout geometry")
    fe = target_geometry if target_geometry is not None else SolidGeometry(target)
    mf = source_geometry if source_geometry is not None else SolidGeometry(source)
    fe_edge, mf_edge = occurrence_mean_edge(target), occurrence_mean_edge(source)
    fe_nodes, mf_nodes = _used_points(target, fe), _used_points(source, mf)
    if len(mf_nodes) < 2:
        raise ValueError("Moldflow source needs distinct corner nodes")
    spacing = float(np.median(cKDTree(mf_nodes).query(mf_nodes, k=2)[0][:, 1]))
    tolerance = 2 * max(fe_edge, spacing)
    covered = float(contained_mask(fe_nodes, source, source_geometry=mf).mean())
    source_covered = float(np.mean(cKDTree(fe_nodes).query(mf_nodes, distance_upper_bound=tolerance)[0] <= tolerance))
    overlap = Overlap(covered >= .98, covered, source_covered, tolerance)
    if not overlap.ok:
        return CutoutPlan(overlap, "refused", (), (),
                          (f"Only {covered:.2%} of target corner nodes are contained in the source; 98% is required. Check units and placement; no mapping was performed.",))
    fe_samples, mf_samples = _boundary_samples(target, fe), _boundary_samples(source, mf)
    candidates = _candidates(fe, mf, fe_samples, mf_samples,
                             distance_factor * max(fe_edge, mf_edge), np.cos(np.deg2rad(angle_limit)))
    if source_covered < .1:
        cut_faces = tuple(key for key, selected in zip(fe_samples[0], candidates) if selected)
        return CutoutPlan(overlap, "submodel", cut_faces, (),
                          (f"Machined submodel: {len(cut_faces)} boundary faces use interior transfer; source elements are not clipped.",))
    planes = _planes(fe_samples, candidates, fe_edge)
    return CutoutPlan(overlap, "partial" if planes else "complete", (), planes,
                      (f"Detected {len(planes)} partial-model cut planes; each preserves its outward sign.",))


def orientation_asymmetry(source, orientation, plane, *, source_geometry=None,
                          max_samples=20000, seed=0):
    """Compare clear principal directions at reflected source-cell centres.

    This is a warning about imposing symmetry, not a tensor modification. A
    missing match or eigenvalue split <= 0.1 is not evidence of symmetry. At most
    20,000 deterministically sampled cells are examined, matching the numerical
    observation contract; counts and unavailable comparisons are reported.
    """
    from .mapping import SolidGeometry
    from .tensors import validate_orientation
    if isinstance(max_samples, bool) or not isinstance(max_samples, (int, np.integer)) or max_samples < 1:
        raise ValueError("asymmetry sample count must be a positive integer")
    normal = np.asarray(plane.normal, float)
    if normal.shape != (3,) or not np.isfinite(normal).all() or not np.isclose(np.linalg.norm(normal), 1) or not np.isfinite(plane.offset):
        raise ValueError("asymmetry plane must have a finite unit normal and offset")
    if orientation.layer_positions is not None:
        raise ValueError("mirror comparison requires 3D element tensors")
    _check_geometry(source, source_geometry)
    require_memory(len(source.element_ids) * 256,
                   label="Fibre mirror comparison")
    geometry = source_geometry if source_geometry is not None else SolidGeometry(source)
    lookup = {int(e): i for i,e in enumerate(orientation.element_ids)}
    values = np.full((len(source.element_ids),3,3),np.nan)
    for i, eid in enumerate(source.element_ids):
        row = lookup.get(int(eid))
        if row is not None:
            values[i] = orientation.tensors[row]
    valid, _ = validate_orientation(values)
    edge = occurrence_mean_edge(source)
    signed = geometry.centres @ normal - plane.offset
    left = np.flatnonzero(signed < -.5 * edge)
    right = np.flatnonzero(signed > .5 * edge)
    record = dict(n=0, median=None, p90=None, warn=False, sampled=0,
                  left_cells=len(left), right_cells=len(right), matched=0,
                  valid_pairs=0, basis="reflected principal direction; absolute dot product")
    if not len(left) or not len(right):
        return record | {"status":"unavailable", "reason":"No source cells sufficiently far on both sides of the plane."}
    rng = np.random.default_rng(seed)
    selected = left if len(left) <= max_samples else rng.choice(left,max_samples,replace=False)
    record["sampled"] = len(selected)
    reflected = geometry.centres[selected] - 2 * signed[selected,None] * normal
    distance, indices = cKDTree(geometry.centres[right]).query(reflected,distance_upper_bound=edge)
    matched = np.isfinite(distance)
    a, b = selected[matched], right[indices[matched]]
    record["matched"] = len(a)
    usable = valid[a] & valid[b]
    a, b = a[usable], b[usable]
    record["valid_pairs"] = len(a)
    if len(a):
        la, va = np.linalg.eigh(values[a])
        lb, vb = np.linalg.eigh(values[b])
        clear = (la[:,-1]-la[:,-2] > .1) & (lb[:,-1]-lb[:,-2] > .1)
        va, vb = va[clear,:,-1], vb[clear,:,-1]
        vb = vb - 2 * (vb @ normal)[:,None] * normal
        angles = np.rad2deg(np.arccos(np.clip(np.abs(np.sum(va*vb,axis=1)),0,1)))
    else:
        angles = np.array([])
    if not len(angles):
        return record | {"status":"unavailable", "reason":"No matched pair has clear principal fibre directions on both sides."}
    median,p90 = float(np.median(angles)),float(np.percentile(angles,90))
    return record | dict(n=len(angles),median=median,p90=p90,warn=median>10.,status="compared",
                         reason="A symmetry boundary requires review." if median>10 else "Sampled principal directions agree within the 10 degree warning threshold.")
