"""Model selection, change detection and fibre workflow state transitions."""

from dataclasses import dataclass
import hashlib
import json
import numpy as np
from .moldflow import MoldflowMesh


def part_header_id(keyword):
    """Read the native PART ID without rewriting padding or a unit suffix."""
    fields = str(keyword).strip().upper().split("/")
    if len(fields) >= 3 and fields[:2] == ["", "PART"]:
        try:
            return int(fields[2])
        except ValueError:
            pass
    return None


def model_key(session):
    digest = hashlib.sha256()
    for resource in sorted(session._deck_resources(), key=lambda r: r.name):
        digest.update(resource.name.encode())
        digest.update(resource.render())
    return digest.hexdigest()


def solid_part(session, part_id):
    view = session.mesh_view()
    parts = [
        c
        for c in session.list_cards()
        if part_header_id(c["keyword"]) == int(part_id)
    ]
    if len(parts) != 1:
        raise ValueError("select one unambiguous native solid PART")
    cells = [c for c in view["cells"] if c.get("part_id") == part_id]
    if not cells:
        raise ValueError("the selected part has no displayed elements")
    known = {"tetra": "tetra", "tetra10": "tetra10", "hexahedron": "hexahedron"}
    # Inventory every native formulation, including elements the viewport may
    # not display, so an unsupported mixed part is never partially processed.
    native_kinds = set()
    for resource in session._deck_resources():
        native_kinds.update(
            resource.mesh_projection()["part_element_kinds"].get(part_id, set())
        )
    if any(
        str(k).upper().strip("/")
        not in {"TETRA", "TETRA4", "TETRA10", "BRICK", "HEXAHEDRON", "HEXA8"}
        for k in native_kinds
    ):
        raise ValueError(
            "fibre assignment requires Tet4/Tet10/Hex8 solids; mixed shell or wedge parts are not supported"
        )
    if any(c["type"].lower() not in known for c in cells):
        raise ValueError(
            "fibre assignment requires Tet4/Tet10/Hex8 solids; shell and wedge elements are refused"
        )
    ids = [int(c["id"]) for c in cells]
    if len(set(ids)) != len(ids):
        raise ValueError("solid element IDs are ambiguous across sources")
    node_ids = sorted({n for c in cells for n in c["nodes"]})
    if any(len(view.get("node_resources", {}).get(n, ())) != 1 for n in node_ids):
        raise ValueError("node coordinates have ambiguous source ownership")
    nodes = dict(zip(view["node_ids"], view["points"]))
    index = {n: i for i, n in enumerate(node_ids)}
    units = session._model_resource(None).unit_context().get("global") or {}
    mesh = MoldflowMesh(
        np.array(node_ids),
        np.array([nodes[n] for n in node_ids]),
        np.array(ids),
        tuple(known[c["type"].lower()] for c in cells),
        tuple(tuple(index[n] for n in c["nodes"]) for c in cells),
        np.full(len(cells), part_id, int),
        units.get("length", ""),
        f"PART {part_id}",
    )
    return mesh


@dataclass(frozen=True)
class WorkflowStamp:
    document_id: str
    revision: int
    key: str

    @classmethod
    def capture(cls, session):
        return cls(session.document.id, session.document.revision, model_key(session))

    def require_current(self, session):
        if (
            session.document.id != self.document_id
            or session.document.revision != self.revision
            or model_key(session) != self.key
        ):
            raise ValueError(
                "the model changed after fibre mapping; regenerate the mapping before export or analysis"
            )
