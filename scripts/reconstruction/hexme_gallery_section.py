"""Cut first-order Gmsh volumes on a common plane in original model coordinates."""
from pathlib import Path

import numpy as np


EDGES = {
    4: ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)),
    5: ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4),
        (0, 4), (1, 5), (2, 6), (3, 7)),
    6: ((0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3), (0, 3), (1, 4), (2, 5)),
    7: ((0, 1), (1, 2), (2, 3), (3, 0), (0, 4), (1, 4), (2, 4), (3, 4)),
}


def save_section(points, blocks, frame, output):
    """Save projected polygon vertices, CSR offsets, Gmsh family and source row."""
    points = np.asarray(points, dtype=np.float64)
    origin = np.asarray(frame["origin"], dtype=np.float64)
    axes = np.asarray(frame["axes"], dtype=np.float64)
    if points.ndim != 2 or points.shape[1] != 3 or origin.shape != (3,) or axes.shape != (3, 3):
        raise ValueError("Expected 3D points, origin and three orthonormal plane axes")
    if not np.all(np.isfinite(points)) or not np.allclose(axes @ axes.T, np.eye(3), atol=1e-8):
        raise ValueError("Invalid section coordinates")
    local = (points - origin) @ axes.T
    # Snap only roundoff near the plane. An exactly coplanar face belongs to the
    # incident cell on the negative side, so a shared face is drawn once.
    tol = 32 * np.finfo(np.float64).eps * max(np.max(np.abs(local), initial=0), np.finfo(float).tiny)
    z = local[:, 2].copy()
    z[np.abs(z) <= tol] = 0.0
    vertices, counts, families, indices = [], [], [], []
    for family, cells in blocks.items():
        family = int(family)
        if family not in EDGES:
            raise ValueError(f"Unsupported volume element type {family}")
        cells = np.asarray(cells)
        edge = np.asarray(EDGES[family], dtype=int)
        if cells.ndim != 2 or cells.shape[1] != edge.max() + 1 or cells.dtype.kind not in "iu":
            raise ValueError(f"Invalid connectivity for element type {family}")
        if cells.size and (cells.min() < 0 or cells.max() >= len(points)):
            raise ValueError("Cell node index outside point array")
        for start in range(0, len(cells), 16384):
            chunk = cells[start:start + 16384]
            heights = z[chunk]
            hit = np.flatnonzero((heights.min(axis=1) < 0) & (heights.max(axis=1) >= 0))
            if not len(hit):
                continue
            zz = heights[hit]
            left, right = edge.T
            crossing = (zz[:, left] < 0) != (zz[:, right] < 0)
            for row in np.flatnonzero(crossing.sum(axis=1) >= 3):
                edges = edge[crossing[row]]
                node = chunk[hit[row]]
                a, b = node[edges[:, 0]], node[edges[:, 1]]
                t = z[a] / (z[a] - z[b])
                xy = local[a, :2] + t[:, None] * (local[b, :2] - local[a, :2])
                # A node on the plane can be the end of several crossed edges.
                # Use the exact projected endpoint before dropping duplicates.
                on_b = z[b] == 0
                xy[on_b] = local[b[on_b], :2]
                if np.any((z[a] == 0) | on_b):
                    xy = np.unique(xy, axis=0)
                if len(xy) < 3:
                    continue
                centered = xy - xy.mean(axis=0)
                order = np.argsort(np.arctan2(centered[:, 1], centered[:, 0]))
                q = centered[order]
                area2 = np.dot(q[:, 0], np.roll(q[:, 1], -1)) - np.dot(q[:, 1], np.roll(q[:, 0], -1))
                if area2 <= tol * np.max(np.abs(q)):
                    continue
                vertices.append(xy[order])
                counts.append(len(xy))
                families.append(family)
                indices.append(start + hit[row])
    xy = np.concatenate(vertices) if vertices else np.empty((0, 2))
    offsets = np.concatenate(([0], np.cumsum(counts, dtype=np.int64)))
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as stream:
        np.savez_compressed(stream, vertices=xy, offsets=offsets, family=np.asarray(families, np.uint8),
                            cell_index=np.asarray(indices, np.int64))
    return len(families)
