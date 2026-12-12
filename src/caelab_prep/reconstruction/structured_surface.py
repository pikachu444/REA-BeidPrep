"""Independent structured surface contracts and public OCCT curve sampling.

Curve discretization uses a thin public Netgen/OCCT binding. The optional
quadrature backend is explicitly selected because its uniform samples need
not equal OCCT's UniformAbscissa samples on nonuniformly parameterized curves.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np


@dataclass(frozen=True)
class Side:
    edges: tuple[tuple[int, bool], ...]
    length: float = 0.


@dataclass(frozen=True)
class Candidate:
    face_index: int
    sides: tuple[Side, ...]
    reason: str = ""


@dataclass(frozen=True)
class StructuredGrid:
    points: np.ndarray
    quads: np.ndarray
    uv: np.ndarray
    shape: tuple[int, int]
    minimum_scaled_jacobian: float
    minimum_angle: float = 0.
    minimum_memory_bytes: int = 0


def _vector(value):
    if hasattr(value, "x"):
        return np.array((value.x, value.y, value.z), dtype=float)
    return np.asarray(value, dtype=float)


def classify_faces(shape, corner_deg=35., max_side_ratio=3., *, face_ids=None):
    """Classify single-wire CAD faces into four tangent-separated edge chains.

Face and edge indices follow the supplied shape's tables. Rejected faces are
returned with reasons so the caller can mesh them through its free-face path.
"""
    if not 0 < corner_deg < 180 or max_side_ratio < 1:
        raise ValueError("Choose a corner angle between 0 and 180 and side ratio at least one.")
    faces, edges = list(shape.faces), list(shape.edges)
    edge_ids = {edge: index for index, edge in enumerate(edges)}
    selected = range(len(faces)) if face_ids is None else face_ids
    candidates, rejected = [], {}
    for index in selected:
        if type(index) is not int or not 0 <= index < len(faces):
            raise ValueError("Selected face index is outside the CAD shape.")
        face = faces[index]
        wires = list(face.wires)
        if len(wires) != 1:
            rejected[index] = "Structured meshing requires one boundary wire without holes."
            continue
        boundary = list(wires[0].edges)
        if not boundary:
            rejected[index] = "The face has no boundary edges."
            continue
        # A degenerate OCCT edge can have no 3D curve. Netgen's start/end
        # getters dereference that curve, so reject this mapped-face candidate
        # before evaluating endpoints or tangents. The full face remains in the
        # free-meshing path; no CAD edge or face is removed.
        lengths = np.asarray([float(edge.mass) for edge in boundary])
        if (not np.isfinite(lengths).all() or
                np.any(lengths <= max(float(lengths.max()), 0.) * 1e-12)):
            rejected[index] = "Boundary has a zero or numerically negligible edge; use free meshing for this face."
            continue
        endpoints = [(_vector(edge.start), _vector(edge.end)) for edge in boundary]
        scale = max(float(np.ptp(np.array(endpoints).reshape(-1, 3), axis=0).max()), 1.)
        tolerance = scale * 1e-9
        ordered = [(0, True)]; remaining = set(range(1, len(boundary)))
        position = endpoints[0][1]
        while remaining:
            matches = [(number, forward) for number in remaining for forward in (True, False)
                       if np.linalg.norm(endpoints[number][0 if forward else 1] - position) <= tolerance]
            if len(matches) != 1:
                break
            number, forward = matches[0]
            ordered.append((number, forward)); remaining.remove(number)
            position = endpoints[number][1 if forward else 0]
        if remaining or np.linalg.norm(position - endpoints[0][0]) > tolerance:
            rejected[index] = "Boundary edges do not form one unambiguous closed chain."
            continue
        corners = []
        undefined = False
        for number in range(len(ordered)):
            before, before_forward = ordered[number - 1]
            after, after_forward = ordered[number]
            def tangent(edge_index, forward, end):
                edge = boundary[edge_index]
                parameter = edge.parameter_interval[int(end == forward)]
                return _vector(edge.Tangent(parameter)) * (1 if forward else -1)
            incoming = tangent(before, before_forward, True)
            outgoing = tangent(after, after_forward, False)
            denominator = np.linalg.norm(incoming) * np.linalg.norm(outgoing)
            if denominator <= 0:
                undefined = True; break
            angle = math.degrees(math.acos(float(np.clip(np.dot(incoming, outgoing) / denominator, -1., 1.))))
            if angle >= corner_deg:
                corners.append(number)
        if undefined or len(corners) != 4:
            rejected[index] = "Boundary does not have four defined tangent corners."
            continue
        sides = []
        for start, end in zip(corners, corners[1:] + [corners[0] + len(ordered)]):
            pieces = [ordered[position % len(ordered)] for position in range(start, end)]
            identifiers = tuple((edge_ids[boundary[number]], forward) for number, forward in pieces)
            length = sum(float(boundary[number].mass) for number, _ in pieces)
            sides.append(Side(identifiers, length))
        lengths = [side.length for side in sides]
        ratio = max(max(lengths[a], lengths[b]) / max(min(lengths[a], lengths[b]), 1e-30)
                    for a, b in ((0, 2), (1, 3)))
        if min(lengths) <= 0 or ratio > max_side_ratio:
            rejected[index] = "Boundary side-length ratio exceeds the structured limit."
            continue
        candidates.append(Candidate(index, tuple(sides)))
    return candidates, rejected


def arc_fractions(node_count, bias=1.):
    """Interior arc fractions, with bias equal to successive segment ratio."""
    if type(node_count) is not int or node_count < 2:
        raise ValueError("At least two edge nodes including the endpoints are required.")
    if not math.isfinite(bias) or bias <= 0:
        raise ValueError("Edge bias must be positive and finite.")
    segments = node_count - 1
    if segments == 1:
        return np.empty(0)
    from ..application.storage import require_memory
    require_memory(segments * 8 * 4, label="CAD edge seed working arrays")
    if abs(bias - 1.) < 1e-9:
        return np.arange(1, segments, dtype=float) / segments
    exponents = np.arange(segments, dtype=float) * math.log(bias)
    weights = np.exp(exponents - exponents.max())
    result = np.cumsum(weights)[:-1] / weights.sum()
    if np.any(np.diff(np.r_[0., result, 1.]) <= 0):
        raise ValueError("The requested bias cannot produce distinct floating-point parameters.")
    return result


def seed_parameters(edge, node_count, bias=1., *, backend="occt"):
    """Return normalized interior edge parameters, not arc fractions.

The default calls public OCCT GCPnts routines through the Netgen Edge API.
The explicit 'quadrature' backend computes precise arc integrals and reports
its different contract through this argument; it is never chosen silently.
"""
    fractions = arc_fractions(node_count, bias)
    if not len(fractions):
        return fractions
    if backend == "occt":
        name = "UniformParameters" if abs(bias - 1.) < 1e-9 else "ArcLengthParameters"
        method = getattr(edge, name, None)
        if method is None:
            raise RuntimeError("Install the public Netgen OCCT edge-parameter binding for original uniform discretization.")
        result = np.asarray(method(node_count if name == "UniformParameters" else fractions.tolist()), dtype=float)
    elif backend == "quadrature":
        from scipy.integrate import quad
        from scipy.optimize import brentq
        first, last = map(float, edge.parameter_interval)
        speed = lambda t: float(np.linalg.norm(_vector(edge.Tangent(first + t * (last - first))))) * abs(last - first)
        length = quad(speed, 0., 1., epsabs=1e-10, epsrel=1e-10)[0]
        if not math.isfinite(length) or length <= 0:
            raise ValueError("A seeded CAD edge must have positive length.")
        result = np.array([brentq(lambda t: quad(speed, 0., t, epsabs=length * 1e-11, epsrel=1e-10)[0] - length * fraction,
                                  0., 1., xtol=2e-14) for fraction in fractions])
    else:
        raise ValueError("Choose the OCCT or explicit quadrature seed backend.")
    if len(result) != node_count - 2 or not np.isfinite(result).all() or np.any(np.diff(np.r_[0., result, 1.]) <= 0):
        raise ValueError("CAD edge discretization did not return distinct ordered interior parameters.")
    return result


def native_edge_index(mesh, segment):
    """Return the CAD edge index from modern descriptors or legacy segments."""
    owner = mesh.EdgeDescriptor(segment.index) if hasattr(mesh, "EdgeDescriptor") else segment
    index = int(owner.edgenr) - 1
    if index < 0:
        raise ValueError("Native segment has no CAD edge number.")
    return index


def native_interval_minima(mesh, edge_map, lengths):
    """Keep native 1D resolution when coordinating uniform mapped partitions.

    A partition bypasses Netgen's curvature and local-size edge subdivision.
    Reuse its actual smallest segment chord, not a fixed set of tangent samples
    or just the number of nonuniform segments. Since chord <= arc length,
    ceil(edge arc length / shortest chord) ensures the new uniform arc interval
    is no longer than any native arc interval. This retains the native sizing
    scale, not the exact partition positions or an independent curvature bound.
    """
    from collections import defaultdict

    points = np.asarray([tuple(point.p) for point in mesh.Points()], dtype=float)
    segments = defaultdict(set)
    for segment in mesh.Elements1D():
        edge = edge_map[native_edge_index(mesh, segment)]
        if edge in lengths:
            # Adjacent face owners can repeat a physical segment. Different CAD
            # edges sharing endpoints must still retain separate identities.
            segments[edge].add(tuple(sorted(int(node.nr) - 1 for node in segment.vertices)))
    counts = {}
    for edge, length in lengths.items():
        pairs = np.asarray(sorted(segments[edge]), dtype=np.int64)
        if pairs.ndim != 2 or pairs.shape[1] != 2:
            raise ValueError(f"CAD edge {edge} has no complete native 1D discretization.")
        chords = np.linalg.norm(points[pairs[:, 1]] - points[pairs[:, 0]], axis=1)
        shortest = float(chords.min())
        if not math.isfinite(length) or length <= 0 or not math.isfinite(shortest) or shortest <= 0:
            raise ValueError(f"CAD edge {edge} has a degenerate native 1D discretization.")
        counts[edge] = max(len(pairs), int(math.ceil(length / shortest)))
    return counts


def assign_intervals(cands, lengths, h, fixed=None, *, edge_sizes=None, minimum_counts=None):
    """Coordinate opposite edges while retaining every supplied fixed count.

Returns edge counts used by accepted faces, accepted candidates, and rejected
face reasons. Composite sides use their summed intervals. A conflicting fixed
count excludes that face from structured meshing instead of changing a seed.
"""
    fixed = fixed or {}
    edge_sizes=edge_sizes or {}
    minimum_counts = minimum_counts or {}
    if any(type(value) is not int or value < 1 for value in minimum_counts.values()):
        raise ValueError("Minimum automatic edge counts must be positive integers.")
    if any(not math.isfinite(value) or value<=0 for value in edge_sizes.values()):
        raise ValueError('Local edge sizes must be positive and finite.')
    parents = {}
    def find(edge):
        parents.setdefault(edge, edge)
        while parents[edge] != edge:
            parents[edge] = parents[parents[edge]]
            edge = parents[edge]
        return edge
    def union(a, b):
        parents[find(a)] = find(b)
    all_edges = []
    for candidate in cands:
        if len(candidate.sides) != 4:
            raise ValueError("A structured candidate requires four sides.")
        for side in candidate.sides:
            all_edges.extend(edge[0] for edge in side.edges)
        for left, right in ((0, 2), (1, 3)):
            a, b = candidate.sides[left].edges, candidate.sides[right].edges
            if len(a) == len(b) == 1:
                union(a[0][0], b[0][0])
    components = {}
    for edge in all_edges:
        components.setdefault(find(edge), set()).add(edge)
    counts = {}
    for group in components.values():
        available = [fixed[edge] for edge in group if edge in fixed]
        if available:
            nominal = int(available[0])
        else:
            sizes = [max(float(lengths[edge]), 1e-12) for edge in group]
            target=min(edge_sizes.get(edge,h) for edge in group)
            nominal = max(1, int(round(math.sqrt(min(sizes) * max(sizes)) / target)))
        # Automatic counts may be raised across opposite/shared sides; caller
        # supplied counts remain exact, and incompatible mapped faces are
        # rejected below instead of silently changing those constraints.
        nominal = max(nominal, max(minimum_counts.get(edge, 1) for edge in group))
        for edge in group:
            counts[edge] = int(fixed.get(edge, nominal))
    kept, rejected, used = [], {}, set()
    for candidate in cands:
        totals = [sum(counts[edge[0]] for edge in side.edges) for side in candidate.sides]
        if totals[0] != totals[2] or totals[1] != totals[3]:
            constrained = any(edge[0] in fixed for side in candidate.sides for edge in side.edges)
            rejected[candidate.face_index] = f"Opposite side interval totals differ: {totals}." + (" Fixed edge counts are retained." if constrained else "")
        else:
            kept.append(candidate)
            used.update(edge[0] for side in candidate.sides for edge in side.edges)
    return {edge: count for edge, count in counts.items() if edge in used}, kept, rejected


def _fractions(points):
    lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
    total = lengths.sum()
    return np.r_[0., np.cumsum(lengths)] / total if total > 0 else np.linspace(0., 1., len(points))


def tfi(bottom, right, top, left):
    """Boundary-preserving Coons grid with successive arc-fraction blending.

Bottom and top run left-to-right; left and right run bottom-to-top. The first
array dimension runs from bottom to top. Inputs may have two or three columns.
"""
    bottom, right, top, left = [np.asarray(value, dtype=float) for value in (bottom, right, top, left)]
    if any(value.ndim != 2 or len(value) < 2 or not np.isfinite(value).all() for value in (bottom, right, top, left)):
        raise ValueError("Each grid boundary needs at least two finite coordinate rows.")
    if bottom.shape != top.shape or right.shape != left.shape or bottom.shape[1] != right.shape[1]:
        raise ValueError("Opposite grid boundaries must have matching dimensions and point counts.")
    from ..application.storage import require_memory
    require_memory(len(bottom) * len(left) * 8 * (6 * bottom.shape[1] + 6),
                   label="Coons grid including interpolation working arrays")
    sb, st, tl, tr = map(_fractions, (bottom, top, left, right))
    v = (1. - sb[None, :]) * tl[:, None] + sb[None, :] * tr[:, None]
    u = (1. - v) * sb[None, :] + v * st[None, :]
    u, v = u[..., None], v[..., None]
    grid = ((1. - v) * bottom[None, :, :] + v * top[None, :, :]
            + (1. - u) * left[:, None, :] + u * right[:, None, :]
            - ((1. - u) * (1. - v) * bottom[0] + u * (1. - v) * bottom[-1]
               + (1. - u) * v * top[0] + u * v * top[-1]))
    grid[0], grid[-1], grid[:, 0], grid[:, -1] = bottom, top, left, right
    return grid


def grid_ok(grid, min_angle=20., min_jac=.2):
    """Check corner angles and signed scaled Jacobians against cell normals."""
    grid = np.asarray(grid, dtype=float)
    if grid.ndim != 3 or min(grid.shape[:2]) < 2 or grid.shape[-1] not in (2, 3):
        raise ValueError("A grid needs at least two rows and columns of XY or XYZ points.")
    if not np.isfinite(grid).all():
        raise ValueError("Grid coordinates must be finite.")
    if grid.shape[-1] == 2:
        grid = np.pad(grid, ((0, 0), (0, 0), (0, 1)))
    corners = (grid[:-1, :-1], grid[:-1, 1:], grid[1:, 1:], grid[1:, :-1])
    normal = np.cross(corners[2] - corners[0], corners[3] - corners[1])
    normal /= np.maximum(np.linalg.norm(normal, axis=-1), 1e-30)[..., None]
    angle, jacobian = math.inf, math.inf
    for index in range(4):
        forward = corners[(index + 1) % 4] - corners[index]
        backward = corners[(index - 1) % 4] - corners[index]
        denominator = (np.maximum(np.linalg.norm(forward, axis=-1), 1e-30)
                       * np.maximum(np.linalg.norm(backward, axis=-1), 1e-30))
        sine = np.einsum("...i,...i->...", np.cross(forward, backward), normal) / denominator
        cosine = np.einsum("...i,...i->...", forward, backward) / denominator
        angle = min(angle, float(np.min(np.degrees(np.arctan2(np.abs(sine), cosine)))))
        jacobian = min(jacobian, float(np.min(sine)))
    return bool(angle >= min_angle and jacobian >= min_jac), angle, jacobian


def surface_grid(face, bottom, right, top, left, *, boundary_xyz=None, min_angle=20., min_jac=.2):
    """Evaluate a UV Coons grid on the actual CAD surface, retaining shared XYZ."""
    from ..application.storage import require_memory
    nodes, cells = len(bottom) * len(left), (len(bottom) - 1) * (len(left) - 1)
    minimum_bytes = nodes * (2 + 3 + 1) * 8 + cells * (4 + 12 * 3) * 8
    require_memory(minimum_bytes, label="Structured CAD grid including quality working arrays")
    uv = tfi(bottom, right, top, left)
    if uv.shape[-1] != 2:
        raise ValueError("Surface boundary coordinates must be UV pairs.")
    ny, nx = uv.shape[:2]
    # Keep peak allocation within the preflight estimate; a list of per-node
    # Python objects would consume much more memory than the dense XYZ array.
    points = np.empty((ny, nx, 3), dtype=float)
    for target, (u, v) in zip(points.reshape(-1, 3), uv.reshape(-1, 2)):
        target[:] = _vector(face.surf.Value(float(u), float(v)))
    if boundary_xyz is not None:
        b, r, t, l = map(lambda p: np.asarray(p, float), boundary_xyz)
        if b.shape != (nx, 3) or t.shape != b.shape or l.shape != (ny, 3) or r.shape != l.shape:
            raise ValueError("Shared XYZ boundaries do not match the UV grid.")
        points[0], points[-1], points[:, 0], points[:, -1] = b, t, l, r
    indices = np.arange(nx * ny).reshape(ny, nx)
    quads = np.column_stack((indices[:-1, :-1].ravel(), indices[:-1, 1:].ravel(),
                            indices[1:, 1:].ravel(), indices[1:, :-1].ravel()))
    flat = points.reshape(-1, 3)
    acceptable, angle, jacobian = grid_ok(points, min_angle, min_jac)
    if not acceptable or jacobian <= 0:
        raise ValueError(f"Structured grid quality failed: minimum angle {angle:.8g}, scaled Jacobian {jacobian:.8g}.")
    return StructuredGrid(flat, quads, uv.reshape(-1, 2), (ny, nx), jacobian, angle, minimum_bytes)


def mapped_face(face, candidate, edge_chains, points, uv_by_node):
    """Map a candidate using existing edge nodes and their face-specific UV.

Each edge chain must follow increasing underlying CAD edge parameter. Side
orientations come from classify_faces. Returns (grid, flat-index to global
boundary node map); failures raise ValueError for the caller's free-face path.
"""
    if len(candidate.sides) != 4:
        raise ValueError("A mapped face requires four boundary sides.")
    sides = []
    for side in candidate.sides:
        joined = []
        for edge_id, forward in side.edges:
            if edge_id not in edge_chains:
                raise ValueError(f"CAD edge {edge_id} has no boundary chain.")
            chain = list(map(int, edge_chains[edge_id]))
            if not forward:
                chain.reverse()
            if len(chain) < 2:
                raise ValueError("Each boundary edge requires both endpoint nodes.")
            if joined:
                if joined[-1] != chain[0]:
                    raise ValueError("CAD edge chains disagree at a shared side endpoint.")
                joined.extend(chain[1:])
            else:
                joined.extend(chain)
        sides.append(joined)
    if any(not side for side in sides) or any(sides[i][-1] != sides[(i + 1) % 4][0] for i in range(4)):
        raise ValueError("Boundary side chains do not close at the same native nodes.")
    bottom, right, top, left = sides[0], sides[1], sides[2][::-1], sides[3][::-1]
    ordered = (bottom, right, top, left)
    if len(bottom) != len(top) or len(right) != len(left):
        raise ValueError("Opposite CAD boundary chains have different interval counts.")
    try:
        uv = [np.asarray([uv_by_node[node] for node in side], float) for side in ordered]
    except (KeyError, IndexError) as exc:
        raise ValueError("A boundary node has no parameters on the selected CAD face.") from exc
    points = np.asarray(points, float)
    xyz = [points[side] for side in ordered]
    extent = max(float(np.ptp(np.vstack(xyz), axis=0).max()), 1.)
    for parameters, coordinates in zip(uv, xyz):
        evaluated = np.array([_vector(face.surf.Value(float(u), float(v))) for u, v in parameters])
        if np.max(np.linalg.norm(evaluated - coordinates, axis=1)) > extent * 1e-7:
            raise ValueError("Boundary UV parameters do not match the existing CAD edge nodes.")
    grid = surface_grid(face, *uv, boundary_xyz=xyz, min_angle=20., min_jac=.2)
    ny, nx = grid.shape
    boundary = {j: node for j, node in enumerate(bottom)}
    boundary.update({(ny - 1) * nx + j: node for j, node in enumerate(top)})
    boundary.update({i * nx: node for i, node in enumerate(left)})
    boundary.update({i * nx + nx - 1: node for i, node in enumerate(right)})
    return grid, boundary
