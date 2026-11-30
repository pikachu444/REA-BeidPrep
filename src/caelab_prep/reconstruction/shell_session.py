"""Native shell topology candidates and atomic, source-preserving application."""

from __future__ import annotations

from collections import defaultdict
from copy import copy, deepcopy
from dataclasses import dataclass, field
import re
import numpy as np

from ..cae_core import PrepError, SelectionRef
from ..radioss.modeling import integer, real
from .adoption import NativeIdAllocator, PROPERTY_FAMILIES_BY_DIMENSION
from .cards.document import CardDocument
from .cards.model import CardError
from .cards.registry import CardRegistry
from .cards.session import declared_version, is_readonly
from .shell_editing import (
    combine_triangles,
    split_quads,
    consistent_normals,
    fill_paths,
    mesh_gap,
    expand_edge_path,
    triangle_min_angle,
)

SHELLS = {"SH3N": 3, "TRIA": 3, "SHELL": 4, "SH4N": 4, "QUAD": 4}
LIST_GROUPS = {
    "GRSH3N/SH3N",
    "GRSHEL/SHEL",
    "GRQUAD/QUAD",
    "GRTRIA/TRIA",
    "GRNOD/NODE",
    "GRBEAM/BEAM",
    "GRBRIC/BRIC",
    "GRTRUS/TRUS",
    "GRPART/PART",
    "SURF/PART",
}


def _stamp(session):
    return (
        session.document.id,
        session.document.revision,
        session._document_epoch,
        session.document.tokens(),
    )


def _ids(values, label):
    out = tuple(values)
    if (
        not out
        or any(type(v) is not int or v <= 0 for v in out)
        or len(set(out)) != len(out)
    ):
        raise PrepError("invalid_selection", f"Choose distinct positive {label} IDs.")
    return out


@dataclass(frozen=True)
class ShellRecord:
    id: int
    family: str
    nodes: tuple[int, ...]
    part: int
    resource_id: str
    card_id: str
    line: int
    suffix: str = ""


@dataclass
class ShellCandidate:
    stamp: tuple
    operation: str
    points: dict
    cells: dict
    removed_ids: tuple = ()
    new_ids: tuple = ()
    mapping: dict = field(default_factory=dict)
    diagnostics: list = field(default_factory=list)
    blocked: list = field(default_factory=list)
    _states: dict = field(default_factory=dict, repr=False)
    ended: bool = False
    geometry_info: dict = field(default_factory=dict)

    @property
    def admissible(self):
        return not self.blocked and not self.ended

    def cancel(self):
        self.ended = True


class ShellEdit:
    """One document baseline, explicit previews, one Undo for all affected files.

    This adapter does not impose the older LAW1-only mesh-edit snapshot profile.
    Family-changing dependencies that lack a proved native conversion are
    reported as blockers, never silently discarded or written dangling.
    """

    def __init__(self, session):
        self.session = session
        with session._lock:
            session._check_model_edit(None, None)
            if session._relations_resource().snapshot()["stale_targets"]:
                raise PrepError(
                    "stale_mesh_targets",
                    "Resolve stale mesh targets before changing shell topology.",
                )
            self.stamp = _stamp(session)
            self.resources = {r.id: r for r in session._deck_resources()}
            self.lines = {
                r.id: r.render().decode("latin1").splitlines(keepends=True)
                for r in self.resources.values()
            }
            view = session.mesh_view()
            self.points = {
                int(n): tuple(map(float, p))
                for n, p in zip(view["node_ids"], view["points"])
            }
            self.node_owners = {
                int(n): tuple(owners) for n, owners in view["node_resources"].items()
            }
            self.records = {}
            variants = defaultdict(list)
            self.all_cells = tuple(view["cells"])
            self.extra_references = []
            for resource in self.resources.values():
                for card in resource.cards:
                    words = card.keyword.upper().strip("/").split("/")
                    family = words[0]
                    if family not in SHELLS:
                        continue
                    if len(words) != 2 or not words[1].isdecimal():
                        raise PrepError(
                            "unsupported_shell_scope",
                            "Shell card part and unit scope must be explicit and unambiguous.",
                        )
                    arity = SHELLS[family]
                    for line in card.data:
                        text = self.lines[resource.id][line].rstrip("\r\n")
                        try:
                            values = tuple(
                                int(text[i * 10 : (i + 1) * 10])
                                for i in range(arity + 1)
                            )
                        except ValueError as exc:
                            raise PrepError(
                                "invalid_shell_record",
                                "The shell record is not a valid fixed-width integer row.",
                            ) from exc
                        eid, *nodes = values
                        if arity == 4 and nodes[2] == nodes[3] and len(set(nodes)) == 3:
                            nodes = nodes[:3]
                        if (
                            len(set(nodes)) != len(nodes)
                            or len(nodes) < 3
                            or any(
                                n not in self.points
                                or len(self.node_owners.get(n, ())) != 1
                                for n in nodes
                            )
                        ):
                            raise PrepError(
                                "invalid_shell_nodes",
                                f"Shell {eid} has repeated, missing or ambiguous node definitions.",
                            )
                        record = ShellRecord(
                            eid,
                            family,
                            tuple(nodes),
                            int(words[1]),
                            resource.id,
                            card.id,
                            line,
                            text[60:],
                        )
                        variants[eid].append(record)
            self._variants = variants
            self._record_keys = {}
            for eid, choices in variants.items():
                families = [
                    "SHELL" if row.family == "SH4N" else row.family for row in choices
                ]
                if len(families) != len(set(families)):
                    raise PrepError(
                        "ambiguous_element_id",
                        f"Element {eid} has multiple definitions in one native family.",
                    )
                for record, family in zip(choices, families):
                    key = eid if len(choices) == 1 else (family, eid)
                    self.records[key] = record
                    self._record_keys[self._cell_key(record)] = key
            # The allocator also includes non-displayed native element rows.
            self.allocator = NativeIdAllocator(session)
            self.allocator.used.setdefault("ELEMENT", set()).update(
                r.id for r in self.records.values()
            )
            self.parsed = []
            self.unparsed = []
            registry = CardRegistry.builtin()
            version = declared_version(session) or 2026
            for resource in self.resources.values():
                for card in resource.cards:
                    try:
                        parsed = CardDocument(
                            session.card_text(card.id),
                            registry.get(card.keyword, version),
                            version,
                        )
                    except CardError as exc:
                        self.unparsed.append((resource, card, str(exc)))
                        continue
                    self.parsed.append((resource, card, parsed))

    def _key(self, record):
        return self._record_keys[self._cell_key(record)]

    def _selected(self, ids, arity=None):
        result, seen = [], set()
        for value in ids:
            if isinstance(value, dict):
                value = SelectionRef(**value)
            if isinstance(value, SelectionRef):
                choices = [
                    r
                    for r in self._variants.get(value.local_id, ())
                    if value.entity_kind == "element"
                    and r.resource_id == value.resource_id
                    and (
                        value.formulation is None
                        or (
                            "SHELL"
                            if value.formulation == "SH4N"
                            else value.formulation
                        )
                        == self._cell_key(r)[1]
                    )
                ]
            elif (
                isinstance(value, tuple)
                and len(value) == 2
                and isinstance(value[0], str)
            ):
                choices = [
                    r
                    for r in self._variants.get(value[1], ())
                    if self._cell_key(r)[1] == value[0].upper()
                ]
            elif type(value) is int and value > 0:
                choices = self._variants.get(value, ())
            else:
                choices = []
            if len(choices) != 1:
                raise PrepError(
                    "ambiguous_element_selection",
                    "Choose one shell/2D element with its native family and resource when its numeric ID is repeated.",
                    {"selection": str(value)},
                )
            record = choices[0]
            key = self._key(record)
            if key in seen:
                raise PrepError(
                    "invalid_selection", "Each selected element must appear only once."
                )
            seen.add(key)
            if arity is not None and len(record.nodes) != arity:
                raise PrepError("wrong_shell_family", f"Choose {arity}-node elements.")
            result.append(record)
        if not result:
            raise PrepError(
                "invalid_selection", "Choose at least one shell/2D element."
            )
        return result

    @staticmethod
    def _cell_key(cell):
        if isinstance(cell, ShellRecord):
            resource, family, identifier = cell.resource_id, cell.family, cell.id
        else:
            resource, family, identifier = (
                cell.get("resource_id"),
                cell.get("formulation"),
                cell["id"],
            )
        return resource, ("SHELL" if family == "SH4N" else family), int(identifier)

    def _new_ids(self, count, removed=()):
        used = self.allocator.used.setdefault("ELEMENT", set())
        retiring = {self._cell_key(self.records[eid]) for eid in removed}
        surviving = {
            int(c["id"]) for c in self.all_cells if self._cell_key(c) not in retiring
        }
        retired_only = {self.records[key].id for key in removed} - surviving
        value = max(used - retired_only, default=0) + 1
        result = []
        for _ in range(count):
            while value in used and value not in retired_only:
                value += 1
            integer(value)
            result.append(value)
            used.add(value)
            value += 1
        return tuple(result)

    def prepare_split(self, element_ids, *, corner=None, diagonal="quality"):
        records = self._selected(element_ids, 4)
        new = []
        mapping = {}
        ids = self._new_ids(2 * len(records), [self._key(r) for r in records])
        cursor = 0
        for record in records:
            order = list(record.nodes)
            d = diagonal
            if corner is not None:
                if len(records) != 1 or corner not in order:
                    raise PrepError(
                        "invalid_corner", "Pick a corner of the selected quad."
                    )
                d = "02" if order.index(corner) % 2 == 0 else "13"
            triangles = split_quads(
                [self.points[n] for n in order], np.array([[0, 1, 2, 3]]), diagonal=d
            )[0][0]
            if np.any(
                triangle_min_angle([self.points[n] for n in order], triangles) <= 1e-10
            ):
                raise PrepError(
                    "degenerate_split",
                    "The selected diagonal creates a degenerate triangle.",
                )
            children = []
            for triangle in triangles:
                eid = ids[cursor]
                cursor += 1
                children.append(eid)
                new.append(
                    ShellRecord(
                        eid,
                        "TRIA" if record.family == "QUAD" else "SH3N",
                        tuple(order[i] for i in triangle),
                        record.part,
                        record.resource_id,
                        "",
                        -1,
                        record.suffix,
                    )
                )
            mapping[self._key(record)] = tuple(children)
        return self._prepare("Split quads", removed=records, added=new, mapping=mapping)

    def prepare_combine(self, element_ids):
        records = self._selected(element_ids, 3)
        if len(records) != 2:
            raise PrepError("invalid_selection", "Choose exactly two triangles.")
        if records[0].part != records[1].part:
            raise PrepError(
                "different_parts", "The two triangles must have the same part."
            )
        if (records[0].family in ("TRIA", "QUAD")) != (
            records[1].family in ("TRIA", "QUAD")
        ):
            raise PrepError(
                "different_physical_families",
                "A plane solid and a shell cannot be combined into one physical element.",
            )
        if records[0].suffix != records[1].suffix:
            raise PrepError(
                "different_shell_data",
                "The triangles carry different additional native row data.",
            )
        nodes = tuple(dict.fromkeys(n for r in records for n in r.nodes))
        lookup = {n: i for i, n in enumerate(nodes)}
        quad = combine_triangles(
            [lookup[n] for n in records[0].nodes],
            [lookup[n] for n in records[1].nodes],
            [self.points[n] for n in nodes],
        )
        eid = self._new_ids(1, [self._key(r) for r in records])[0]
        new = ShellRecord(
            eid,
            "QUAD" if records[0].family in ("TRIA", "QUAD") else "SHELL",
            tuple(nodes[i] for i in quad),
            records[0].part,
            records[0].resource_id,
            "",
            -1,
            records[0].suffix,
        )
        return self._prepare(
            "Combine triangles",
            removed=records,
            added=[new],
            mapping={self._key(r): (eid,) for r in records},
        )

    def prepare_normals(self, seeds, *, reverse=False, propagate=True):
        records = self._selected(seeds)
        selected = {self._key(r) for r in records}
        if any(r.family in ("TRIA", "QUAD") for r in records):
            raise PrepError(
                "not_shell", "Plane solid elements do not use shell normal reversal."
            )
        if propagate:
            edges = defaultdict(list)
            for r in self.records.values():
                if r.family in ("TRIA", "QUAD"):
                    continue
                for a, b in zip(r.nodes, r.nodes[1:] + r.nodes[:1]):
                    edges[tuple(sorted((a, b)))].append(self._key(r))
            queue = list(selected)
            while queue:
                r = self.records[queue.pop()]
                for a, b in zip(r.nodes, r.nodes[1:] + r.nodes[:1]):
                    use = edges[tuple(sorted((a, b)))]
                    if len(use) != 2:
                        continue
                    for other in use:
                        if other not in selected:
                            selected.add(other)
                            queue.append(other)
            proposed, branches = consistent_normals(
                {i: self.records[i].nodes for i in sorted(selected, key=str)},
                seeds=[self._key(r) for r in records],
                reverse=reverse,
            )
            branches = [
                edge
                for edge, uses in edges.items()
                if len(uses) > 2 and set(uses) & selected
            ]
        else:
            proposed = {self._key(r): (r.nodes[0], *r.nodes[:0:-1]) for r in records}
            branches = []
        updates = {
            eid: nodes
            for eid, nodes in proposed.items()
            if nodes != self.records[eid].nodes
        }
        candidate = self._prepare("Orient shell normals", updates=updates)
        candidate.diagnostics.extend(
            (
                f"{len(updates)} shell windings changed.",
                f"{len(branches)} non-manifold edges stop propagation.",
                "Material directions and directional loads should be reviewed after reversing shell winding.",
            )
        )
        return candidate

    def prepare_fill(
        self,
        first,
        second,
        *,
        part_id,
        size,
        path_mode=False,
        connector_a=None,
        connector_b=None,
        flip_second=None,
        make_quads=True,
    ):
        first, second = _ids(first, "path node"), _ids(second, "path node")
        if set(first) & set(second):
            raise PrepError(
                "shared_path_nodes", "The two paths must have distinct nodes."
            )
        if any(
            n not in self.points or len(self.node_owners.get(n, ())) != 1
            for n in (*first, *second)
        ):
            raise PrepError("invalid_path", "A boundary node is missing or ambiguous.")
        if path_mode:
            cells = [r.nodes for r in self.records.values()]
            first = expand_edge_path(first, cells, self.points)
            second = expand_edge_path(second, cells, self.points)
        matches = (
            self.session._native_matches("PART", part_id)
            if type(part_id) is int
            else []
        )
        if len(matches) != 1:
            raise PrepError(
                "invalid_part", "Choose one existing, unambiguous shell part."
            )
        part_resource, _, part_refs = self.session._part_native_references(
            matches[0]["id"]
        )
        properties = self.session._native_matches(
            "PROP", part_refs["native_property_id"]
        )
        if (
            len(properties) != 1
            or properties[0]["keyword"].strip("/").split("/")[1].upper()
            not in PROPERTY_FAMILIES_BY_DIMENSION[2]
        ):
            raise PrepError(
                "invalid_part",
                "Gap fill requires a shell property, including supported orthotropic or composite shell families.",
            )
        xyz, blocks, info = mesh_gap(
            [self.points[n] for n in first],
            [self.points[n] for n in second],
            size=size,
            connector_a=connector_a,
            connector_b=connector_b,
            flip_second=flip_second,
            make_quads=make_quads,
        )
        target_resource = next(
            (r.resource_id for r in self.records.values() if r.part == part_id),
            part_resource.id,
        )
        boundary = (*first, *second)
        new_node_ids = (
            tuple(self.allocator.reserve("NODE", len(xyz) - len(boundary)))
            if len(xyz) > len(boundary)
            else ()
        )
        allnodes = boundary + new_node_ids
        connectivity = [
            (family, row) for family, rows in blocks.items() for row in rows
        ]
        eids = self._new_ids(len(connectivity))
        added = [
            ShellRecord(
                eid,
                "SH3N" if family == "triangle" else "SHELL",
                tuple(allnodes[i] for i in row),
                part_id,
                target_resource,
                "",
                -1,
            )
            for eid, (family, row) in zip(eids, connectivity)
        ]
        candidate = self._prepare(
            "Fill shell gap",
            added=added,
            new_nodes={n: tuple(p) for n, p in zip(new_node_ids, xyz[len(boundary) :])},
            node_resource=target_resource,
        )
        candidate.diagnostics.append(
            "Existing path nodes and edges are fixed; long boundary edges can limit the interior mesh quality."
        )
        candidate.diagnostics.extend(
            [
                f'{len(connectivity)} shell elements; minimum angle {info["worst_angle"]:.3g} degrees.',
                f'Joining sides: {info["connector_a"]} / {info["connector_b"]} nodes; second path reversed: {info["flip_second"]}.',
            ]
        )
        ordered_second = second[::-1] if info["flip_second"] else second
        candidate.geometry_info = {
            "connector_edges": (
                (first[-1], ordered_second[0]),
                (ordered_second[-1], first[0]),
            ),
            "connector_counts": (info["connector_a"], info["connector_b"]),
        }
        return candidate

    def prepare_delete(
        self, element_ids=(), *, part_ids=(), node_ids=(), delete_orphans=True
    ):
        selected = self._selected(element_ids) if element_ids else []
        selected.extend(r for r in self.records.values() if r.part in set(part_ids))
        removed = list({self._key(r): r for r in selected}.values())
        if not removed and not node_ids and not part_ids:
            raise PrepError(
                "empty_selection", "Choose elements, parts or unused nodes to delete."
            )
        retiring = {self._cell_key(r) for r in removed}
        if part_ids:
            unsupported = [
                c
                for c in self.all_cells
                if c.get("part_id") in part_ids and self._cell_key(c) not in retiring
            ]
            if unsupported:
                raise PrepError(
                    "unsupported_part_delete",
                    "This shell operation cannot remove non-shell elements of the selected part.",
                )
        used = {
            n
            for c in self.all_cells
            if self._cell_key(c) not in retiring
            for n in c["nodes"]
        }
        explicit = set(node_ids)
        if any(type(n) is not int or n not in self.points for n in explicit):
            raise PrepError("invalid_node", "A requested node does not exist.")
        if explicit & used:
            raise PrepError(
                "node_in_use",
                "Explicit node deletion would leave surviving element connectivity dangling.",
            )
        eligible = (
            {n for r in removed for n in r.nodes} - used if delete_orphans else set()
        )
        return self._prepare(
            "Delete shells and unused nodes",
            removed=removed,
            removed_nodes=explicit | eligible,
            removed_parts=set(part_ids),
        )

    def _prepare(
        self,
        operation,
        *,
        removed=(),
        added=(),
        updates=None,
        mapping=None,
        new_nodes=None,
        node_resource=None,
        removed_nodes=(),
        removed_parts=(),
    ):
        updates = updates or {}
        mapping = mapping or {}
        new_nodes = new_nodes or {}
        removed_nodes = set(removed_nodes)
        removed_parts = set(removed_parts)
        removed_ids = {r.id for r in removed}
        removed_keys = {self._key(r) for r in removed}
        deleted_cards = set()
        changed = defaultdict(dict)
        extra = defaultdict(list)
        blocked = []
        notes = []
        for r in removed:
            changed[r.resource_id][r.line] = ""
        for part_id in removed_parts:
            matches = (
                self.session._native_matches("PART", part_id)
                if type(part_id) is int
                else []
            )
            if len(matches) != 1:
                raise PrepError("invalid_part", "A deleted part must resolve uniquely.")
            item = matches[0]
            deleted_cards.add((item["resource_id"], item["id"]))
        for r in removed:
            if r.part in removed_parts:
                deleted_cards.add((r.resource_id, r.card_id))
        for eid, nodes in updates.items():
            r = self.records[eid]
            text = self.lines[r.resource_id][r.line]
            body = text.rstrip("\r\n")
            ending = text[len(body) :]
            native_nodes = (
                nodes + nodes[-1:]
                if SHELLS[r.family] == 4 and len(nodes) == 3
                else nodes
            )
            changed[r.resource_id][r.line] = (
                body[:10]
                + "".join(integer(n) for n in native_nodes)
                + body[(SHELLS[r.family] + 1) * 10 :]
                + ending
            )
        for resource in self.resources.values():
            for card in resource.cards:
                if card.keyword.upper().split("/")[1] == "NODE":
                    for row in card.data:
                        if int(self.lines[resource.id][row][:10]) in removed_nodes:
                            changed[resource.id][row] = ""
        if new_nodes:
            extra[node_resource].append(
                "/NODE\n"
                + "".join(
                    integer(n) + "".join(real(float(x)) for x in p) + "\n"
                    for n, p in new_nodes.items()
                )
            )
        grouped = defaultdict(list)
        for r in added:
            grouped[(r.resource_id, r.family, r.part)].append(r)
        for (rid, family, part), records in grouped.items():
            extra[rid].append(
                f"/{family}/{part}\n"
                + "".join(
                    (integer(r.id) + "".join(integer(n) for n in r.nodes)).ljust(
                        60 if r.suffix else 0
                    )
                    + r.suffix
                    + "\n"
                    for r in records
                )
            )
        affected_namespaces = {
            "ELEM": removed_ids,
            "NODE": removed_nodes,
            "PART": removed_parts,
        }
        for _, card, parsed in self.parsed:
            invalid = [
                value.path
                for value in parsed.fields
                if value.error
                and value.spec.role != "identity"
                and affected_namespaces.get(value.spec.reference)
            ]
            if invalid:
                blocked.append(
                    {
                        "card_id": card.id,
                        "keyword": card.keyword,
                        "reason": "A malformed native reference prevents a complete topology dependency check.",
                        "fields": invalid,
                    }
                )
        group_ids = set()
        for owner in self.resources.values():
            for item in owner.cards:
                words = item.keyword.strip("/").split("/")
                if words[0].startswith("GR") and len(words) > 2 and words[2].isdigit():
                    group_ids.add(int(words[2]))
        next_group_id = max(group_ids, default=0) + 1
        converted_cards = {}
        # Materialize group-derived surfaces/node sets while preserving their
        # native identity. Contact and load cards continue to resolve that ID.
        explicit_groups = {}
        for owner, item, parsed in self.parsed:
            words = item.keyword.upper().strip("/").split("/")
            if "/".join(words[:2]) not in ("GRSHEL/SHEL", "GRSH3N/SH3N"):
                continue
            members = set()
            for value in parsed.fields:
                if value.spec.reference == "ELEM" and isinstance(value.value, int):
                    if value.value > 0:
                        members.add(value.value)
                    elif value.value < 0:
                        members.discard(-value.value)
            explicit_groups[(words[0], int(words[2]))] = members
        group_families = {
            "GRSHEL": {"SHELL", "SH4N"},
            "GRSH3N": {"SH3N"},
            "GRQUAD": {"QUAD"},
            "GRTRIA": {"TRIA"},
        }

        def family_mapping(group_family):
            allowed = group_families.get(group_family, set())
            return {
                r.id: mapping[self._key(r)]
                for r in removed
                if r.family in allowed and self._key(r) in mapping
            }

        affected_groups = {
            key
            for key, members in explicit_groups.items()
            if members & {r.id for r in removed if r.family in group_families[key[0]]}
        }
        future = {r.id: r.nodes for r in added}
        for owner in self.resources.values():
            for item in owner.cards:
                words = item.keyword.upper().strip("/").split("/")
                if (
                    len(words) < 3
                    or words[0] not in ("SURF", "GRNOD")
                    or words[1] not in ("GRSHEL", "GRSH3N")
                ):
                    continue
                try:
                    values = [
                        int(self.lines[owner.id][line][offset : offset + 10])
                        for line in item.data[1:]
                        for offset in range(0, 100, 10)
                        if self.lines[owner.id][line][offset : offset + 10].strip()
                    ]
                except ValueError:
                    blocked.append(
                        {
                            "card_id": item.id,
                            "keyword": item.keyword,
                            "reason": "The group selector list is not valid fixed-width native IDs.",
                        }
                    )
                    continue
                if not any((words[1], abs(v)) in affected_groups for v in values):
                    continue
                if any((words[1], abs(v)) not in explicit_groups for v in values if v):
                    blocked.append(
                        {
                            "card_id": item.id,
                            "keyword": item.keyword,
                            "reason": "All selected shell groups must have resolved explicit members before materializing this target.",
                        }
                    )
                    continue
                selected_nodes = set()
                selected_faces = []
                seen_faces = set()
                remap = family_mapping(words[1])
                retiring_family = {
                    r.id for r in removed if r.family in group_families[words[1]]
                }
                existing_family = {
                    r.id: r.nodes
                    for r in self.records.values()
                    if r.family in group_families[words[1]]
                }
                for value in values:
                    for parent in sorted(
                        explicit_groups.get((words[1], abs(value)), ())
                    ):
                        for eid in remap.get(
                            parent, () if parent in retiring_family else (parent,)
                        ):
                            nodes = (
                                future[eid]
                                if parent in remap
                                else existing_family.get(eid)
                            )
                            if nodes is None:
                                blocked.append(
                                    {
                                        "card_id": item.id,
                                        "keyword": item.keyword,
                                        "reason": "A selected group contains an unresolved element in its own native family.",
                                    }
                                )
                                continue
                            if words[0] == "GRNOD":
                                if value > 0:
                                    selected_nodes.update(nodes)
                                else:
                                    selected_nodes.difference_update(nodes)
                            else:
                                nodes = (
                                    nodes if value > 0 else (nodes[0], *nodes[:0:-1])
                                )
                                if nodes not in seen_faces:
                                    selected_faces.append(nodes)
                                    seen_faces.add(nodes)
                if words[0] == "GRNOD":
                    destination = "GRNOD/NODE"
                    members = sorted(selected_nodes)
                    rows = [
                        "".join(integer(n) for n in members[i : i + 10])
                        for i in range(0, len(members), 10)
                    ] or [""]
                else:
                    destination = "SURF/SEG"
                    rows = [
                        integer(i + 1) + "".join(integer(n) for n in nodes)
                        for i, nodes in enumerate(selected_faces)
                    ] or [""]
                old = self.lines[owner.id]
                title_line = old[item.data[0]] if item.data else "\n"
                comments = [
                    old[i]
                    for i in range(item.start + 1, item.stop)
                    if old[i].lstrip().startswith(("#", "$"))
                ]
                header = "/" + destination + "/" + "/".join(words[2:])
                text = (
                    header
                    + owner.newline
                    + title_line.rstrip("\r\n")
                    + owner.newline
                    + "".join(comments)
                    + owner.newline.join(rows)
                    + owner.newline
                )
                converted_cards[(owner.id, item.id)] = text
                notes.append(
                    f"{item.keyword} materialized as /{destination} with its native ID and directional membership preserved."
                )
        for resource, card, parsed in self.parsed:
            if (resource.id, card.id) in deleted_cards:
                continue
            words = card.keyword.upper().strip("/").split("/")
            pair = "/".join(words[:2])
            refs = []
            for value in parsed.fields:
                if (
                    value.spec.role == "identity"
                    or value.spec.reference not in affected_namespaces
                ):
                    continue
                applicable = affected_namespaces[value.spec.reference]
                if value.spec.reference == "ELEM":
                    families = {
                        "GRSHEL/SHEL": {"SHELL", "SH4N"},
                        "GRSH3N/SH3N": {"SH3N"},
                        "GRQUAD/QUAD": {"QUAD"},
                        "GRTRIA/TRIA": {"TRIA"},
                        "GRBRIC/BRIC": set(),
                        "GRBEAM/BEAM": set(),
                        "GRTRUS/TRUS": set(),
                    }.get(pair)
                    if families is not None:
                        applicable = {r.id for r in removed if r.family in families}
                if isinstance(value.value, int) and abs(value.value) in applicable:
                    refs.append(value)
            if not refs:
                continue
            if (
                words[0] in SHELLS
                and all(v.spec.reference == "NODE" for v in refs)
                and any(r.card_id == card.id for r in removed)
            ):
                continue
            if pair in LIST_GROUPS:
                remap = family_mapping(words[0])
                if remap and any(
                    v.spec.reference == "ELEM" and abs(v.value) in remap for v in refs
                ):
                    source_family = words[0]
                    group_id = int(words[2])
                    dependents = []
                    effective_members = set()
                    for value in parsed.fields:
                        if value.spec.reference == "ELEM" and isinstance(
                            value.value, int
                        ):
                            if value.value > 0:
                                effective_members.add(value.value)
                            elif value.value < 0:
                                effective_members.discard(-value.value)
                    converted = list(
                        dict.fromkeys(
                            child
                            for parent in sorted(effective_members)
                            for child in remap.get(parent, ())
                        )
                    )
                    incomplete = [
                        target
                        for target in converted
                        if not {
                            parent
                            for parent, children in remap.items()
                            if target in children
                        }
                        <= effective_members
                    ]
                    if incomplete:
                        blocked.append(
                            {
                                "card_id": card.id,
                                "keyword": card.keyword,
                                "reason": "Combining only part of this group would enlarge its physical membership.",
                                "new_ids": incomplete,
                            }
                        )
                        continue
                    target_families = {r.family for r in added if r.id in converted}
                    group_family = {
                        "SHELL": "GRSHEL/SHEL",
                        "SH4N": "GRSHEL/SHEL",
                        "SH3N": "GRSH3N/SH3N",
                        "QUAD": "GRQUAD/QUAD",
                        "TRIA": "GRTRIA/TRIA",
                    }
                    destinations = {group_family[f] for f in target_families}
                    if len(destinations) > 1:
                        blocked.append(
                            {
                                "card_id": card.id,
                                "keyword": card.keyword,
                                "reason": "The replacement group needs multiple native element families.",
                            }
                        )
                        continue
                    destination = next(iter(destinations), pair)
                    if destination != pair:
                        for dep_owner, dep_card, dep in self.parsed:
                            if (
                                dep_card.id == card.id
                                or (dep_owner.id, dep_card.id) in converted_cards
                            ):
                                continue
                            if any(
                                v.spec.role != "identity"
                                and v.spec.reference in (source_family, "GRELEM")
                                and isinstance(v.value, int)
                                and abs(v.value) == group_id
                                for v in dep.fields
                            ):
                                dependents.append(dep_card.keyword)
                        for dep_owner, dep_card, error in self.unparsed:
                            if (dep_owner.id, dep_card.id) in converted_cards:
                                continue
                            dep_words = dep_card.keyword.upper().strip("/").split("/")
                            if (
                                len(dep_words) > 1 and dep_words[1] == source_family
                            ) or dep_words[0] in ("SECT", "DSIZE"):
                                if any(
                                    str(group_id) == token.lstrip("+-")
                                    for line in self.lines[dep_owner.id][
                                        dep_card.start + 1 : dep_card.stop
                                    ]
                                    for token in line.split()
                                ):
                                    dependents.append(dep_card.keyword)
                    if dependents:
                        blocked.append(
                            {
                                "card_id": card.id,
                                "keyword": card.keyword,
                                "reason": "Family-specific group conversion has dependent cards requiring native conversion.",
                                "dependents": dependents,
                                "mapping": mapping,
                            }
                        )
                        continue
                    for value in refs:
                        row = card.start + value.line
                        text = changed[resource.id].get(
                            row, self.lines[resource.id][row]
                        )
                        if text:
                            changed[resource.id][row] = (
                                text[: value.start]
                                + " " * value.spec.width
                                + text[value.stop :]
                            )
                    if converted:
                        rows = [
                            "".join(integer(n) for n in converted[i : i + 10])
                            for i in range(0, len(converted), 10)
                        ]
                        if destination == pair:
                            last = card.data[-1]
                            changed[resource.id][last] = (
                                changed[resource.id]
                                .get(last, self.lines[resource.id][last])
                                .rstrip("\r\n")
                                + resource.newline
                                + resource.newline.join(rows)
                                + resource.newline
                            )
                            notes.append(
                                f"{card.keyword}: replacement members remain in the same native group family."
                            )
                        else:
                            ident = next_group_id
                            next_group_id += 1
                            title_line = next(
                                (self.lines[resource.id][i] for i in card.data),
                                "Converted shell group\n",
                            )
                            extra[resource.id].append(
                                f"/{destination}/{ident}\n"
                                + title_line.rstrip("\r\n")
                                + "\n"
                                + "\n".join(rows)
                                + "\n"
                            )
                            notes.append(
                                f"{card.keyword}: replacement members moved to /{destination}/{ident}; the source group and its comments remain."
                            )
                    continue
                for value in refs:
                    row = card.start + value.line
                    text = changed[resource.id].get(row, self.lines[resource.id][row])
                    if text:
                        changed[resource.id][row] = (
                            text[: value.start]
                            + " " * value.spec.width
                            + text[value.stop :]
                        )
                notes.append(
                    f"{card.keyword}: removed retired members; the group remains even when empty."
                )
            else:
                blocked.append(
                    {
                        "card_id": card.id,
                        "keyword": card.keyword,
                        "reason": "A native reference to a retiring entity requires an explicit repair.",
                        "fields": [v.path for v in refs],
                    }
                )
        for resource, card, error in self.unparsed:
            words = card.keyword.upper().strip("/").split("/")
            if removed_ids and (
                words[0] in ("GRSH3N", "GRSHEL", "GRQUAD", "GRTRIA")
                or "/".join(words[:2]) in ("TH/SHEL", "TH/SHELL", "TH/SH3N", "TH/TRIA")
            ):
                blocked.append(
                    {
                        "card_id": card.id,
                        "keyword": card.keyword,
                        "reason": "This shell-reference layout is not modeled for automatic topology repair.",
                        "detail": error,
                    }
                )
        touched = (
            set(changed)
            | set(extra)
            | {rid for rid, cid in converted_cards}
            | {rid for rid, cid in deleted_cards}
        )
        for rid in touched:
            if is_readonly(self.resources[rid]):
                blocked.append(
                    {
                        "resource_id": rid,
                        "reason": "Solver-written initial-state includes are read-only.",
                    }
                )
        states = {}
        for rid in touched:
            original = self.resources[rid]
            draft = copy(original)
            lines = self.lines[rid]
            for card in original.cards:
                if (rid, card.id) in deleted_cards:
                    draft.restore(draft.deleted_state(card.id))
                    continue
                if (rid, card.id) in converted_cards:
                    state = draft.deleted_state(card.id)
                    state["retained_comments"].pop(card.id, None)
                    if card.id in state["deleted"]:
                        state["retained_comments"][card.id] = ""
                    state["created"] = [
                        item
                        for item in state["created"]
                        if not (item.get("id") == card.id and "comments" in item)
                    ]
                    draft.restore(state)
                    state, _ = draft.inserted_state(converted_cards[(rid, card.id)])
                    draft.restore(state)
                    continue
                edits = {
                    i: v for i, v in changed[rid].items() if card.start <= i < card.stop
                }
                if not edits:
                    continue
                text = "".join(
                    edits.get(i, lines[i]) for i in range(card.start, card.stop)
                )
                # Keep empty cards and comments; no unrelated line is repacked.
                draft.restore(draft.replaced_state(card.id, text))
            if extra[rid]:
                state, _ = draft.inserted_states(extra[rid])
                draft.restore(state)
            states[rid] = draft.snapshot()
        relations = self.session._relations_resource()
        relation_state = relations.snapshot()
        for rid in touched:
            relation_state["mesh_revisions"][rid] = (
                relation_state["mesh_revisions"].get(rid, 0) + 1
            )
        if touched:
            states[relations.id] = relation_state
        live = {
            eid: r.nodes for eid, r in self.records.items() if eid not in removed_keys
        }
        live.update(updates)
        live.update({r.id: r.nodes for r in added})
        points = {n: p for n, p in self.points.items() if n not in removed_nodes}
        points.update(new_nodes)
        candidate = ShellCandidate(
            self.stamp,
            operation,
            points,
            live,
            tuple(sorted(removed_keys, key=str)),
            tuple(r.id for r in added),
            dict(mapping),
            notes,
            blocked,
            states,
        )
        return candidate

    def commit(self, candidate):
        s = self.session
        with s._lock:
            s._check_model_edit(candidate.stamp[1], candidate.stamp[0])
            if candidate.ended or _stamp(s) != candidate.stamp:
                raise PrepError(
                    "stale_shell_candidate",
                    "Prepare a fresh shell preview; the document changed.",
                )
            if candidate.blocked:
                raise PrepError(
                    "shell_reference_repair",
                    "Resolve the listed native dependencies before applying.",
                    {"blocked": candidate.blocked},
                )
            if s._relations_resource().snapshot()["stale_targets"]:
                raise PrepError(
                    "stale_mesh_targets", "Resolve stale mesh targets before editing."
                )
            change = (
                s.dispatcher.execute_many(
                    deepcopy(candidate._states),
                    candidate.operation,
                    expected_revision=s.document.revision,
                    kind="structure",
                )
                if candidate._states
                else None
            )
            candidate.ended = True
            return {
                "new_ids": candidate.new_ids,
                "mapping": candidate.mapping,
                "change": change.to_dict() if change else None,
                "diagnostics": candidate.diagnostics,
            }
