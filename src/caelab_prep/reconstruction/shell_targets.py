"""Read native contact surfaces without changing their directional membership.

Explicit segments need not coincide with an element face. Their node geometry
is returned even when no whole-element selection can represent the surface.
"""

from __future__ import annotations

from collections import defaultdict
import re

import numpy as np

from ..cae_core import PrepError, SelectionRef
from ..application.contracts import ObjectRef


def _fail(message, **details):
    raise PrepError("invalid_surface", message, details)


def _members(resource, card):
    lines = resource.render().decode("latin1").splitlines()
    result = []
    for index in card.data[1:]:
        line = lines[index]
        if line[100:].strip():
            _fail("A surface/group list exceeds ten native ID fields.", card_id=card.id)
        for start in range(0, min(len(line), 100), 10):
            text = line[start : start + 10].strip()
            if text:
                if not re.fullmatch(r"[+-]?\d+", text):
                    _fail(
                        "A surface/group member is not a fixed-width integer.",
                        card_id=card.id,
                    )
                if int(text):
                    result.append(int(text))
    return result


def _face(nodes, *, allow_edge=False):
    nodes = tuple(nodes)
    if len(nodes) == 4 and nodes[2] == nodes[3]:
        nodes = nodes[:3]
    if (
        len(nodes) not in ((2, 3, 4) if allow_edge else (3, 4))
        or len(set(nodes)) != len(nodes)
        or min(nodes) <= 0
    ):
        _fail("A segment needs distinct positive nodes in a supported 2D/3D format.")
    return nodes


def _reverse(nodes):
    return (nodes[0], *nodes[:0:-1])


def resolve_surface(session, card_id):
    """Return checked segments, exact element refs and uniquely owned node refs.

    ``kind`` is ``element`` only when every segment corresponds uniquely to a
    whole shell/2D element. Otherwise it is ``node``; ``segments`` still carries
    the complete directional surface for a polygon overlay. No parent volume
    is selected merely because one of its faces belongs to the contact.
    """
    with session._lock:
        if card_id in session._relations_resource().snapshot()["stale_targets"]:
            raise PrepError(
                "stale_mesh_target",
                "Reconnect this surface before resolving its targets.",
            )
        resource, card, identity = session._unique_card(card_id, "SURF")
        words = card.keyword.upper().strip("/").split("/")
        if (
            len(words) not in (3, 4)
            or not words[2].isdecimal()
            or (len(words) == 4 and not words[3].isdecimal())
        ):
            _fail(
                "The surface ID and optional unit ID must be explicit.", card_id=card_id
            )
        view = session.mesh_view()
        points = {
            int(n): np.asarray(p, dtype=float)
            for n, p in zip(view["node_ids"], view["points"])
        }
        owners = view["node_resources"]
        cells = view["cells"]
        shell_cells = [
            c
            for c in cells
            if c.get("formulation") in ("SHELL", "SH4N", "SH3N", "QUAD", "TRIA")
        ]
        segments = []
        source_refs = []
        if words[1] == "SEG":
            lines = resource.render().decode("latin1").splitlines()
            for line_number in card.data[1:]:
                line = lines[line_number]
                if not line.strip():
                    continue
                try:
                    values = [
                        int(line[start : start + 10].strip() or "0")
                        for start in range(0, 50, 10)
                    ]
                except ValueError:
                    _fail(
                        "An explicit segment row is not fixed-width integer data.",
                        card_id=card_id,
                        line=line_number,
                    )
                sid, *nodes = values
                if sid < 0:
                    _fail(
                        "A segment ID must be nonnegative when supplied.",
                        card_id=card_id,
                    )
                while nodes and nodes[-1] == 0:
                    nodes.pop()
                # Segment IDs are optional. The public format also permits
                # pasted shell rows, whose angle/thickness columns are unused.
                segments.append(_face(nodes, allow_edge=True))
        elif words[1] == "PART":
            for part_id in _members(resource, card):
                matches = session._native_matches("PART", abs(part_id))
                if len(matches) != 1:
                    _fail("The surface PART is missing or ambiguous.", part_id=part_id)
                match = matches[0]
                try:
                    complete = session._part_cells(ObjectRef(session.document.id,
                        match['resource_id'], match['id'], 'rad-card', match['keyword']))
                except PrepError as exc:
                    if exc.code == 'invalid_deck':
                        raise PrepError('incompatible_surface', str(exc), exc.details) from exc
                    raise
                members = [
                    c
                    for c in complete
                    if c.get("part_id") == abs(part_id)
                    and c.get("type") not in ("line", "vertex")
                ]
                if not members or any(c not in shell_cells for c in members):
                    raise PrepError(
                        "incompatible_surface",
                        "This plain PART surface needs nonempty shell/2D elements; volume skin requires ALL or EXT.",
                        {"part_id": part_id},
                    )
                for cell in members:
                    face = _face(cell["nodes"])
                    segments.append(face if part_id > 0 else _reverse(face))
                    source_refs.append(session._element_selection_ref(cell))
        elif words[1] in ("GRSHEL", "GRSH3N"):
            group_family = words[1]
            member_family = "SHEL" if group_family == "GRSHEL" else "SH3N"
            allowed = {"SHELL", "SH4N"} if group_family == "GRSHEL" else {"SH3N"}
            for signed_id in _members(resource, card):
                matches = [
                    item
                    for item in session.list_cards()
                    if item["keyword"].strip("/").upper().split("/")[:3]
                    == [group_family, member_family, str(abs(signed_id))]
                ]
                if len(matches) != 1:
                    _fail(
                        "The surface group needs one explicit native member list.",
                        group_family=group_family,
                        group_id=abs(signed_id),
                    )
                owner = session._find_card(matches[0]["id"])
                group = owner.card(matches[0]["id"])
                members = set()
                for value in _members(owner, group):
                    if value > 0:
                        members.add(value)
                    else:
                        members.discard(-value)
                for eid in sorted(members):
                    choices = [
                        c
                        for c in shell_cells
                        if c["id"] == eid and c.get("formulation") in allowed
                    ]
                    if len(choices) != 1:
                        _fail(
                            "A surface group element is missing or ambiguous in its native family.",
                            element_id=eid,
                            group_family=group_family,
                        )
                    face = _face(choices[0]["nodes"])
                    segments.append(face if signed_id > 0 else _reverse(face))
                    source_refs.append(session._element_selection_ref(choices[0]))
        else:
            raise PrepError(
                "unsupported_surface",
                "This native surface selector has no resolver yet.",
                {"keyword": card.keyword},
            )
        node_ids = tuple(dict.fromkeys(n for face in segments for n in face))
        element_nodes = {
            n
            for cell in cells
            if cell.get("type") not in ("line", "vertex")
            for n in cell["nodes"]
        }
        for n in node_ids:
            if (
                n not in points
                or len(owners.get(n, ())) != 1
                or not np.all(np.isfinite(points[n]))
            ):
                _fail("A surface node is missing, ambiguous or nonfinite.", node_id=n)
            if n not in element_nodes:
                _fail(
                    "A surface node must belong to a shell or volume/2D element.",
                    node_id=n,
                )
        for face in segments:
            xyz = np.asarray([points[n] for n in face])
            scale = max(np.linalg.norm(xyz[1:] - xyz[0], axis=1), default=0)
            areas = [
                np.linalg.norm(np.cross(xyz[i] - xyz[0], xyz[i + 1] - xyz[0]))
                for i in range(1, len(face) - 1)
            ]
            if not scale or any(a <= 1e-14 * scale * scale for a in areas):
                _fail("A contact segment has zero geometric area.", nodes=face)
        node_refs = tuple(SelectionRef(owners[n][0], "node", n) for n in node_ids)
        if words[1] == "SEG":
            by_nodes = defaultdict(list)
            for cell in shell_cells:
                by_nodes[frozenset(_face(cell["nodes"]))].append(cell)
            source_refs = []
            for face in segments:
                choices = by_nodes[frozenset(face)]
                if len(choices) != 1:
                    source_refs = []
                    break
                source_refs.append(session._element_selection_ref(choices[0]))
        element_refs = tuple(dict.fromkeys(source_refs))
        kind = "element" if element_refs else "node"
        return {
            "native_id": identity[1],
            "card_id": card_id,
            "resource_id": resource.id,
            "segments": tuple(segments),
            "node_refs": node_refs,
            "element_refs": element_refs,
            "kind": kind,
            "refs": element_refs if element_refs else node_refs,
            "points": {n: tuple(map(float, points[n])) for n in node_ids},
        }
