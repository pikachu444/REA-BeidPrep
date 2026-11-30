"""Bridge Beid containers and the native editable document without data loss."""

from copy import copy, deepcopy
from pathlib import Path
from hashlib import sha256
import json, re, tempfile, zipfile
import numpy as np
from .beid import BeidProject, ElementTable, read_beid, write_beid, safe_member
from .native import (
    stage_native,
    install_staged,
    graph_roots,
    validate_readonly,
    require_declared_units,
    _root_view,
)
from ...application import PrepSession
from ...application.feature_archives import FeatureArchive, load_feature
from ...radioss.modeling import real, integer
from ...radioss.includes import include_lookup
from ...application.storage import require_disk, CHUNK_BYTES

SNAPSHOT_MEMBER = "caelab/document.caeprep"


def _public_digest(project):
    """A stale private snapshot must never supersede an external project edit."""
    metadata = {
        k: v
        for k, v in project.metadata.items()
        if k not in ("caelab_snapshot", "created", "modified")
    }
    digest = sha256()
    for text in json.JSONEncoder(
        sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).iterencode(metadata):
        digest.update(text.encode())

    def add(name, raw):
        digest.update(name.encode() + b"\0")
        digest.update(len(raw).to_bytes(8, "little"))
        digest.update(raw)

    add(
        "node_ids",
        memoryview(np.ascontiguousarray(project.node_ids, dtype="<i8")).cast("B"),
    )
    add(
        "points",
        memoryview(np.ascontiguousarray(project.points, dtype="<f8").ravel()).cast("B"),
    )
    for family, table in sorted(project.elements.items()):
        for key, array in [
            ("ids", table.ids),
            ("part_ids", table.part_ids),
            ("conn", table.connectivity),
        ]:
            add(
                f"{family}/{key}",
                memoryview(np.ascontiguousarray(array, dtype="<i8").ravel()).cast("B"),
            )
    for name, raw in sorted(project.members.items()):
        if name != SNAPSHOT_MEMBER:
            add(name, raw)
    return digest.hexdigest()


def _compatibility_archive(project, document_id, path):
    metadata = deepcopy(project.metadata)
    metadata.pop("caelab_snapshot", None)
    members = {
        name: raw for name, raw in project.members.items() if name != SNAPSHOT_MEMBER
    }
    return FeatureArchive(
        document_id,
        "beid",
        {"schema": 1, "metadata": metadata, "source": str(path)},
        members,
    )


def _snapshot_file(session, path):
    # Saving this detached view cannot change the live path, dirty state or
    # notify the GUI. Core v7 validation/encoding remains the single codec.
    view = copy(session)
    view.document = copy(session.document)
    view.document.resources = dict(session.document.resources)
    view._listeners = []
    view.save_project(path)


def _file_hash(path):
    digest = sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _extract_snapshot(source, target, expected_hash):
    digest = sha256()
    with zipfile.ZipFile(source) as archive:
        require_disk(
            target.parent,
            archive.getinfo(SNAPSHOT_MEMBER).file_size,
            label="Embedded working document",
        )
        with archive.open(SNAPSHOT_MEMBER) as incoming, target.open("wb") as outgoing:
            for chunk in iter(lambda: incoming.read(CHUNK_BYTES), b""):
                digest.update(chunk)
                outgoing.write(chunk)
    if digest.hexdigest() != expected_hash:
        raise ValueError("Embedded working document hash does not match its manifest")


def _mesh_deck(project):
    """A mesh-only project has no solver units or complete material definitions."""
    text = [
        "#RADIOSS STARTER",
        "/BEGIN",
        project.metadata.get("name", "Beid mesh"),
        "      2026         0",
        "",
        "",
        "/NODE",
    ]
    text.extend(
        integer(int(n)) + "".join(real(float(v)) for v in p)
        for n, p in zip(project.node_ids, project.points)
    )
    records = {int(p["part_id"]): p for p in project.metadata.get("parts", [])}
    used = {int(p) for table in project.elements.values() for p in table.part_ids}
    for part in sorted(used):
        p = records.get(part, {})
        text.extend(
            [
                f"/PART/{part}",
                str(p.get("name", f"Part {part}"))[:100],
                f"{int(p.get('prop_id',0)):10d}{int(p.get('material_id',0)):10d}{0:10d}",
            ]
        )
    for family, table in project.elements.items():
        for part in sorted(set(map(int, table.part_ids))):
            text.append(f"/{family}/{part}")
            for eid, nodes, pid in zip(table.ids, table.connectivity, table.part_ids):
                if int(pid) != part:
                    continue
                row = "".join(integer(int(n)) for n in nodes)
                (
                    text.extend([integer(int(eid)), row])
                    if family == "TETRA10"
                    else text.append(integer(int(eid)) + row)
                )
    return ("\n".join([*text, "/END", ""])).encode("latin1", "replace")


def _public_cad_digest(project):
    data = {
        key: project.metadata.get(key, [])
        for key in ("cad_bodies", "cad_items", "parts")
    }
    digest = sha256(
        json.dumps(
            data,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode()
    )
    names = sorted(
        {
            body[key]
            for body in data["cad_bodies"]
            for key in ("brep_file", "step_file")
            if body.get(key)
        }
    )
    for name in names:
        raw = project.members.get(name)
        digest.update(
            name.encode()
            + b"\0"
            + (b"missing" if raw is None else sha256(raw).digest())
        )
    return digest.hexdigest()


def _cad_archive(project, document_id):
    extension = project.metadata.get("caelab_cad_document")
    if extension and extension.get("public_sha256") == _public_cad_digest(project):
        files = {
            safe_member(name): project.members[safe_member(member)]
            for name, member in extension["assets"].items()
        }
        return FeatureArchive(
            document_id, "cad-document", deepcopy(extension["data"]), files
        )
    bodies = []
    files = {}
    items = {
        item.get("body_uid"): item for item in project.metadata.get("cad_items", [])
    }
    styles = {
        "solid": "shaded",
        "solid_edges": "shaded_edges",
        "wireframe": "wireframe",
        "points": "points",
    }
    for index, body in enumerate(project.metadata.get("cad_bodies", [])):
        uid = str(body.get("uid", f"body-{index}"))
        item = items.get(uid, {})
        member = next(
            (
                body.get(key)
                for key in ("brep_file", "step_file")
                if body.get(key) in project.members
            ),
            None,
        )
        if not member or member not in project.members:
            raise ValueError(f"CAD body {uid} has no exact geometry asset")
        asset = f"bodies/{index:06d}" + Path(member).suffix.lower()
        files[asset] = project.members[member]
        metadata = {
            "uid": uid,
            "name": body.get("name", ""),
            "color": item.get("color") or body.get("color") or [0.72, 0.76, 0.82],
            "visible": item.get("visible", True),
            "style": styles.get(item.get("cad_mode", "solid_edges"), "shaded_edges"),
            "opacity": item.get("opacity", body.get("opacity", 1.0)),
            "part_id": body.get("part_id"),
            "source_file": body.get("source_file"),
            "provenance": body.get("origin", "beid-import"),
            "recipe": deepcopy(body.get("recipe", body.get("ribmid2_settings", {}))),
            "metadata": {
                "beid": deepcopy(body),
                "is_midsurface": bool(body.get("is_midsurface", False)),
                "units": body.get("units"),
                "source_units": body.get("source_units"),
            },
            "brep": asset,
        }
        bodies.append(metadata)
    return (
        FeatureArchive(
            document_id,
            "cad-document",
            {
                "schema": 1,
                "bodies": bodies,
                "parts": {},
                "properties": {},
                "subsets": {},
            },
            files,
        )
        if bodies
        else None
    )


def stage_beid(path, *, progress=None, cancelled=None):
    path = Path(path).expanduser().resolve()
    project = read_beid(path, skip_members=(SNAPSHOT_MEMBER,))
    extension = project.metadata.get("caelab_snapshot")
    with zipfile.ZipFile(path) as archive:
        has_snapshot = SNAPSHOT_MEMBER in archive.namelist()
    if (
        extension
        and extension.get("schema") == 1
        and extension.get("public_sha256") == _public_digest(project)
        and has_snapshot
    ):
        if cancelled and cancelled():
            raise InterruptedError("File operation cancelled")
        with tempfile.TemporaryDirectory(prefix="caelab-beid-state-") as folder:
            snapshot = Path(folder) / "state.caeprep"
            _extract_snapshot(path, snapshot, extension.get("sha256"))
            staged = PrepSession()
            staged.open_project(snapshot)
        staged._source_paths.add(str(path))
        staged._source_path = str(path)
        compat = _compatibility_archive(project, staged.document.id, path)
        staged.document.resources[compat.id] = compat
        staged.document.mark_saved(str(path))
        validate_readonly(staged)
        return staged
    with tempfile.TemporaryDirectory(prefix="caelab-beid-") as folder:
        folder = Path(folder)
        rad = folder / "rad"
        rad.mkdir()
        for name, raw in project.members.items():
            if name.startswith("rad/"):
                destination = folder / safe_member(name)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(raw)
        root = rad / "project.rad"
        has_engine = False
        # The public Beid root is authoritative when no validated complete
        # working snapshot is used. Private split copies may be stale after
        # another application saves or edits rad/project.rad.
        if root.exists():
            raw = root.read_bytes()
            lines = raw.splitlines(keepends=True)
            end = next(
                (i for i, line in enumerate(lines) if line.strip().upper() == b"/END"),
                None,
            )
            trailing = b"".join(lines[end + 1 :]) if end is not None else b""
            if re.search(rb"^/", trailing, re.M):
                if not any(
                    entry[1] == "engine"
                    for entry in project.metadata.get("rad_card_origins", [])
                    if isinstance(entry, list) and len(entry) == 2
                ):
                    raise ValueError(
                        "Cards after the Starter END have no verified Engine origin"
                    )
                root = rad / "project_0000.rad"
                root.write_bytes(b"".join(lines[: end + 1]))
                (rad / "project_0001.rad").write_bytes(trailing)
                has_engine = True
        else:
            root.write_bytes(_mesh_deck(project))
        staged = stage_native(
            root, include_engine=has_engine, progress=progress, cancelled=cancelled
        )
    staged.document.name = project.metadata.get("name", path.stem)
    staged._source_paths = {str(path)}
    staged._source_path = str(path)
    compat = _compatibility_archive(project, staged.document.id, path)
    staged.document.resources[compat.id] = compat
    cad = _cad_archive(project, staged.document.id)
    if cad:
        staged.document.resources[cad.id] = cad
    view = staged.mesh_view()
    cached = set(map(int, project.node_ids))
    actual = set(map(int, view["node_ids"]))
    if cached != actual:
        staged._diagnostics.append(
            {
                "severity": "warning",
                "code": "beid_cache_mismatch",
                "message": "Native deck nodes differ from the saved display cache; native deck data is active.",
                "cached_nodes": len(cached),
                "native_nodes": len(actual),
            }
        )
    if not staged.document.resources[staged._root_id].unit_context().get("global"):
        staged._diagnostics.append(
            {
                "severity": "warning",
                "code": "units_required",
                "message": "Declare mass, length and time units before native solver export.",
            }
        )
    if extension:
        staged._diagnostics.append(
            {
                "severity": "warning",
                "code": "beid_external_edit",
                "message": "The interoperable Beid data changed outside this application. Its native data is active; the old working-document snapshot was not restored.",
            }
        )
    staged.document.mark_saved(str(path))
    return staged


def open_beid(session, path, **kwargs):
    staged = stage_beid(
        path,
        progress=kwargs.pop("progress", None),
        cancelled=kwargs.pop("cancelled", None),
    )
    return install_staged(session, staged, **kwargs)


def project_from_session(session):
    validate_readonly(session)
    archive = load_feature(session, "beid")
    metadata = deepcopy(archive["data"]["metadata"]) if archive else {}
    members = {
        name: raw
        for name, raw in (archive["files"] if archive else {}).items()
        if name != SNAPSHOT_MEMBER
    }
    metadata.update(format="beid", version="1.0", name=session.document.name)
    for key in (
        "settings",
        "parts",
        "cad_items",
        "cad_bodies",
        "mesh_controls",
        "mixed_element_parts",
        "rad_card_origins",
    ):
        metadata.setdefault(key, {} if key == "settings" else [])
    view = session.mesh_view()
    nodes = np.asarray(view["node_ids"], np.int64)
    points = np.asarray(view["points"], float).reshape(-1, 3)
    if len(np.unique(nodes)) != len(nodes) or any(
        len(owners) != 1 for owners in view.get("node_resources", {}).values()
    ):
        raise ValueError(
            "Resolve ambiguous native node IDs before saving a Beid mesh cache"
        )
    tables = {}
    groups = {}
    families = {
        "triangle": "SH3N",
        "quad": "SHELL",
        "tetra": "TETRA4",
        "tetra10": "TETRA10",
        "hexahedron": "BRICK",
        "wedge": "PENTA6",
        "line": "BEAM",
    }
    for cell in view["cells"]:
        family = cell.get("formulation") or families.get(cell["type"])
        if family not in (
            "SHELL",
            "SH3N",
            "BRICK",
            "TETRA4",
            "TETRA10",
            "PENTA6",
            "BEAM",
            "TRUSS",
            "SPRING",
            "SPHCEL",
        ):
            raise ValueError(f"Beid mesh cache does not support {family}")
        groups.setdefault(family, []).append(cell)
    for family, cells in groups.items():
        tables[family] = ElementTable(
            np.array([c["id"] for c in cells], np.int64),
            np.array([c.get("part_id", 0) or 0 for c in cells], np.int64),
            np.array([c["nodes"] for c in cells], np.int64),
        )
    roots = graph_roots(session)
    metadata["caelab_file_roots"] = []
    origins = []
    combined = []
    for root in roots:
        root_member = (
            "rad/" + ("project_0000.rad" if len(roots) > 1 else "project.rad")
            if root["role"] == "starter"
            else "rad/project_0001.rad"
        )
        metadata["caelab_file_roots"].append(
            {"role": root["role"], "member": root_member}
        )
        view = _root_view(session, root)
        logical = {
            rid: root_member[4:] if rid == root["resource_id"] else safe_member(path)
            for rid, path in view._paths.items()
        }
        payloads = {}
        expected = {}
        complete = True
        for rid, path in logical.items():
            resource = session.document.resources[rid]
            raw = resource.render()
            included = []
            for ordinal in range(len(resource.include_directives)):
                child = session._include_bindings.get((rid, ordinal))
                if child not in logical:
                    complete = False
                else:
                    included.append(logical[child])
            if (
                rid == root["resource_id"]
                and root["role"] == "starter"
                and view._source_roots()
            ):
                lines = raw.decode("latin1").splitlines(keepends=True)
                end = next(
                    (
                        i
                        for i, line in enumerate(lines)
                        if line.strip().upper() == "/END"
                    ),
                    len(lines),
                )
                lines[end:end] = [
                    f"#include {logical[source]}{resource.newline}"
                    for source in view._source_roots()
                ]
                raw = "".join(lines).encode("latin1")
                included.extend(logical[source] for source in view._source_roots())
            payloads[path] = raw
            expected[path] = tuple(included)
        # Requalify only paths needed to keep the existing include bindings
        # after the root filename changes; untouched payloads stay exact.
        if complete:
            view._qualify_export_includes(
                root_member[4:], payloads, expected, include_lookup(payloads)
            )
        for name, raw in payloads.items():
            members["rad/" + name] = raw
        seen = set()

        def record_origins(rid):
            if rid in seen:
                return
            seen.add(rid)
            resource = session.document.resources[rid]
            events = [(card.start, "card", card) for card in resource.cards]
            events.extend(
                (directive.header_row, "include", ordinal)
                for ordinal, directive in enumerate(resource.include_directives)
            )
            for _, kind, value in sorted(events, key=lambda item: item[0]):
                if kind == "include":
                    child = session._include_bindings.get((rid, value))
                    if child:
                        record_origins(child)
                else:
                    if (
                        rid == root["resource_id"]
                        and root["role"] == "starter"
                        and value.keyword.upper() == "/END"
                    ):
                        for source in view._source_roots():
                            record_origins(source)
                    words = value.keyword.strip("/").split("/")
                    base = "/" + "/".join(
                        word for word in words if not word.lstrip("-").isdigit()
                    )
                    origins.append([base, root["role"]])

        record_origins(root["resource_id"])
        for source in view._source_roots():
            record_origins(source)
        combined.append(payloads[root_member[4:]])
    members["rad/project.rad"] = b"\n".join(combined)
    metadata["rad_card_origins"] = origins
    old_parts = {int(p["part_id"]): p for p in metadata["parts"]}
    parts = []
    for resource in session._deck_resources():
        for card in resource.cards:
            if not re.fullmatch(r"/PART/\d+", card.keyword, re.I):
                continue
            pid = int(card.keyword.split("/")[2])
            record = deepcopy(
                old_parts.get(
                    pid,
                    {
                        "part_id": pid,
                        "color": [0.6, 0.6, 0.8],
                        "visible": True,
                        "body_uid": "",
                        "cad_mode": "solid_edges",
                    },
                )
            )
            record["name"] = resource.lines[card.data[0]].strip() if card.data else ""
            row = resource.lines[card.data[1]] if len(card.data) > 1 else ""
            record.update(
                prop_id=int(row[:10].strip() or 0),
                material_id=int(row[10:20].strip() or 0),
            )
            parts.append(record)
    metadata["parts"] = parts
    cad = load_feature(session, "cad-document")
    if cad:
        assets = {}
        for name, raw in cad["files"].items():
            member = "caelab/cad-document/" + safe_member(name)
            members[member] = raw
            assets[name] = member
        metadata["caelab_cad_document"] = {
            "schema": 1,
            "data": deepcopy(cad["data"]),
            "assets": assets,
        }
        metadata["cad_bodies"] = []
        metadata["cad_items"] = []
        for index, body in enumerate(cad["data"]["bodies"]):
            asset = body["brep"]
            raw = cad["files"][asset]
            uid = body["uid"]
            member = f"cad/{index:06d}" + Path(asset).suffix
            members[member] = raw
            old = deepcopy(body.get("metadata", {}).get("beid", {}))
            old.update(
                uid=uid,
                name=body["name"],
                color=body["color"],
                part_id=body.get("part_id"),
                origin=body.get("provenance", "independent"),
                recipe=body.get("recipe", {}),
                units=body.get("metadata", {}).get("units"),
                source_units=body.get("metadata", {}).get("source_units"),
                source_file=body.get("source_file"),
            )
            old[
                "brep_file" if Path(asset).suffix.lower() == ".brep" else "step_file"
            ] = member
            metadata["cad_bodies"].append(old)
            metadata["cad_items"].append(
                {
                    "item_id": index + 1,
                    "body_uid": uid,
                    "name": body["name"],
                    "color": body["color"],
                    "visible": body.get("visible", True),
                    "opacity": body.get("opacity", 1.0),
                    "cad_mode": {"shaded": "solid", "shaded_edges": "solid_edges"}.get(
                        body.get("style"), body.get("style", "solid_edges")
                    ),
                }
            )
    project = BeidProject(metadata, nodes, points, tables, members).validate()
    if cad:
        metadata["caelab_cad_document"]["public_sha256"] = _public_cad_digest(project)
    return project


def save_beid(session, path):
    with session._lock:
        require_declared_units(session)
        target = Path(path).expanduser().resolve()
        if target.suffix.lower() != ".beid":
            target = target.with_suffix(".beid")
        current = session.document.save_state.path
        same_project = (
            current is not None
            and target == Path(current).resolve()
            and target.suffix.lower() == ".beid"
        )
        if session._protected(target) and not same_project:
            raise ValueError("Save As cannot overwrite a protected source file")
        project = project_from_session(session)
        with tempfile.TemporaryDirectory(prefix="caelab-beid-state-") as folder:
            snapshot = Path(folder) / "state.caeprep"
            _snapshot_file(session, snapshot)
            project.metadata["caelab_snapshot"] = {
                "schema": 1,
                "member": SNAPSHOT_MEMBER,
                "public_sha256": _public_digest(project),
                "sha256": _file_hash(snapshot),
            }
            result = write_beid(
                project, target, stream_members={SNAPSHOT_MEMBER: snapshot}
            )
        session.document.mark_saved(str(result))
        session._notify("save")
        return {
            "path": str(result),
            "document_id": session.document.id,
            "revision": session.document.revision,
        }
