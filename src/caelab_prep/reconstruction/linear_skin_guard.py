"""Conservative final-position intersection check around a changed Tri3 skin.

This checks changed triangles against all nonadjacent surface triangles. It
does not certify the intermediate deformation path or a continuous CAD face.
Shared-node pairs are excluded and reported separately. The caller separately
checks the oriented complex and positive volume cells; this helper does not
claim a proof of global injectivity for their shared-node neighborhoods.
"""
from __future__ import annotations

import numpy as np


def triangle_separating_gap(first, second):
    """Return a separating projection gap, or <= 0 for a possible intersection.

Both plane normals, nine edge cross products, and six in-plane edge normals
are used. The latter also separate coplanar triangles. Computation in local,
dimensionless coordinates avoids unit-dependent axis rejection.
    """
    first, second = np.asarray(first, float), np.asarray(second, float)
    origin = .5 * (first.mean(0) + second.mean(0))
    edges_a = np.roll(first, -1, axis=0) - first
    edges_b = np.roll(second, -1, axis=0) - second
    scale = max(np.linalg.norm(edges_a, axis=1).max(), np.linalg.norm(edges_b, axis=1).max())
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError('Degenerate comparison triangles')
    a, b = (first-origin) / scale, (second-origin) / scale
    ea, eb = edges_a / scale, edges_b / scale
    na, nb = np.cross(ea[0], ea[1]), np.cross(eb[0], eb[1])
    axes = np.vstack((na, nb, np.cross(ea[:, None, :], eb[None, :, :]).reshape(-1, 3),
                      np.cross(na, ea), np.cross(nb, eb)))
    lengths = np.linalg.norm(axes, axis=1)
    usable = lengths > 64 * np.finfo(float).eps
    if not np.any(usable):
        raise ValueError('Degenerate comparison triangles')
    axes = axes[usable] / lengths[usable, None]
    pa, pb = a @ axes.T, b @ axes.T
    return float(scale * np.max(np.maximum(pa.min(0)-pb.max(0), pb.min(0)-pa.max(0))))


def changed_skin_nonadjacent_clearance(reference_points, points, triangles, *, check_budget=None):
    """Reject possible final intersections involving a changed nonadjacent pair.

The sphere tree is only a broad-phase candidate filter. Every retained pair
also passes exact AABB filtering before the full triangle separating-axis
test. Touching at or below floating-point tolerance is conservatively refused.
    """
    from scipy.spatial import cKDTree
    reference_points, points = np.asarray(reference_points), np.asarray(points)
    triangles = np.asarray(triangles)
    changed_nodes = np.any(points != reference_points, axis=1)
    changed = np.flatnonzero(changed_nodes[triangles].any(axis=1))
    report = dict(changed_triangles=len(changed), aabb_pairs=0, shared_node_pairs_excluded=0,
                  nonadjacent_sat_pairs=0, possible_intersections=[], accepted=True,
                  scope='Final changed linear triangles versus all nonadjacent linear skin triangles')
    if not len(changed):
        return report
    xyz = points[triangles]
    low, high = xyz.min(axis=1), xyz.max(axis=1)
    centers = .5 * (low+high)
    radii = np.linalg.norm(high-low, axis=1) / 2
    epsilon = 64 * np.finfo(float).eps * max(float(np.abs(xyz).max()), float(np.ptp(xyz.reshape(-1, 3), axis=0).max()), np.finfo(float).tiny)
    report['projection_tolerance'] = epsilon
    tree = cKDTree(centers)
    max_radius = float(radii.max())
    changed_mask = np.zeros(len(triangles), bool)
    changed_mask[changed] = True
    minimum_gap = np.inf
    for i in changed:
        if check_budget is not None:
            check_budget()
        candidates = np.asarray(tree.query_ball_point(centers[i], radii[i]+max_radius+4*epsilon), dtype=np.int64)
        candidates = candidates[np.all(high[candidates] >= low[i]-epsilon, axis=1)
                                & np.all(low[candidates] <= high[i]+epsilon, axis=1)]
        for j in candidates:
            if i == j or (changed_mask[j] and j < i):
                continue
            report['aabb_pairs'] += 1
            if np.any(triangles[i, :, None] == triangles[j, None, :]):
                report['shared_node_pairs_excluded'] += 1
                continue
            if check_budget is not None:
                check_budget()
            gap = triangle_separating_gap(xyz[i], xyz[j])
            report['nonadjacent_sat_pairs'] += 1
            minimum_gap = min(minimum_gap, gap)
            if gap <= epsilon:
                report['possible_intersections'].append([int(i), int(j)])
                report['accepted'] = False
                # One offending pair is already sufficient to refuse the proposal.
                report['minimum_separating_gap'] = minimum_gap
                return report
    report['minimum_separating_gap'] = minimum_gap if np.isfinite(minimum_gap) else None
    return report
