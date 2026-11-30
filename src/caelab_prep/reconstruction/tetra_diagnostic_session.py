"""Capture exact native identities and apply explicit surface diagnostic repairs."""
from __future__ import annotations
from collections import defaultdict
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
import numpy as np
from .tetra_diagnostics import SurfaceBody, _quad_split

TRI = {"triangle", "triangle3", "tri3", "triangle 3"}
QUAD = {"quad", "quad4", "shell4", "quadrilateral 4"}


def part_identity(cell):
    reference = cell.get("part_ref", (cell.get("resource_id"), f"/PART/{cell.get('part_id')}"))
    if isinstance(reference, Mapping):
        resource, scope = reference.get("resource_id"), reference.get("native_scope")
    elif isinstance(reference, (tuple, list)) and len(reference) == 2:
        resource, scope = reference
    else:
        resource, scope = getattr(reference, "resource_id", None), getattr(reference, "native_scope", None)
    words = str(scope).upper().split("/")
    if isinstance(resource, str) and len(words) in (3, 4) and words[:2] == ["", "PART"] and words[2].isdigit():
        return resource, f"/PART/{int(words[2])}"
    return None


def element_key(cell):
    return (cell["resource_id"], int(cell["id"]), cell.get("formulation"))


def element_reference(key):
    return {"resource_id": key[0], "entity_kind": "element", "local_id": key[1], "formulation": key[2]}


def select_surface_cells(view, *, part=None, selection=None):
    cells = list(view["cells"])
    if part is not None:
        cells = [c for c in cells if part_identity(c) == part]
    if selection is not None:
        if selection.get("kind") != "element":
            raise ValueError("Select source shell elements first")
        refs = selection.get("refs", ())
        if refs:
            wanted = {(r["resource_id"], int(r.get("local_id", r.get("id"))), r.get("formulation")) for r in refs}
            cells = [c for c in cells if element_key(c) in wanted or (*element_key(c)[:2], None) in wanted]
            for resource, identifier, family in wanted:
                matches = [c for c in cells if c["resource_id"] == resource and c["id"] == identifier and (family is None or c.get("formulation") == family)]
                if len(matches) != 1:
                    raise ValueError("Selected element identity is missing or ambiguous; include its native family")
        else:
            wanted = set(selection.get("ids", ()))
            cells = [c for c in cells if c["id"] in wanted]
            by_id = defaultdict(list)
            for cell in cells:
                by_id[cell["id"]].append(cell)
            if any(len(by_id[identifier]) != 1 for identifier in wanted):
                raise ValueError("Each selected numeric element ID must resolve exactly once; select its exact resource and native family")
    if not cells:
        raise ValueError("Choose a shell part or select source shell elements first")
    if any(c["type"].lower() not in TRI | QUAD for c in cells):
        raise ValueError("Source includes non-shell or higher-order elements; choose linear shells")
    if len({element_key(c) for c in cells}) != len(cells):
        raise ValueError("Source contains repeated native element identities")
    return cells


@dataclass(frozen=True)
class SurfaceSnapshot:
    stamp: tuple
    points: np.ndarray
    bodies: tuple[SurfaceBody, ...]
    node_keys: tuple
    view: dict
    source: tuple
    source_signature: tuple
    materials: dict = field(default_factory=dict)
    time_unit: str = ""
    timestep_unavailable: str = ""
    source_tokens: object = None

    def fill_boundary(self):
        """Combine explicitly shared interfaces, preserving each body bit."""
        if len(self.bodies) > 64:
            raise ValueError("The selected fill backend represents at most 64 bodies per job; the complete diagnostics are retained")
        faces, masks, at = [], [], {}
        for body_index, body in enumerate(self.bodies):
            rows = [tuple(map(int, t)) for t in body.triangles]
            for q in body.quads:
                halves, _ = _quad_split(self.points[q])
                rows.extend(tuple(int(q[i]) for i in half) for half in halves)
            for face in rows:
                key = tuple(sorted(face))
                if key not in at:
                    at[key] = len(faces); faces.append(face); masks.append(0)
                masks[at[key]] |= 1 << body_index
        return np.asarray(faces, np.int32).reshape(-1, 3), np.asarray(masks, np.uint64)


def capture_surface(session, *, part=None, selection=None, source_signature=()):
    with session._lock:
        view = session.mesh_view()
        invalid = [d for d in session.diagnostics() if d.get("unresolved_include") or d.get("code") in {
            "node_display_parse", "element_display_parse", "missing_display_nodes", "display_transform_not_applied"}]
        if invalid:
            raise ValueError("Cannot check an incomplete native surface: " + "; ".join(str(d.get("code", "include")) + ": " + str(d.get("message", "unresolved source")) for d in invalid))
        cells = select_surface_cells(view, part=part, selection=selection)
        used = sorted({int(n) for cell in cells for n in cell["nodes"]})
        raw_counts = session._raw_node_counts()
        if any(raw_counts.get(n, 0) != 1 or len(view["node_resources"].get(n, ())) != 1 for n in used):
            raise ValueError("Source nodes must have exactly one native definition, including repeated rows within one file")
        lookup = dict(zip(view["node_ids"], view["points"]))
        points = np.asarray([lookup[n] for n in used], float)
        index = {n: i for i, n in enumerate(used)}
        groups = defaultdict(list)
        for cell in cells:
            groups[part_identity(cell) or (cell["resource_id"], None)].append(cell)
        bodies = []
        all_tri, all_quad = [], []
        for (resource, pid), group in sorted(groups.items(), key=lambda value: str(value[0])):
            tri, quad, tri_ids, quad_ids = [], [], [], []
            for cell in group:
                row = [index[n] for n in cell["nodes"]]
                # Native triangular SHELL representations are normalized before
                # geometric checking, while exact family/source identity remains.
                if len(row) == 4 and row[3] == row[2]:
                    row = row[:3]
                if len(row) == 3:
                    tri.append(row); tri_ids.append(element_key(cell))
                elif len(row) == 4:
                    quad.append(row); quad_ids.append(element_key(cell))
                else:
                    raise ValueError("Only linear three/four-node shells can be checked")
            ta = np.asarray(tri, np.int32).reshape(-1, 3); qa = np.asarray(quad, np.int32).reshape(-1, 4)
            ta.setflags(write=False); qa.setflags(write=False)
            bodies.append(SurfaceBody(f"Part {str(pid).rsplit('/', 1)[-1] if pid is not None else 'unassigned'} · {resource}", ta, qa, tuple(tri_ids + quad_ids)))
            all_tri.extend(tri); all_quad.extend(quad)
        material_rows = {}; time_unit = ""; unavailable = ""
        try:
            if not session._model_resource(None).unit_context()["global"]:
                raise ValueError("Source units are not declared")
            from .quality import capture_quality
            quality = capture_quality(session, dimension=2)
            time_unit = quality.units.time_name
            for cell in cells:
                material_rows[element_key(cell)] = deepcopy(quality.materials.get(cell.get("part_id"), {}))
        except Exception as exc:
            unavailable = str(exc)
        points.setflags(write=False)
        state = session.describe()
        filtered = {**view, "cells": tuple(cells)}  # Projection records and nested arrays are immutable snapshots.
        return SurfaceSnapshot((state["document_id"], state["revision"], state["document_epoch"]), points, tuple(bodies),
            tuple((view["node_resources"][n][0], n) for n in used), filtered,
            (points, np.asarray(all_tri, np.int32).reshape(-1, 3), np.asarray(all_quad, np.int32).reshape(-1, 4), used), tuple(source_signature), material_rows, time_unit, unavailable, session.document.tokens())


def apply_orientation_repair(session, snapshot, issue):
    if issue.kind not in {"orientation", "inward"} or not issue.details.get("repairable"):
        raise ValueError("Only a proven closed, consistently orientable body's winding can be repaired")
    keys = issue.details.get("flipped_element_ids", ())
    if not keys:
        raise ValueError("No source winding changes are required")
    with session._lock:
        state = session.describe()
        current = (state["document_id"], state["revision"], state["document_epoch"])
        if current != snapshot.stamp or session.document.tokens() != snapshot.source_tokens:
            raise ValueError("The source changed; recheck before repairing orientation")
        from .shell_session import ShellEdit
        editor = ShellEdit(session)
        candidate = editor.prepare_normals([element_reference(key) for key in keys], propagate=False)
        return editor.commit(candidate)


def _check_snapshot(session, snapshot):
    state = session.describe()
    current = (state['document_id'], state['revision'], state['document_epoch'])
    if current != snapshot.stamp or session.document.tokens() != snapshot.source_tokens:
        raise ValueError('The source changed; recheck before repairing topology')


def split_target(snapshot, issue, index):
    """Return an exact current source key and optional node-on-edge contract."""
    if issue is None or issue.kind not in {'poor_quad', 't_junction'}:
        raise ValueError('Select a poor quad or a node-on-edge location first')
    if type(index) is not int or not 0 <= index < len(issue.locations):
        raise ValueError('Select one recorded repair location')
    keys = issue.locations[index].element_ids
    junction = None
    if issue.kind == 't_junction':
        targets = issue.details.get('repair_targets', ())
        if len(targets) != len(issue.locations):
            raise ValueError('Recheck to recover the exact node and edge identities')
        junction = targets[index]
        keys = junction['owners']
    if len(keys) != 1:
        raise ValueError('This edge does not have exactly one source owner; repair the shared/nonmanifold topology explicitly')
    key = tuple(keys[0])
    body = next((body for body in snapshot.bodies if body.name in issue.bodies and key in body.element_ids), None)
    if body is None:
        raise ValueError('The repair target is not in the inspected body')
    rows = [*body.triangles, *body.quads]
    row = rows[body.element_ids.index(key)]
    return key, tuple(map(int, row)), junction


def prepare_topology_repair(session, snapshot, issue, index, *, at_node=False):
    """Prepare a single explicit split through the native shell transaction."""
    from .shell_session import ShellEdit, ShellRecord
    from .shell_editing import triangle_min_angle
    with session._lock:
        _check_snapshot(session, snapshot)
        key, row, junction = split_target(snapshot, issue, index)
        editor = ShellEdit(session)
        record = editor._selected([element_reference(key)])[0]
        if not at_node:
            if len(row) != 4:
                raise ValueError('The current source element is not a quad; use Split at node')
            halves, _ = _quad_split(snapshot.points[np.asarray(row)])
            diagonal = '02' if set(halves[0]) & set(halves[1]) == {0, 2} else '13'
            candidate = editor.prepare_split([element_reference(key)], diagonal=diagonal)
            candidate.operation = 'Split diagnostic quad'
        else:
            if junction is None:
                raise ValueError('Select a node-on-edge diagnostic first')
            if len(row) != 3:
                raise ValueError('The edge owner is a quad. Split the quad first, then recheck and Split at node')
            node = tuple(junction['node']); edge = tuple(tuple(n) for n in junction['edge'])
            if node not in snapshot.node_keys or any(n not in snapshot.node_keys for n in edge):
                raise ValueError('The diagnostic node or edge source is missing')
            node_id = int(node[1]); a, b = (int(n[1]) for n in edge)
            if a == b or a not in record.nodes or b not in record.nodes or node_id in record.nodes:
                raise ValueError('The selected source triangle no longer owns the unsplit edge')
            if editor.node_owners.get(node_id) != (node[0],):
                raise ValueError('The inserted node has an ambiguous native definition')
            xyz = np.asarray([editor.points[n] for n in (a, b, node_id)])
            edge_vector = xyz[1] - xyz[0]; squared = float(edge_vector @ edge_vector)
            fraction = float((xyz[2] - xyz[0]) @ edge_vector / squared) if squared else 0.
            tolerance = max(float(np.linalg.norm(snapshot.points.max(axis=0) - snapshot.points.min(axis=0))), np.sqrt(squared)) * 1e-9
            if not 1e-6 < fraction < 1 - 1e-6 or np.linalg.norm(xyz[2] - (xyz[0] + fraction * edge_vector)) > tolerance:
                raise ValueError('The diagnostic node is no longer in the source edge interior')
            children = [tuple(node_id if n == endpoint else n for n in record.nodes) for endpoint in (b, a)]
            for child in children:
                if triangle_min_angle(np.asarray([editor.points[n] for n in child]), np.asarray([[0, 1, 2]]))[0] <= 1e-10:
                    raise ValueError('The selected node creates a degenerate triangle')
            ids = editor._new_ids(2, [editor._key(record)])
            # A native SHELL triangle uses its repeated final node. The common
            # writer intentionally receives its actual family-sized row.
            added = [ShellRecord(eid, record.family,
                        child + child[-1:] if record.family in {'SHELL', 'SH4N', 'QUAD'} else child,
                        record.part, record.resource_id, '', -1, record.suffix)
                     for eid, child in zip(ids, children)]
            candidate = editor._prepare('Split diagnostic triangle at node', removed=[record], added=added,
                                        mapping={editor._key(record): ids})
        return editor, candidate, key


def apply_topology_repair(session, snapshot, issue, index, *, at_node=False):
    with session._lock:
        editor, candidate, key = prepare_topology_repair(session, snapshot, issue, index, at_node=at_node)
        if candidate.blocked:
            raise ValueError('Split blocked by native dependencies: ' + '; '.join(
                str(item.get('keyword', item.get('resource_id', 'source'))) + ': ' + str(item.get('reason', item))
                for item in candidate.blocked))
        result = editor.commit(candidate)
        result['source_element'] = key
        return result


def surface_timesteps(snapshot, cancel=None):
    """Resolved native material estimates only; never use quality-panel fallback."""
    from .quality import shell_speed, tri_length, quad_length
    from .tetra_diagnostics import _check_cancel
    output = {}
    for body in snapshot.bodies:
        _check_cancel(cancel)
        if snapshot.timestep_unavailable:
            output[body.name] = "Timestep unavailable: " + snapshot.timestep_unavailable
            continue
        samples = []; missing = []; estimated_laws = set()
        cells = [*body.triangles, *body.quads]
        for row, key in zip(cells, body.element_ids):
            _check_cancel(cancel)
            material = snapshot.materials.get(key, {})
            if material.get("source") != "part" or material.get("void"):
                missing.append(material.get("note", "unresolved native material"))
                continue
            try:
                speed, confirmed = shell_speed(material["law"], material["rho"], material["E"], material["nu"])
                xyz = snapshot.points[np.asarray(row)][None]
                length = (tri_length if len(row) == 3 else quad_length)(xyz)[0]
                samples.append(float(length / speed))
                if not confirmed:
                    estimated_laws.add(material.get("law"))
            except (KeyError, ValueError, TypeError) as exc:
                missing.append(str(exc))
        if missing:
            output[body.name] = f"Smallest timestep unavailable: {len(missing)} face(s) have unresolved material data. {missing[0]}"
        elif samples:
            qualifier = " Additional law approximation: " + ", ".join(map(str, sorted(estimated_laws, key=str))) if estimated_laws else ""
            output[body.name] = f"Estimated smallest surface timestep: {min(samples):.8g} {snapshot.time_unit}. Resolved native material; surface length / wave speed, before volume meshing." + qualifier
        else:
            output[body.name] = "Smallest timestep unavailable: no surface faces."
    return output
