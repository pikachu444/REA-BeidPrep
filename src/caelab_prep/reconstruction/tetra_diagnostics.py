"""Collect surface-fill diagnostics without changing or admitting a model.

This independent collector keeps issue counts separate from navigable locations.
Existing native/Standard admission and post-generation checks remain authoritative.
Intersection locations use exact binary-float predicates; near-tolerance vendor
behavior remains a separately tested compatibility question, not a relaxed gate.
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from itertools import combinations, islice
from typing import Callable
import hashlib
import math
import numpy as np

from ..application import surface_tet as exact
from ..application.storage import require_memory
from .quality import tri_metrics, quad_metrics, corner_angles

CATEGORIES = {
    "open_edge": ("TETRA-013", "Open boundary", "error"),
    "t_junction": ("TETRA-014", "Node on an unsplit edge", "error"),
    "self_intersection": ("TETRA-015", "Crossing faces", "error"),
    "overlap": ("TETRA-016", "Crossing bodies", "error"),
    "nonmanifold_edge": ("TETRA-017", "Edge used by more than two faces", "error"),
    "duplicate_node": ("TETRA-018", "Coincident unjoined nodes", "error"),
    "degenerate": ("TETRA-019", "Degenerate face", "error"),
    "duplicate_element": ("TETRA-020", "Repeated face", "error"),
    "poor_quad": ("TETRA-021", "Quad cannot be safely split", "error"),
    "empty": ("TETRA-022", "Empty body", "error"),
    "volume": ("TETRA-023", "No enclosed volume", "error"),
    "orientation": ("TETRA-024", "Inconsistent face orientation", "info"),
    "inward": ("TETRA-024", "Inward surface", "info"),
    "poor_surface": ("TETRA-025", "Poor surface quality", "info"),
    "pieces": (None, "Disconnected boundary pieces", "info"),
    "touch_unshared": (None, "Bodies touch without shared nodes", "info"),
}


@dataclass(frozen=True)
class SurfaceBody:
    name: str
    triangles: object = ()
    quads: object = ()
    element_ids: tuple = ()


@dataclass(frozen=True)
class IssueLocation:
    xyz: tuple[float, float, float]
    node_ids: tuple = ()
    element_ids: tuple = ()
    reason: str = ""


@dataclass(frozen=True)
class SurfaceIssue:
    kind: str
    bodies: tuple[str, ...]
    count: int
    locations: tuple[IssueLocation, ...] = ()
    details: dict = field(default_factory=dict)

    @property
    def severity(self):
        return CATEGORIES[self.kind][2]

    @property
    def blocking(self):
        # Empty/zero-volume are meaningful errors even with count == 0.
        return self.severity == "error"

    @property
    def display_count(self):
        if self.kind in {"orientation", "inward"}:
            return self.details.get("flipped_faces", self.count)
        return 1 if self.kind in {"empty", "volume"} else self.count

    @property
    def title(self):
        return CATEGORIES[self.kind][1]


@dataclass(frozen=True)
class DiagnosticReport:
    issues: tuple[SurfaceIssue, ...]
    fingerprint: str
    body_names: tuple[str, ...]
    complete: bool = True
    notes: tuple[str, ...] = ()
    admission_blockers: tuple[str, ...] = ()

    @property
    def ready(self):
        return self.complete and not self.admission_blockers and not any(issue.blocking for issue in self.issues)

    def for_body(self, name):
        return tuple(issue for issue in self.issues if name in issue.bodies)


class DiagnosticCancelled(RuntimeError):
    pass


def _check_cancel(cancel):
    if cancel is not None and cancel():
        raise DiagnosticCancelled("Surface diagnostic scan cancelled")


def _connectivity(value, width, node_count):
    raw = np.asarray(value)
    if raw.size == 0:
        return np.empty((0, width), np.int64)
    if raw.ndim != 2 or raw.shape[1] != width or raw.dtype.kind not in "iu":
        raise ValueError(f"Expected integer connectivity with {width} corners")
    if raw.min() < 0 or raw.max() >= node_count:
        raise ValueError("Surface connectivity references an absent node")
    return np.asarray(raw, np.int64)


def _groups(edges):
    """Connected edge components, without discarding any source edge."""
    neighbors = defaultdict(set)
    for a, b in edges:
        neighbors[a].add(b)
        neighbors[b].add(a)
    seen = set()
    for start in sorted(neighbors):
        if start in seen:
            continue
        pending = [start]
        component = set()
        while pending:
            node = pending.pop()
            if node in seen:
                continue
            seen.add(node)
            component.add(node)
            pending.extend(neighbors[node] - seen)
        yield component


def _intersection_point(left, right, points):
    """Representative point on the actual exact intersection, not AABB center."""
    a, b = [tuple(points[i] for i in row) for row in (left, right)]
    hits = set()
    for first, second in ((a, b), (b, a)):
        normal = exact._cross(exact._sub(second[1], second[0]), exact._sub(second[2], second[0]))
        for i in range(3):
            hits.update(exact._segment_triangle(first[i], first[(i + 1) % 3], second, normal))
    if not hits:
        return tuple(float(x) for x in a[0])
    return tuple(float(sum(p[i] for p in hits) / len(hits)) for i in range(3))


def _boundary_contact(left, right, points):
    """A shared geometric boundary is a junction/contact, not a crossing face."""
    triangles = [tuple(points[n] for n in row) for row in (left, right)]
    hits = set()
    for first, second in (triangles, triangles[::-1]):
        normal = exact._cross(exact._sub(second[1], second[0]), exact._sub(second[2], second[0]))
        for i in range(3):
            hits.update(exact._segment_triangle(first[i], first[(i + 1) % 3], second, normal))
    return bool(hits) and all(any(all(exact._on_segment(p, tri[i], tri[(i + 1) % 3]) for p in hits) for i in range(3)) for tri in triangles)


def _quad_split(points):
    """Prefer a shorter diagonal, then use the non-sliver alternative if needed."""
    choices = (((0, 1, 2), (0, 2, 3)), ((0, 1, 3), (1, 2, 3)))
    qualities = []
    warps = []
    for choice in choices:
        xyz = points[np.asarray(choice)]
        qualities.append(float(corner_angles(xyz).min()))
        normals = np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0])
        denominator = np.linalg.norm(normals[0]) * np.linalg.norm(normals[1])
        warps.append(180. if denominator == 0 else math.degrees(math.acos(float(np.clip(np.dot(*normals) / denominator, -1., 1.)))))
    diagonals = np.asarray((points[2] - points[0], points[3] - points[1]))
    diagonal_lengths = np.linalg.norm(diagonals, axis=1)
    selected = int(diagonal_lengths[1] < diagonal_lengths[0])
    if abs(diagonal_lengths[1] - diagonal_lengths[0]) <= .001 * max(diagonal_lengths):
        # An unoriented geometric key keeps a shared quad's diagonal identical
        # after cyclic reindexing/reversal. An irrational reference axis avoids
        # privileging one Cartesian projection of a spatial face.
        axis = np.asarray((1., math.sqrt(2.), math.pi))
        alignment = np.abs(diagonals @ axis) / np.maximum(diagonal_lengths, 1e-300)
        selected = int(alignment[1] > alignment[0])
        if alignment[0] == alignment[1]:
            pairs = [tuple(sorted((tuple(points[a]), tuple(points[b])))) for a, b in ((0, 2), (1, 3))]
            selected = int(pairs[1] < pairs[0])
    if qualities[selected] < 10 <= qualities[1 - selected]:
        selected = 1 - selected
    reasons = []
    if qualities[selected] < 10:
        reasons.append("split triangle angle below 10 degrees")
    if max(warps) > 15:
        reasons.append("split-normal warpage above 15 degrees")
    return choices[selected], tuple(reasons)


def _poor_reasons(xyz, width):
    metrics = tri_metrics(xyz) if width == 3 else quad_metrics(xyz)
    # Original tetra panel uses the Fail boundary, excludes Jacobians, and treats
    # equality as acceptable. These are not the broader Poor+Fail display bands.
    limits = [("min_angle", 10. if width == 3 else 30., -1), ("max_angle", 150., 1), ("aspect", 20., 1), ("skew", 60., 1)]
    if width == 4:
        limits += [("warpage", 30., 1), ("taper", .7, 1)]
    output = {}
    for name, threshold, direction in limits:
        values = metrics[name]
        failed = ~np.isfinite(values) | ((values - threshold) * direction > 0)
        for row in np.flatnonzero(failed):
            output.setdefault(int(row), name)
    return output


def collect_surface_diagnostics(points, bodies, *, node_ids=None,
                                cancel: Callable[[], bool] | None = None):
    """Return every discovered issue; inspection never mutates input arrays.

    Node indices are zero based; optional source identifiers remain in locations.
    Each body owns a TRI3/QUAD4 array and a matching combined element-id sequence.
    Memory admission uses available resources, without an arbitrary model cap.
    """
    xyz = np.asarray(points, np.float64)
    if xyz.size == 0:
        xyz = xyz.reshape(0, 3)
    if xyz.ndim != 2 or xyz.shape[1] != 3 or not np.isfinite(xyz).all():
        raise ValueError("Expected finite Nx3 surface coordinates")
    bodies = tuple(bodies)
    if not bodies:
        raise ValueError("At least one explicitly named body is required")
    names = tuple(b.name for b in bodies)
    if len(set(names)) != len(names) or any(not isinstance(n, str) or not n for n in names):
        raise ValueError("Body names must be nonempty and unique")
    node_ids = tuple(range(len(xyz))) if node_ids is None else tuple(node_ids)
    if len(node_ids) != len(xyz) or len(set(node_ids)) != len(node_ids):
        raise ValueError("One unique source identifier per node is required")
    arrays = [(_connectivity(b.triangles, 3, len(xyz)), _connectivity(b.quads, 4, len(xyz))) for b in bodies]
    count = sum(len(t) + len(q) for t, q in arrays)
    require_memory(len(xyz) * 768 + count * 2048, label="Surface diagnostic working set")
    digest = hashlib.sha256(xyz.tobytes())
    digest.update(repr(node_ids).encode())
    issues = []
    admission_blockers = []
    state = []
    work = 0
    def pulse():
        nonlocal work
        _check_cancel(cancel)
        work += 1
        if work % 256 == 0:
            require_memory(256 * 1024, label="Additional surface diagnostic records")
    # Geometrically identical endpoints are the same permitted contact for exact
    # crossing predicates, while topology still uses their distinct source IDs.
    coordinate_ids = {}
    geometric = []
    rational = {}
    for p in xyz:
        pulse()
        key = tuple(map(float, p))
        gid = coordinate_ids.setdefault(key, len(coordinate_ids))
        geometric.append(gid)
        if gid not in rational:
            rational[gid] = exact._fraction_point(key)

    def location(nodes=(), elements=(), reason="", position=None):
        chosen = sorted(set(nodes))
        center = np.mean(xyz[chosen], axis=0) if position is None else position
        return IssueLocation(tuple(map(float, center)), tuple(node_ids[i] for i in chosen), tuple(elements), reason)

    for body, (tri, quad) in zip(bodies, arrays):
        _check_cancel(cancel)
        cells = [tuple(map(int, row)) for row in tri] + [tuple(map(int, row)) for row in quad]
        ids = tuple(body.element_ids) if body.element_ids else tuple(range(1, len(cells) + 1))
        if len(ids) != len(cells) or len(set(ids)) != len(ids):
            raise ValueError("One unique source identifier per body element is required")
        digest.update(body.name.encode()); digest.update(tri.tobytes()); digest.update(quad.tobytes()); digest.update(repr(ids).encode())
        used = sorted({v for row in cells for v in row})
        info = {"body": body.name, "cells": cells, "ids": ids, "used": used, "facets": [], "owners": []}
        state.append(info)
        def emit(kind, amount, places=(), **details):
            issues.append(SurfaceIssue(kind, (body.name,), int(amount), tuple(places), details))
        if not cells:
            emit("empty", 0)
            continue
        edges = defaultdict(list)
        repeats = []
        first = {}
        for i, cell in enumerate(cells):
            pulse()
            canonical = tuple(sorted(cell))
            if canonical in first:
                repeats.append((first[canonical], i))
            else:
                first[canonical] = i
            for a, b in zip(cell, cell[1:] + cell[:1]):
                edges[tuple(sorted((a, b)))].append((i, 1 if a < b else -1))
        mean_edge = float(np.mean([np.linalg.norm(xyz[a] - xyz[b]) for a, b in edges]))
        scale = mean_edge if mean_edge > 0 else 1.
        if repeats:
            emit("duplicate_element", len(repeats), [location(cells[j], (ids[i], ids[j])) for i, j in repeats])
        from scipy.spatial import cKDTree
        tree = cKDTree(xyz[used])
        duplicates = []
        # Query one point at a time: dense coincidence does not allocate a global
        # pair matrix. All pairs are retained unless resource admission refuses.
        for i, node in enumerate(used):
            _check_cancel(cancel)
            for j in tree.query_ball_point(xyz[node], scale * 1e-4):
                if j > i:
                    pulse()
                    duplicates.append(location((node, used[j])))
        if duplicates:
            emit("duplicate_node", len(duplicates), duplicates)
        bad = set()
        poor_quad = {}
        for i, cell in enumerate(cells):
            pulse()
            splits, reasons = (((0, 1, 2),), ()) if len(cell) == 3 else _quad_split(xyz[list(cell)])
            if len(cell) == 4:
                if reasons:
                    poor_quad[i] = "; ".join(reasons)
            for local in splits:
                facet = tuple(cell[n] for n in local)
                p = xyz[list(facet)]
                doubled_area = np.linalg.norm(np.cross(p[1] - p[0], p[2] - p[0]))
                if len(set(facet)) < 3 or doubled_area <= 1e-12 * scale * scale:
                    bad.add(i)
                else:
                    info["facets"].append(tuple(geometric[n] for n in facet))
                    info["owners"].append(i)
        if bad:
            emit("degenerate", len(bad), [location(cells[i], (ids[i],)) for i in sorted(bad)])
        if poor_quad:
            emit("poor_quad", len(poor_quad), [location(cells[i], (ids[i],), reason) for i, reason in poor_quad.items()])
        for kind, selected in (("open_edge", [e for e, uses in edges.items() if len(uses) == 1]), ("nonmanifold_edge", [e for e, uses in edges.items() if len(uses) > 2])):
            if selected:
                emit(kind, len(selected), [location(component) for component in _groups(selected)], edge_node_ids=tuple(tuple(node_ids[n] for n in e) for e in selected))
        junctions = []; junction_targets = []
        for a, b in edges:
            _check_cancel(cancel)
            vector = xyz[b] - xyz[a]; squared = float(np.dot(vector, vector))
            if squared == 0:
                continue
            midpoint = (xyz[a] + xyz[b]) * .5
            for local in tree.query_ball_point(midpoint, math.sqrt(squared) * .5 + scale * 1e-9):
                pulse()
                node = used[local]
                if node in (a, b):
                    continue
                fraction = float(np.dot(xyz[node] - xyz[a], vector) / squared)
                if 1e-6 < fraction < 1 - 1e-6 and np.linalg.norm(xyz[node] - (xyz[a] + fraction * vector)) <= scale * 1e-9:
                    owners = tuple(ids[i] for i, _ in edges[(a, b)])
                    junctions.append(location((node, a, b), owners, position=xyz[node]))
                    junction_targets.append({'node': node_ids[node], 'edge': (node_ids[a], node_ids[b]),
                                             'owners': owners, 'owner_widths': tuple(len(cells[i]) for i, _ in edges[(a, b)])})
        if junctions:
            emit("t_junction", len(junctions), junctions, repair_targets=tuple(junction_targets))
        # Orientation is reported separately from topology and never repairs the
        # source. Conflicting edge count differs from the number of flipped faces.
        adjacency = defaultdict(list)
        conflicts = []
        for edge, uses in edges.items():
            if len(uses) == 2:
                (i, sign), (j, other) = uses
                relation = -sign * other
                adjacency[i].append((j, relation)); adjacency[j].append((i, relation))
                if relation == -1:
                    conflicts.append(edge)
        direction = {}; components = []; orientable = True
        for seed in range(len(cells)):
            if seed in direction:
                continue
            direction[seed] = 1; component = []; queue = deque([seed])
            while queue:
                pulse()
                current = queue.popleft(); component.append(current)
                for other, relation in adjacency[current]:
                    wanted = direction[current] * relation
                    if other in direction and direction[other] != wanted:
                        orientable = False
                    elif other not in direction:
                        direction[other] = wanted; queue.append(other)
            components.append(component)
        closed = all(len(uses) == 2 for uses in edges.values()) and not bad
        if len(components) > 1 and closed:
            emit("pieces", len(components), [location({n for i in component for n in cells[i]}, [ids[i] for i in component]) for component in components])
        if not orientable:
            admission_blockers.append(f"{body.name}: contradictory orientation constraints; automatic winding repair is unavailable.")
        flipped = set(); volumes = []
        if closed and orientable:
            from .netgen_fill import _inside_shell
            owner_component = {owner: index for index, component in enumerate(components) for owner in component}
            component_facets = [[] for _ in components]
            for facet, owner in zip(info["facets"], info["owners"]):
                component_facets[owner_component[owner]].append(facet if direction[owner] == 1 else facet[::-1])
            component_bounds = []
            spatial = np.asarray(list(coordinate_ids), float)
            for component, oriented in zip(components, component_facets):
                pulse()
                origin = rational[oriented[0][0]] if oriented else (0, 0, 0)
                volume = sum(exact._dot(exact._sub(rational[a], origin), exact._cross(exact._sub(rational[b], origin), exact._sub(rational[c], origin))) for a, b, c in oriented) / 6
                volumes.append(float(volume))
                vertices = spatial[np.unique(np.asarray(oriented, np.int64))]
                component_bounds.append((tuple(vertices.min(axis=0)), tuple(vertices.max(axis=0))))
            depths = [0] * len(components)
            for first_component, second_component in exact._aabb_pairs(component_bounds):
                pulse()
                for inner, outer in ((first_component, second_component), (second_component, first_component)):
                    lo, hi = component_bounds[inner]; outer_lo, outer_hi = component_bounds[outer]
                    if all(outer_lo[k] <= lo[k] and hi[k] <= outer_hi[k] for k in range(3)):
                        probe = spatial[component_facets[inner][0][0]]
                        try:
                            depths[inner] += int(_inside_shell(probe, spatial, np.asarray(component_facets[outer], np.int64)))
                        except ValueError:
                            orientable = False
                            admission_blockers.append(f"{body.name}: touching closed components do not establish a unique cavity orientation; winding repair is unavailable.")
            if orientable:
                for component, volume, depth in zip(components, volumes, depths):
                    expected_sign = (-1 if volume < 0 else 1) * (-1 if depth % 2 else 1)
                    flipped.update(i for i in component if direction[i] * expected_sign == -1)
            enclosed = sum(abs(volume) * (-1 if depth % 2 else 1) for volume, depth in zip(volumes, depths))
            if not volumes or enclosed <= 0:
                emit("volume", 0)
        if conflicts:
            emit("orientation", len(conflicts), [location(cells[i], (ids[i],)) for i in sorted(flipped)], flipped_faces=len(flipped), flipped_element_ids=tuple(ids[i] for i in sorted(flipped)), repairable=bool(closed and orientable))
        elif flipped and len(flipped) == len(cells):
            emit("inward", len(flipped), (), flipped_faces=len(flipped), flipped_element_ids=tuple(ids[i] for i in sorted(flipped)), repairable=bool(closed and orientable))
        poor = {}
        for array, offset, width in ((tri, 0, 3), (quad, len(tri), 4)):
            if len(array):
                poor.update({i + offset: reason for i, reason in _poor_reasons(xyz[array], width).items() if i + offset not in poor_quad and i + offset not in bad})
        if poor:
            emit("poor_surface", len(poor), [location(cells[i], (ids[i],), reason) for i, reason in poor.items()])

    # One global broad-phase also collects between-body crossings, retaining
    # source-element pair counts when a quad has two triangles.
    facets = []; owners = []; bounds = []
    for body_index, info in enumerate(state):
        for facet, owner in zip(info["facets"], info["owners"]):
            pulse()
            facets.append(facet); owners.append((body_index, owner))
            p = np.array([[float(v) for v in rational[n]] for n in facet])
            bounds.append((tuple(p.min(axis=0)), tuple(p.max(axis=0))))
    crossings = defaultdict(dict)
    separation = None
    if facets:
        try:
            from .native.surface import SeparationFilter
            separation = SeparationFilter(list(coordinate_ids), facets)
        except (ImportError, RuntimeError, AttributeError, OSError):
            separation = None
    pairs = iter(exact._aabb_pairs(bounds))
    for batch in iter(lambda: list(islice(pairs, 1024)), []):
        pulse()
        separated = separation(batch) if separation is not None else (False,) * len(batch)
        for (a, b), disjoint in zip(batch, separated):
            if disjoint:
                continue
            pulse()
            ba, ea = owners[a]; bb, eb = owners[b]
            if ba == bb and (ea == eb or set(facets[a]) == set(facets[b])):
                continue
            left, right = facets[a], facets[b]
            if ba != bb:
                normal = exact._cross(exact._sub(rational[left[1]], rational[left[0]]), exact._sub(rational[left[2]], rational[left[0]]))
                if all(exact._dot(normal, exact._sub(rational[n], rational[left[0]])) == 0 for n in right):
                    continue  # Coplanar contact does not establish crossing bodies.
            if exact._intersects_beyond_shared(left, right, rational) and not _boundary_contact(left, right, rational):
                key = (ba, bb) if ba <= bb else (bb, ba)
                pair = tuple(sorted((ea, eb))) if ba == bb else (ea, eb) if ba < bb else (eb, ea)
                crossings[key].setdefault(pair, _intersection_point(left, right, rational))
    for (a, b), pairs in sorted(crossings.items()):
        kind = "self_intersection" if a == b else "overlap"
        places = tuple(IssueLocation(position, (), (state[a]["ids"][i], state[b]["ids"][j])) for (i, j), position in pairs.items())
        issues.append(SurfaceIssue(kind, (names[a],) if a == b else (names[a], names[b]), len(pairs), places))
    for a, b in combinations(range(len(state)), 2):
        _check_cancel(cancel)
        left, right = state[a]["used"], state[b]["used"]
        if not left or not right:
            continue
        # Exact coincident contacts remain information, never an automatic weld.
        right_at = defaultdict(list)
        for node in right:
            right_at[geometric[node]].append(node)
        contacts = []
        for node in left:
            for other in right_at.get(geometric[node], ()):
                pulse()
                if node != other:
                    contacts.append(location((node, other)))
        if contacts:
            issues.append(SurfaceIssue("touch_unshared", (names[a], names[b]), len(contacts), tuple(contacts)))
    notes = ("Diagnostic readiness does not bypass fill admission or post-generation audits.",
             "Near-contact tolerances and equal-diagonal tie parity remain under comparison.")
    return DiagnosticReport(tuple(issues), digest.hexdigest(), names, notes=notes, admission_blockers=tuple(admission_blockers))
