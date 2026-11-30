"""Shell connectivity and ordered-path geometry operations."""

from __future__ import annotations
from collections import defaultdict, deque
import math
import numpy as np


def _xyz(value):
    points = np.asarray(value, float)
    if points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all():
        raise ValueError("Finite three-dimensional coordinates are required.")
    return points


def triangle_min_angle(points, triangles):
    p = _xyz(points)
    t = np.asarray(triangles, dtype=np.int64)
    if (
        t.ndim != 2
        or t.shape[1] != 3
        or (len(t) and (t.min() < 0 or t.max() >= len(p)))
    ):
        raise ValueError("Triangle connectivity is invalid.")
    values = np.full(len(t), 180.0)
    for i in range(3):
        a = p[t[:, (i + 1) % 3]] - p[t[:, i]]
        b = p[t[:, (i + 2) % 3]] - p[t[:, i]]
        den = np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1)
        angle = np.degrees(
            np.arccos(
                np.clip(np.einsum("ij,ij->i", a, b) / np.maximum(den, 1e-300), -1, 1)
            )
        )
        values = np.minimum(values, np.where(den > 0, angle, 0))
    return values


def split_quads(points, quads, *, diagonal="quality"):
    p = _xyz(points)
    raw = np.asarray(quads)
    if (
        raw.ndim != 2
        or raw.shape[1] != 4
        or raw.dtype.kind not in "iu"
        or (len(raw) and (raw.min() < 0 or raw.max() >= len(p)))
    ):
        raise ValueError("Quad connectivity is invalid.")
    q = raw.astype(np.int64)
    if any(len(set(row)) != 4 for row in q.tolist()):
        raise ValueError("A quad needs four distinct nodes.")
    a = np.stack((q[:, [0, 1, 2]], q[:, [0, 2, 3]]), axis=1)
    b = np.stack((q[:, [1, 2, 3]], q[:, [1, 3, 0]]), axis=1)
    qa = triangle_min_angle(p, a.reshape(-1, 3)).reshape(-1, 2).min(axis=1)
    qb = triangle_min_angle(p, b.reshape(-1, 3)).reshape(-1, 2).min(axis=1)
    if diagonal == "02":
        choose = np.ones(len(q), bool)
    elif diagonal == "13":
        choose = np.zeros(len(q), bool)
    elif diagonal == "quality":
        choose = qa >= qb
        direction = np.array([1.0, np.sqrt(2), np.pi])
        direction /= np.linalg.norm(direction)
        da = p[q[:, 2]] - p[q[:, 0]]
        db = p[q[:, 3]] - p[q[:, 1]]
        near = np.abs(qa - qb) <= 0.001 * np.maximum(qa, qb)
        choose[near] = np.abs(da[near] @ direction) >= np.abs(db[near] @ direction)
    else:
        raise ValueError("Choose quality, 02 or 13 diagonal.")
    return (
        np.where(choose[:, None, None], a, b),
        np.where(choose[:, None], q[:, [0, 2]], q[:, [1, 3]]),
        np.where(choose, qa, qb),
        np.where(choose, qb, qa),
    )


def _plane(points):
    p = _xyz(points)
    centre = p.mean(axis=0)
    _, s, vh = np.linalg.svd(p - centre, full_matrices=False)
    if len(s) < 2 or s[1] <= 1e-14 * max(s[0], 1e-300):
        raise ValueError("The boundary does not define a two-dimensional patch.")
    return (p - centre) @ vh[:2].T


def simple_loop(points2d):
    p = np.asarray(points2d, float)
    if p.ndim != 2 or p.shape[1] != 2 or len(p) < 3 or not np.isfinite(p).all():
        return False
    scale = max(float(np.ptp(p, axis=0).max()), 1e-150)
    tol = 1e-12 * scale**2

    def orient(a, b, c):
        u, v = b - a, c - a
        return u[0] * v[1] - u[1] * v[0]

    for i in range(len(p)):
        a, b = p[i], p[(i + 1) % len(p)]
        if np.linalg.norm(b - a) <= 1e-12 * scale:
            return False
        for j in range(i + 1, len(p)):
            if j == i + 1 or (i == 0 and j == len(p) - 1):
                continue
            c, d = p[j], p[(j + 1) % len(p)]
            values = [
                orient(a, b, c),
                orient(a, b, d),
                orient(c, d, a),
                orient(c, d, b),
            ]
            if values[0] * values[1] < -(tol**2) and values[2] * values[3] < -(tol**2):
                return False
            for value, x, u, v in (
                (values[0], c, a, b),
                (values[1], d, a, b),
                (values[2], a, c, d),
                (values[3], b, c, d),
            ):
                if abs(value) <= tol and np.dot(x - u, x - v) <= tol:
                    return False
    return True


def path_orientation(first, second):
    a, b = _xyz(first), _xyz(second)
    if min(len(a), len(b)) < 2:
        raise ValueError("Each ordered path needs at least two nodes.")
    options = []
    for reverse in (False, True):
        p = b[::-1] if reverse else b
        if simple_loop(_plane(np.vstack((a, p)))):
            cost = float(np.linalg.norm(a[-1] - p[0]) + np.linalg.norm(p[-1] - a[0]))
            options.append((cost, reverse))
    if not options:
        raise ValueError("The two paths cross or do not enclose a simple patch.")
    return min(options, key=lambda pair: (pair[0], pair[1]))[1]


def connector_node_count(length, size):
    if not np.isfinite([length, size]).all() or length < 0 or size <= 0:
        raise ValueError("Length must be nonnegative and size positive.")
    return max(2, int(math.ceil(length / size)) + 1)


def combine_triangles(first, second, points):
    """Return a four-node boundary with the first triangle's winding."""
    a, b = tuple(first), tuple(second)
    p = _xyz(points)
    if any(
        not isinstance(n, (int, np.integer))
        or isinstance(n, (bool, np.bool_))
        or n < 0
        or n >= len(p)
        for n in (*a, *b)
    ):
        raise ValueError("Triangle indices must identify existing points.")
    if (
        len(a) != 3
        or len(b) != 3
        or len(set(a)) != 3
        or len(set(b)) != 3
        or len(set(a) & set(b)) != 2
    ):
        raise ValueError("Choose two triangles sharing exactly one edge.")
    edges = []
    for tri in (a, b):
        edges.extend((tri[i], tri[(i + 1) % 3]) for i in range(3))
    shared = set(a) & set(b)
    directions = [edge for edge in edges if set(edge) == shared]
    if directions[0] == directions[1]:
        b = b[::-1]
        return combine_triangles(a, b, points)
    boundary = [edge for edge in edges if set(edge) != shared]
    following = dict(boundary)
    start = a[0]
    out = [start]
    for _ in range(3):
        out.append(following[out[-1]])
    if following[out[-1]] != start or len(set(out)) != 4:
        raise ValueError("Triangle boundaries do not form one quad.")
    coordinates = p[list(out)]
    if not simple_loop(_plane(coordinates)):
        raise ValueError("The combined quad would cross itself.")
    return tuple(out)


def consistent_normals(cells, *, seeds=(), reverse=False):
    """Propagate winding over manifold shell edges without crossing branches."""
    shells = {key: tuple(value) for key, value in cells.items()}
    if any(len(c) not in (3, 4) or len(set(c)) != len(c) for c in shells.values()):
        raise ValueError("Normal propagation requires linear triangles or quads.")
    edges = defaultdict(list)
    for key, cell in shells.items():
        for a, b in zip(cell, cell[1:] + cell[:1]):
            edges[tuple(sorted((a, b)))].append((key, 1 if a < b else -1))
    signs = {}
    branches = [edge for edge, uses in edges.items() if len(uses) > 2]
    order = list(dict.fromkeys([*seeds, *shells]))
    if any(k not in shells for k in order):
        raise ValueError("A normal seed is not a selected shell.")
    for seed in order:
        if seed in signs:
            continue
        signs[seed] = -1 if reverse else 1
        queue = deque([seed])
        while queue:
            key = queue.popleft()
            cell = shells[key]
            for a, b in zip(cell, cell[1:] + cell[:1]):
                uses = edges[tuple(sorted((a, b)))]
                if len(uses) != 2:
                    continue
                direction = 1 if a < b else -1
                for other, sign in uses:
                    if other == key:
                        continue
                    wanted = -signs[key] * direction * sign
                    if other in signs and signs[other] != wanted:
                        raise ValueError("The shell patch is not orientable.")
                    if other not in signs:
                        signs[other] = wanted
                        queue.append(other)
    return {
        k: (c if signs[k] > 0 else (c[0], *c[:0:-1])) for k, c in shells.items()
    }, branches


def expand_edge_path(picks, cells, points):
    """Expand ordered anchors along shortest existing shell perimeter edges."""
    import heapq

    anchors = tuple(picks)
    if not anchors or len(set(anchors)) != len(anchors):
        raise ValueError("Pick distinct ordered path nodes.")
    graph = defaultdict(dict)
    for cell in cells:
        for a, b in zip(cell, cell[1:] + cell[:1]):
            distance = float(np.linalg.norm(np.asarray(points[a]) - points[b]))
            graph[a][b] = distance
            graph[b][a] = distance
    result = [anchors[0]]
    for start, end in zip(anchors, anchors[1:]):
        distances = {start: 0.0}
        previous = {}
        queue = [(0.0, start)]
        while queue:
            distance, node = heapq.heappop(queue)
            if distance != distances[node]:
                continue
            if node == end:
                break
            for target, length in graph[node].items():
                proposed = distance + length
                if proposed < distances.get(target, float("inf")):
                    distances[target] = proposed
                    previous[target] = node
                    heapq.heappush(queue, (proposed, target))
        if end not in distances:
            raise ValueError("Path anchors are disconnected in the shell edge graph.")
        segment = [end]
        while segment[-1] != start:
            segment.append(previous[segment[-1]])
        result.extend(segment[-2::-1])
    if len(result) != len(set(result)):
        raise ValueError("The expanded path visits a node more than once.")
    return tuple(result)


def fill_paths(
    first, second, *, size, connector_a=None, connector_b=None, flip_second=None
):
    """Independent boundary-preserving gap mesh, returned as points and triangles.

    The first and second input runs occupy unchanged leading index ranges.
    Joining sides may receive new nodes. Interior triangles are refined consistently;
    pre-existing path edges are never split or moved.
    """
    a, b = _xyz(first), _xyz(second)
    if (
        not len(a)
        or not len(b)
        or len(a) + len(b) < 3
        or not np.isfinite(size)
        or size <= 0
    ):
        raise ValueError("Two nonempty paths and a positive element size are required.")
    if flip_second is None:
        flip_second = path_orientation(a, b) if min(len(a), len(b)) >= 2 else False
    order_b = list(range(len(a), len(a) + len(b)))
    if flip_second:
        order_b.reverse()
    points = np.vstack((a, b)).tolist()
    second_ordered = np.asarray(points)[order_b]
    joins = [(len(a) - 1, order_b[0], connector_a), (order_b[-1], 0, connector_b)]
    connector_indices = []
    for start, end, count in joins:
        count = (
            connector_node_count(
                np.linalg.norm(np.asarray(points[end]) - points[start]), size
            )
            if count is None
            else count
        )
        if type(count) is not int or not 2 <= count <= 9999:
            raise ValueError(
                "Each joining edge needs 2 to 9999 nodes including endpoints."
            )
        added = []
        for point in np.linspace(points[start], points[end], count)[1:-1]:
            added.append(len(points))
            points.append(point.tolist())
        connector_indices.append(added)
    boundary = (
        list(range(len(a))) + connector_indices[0] + order_b + connector_indices[1]
    )
    projected = _plane(np.asarray(points)[boundary])
    if not simple_loop(projected):
        raise ValueError("The path boundary crosses itself or has coincident corners.")
    area = 0.5 * sum(
        projected[i, 0] * projected[(i + 1) % len(projected), 1]
        - projected[i, 1] * projected[(i + 1) % len(projected), 0]
        for i in range(len(projected))
    )
    direction = 1 if area > 0 else -1
    scale = max(float(np.ptp(projected, axis=0).max()), 1e-150)
    eps = scale * scale * 1e-13

    def orient(i, j, k):
        u, v = projected[j] - projected[i], projected[k] - projected[i]
        return direction * (u[0] * v[1] - u[1] * v[0])

    pending = list(range(len(boundary)))
    triangles = []
    while len(pending) > 3:
        found = False
        for position, j in enumerate(pending):
            i, k = pending[position - 1], pending[(position + 1) % len(pending)]
            if orient(i, j, k) <= eps:
                continue
            if any(
                min(orient(i, j, m), orient(j, k, m), orient(k, i, m)) >= -eps
                for m in pending
                if m not in (i, j, k)
            ):
                continue
            triangles.append([boundary[i], boundary[j], boundary[k]])
            del pending[position]
            found = True
            break
        if not found:
            raise ValueError(
                "The boundary cannot be triangulated without a degenerate element."
            )
    triangles.append([boundary[i] for i in pending])
    points, triangles = _refine_patch(points, triangles, boundary, size)
    xyz = np.asarray(points, float)
    tri = np.asarray(triangles, dtype=np.int64)
    if np.any(triangle_min_angle(xyz, tri) <= 1e-10):
        raise ValueError("The gap mesh contains a degenerate triangle.")
    return (
        xyz,
        tri,
        {
            "flip_second": bool(flip_second),
            "connector_a": len(connector_indices[0]) + 2,
            "connector_b": len(connector_indices[1]) + 2,
            "worst_angle": float(triangle_min_angle(xyz, tri).min()),
        },
    )


def _refine_patch(points, triangles, boundary, size):
    """Insert a triangular lattice then flip unconstrained diagonals in 2D.

    Boundary identities remain fixed. New XYZ positions use the initial
    piecewise-linear boundary patch. This is an independent gap mesher.
    """
    xyz = np.asarray(points, float)
    centre = xyz.mean(axis=0)
    _, _, vh = np.linalg.svd(xyz - centre, full_matrices=False)
    uv = ((xyz - centre) @ vh[:2].T).tolist()
    extent = float(np.ptp(uv, axis=0).max())
    eps = 1e-12 * max(extent * extent, 1e-300)

    def orient(a, b, c):
        u = np.asarray(uv[b]) - uv[a]
        v = np.asarray(uv[c]) - uv[a]
        return u[0] * v[1] - u[1] * v[0]

    for t in triangles:
        if orient(*t) < 0:
            t[1], t[2] = t[2], t[1]
    originals = [list(t) for t in triangles]
    original_uv = np.asarray(uv)
    lo, hi = original_uv.min(axis=0), original_uv.max(axis=0)
    boundary_a = original_uv[boundary]
    boundary_b = original_uv[boundary[1:] + boundary[:1]]
    boundary_v = boundary_b - boundary_a
    boundary_l2 = np.einsum("ij,ij->i", boundary_v, boundary_v)
    row = 0
    y = lo[1] + size * np.sqrt(3) / 4
    while y < hi[1]:
        x = lo[0] + size * (0.5 if row % 2 == 0 else 1.0)
        while x < hi[0]:
            point = np.array([x, y])
            parameters = np.clip(
                np.einsum("ij,ij->i", point - boundary_a, boundary_v) / boundary_l2,
                0.0,
                1.0,
            )
            distances = np.linalg.norm(
                point - (boundary_a + parameters[:, None] * boundary_v), axis=1
            )
            if np.any(distances < 0.18 * np.sqrt(boundary_l2)):
                x += size
                continue
            chart = np.asarray(uv)
            conn = np.asarray(triangles, dtype=int)
            a, b, c = chart[conn[:, 0]], chart[conn[:, 1]], chart[conn[:, 2]]

            def cross(u, v):
                return u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]

            values = np.column_stack(
                (
                    cross(b - a, point - a),
                    cross(c - b, point - b),
                    cross(a - c, point - c),
                )
            )
            inside = np.flatnonzero(np.all(values >= -eps, axis=1))
            if len(inside) and np.min(np.linalg.norm(chart - point, axis=1)) > max(
                extent * 1e-10, size * 0.1
            ):
                # Never insert onto an existing constrained boundary.
                index = int(inside[0])
                t = triangles[index]
                zeros = np.flatnonzero(abs(values[index]) <= eps)
                if not len(zeros) or len(inside) == 2:
                    a0, b0, c0 = chart[t]
                    u, v = b0 - a0, c0 - a0
                    delta = point - a0
                    den = u[0] * v[1] - u[1] * v[0]
                    w1 = (delta[0] * v[1] - delta[1] * v[0]) / den
                    w2 = (u[0] * delta[1] - u[1] * delta[0]) / den
                    position = (
                        np.asarray(points[t[0]]) * (1 - w1 - w2)
                        + np.asarray(points[t[1]]) * w1
                        + np.asarray(points[t[2]]) * w2
                    )
                    n = len(points)
                    points.append(position.tolist())
                    uv.append(point.tolist())
                    replacement = []
                    incident = set(map(int, inside))
                    for i in sorted(incident):
                        old = triangles[i]
                        z = np.flatnonzero(abs(values[i]) <= eps)
                        if len(z):
                            k = int(z[0])
                            u, v, w = old[k], old[(k + 1) % 3], old[(k + 2) % 3]
                            replacement.extend(([u, n, w], [n, v, w]))
                        else:
                            replacement.extend(
                                (
                                    [old[0], old[1], n],
                                    [old[1], old[2], n],
                                    [old[2], old[0], n],
                                )
                            )
                    triangles = [
                        t for i, t in enumerate(triangles) if i not in incident
                    ] + replacement
            x += size
        row += 1
        y = lo[1] + size * np.sqrt(3) * (0.25 + row * 0.5)
    # Lawson edge flips. Tolerance prevents co-circular ties from oscillating.
    edge_uses = defaultdict(set)

    def edges(t):
        return [tuple(sorted((t[i], t[(i + 1) % 3]))) for i in range(3)]

    for i, t in enumerate(triangles):
        for e in edges(t):
            edge_uses[e].add(i)
    queue = deque(e for e, u in edge_uses.items() if len(u) == 2)
    while queue:
        edge = queue.popleft()
        uses = edge_uses.get(edge, set())
        if len(uses) != 2:
            continue
        i, j = sorted(uses)
        a, b = edge
        c = next(n for n in triangles[i] if n not in edge)
        d = next(n for n in triangles[j] if n not in edge)
        if orient(c, d, a) * orient(c, d, b) >= -eps * eps:
            continue
        chart = np.asarray([uv[a], uv[b], uv[c]]) - uv[d]
        matrix = np.column_stack((chart, np.einsum("ij,ij->i", chart, chart)))
        value = float(np.linalg.det(matrix)) * (1 if orient(a, b, c) > 0 else -1)
        tolerance = 1e-12 * max(float(np.max(abs(chart))) ** 4, 1e-300)
        if value <= tolerance:
            continue
        replacements = [[c, d, a], [d, c, b]]
        for t in replacements:
            if orient(*t) < 0:
                t[1], t[2] = t[2], t[1]
        for index, t in zip((i, j), replacements):
            for e in edges(triangles[index]):
                edge_uses[e].discard(index)
            triangles[index] = t
            for e in edges(t):
                edge_uses[e].add(index)
                queue.append(e)
    # Restore the ordered boundary's winding, independently of SVD axis signs.
    if (
        originals
        and tuple(triangles[0])
        and direction_sign(points, boundary, triangles) < 0
    ):
        triangles = [[a, c, b] for a, b, c in triangles]
    return points, triangles


def direction_sign(points, boundary, triangles):
    xyz = np.asarray(points, float)
    origin = xyz[boundary[0]]
    normal = sum(
        (
            np.cross(xyz[a] - origin, xyz[b] - origin)
            for a, b in zip(boundary, boundary[1:] + boundary[:1])
        ),
        np.zeros(3),
    )
    a, b, c = triangles[0]
    return float(normal @ np.cross(xyz[b] - xyz[a], xyz[c] - xyz[a]))


def mesh_gap(first, second, *, make_quads=True, **options):
    """Generate a constrained mixed shell patch with the shared native converter."""
    xyz, tri, info = fill_paths(first, second, **options)
    if not make_quads:
        return xyz, {"triangle": tri}, info
    from .native.quad import quad_face, QuadOptions

    uses = defaultdict(int)
    for t in tri:
        for a, b in zip(t, np.roll(t, -1)):
            uses[tuple(sorted((int(a), int(b))))] += 1
    boundary = np.array(
        [edge for edge, count in uses.items() if count == 1], dtype=np.int32
    )
    fixed = np.zeros(len(xyz), dtype=bool)
    fixed[np.unique(boundary)] = True
    normals = np.zeros_like(xyz)
    for t in tri:
        n = np.cross(xyz[t[1]] - xyz[t[0]], xyz[t[2]] - xyz[t[0]])
        normals[t] += n
    norms = np.linalg.norm(normals, axis=1)
    if np.any(norms <= 0):
        raise ValueError("The patch has an undefined vertex normal.")
    normals /= norms[:, None]
    result = quad_face(
        xyz,
        normals,
        tri,
        fixed,
        locked_edges=boundary,
        options=QuadOptions(target_size=float(options["size"])),
    )
    if not np.array_equal(result.xyz[: len(xyz)][fixed], xyz[fixed]):
        raise ValueError("The converter moved a constrained boundary node.")
    blocks = {}
    if len(result.triangles):
        blocks["triangle"] = result.triangles
    if len(result.quads):
        blocks["quad"] = result.quads
    angles = (
        list(triangle_min_angle(result.xyz, result.triangles))
        if len(result.triangles)
        else []
    )
    for quad in result.quads:
        p = result.xyz[quad]
        a = np.roll(p, 1, axis=0) - p
        b = np.roll(p, -1, axis=0) - p
        cosine = np.einsum("ij,ij->i", a, b) / np.maximum(
            np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1), 1e-300
        )
        angles.extend(np.degrees(np.arccos(np.clip(cosine, -1, 1))).tolist())
    info = dict(
        info,
        native_diagnostic=result.diagnostic,
        triangle_count=len(result.triangles),
        quad_count=len(result.quads),
        worst_angle=float(min(angles)),
    )
    return result.xyz, blocks, info
