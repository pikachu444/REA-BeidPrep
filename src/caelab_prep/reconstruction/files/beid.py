"""Interoperable version-1 Beid project containers.

This codec stores independent data in the documented ZIP/JSON/NumPy layout.
Unknown members and metadata are retained so an unhandled recipe is not lost.
CAD BREP/STEP bytes are geometry assets; display tessellation is never used as
an exact-shape substitute. Loading never extracts arbitrary archive paths.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
import io, json, os, tempfile, zipfile, shutil
import numpy as np
from ...application.storage import (
    preflight_archive,
    require_disk,
    write_member,
    write_json_member,
    CHUNK_BYTES,
)

WIDTHS = {
    "SHELL": 4,
    "SH3N": 3,
    "BRICK": 8,
    "TETRA4": 4,
    "TETRA10": 10,
    "PENTA6": 6,
    "BEAM": 2,
    "TRUSS": 2,
    "SPRING": 2,
    "SPHCEL": 1,
}


def safe_member(name):
    if (
        not isinstance(name, str)
        or not name
        or "\\" in name
        or ":" in name
        or "\x00" in name
    ):
        raise ValueError("invalid project member path")
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("project member escapes its archive")
    if path.as_posix() != name:
        raise ValueError("project member path is not canonical")
    return path.as_posix()


def _ids(value, label):
    result = np.asarray(value)
    if (
        result.ndim != 1
        or result.dtype.kind not in "iu"
        or np.any(result < 1)
        or np.any(result > 9999999999)
        or len(np.unique(result)) != len(result)
    ):
        raise ValueError(f"{label} must be unique positive native IDs")
    return result.astype(np.int64, copy=False)


@dataclass(frozen=True)
class ElementTable:
    ids: np.ndarray
    part_ids: np.ndarray
    connectivity: np.ndarray


@dataclass
class BeidProject:
    metadata: dict
    node_ids: np.ndarray
    points: np.ndarray
    elements: dict[str, ElementTable]
    members: dict[str, bytes] = field(default_factory=dict)

    def validate(self):
        if self.metadata.get("format") != "beid":
            raise ValueError("not a Beid project")
        try:
            major = int(str(self.metadata.get("version", "0")).split(".")[0])
        except ValueError:
            raise ValueError("invalid Beid format version") from None
        if major not in (0, 1):
            raise ValueError("unsupported Beid project version")
        if not isinstance(self.metadata.get("name", ""), str):
            raise ValueError("invalid project name")
        ids = _ids(self.node_ids, "node IDs")
        points = np.asarray(self.points, float)
        if points.shape != (len(ids), 3) or not np.isfinite(points).all():
            raise ValueError("project coordinates must be finite Nx3 values")
        have = set(map(int, ids))
        seen = {}
        for family, table in self.elements.items():
            if family not in WIDTHS:
                raise ValueError(f"unsupported cached element family {family}")
            eid = _ids(table.ids, f"{family} element IDs")
            conn = np.asarray(table.connectivity)
            parts = np.asarray(table.part_ids)
            if (
                parts.shape != (len(eid),)
                or parts.dtype.kind not in "iu"
                or np.any(parts < 0)
            ):
                raise ValueError("invalid element part IDs")
            if conn.shape != (len(eid), WIDTHS[family]) or conn.dtype.kind not in "iu":
                raise ValueError(f"invalid {family} connectivity shape")
            if any(int(n) not in have for n in conn.flat):
                raise ValueError("element connectivity references a missing node")
            if any(len(set(row)) != WIDTHS[family] for row in conn):
                raise ValueError("element connectivity repeats a node")
            namespace = (
                "SOLID"
                if family in ("BRICK", "TETRA4", "TETRA10", "PENTA6")
                else "SHELL" if family in ("SHELL", "SH3N") else family
            )
            pool = seen.setdefault(namespace, set())
            if pool.intersection(map(int, eid)):
                raise ValueError("duplicate element IDs within a solver namespace")
            pool.update(map(int, eid))
        for key in ("parts", "cad_items", "cad_bodies", "mesh_controls"):
            if not isinstance(self.metadata.get(key, []), list):
                raise ValueError(f"{key} must be a list")
        for name, raw in self.members.items():
            safe_member(name)
            if not isinstance(raw, bytes):
                raise ValueError("project members must contain bytes")
        return self


def _arrays(raw, required):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if len(archive.infolist()) != len(required):
            raise ValueError("Unexpected mesh cache array inventory")
        preflight_archive(archive, label="Beid mesh arrays")
    with np.load(io.BytesIO(raw), allow_pickle=False) as data:
        if set(data.files) != set(required):
            raise ValueError("unexpected mesh cache array inventory")
        return {key: data[key] for key in required}


def read_beid(path, *, skip_members=()):
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        names = [safe_member(e.filename) for e in entries if not e.is_dir()]
        if len(set(names)) != len(names):
            raise ValueError("duplicate project archive member")
        selected = [name for name in names if name not in skip_members]
        preflight_archive(archive, label="Beid working data", memory_members=selected)
        members = {name: archive.read(name) for name in selected}
    metadata = json.loads(members.pop("project.json"))
    if not isinstance(metadata, dict):
        raise ValueError("project.json must be an object")
    nodes = _arrays(members.pop("mesh/nodes.npz"), ("ids", "coords"))
    tables = {}
    for name in list(members):
        if name.startswith("mesh/") and name.endswith(".npz"):
            family = Path(name).stem
            values = _arrays(members.pop(name), ("ids", "part_ids", "conn"))
            tables[family] = ElementTable(
                values["ids"], values["part_ids"], values["conn"]
            )
    return BeidProject(
        metadata, nodes["ids"], nodes["coords"], tables, members
    ).validate()


def _write_npz(archive, name, **arrays):
    # NPZ already compresses its NPY records; avoid a second compression pass.
    info = zipfile.ZipInfo(name)
    info.compress_type = zipfile.ZIP_STORED
    with archive.open(info, "w", force_zip64=True) as stream:
        np.savez_compressed(stream, **arrays)


def write_beid(project, path, *, stream_members=None):
    project.validate()
    path = Path(path).expanduser().resolve()
    if path.suffix.lower() != ".beid":
        path = path.with_suffix(".beid")
    metadata = dict(project.metadata)
    metadata["format"] = "beid"
    metadata["version"] = "1.0"
    metadata["modified"] = (
        datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    )
    metadata.setdefault("created", metadata["modified"])
    members = dict(project.members)
    stream_members = stream_members or {}
    if set(members) & set(stream_members):
        raise ValueError("Duplicate streamed project member")
    for name in (*members, *stream_members):
        safe_member(name)
        if (
            name == "project.json"
            or name == "mesh/nodes.npz"
            or name.startswith("mesh/")
            and name.endswith(".npz")
        ):
            raise ValueError("extra member collides with managed project data")
    require_disk(
        path.parent,
        1024 + sum(128 + 2 * len(n.encode()) for n in (*members, *stream_members)),
        label="Beid ZIP metadata",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".beid-", dir=path.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(
            temporary, "w", compression=zipfile.ZIP_DEFLATED
        ) as archive:
            write_json_member(archive, "project.json", metadata)
            _write_npz(
                archive,
                "mesh/nodes.npz",
                ids=np.asarray(project.node_ids),
                coords=np.asarray(project.points, float),
            )
            for family, table in project.elements.items():
                _write_npz(
                    archive,
                    f"mesh/{family}.npz",
                    ids=table.ids,
                    part_ids=table.part_ids,
                    conn=table.connectivity,
                )
            for name, raw in members.items():
                write_member(archive, name, raw)
            for name, source in stream_members.items():
                info = zipfile.ZipInfo(name)
                info.compress_type = zipfile.ZIP_STORED
                with (
                    Path(source).open("rb") as input_stream,
                    archive.open(info, "w", force_zip64=True) as output_stream,
                ):
                    shutil.copyfileobj(input_stream, output_stream, CHUNK_BYTES)
        with open(temporary, "r+b") as stream:
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return path
