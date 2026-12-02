"""Improve a fixed-boundary Tet4 fill by relocating interior vertex stars."""
from itertools import combinations

import numpy as np

from .field_hex_transition import _TET_REFERENCE_INVERSE

_EDGES = tuple(combinations(range(4), 2))
_CORNER_EDGES = [[i for i, edge in enumerate(_EDGES) if corner in edge] for corner in range(4)]


def tet_quality(points):
    """Signed unit-edge corner Jacobian and regular-reference SICN for linear tets."""
    edges = points[:, 1:] - points[:, :1]
    jac = edges.transpose(0, 2, 1) @ _TET_REFERENCE_INVERSE
    cof = np.cross(np.roll(jac, -1, axis=2), np.roll(jac, -2, axis=2), axis=1)
    lengths = np.stack([np.linalg.norm(points[:, i] - points[:, j], axis=1) for i, j in _EDGES], axis=1)
    products = lengths[:, _CORNER_EDGES].prod(axis=2)
    with np.errstate(divide="ignore", invalid="ignore"):
        sj = (np.linalg.det(edges)[:, None] / products).min(axis=1)
        sicn = 3 * np.linalg.det(jac) / (np.linalg.norm(jac, axis=(1, 2)) * np.linalg.norm(cof, axis=(1, 2)))
    return np.nan_to_num(np.column_stack((sj, sicn)), nan=-1., posinf=-1., neginf=-1.)


def _star_position(points, movable, floors):
    from scipy.optimize import minimize

    origin = points[movable][0]
    delta = points - origin
    radius = np.max(np.abs(delta))
    if not np.isfinite(radius) or radius == 0:
        return None
    local = delta / radius
    weights = np.where(floors > 0, floors, 1.)

    def margins(position):
        local[movable] = position
        return ((tet_quality(local) - floors) / weights).ravel()

    # All incident tets enter the constraints, including cells above the floors.
    # Search in local coordinates so distant origins and mesh units do not bias it.
    start = np.zeros(3)
    initial = margins(start).min()
    optimum = minimize(lambda z: -z[3], np.r_[start, initial], method="SLSQP",
                       bounds=[(-1., 1.)] * 3 + [(None, .05)],
                       constraints={"type": "ineq", "fun": lambda z: margins(z[:3]) - z[3]},
                       options={"maxiter": 30, "ftol": 1e-8})
    position = origin + radius * optimum.x[:3]
    proposal = points.copy()
    proposal[movable] = position
    if np.isfinite(position).all() and np.all(tet_quality(proposal) > floors):
        return position
    return None


def repair_tet_stars(mesh, minimum_sj, minimum_sicn):
    """Modify only volume-classified nodes in a tet-only, surface-constrained region."""
    tags, coords, _ = mesh.getNodes()
    order = np.argsort(tags)
    ids = np.asarray(tags)[order]
    xyz = np.asarray(coords).reshape(-1, 3)[order]
    _, flat = mesh.getElementsByType(4)
    cells = np.searchsorted(ids, flat).reshape(-1, 4)
    floors = np.array((minimum_sj, minimum_sicn))
    bad = []
    severity = []
    weights = np.where(floors > 0, floors, 1.)
    for first in range(0, len(cells), 16384):
        values = tet_quality(xyz[cells[first:first + 16384]])
        deficient = np.flatnonzero(np.any((values < floors) | (values <= 0), axis=1))
        bad.extend(first + deficient)
        severity.extend((values[deficient] / weights).min(axis=1))
    stats = {"below_before": len(bad), "stars_tried": 0, "nodes_relocated": 0}
    if not bad:
        return stats
    interior, _, _ = mesh.getNodes(3, -1)
    free = np.intersect1d(np.unique(cells[bad]), np.searchsorted(ids, interior))
    if len(free) > 32:
        # Give the worst deficient stars priority independently of mesh numbering.
        rank = np.full(len(ids), np.inf)
        for corner in range(4):
            np.minimum.at(rank, cells[bad, corner], severity)
        x, y, z = xyz[free].T
        free = free[np.lexsort((z, y, x, rank[free]))[:32]]
    nearby = cells[np.isin(cells, free).any(axis=1)]
    for node in free:
        incident = nearby[np.any(nearby == node, axis=1)]
        patch = xyz[incident]
        if np.all(tet_quality(patch) > floors):
            continue
        stats["stars_tried"] += 1
        position = _star_position(patch, incident == node, floors)
        if position is not None:
            mesh.setNode(int(ids[node]), position, [])
            xyz[node] = position
            stats["nodes_relocated"] += 1
    return stats
