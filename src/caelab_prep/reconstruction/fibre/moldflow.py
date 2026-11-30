"""Moldflow neutral mesh and element orientation interchange.

Coordinates are never silently rescaled. Tensor components are xx, yy, zz,
xy, xz, yz. Invalid tensor records remain visible in their validation report.
"""

from dataclasses import dataclass, field
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import numpy as np
from .tensors import matrices_from_moldflow, validate_orientation

SHAPES = {
    2: ("line", 2),
    3: ("triangle", 3),
    4: ("quad", 4),
    5: ("tetra", 4),
    7: ("wedge", 6),
    8: ("hexahedron", 8),
}
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[EeDd][-+]?\d+)?")
LENGTH_TO_MM = {"mm": 1.0, "m": 1000.0, "cm": 10.0, "in": 25.4}


@dataclass(frozen=True)
class MoldflowMesh:
    node_ids: np.ndarray
    points: np.ndarray
    element_ids: np.ndarray
    families: tuple[str, ...]
    connectivity: tuple[tuple[int, ...], ...]  # compact point indices
    properties: np.ndarray
    unit: str
    source: str = ""
    title: str = ""

    def __post_init__(self):
        n, p, e = (
            np.asarray(self.node_ids),
            np.asarray(self.points),
            np.asarray(self.element_ids),
        )
        if self.unit not in LENGTH_TO_MM:
            raise ValueError("coordinate unit must be explicitly mm, m, cm or in")
        if (
            n.ndim != 1
            or e.ndim != 1
            or not len(n)
            or not len(e)
            or p.shape != (len(n), 3)
            or not np.isfinite(p).all()
        ):
            raise ValueError("mesh needs finite nodes and elements")
        if (
            n.dtype.kind not in "iu"
            or e.dtype.kind not in "iu"
            or np.any(n <= 0)
            or np.any(e <= 0)
            or len(set(n)) != len(n)
            or len(set(e)) != len(e)
        ):
            raise ValueError(
                "node and element IDs must be unique positive integers within their namespaces"
            )
        if (
            len(self.families) != len(e)
            or len(self.connectivity) != len(e)
            or len(self.properties) != len(e)
        ):
            raise ValueError("element metadata length mismatch")
        expected = {v[0]: v[1] for v in SHAPES.values()}
        expected["tetra10"] = 10
        for family, ids in zip(self.families, self.connectivity):
            if (
                family not in expected
                or len(ids) != expected[family]
                or len(set(ids)) != len(ids)
                or any(i < 0 or i >= len(n) for i in ids)
            ):
                raise ValueError("invalid element family or connectivity")

    def coordinates(self, unit="mm"):
        if unit not in LENGTH_TO_MM:
            raise ValueError("unknown target unit")
        return (
            np.asarray(self.points, float)
            * LENGTH_TO_MM[self.unit]
            / LENGTH_TO_MM[unit]
        )

    def centres(self, unit="mm"):
        p = self.coordinates(unit)
        return np.array(
            [
                p[list(c[:4] if family == "tetra10" else c)].mean(0)
                for family, c in zip(self.families, self.connectivity)
            ]
        )


def read_pat(path, *, unit):
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    nodes, points, ids, families, conn, props = [], [], [], [], [], []
    title = ""
    i = 0
    while i < len(lines):
        tokens = lines[i].split()
        i += 1
        if not tokens or tokens[0].startswith(("#", "$")):
            continue
        try:
            header = [int(x) for x in tokens]
        except ValueError:
            continue
        if len(header) < 4:
            continue
        packet, identity, shape, count = header[:4]
        if count < 0 or count > len(lines) - i:
            if packet == 99:
                break
            raise ValueError(f"truncated PAT packet at line {i}")
        body = lines[i : i + count]
        i += count
        if packet == 99:
            break
        if packet == 25:
            title = body[0] if body else ""
            continue
        if packet == 1:
            xyz = [
                float(x.replace("D", "E").replace("d", "e"))
                for x in NUMBER.findall(body[0] if body else "")
            ]
            if len(xyz) < 3:
                raise ValueError(f"PAT node {identity} has no 3D coordinates")
            nodes.append(identity)
            points.append(xyz[:3])
        elif packet == 2:
            if shape not in SHAPES:
                raise ValueError(f"unsupported PAT element shape {shape}")
            if len(body) < 2:
                raise ValueError(f"PAT element {identity} lacks connectivity")
            metadata = body[0].split()
            try:
                size = int(metadata[0])
                prop = int(metadata[2])
                verts = [int(x) for x in " ".join(body[1:]).split()]
            except (ValueError, IndexError):
                raise ValueError(f"invalid PAT element {identity}") from None
            family, expected = SHAPES[shape]
            if size != expected or len(verts) < expected:
                raise ValueError(f"PAT element {identity}: unexpected node count")
            ids.append(identity)
            families.append(family)
            conn.append(tuple(verts[:expected]))
            props.append(prop)
    lookup = {v: k for k, v in enumerate(nodes)}
    try:
        compact = tuple(tuple(lookup[n] for n in c) for c in conn)
    except KeyError as e:
        raise ValueError(
            f"PAT connectivity references missing node {e.args[0]}"
        ) from None
    return MoldflowMesh(
        np.asarray(nodes, dtype=np.int64),
        np.asarray(points, float),
        np.asarray(ids, dtype=np.int64),
        tuple(families),
        compact,
        np.asarray(props, dtype=np.int64),
        unit,
        str(path),
        title,
    )


@dataclass(frozen=True)
class OrientationData:
    element_ids: np.ndarray
    tensors: np.ndarray  # (n,3,3) or (n,layers,3,3)
    layer_positions: np.ndarray | None = None
    dataset_id: int = 4009
    name: str = "Fibre orientation"
    source: str = ""
    block_time: float | None = None
    diagnostics: dict = field(default_factory=dict)

    def __post_init__(self):
        ids = np.asarray(self.element_ids)
        if (
            ids.ndim != 1
            or ids.dtype.kind not in "iu"
            or np.any(ids <= 0)
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("orientation element IDs must be unique positive integers")
        expected = (
            (len(ids), 3, 3)
            if self.layer_positions is None
            else (len(ids), len(self.layer_positions), 3, 3)
        )
        if np.asarray(self.tensors).shape != expected:
            raise ValueError("orientation shape mismatch")
        if self.layer_positions is not None:
            z = np.asarray(self.layer_positions, float)
            if (
                len(z) < 2
                or not np.isfinite(z).all()
                or np.any(np.diff(z) <= 0)
                or z[0] < -1
                or z[-1] > 1
            ):
                raise ValueError(
                    "normalized thickness layers must increase within [-1,1]"
                )

    def validity(self):
        return validate_orientation(self.tensors)


def _tag(node):
    return node.tag.rsplit("}", 1)[-1]


def read_orientation_xml(path, *, block="last"):
    # ElementTree does not resolve external entities. Disallow a DTD explicitly
    # and reject nodal datasets instead of joining node IDs to element IDs.
    data = Path(path).read_bytes()
    if b"<!DOCTYPE" in data.upper():
        raise ValueError("DTD declarations are not supported")
    root = ET.fromstring(data)
    datasets = [n for n in root.iter() if _tag(n) == "Dataset"]
    if len(datasets) != 1:
        raise ValueError("select an XML export with one orientation dataset")
    dataset = datasets[0]
    try:
        did = int(dataset.attrib["ID"])
    except (KeyError, ValueError):
        raise ValueError("orientation dataset ID is required") from None
    if did not in (4009, 4010):
        raise ValueError(
            f"dataset {did} is not an element orientation tensor (4009/4010)"
        )
    dtypes = [(n.text or "").strip() for n in dataset.iter() if _tag(n) == "DataType"]
    if dtypes and not all(s.startswith("ELDT") for s in dtypes):
        raise ValueError("nodal/nonmesh XML cannot map to elements")
    ncomp = [
        int(n.text)
        for n in dataset.iter()
        if _tag(n) == "NumberOfComponents" and n.text
    ]
    if ncomp and any(n != 6 for n in ncomp):
        raise ValueError("orientation records require six components")
    blocks = []
    for b in dataset.iter():
        if _tag(b) != "Block":
            continue
        variables = [n for n in b.iter() if _tag(n) == "IndpVar"]
        variable = variables[0].attrib.get("Name", "") if variables else ""
        value = (
            float(variables[0].attrib["Value"])
            if variables and "Value" in variables[0].attrib
            else None
        )
        records = {}
        for node in b.iter():
            if _tag(node) != "ElementData":
                continue
            eid = int(node.attrib["ID"])
            if eid in records:
                raise ValueError(f"duplicate XML element {eid} in one block")
            texts = [n.text or "" for n in node if _tag(n) == "DeptValues"]
            values = np.fromstring(" ".join(texts), sep=" ")
            if len(values) != 6:
                raise ValueError(f"XML element {eid} needs six tensor components")
            values[np.abs(values) > 1e29] = np.nan
            records[eid] = values
        if not records:
            raise ValueError("orientation block contains no element records")
        blocks.append((variable, value, records))
    if not blocks:
        raise ValueError("orientation XML has no blocks")
    if did == 4010:
        if not all(v == "Normalized thickness" and x is not None for v, x, _ in blocks):
            raise ValueError(
                "layered XML must use Normalized thickness, not time blocks"
            )
        blocks.sort(key=lambda b: b[1])
        ids = np.array(sorted(blocks[0][2]), dtype=np.int64)
        if not all(set(ids) == set(r) for _, _, r in blocks):
            raise ValueError("layer blocks list different element IDs")
        tensors = matrices_from_moldflow(
            np.array([[r[int(i)] for _, _, r in blocks] for i in ids])
        )
        return OrientationData(
            ids,
            tensors,
            np.array([x for _, x, _ in blocks]),
            did,
            dataset.attrib.get("Name", ""),
            str(path),
        )
    if block == "all":
        raise ValueError("choose one time block; all blocks are not one tensor field")
    index = len(blocks) - 1 if block == "last" else int(block)
    if not 0 <= index < len(blocks):
        raise ValueError("time block index is out of range")
    _, time, records = blocks[index]
    ids = np.array(sorted(records), dtype=np.int64)
    tensors = matrices_from_moldflow(np.array([records[int(i)] for i in ids]))
    return OrientationData(
        ids,
        tensors,
        None,
        did,
        dataset.attrib.get("Name", ""),
        str(path),
        time,
        {"blocks": len(blocks), "selected_block": index},
    )
