"""Staged Starter/Engine import and atomic native-copy export.

File ownership is explicit. Engine files form an independent include graph;
initial-state resources retain their exact imported bytes and are immutable.
The files feature archive supplies persistent roles for the core codec hooks.
"""

from copy import copy
from hashlib import sha256
from pathlib import Path
import math, re
from ...application import PrepSession
from ...application.feature_archives import FeatureArchive, load_feature
from ...cae_core import PrepError
from ...radioss import DeckResource


def file_metadata(session):
    archive = load_feature(session, "files") if session.document is not None else None
    return (
        archive["data"]
        if archive
        else {
            "schema": 1,
            "roots": [
                {
                    "role": "starter",
                    "resource_id": session._root_id,
                    "resources": list(session._paths),
                }
            ],
            "readonly": {},
        }
    )


def graph_roots(session):
    return file_metadata(session)["roots"]


def readonly_ids(session):
    return frozenset(file_metadata(session).get("readonly", {}))


def validate_readonly(session, states=None):
    """Core hooks call this before publishing edits or exporting any files."""
    metadata = file_metadata(session)
    for rid, digest in metadata.get("readonly", {}).items():
        resource = session.document.resources.get(rid)
        if not isinstance(resource, DeckResource):
            raise PrepError(
                "readonly_source_missing", "An initial-state resource is missing."
            )
        raw = resource.render()
        if states is not None and rid in states:
            candidate = DeckResource(
                resource.raw, resource_id=rid, name=resource.name, is_include=True
            )
            candidate.restore(states[rid])
            raw = candidate.render()
        if sha256(raw).hexdigest() != digest:
            raise PrepError(
                "readonly_initial_state",
                "Solver initial-state (.sta) files cannot be edited or rewritten.",
                {"resource_id": rid, "name": resource.name},
            )


def _cancelled(cancelled):
    if cancelled and cancelled():
        raise InterruptedError("File operation cancelled")


def stage_native(path, *, include_engine=True, progress=None, cancelled=None):
    path = Path(path).expanduser().resolve()
    _cancelled(cancelled)
    staged = PrepSession()
    staged.open_rad(path, progress=progress, cancelled=cancelled)
    if progress:
        progress({"phase": "starter", "files": len(staged._paths), "path": str(path)})
    roots = [
        {
            "role": "starter",
            "resource_id": staged._root_id,
            "resources": list(staged._paths),
        }
    ]
    match = re.match(r"^(.*)_0000\.rad$", path.name, re.I)
    engine_path = (
        path.with_name(match.group(1) + "_0001.rad")
        if match
        else (
            path.with_name(path.stem + "_0001.rad")
            if path.suffix.lower() == ".rad" and not path.stem.lower().endswith("_0001")
            else None
        )
    )
    if include_engine and engine_path and engine_path.is_file():
        _cancelled(cancelled)
        engine = PrepSession()
        engine.open_rad(engine_path, progress=progress, cancelled=cancelled)
        by_path = {logical.casefold(): rid for rid, logical in staged._paths.items()}
        mapping = {}
        for rid, logical in engine._paths.items():
            existing = by_path.get(logical.casefold())
            if existing is not None:
                if (
                    staged.document.resources[existing].raw
                    != engine.document.resources[rid].raw
                ):
                    raise ValueError("Starter and Engine claim conflicting file bytes")
                mapping[rid] = existing
            else:
                mapping[rid] = rid
                staged.document.resources[rid] = engine.document.resources[rid]
                staged._paths[rid] = logical
        for (owner, ordinal), child in engine._include_bindings.items():
            staged._include_bindings[mapping[owner], ordinal] = mapping[child]
        staged._source_paths.update(engine._source_paths)
        staged._diagnostics.extend(
            {
                **d,
                "resource_id": mapping.get(d.get("resource_id"), d.get("resource_id")),
            }
            for d in engine._diagnostics
        )
        roots.append(
            {
                "role": "engine",
                "resource_id": mapping[engine._root_id],
                "resources": [mapping[rid] for rid in engine._paths],
            }
        )
        if progress:
            progress(
                {
                    "phase": "engine",
                    "files": len(engine._paths),
                    "path": str(engine_path),
                }
            )
    readonly = {
        rid: sha256(resource.raw).hexdigest()
        for rid, resource in staged.document.resources.items()
        if isinstance(resource, DeckResource)
        and Path(staged._paths[rid]).suffix.lower() == ".sta"
    }
    feature = FeatureArchive(
        staged.document.id,
        "files",
        {"schema": 1, "roots": roots, "readonly": readonly},
        {
            f"initial-state/{rid}.sta": staged.document.resources[rid].raw
            for rid in readonly
        },
    )
    staged.document.resources[feature.id] = feature
    staged.document.mark_saved()
    _cancelled(cancelled)
    return staged


def install_staged(session, staged, *, expected_document=None, expected_revision=None):
    """Publish a fully parsed document once; failed parsing never replaces it."""
    with session._lock:
        if expected_document is not None and (
            session.document is None or session.document.id != expected_document
        ):
            raise PrepError(
                "stale_file_operation", "The document changed while loading files."
            )
        if (
            expected_revision is not None
            and session.document is not None
            and session.document.revision != expected_revision
        ):
            raise PrepError(
                "stale_file_operation", "The model was edited while loading files."
            )
        validate_readonly(staged)
        session._install(
            staged.document,
            staged._root_id,
            dict(staged._paths),
            set(staged._source_paths),
            list(staged._diagnostics),
            staged._source_path,
            include_bindings=dict(staged._include_bindings),
        )
        session._notify("document")
        return session.describe()


def open_native(
    session,
    path,
    *,
    include_engine=True,
    progress=None,
    cancelled=None,
    expected_document=None,
    expected_revision=None,
):
    staged = stage_native(
        path, include_engine=include_engine, progress=progress, cancelled=cancelled
    )
    _cancelled(cancelled)
    return install_staged(
        session,
        staged,
        expected_document=expected_document,
        expected_revision=expected_revision,
    )


def _root_view(session, root):
    """A read-only view of one root for the existing checked INCLUDE exporter."""
    view = copy(session)
    document = copy(session.document)
    engine_only = set().union(
        *(set(r["resources"]) for r in graph_roots(session) if r["role"] == "engine")
    ) - set(graph_roots(session)[0]["resources"])
    keep = (
        set(root["resources"])
        if root["role"] == "engine"
        else set(session._paths) - engine_only
    )
    document.resources = {
        rid: r
        for rid, r in session.document.resources.items()
        if (not isinstance(r, DeckResource) or rid in keep)
        and not (isinstance(r, FeatureArchive) and r.feature == "files")
    }
    view.document = document
    view._root_id = root["resource_id"]
    view._paths = {rid: path for rid, path in session._paths.items() if rid in keep}
    view._include_bindings = {
        (owner, n): target
        for (owner, n), target in session._include_bindings.items()
        if owner in keep and target in keep
    }
    view._diagnostics = [
        d
        for d in session._diagnostics
        if d.get("resource_id") in keep or not d.get("resource_id")
    ]
    if root["role"] == "engine":
        # An Engine graph does not import Starter assembly sources.
        from ...application.source_models import SourceArchiveResource

        document.resources = {
            rid: r
            for rid, r in document.resources.items()
            if not isinstance(r, SourceArchiveResource)
        }
    return view


def native_outputs(session, path):
    target = Path(path).expanduser().resolve()
    validate_readonly(session)
    require_declared_units(session)
    roots = graph_roots(session)
    if len(roots) > 1 and not target.name.lower().endswith("_0000.rad"):
        raise ValueError("A Starter/Engine export needs a filename ending in _0000.rad")
    outputs = {}
    folded = {}
    for root in roots:
        destination = (
            target
            if root["role"] == "starter"
            else target.with_name(target.name[:-9] + "_0001.rad")
        )
        view = _root_view(session, root)
        for filename, raw in view._rad_outputs(destination):
            key = str(filename).casefold()
            if key in folded and folded[key] != filename:
                raise ValueError("Native output paths differ only by letter case")
            if filename in outputs and outputs[filename] != raw:
                raise ValueError(
                    "Starter and Engine outputs conflict at a shared include path"
                )
            outputs[filename] = raw
            folded[key] = filename
    return tuple(outputs.items())


def require_declared_units(session):
    if file_metadata(session).get("requires_units") and not session.document.resources[
        session._root_id
    ].unit_context().get("global"):
        raise PrepError(
            "units_required",
            "Declare mass, length and time in /BEGIN before saving or exporting the converted model.",
            {"fields": ["mass", "length", "time"]},
        )


def declare_units(session, mass, length, time):
    """Declare existing numbers; no automatic coordinate or material scaling."""
    allowed = {
        "mass": ("Mg", "kg", "g"),
        "length": ("mm", "cm", "m"),
        "time": ("s", "ms"),
    }
    values = {"mass": mass, "length": length, "time": time}
    if any(values[k] not in choices for k, choices in allowed.items()):
        raise ValueError("Choose supported mass, length and time units")
    with session._lock:
        resource = session.document.resources[session._root_id]
        card = next((c for c in resource.cards if c.keyword.upper() == "/BEGIN"), None)
        if card is None:
            raise ValueError("Create a BEGIN card before declaring units")
        rows = [resource.lines[i].rstrip("\r\n") for i in card.data]
        if len(rows) < 2:
            raise ValueError("BEGIN needs its model name and deck version")
        unit = "".join(f"{values[k]:>20}" for k in ("mass", "length", "time"))
        text = "\n".join(["/BEGIN", rows[0], rows[1], unit, unit, ""])
        change = session.dispatcher.execute(
            resource.id,
            resource.replaced_state(card.id, text),
            "Declare converted model units",
            kind="field",
        )
        return change.to_dict() if change else None


def export_native(session, path, *, cancelled=None):
    with session._lock:
        _cancelled(cancelled)
        outputs = native_outputs(session, path)
        _cancelled(cancelled)
        session._write_output_batch(outputs)
        return {
            "path": str(Path(path).resolve()),
            "files": [str(p) for p, _ in outputs],
            "roles": graph_roots(session),
            "document_id": session.document.id,
            "revision": session.document.revision,
        }


def create_engine(session, run_name, end_time, *, expected_revision=None):
    """Add an explicit Engine root and its role/path registry as one command."""
    if not isinstance(run_name, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]*", run_name
    ):
        raise ValueError(
            "The run name must be a portable filename without spaces or separators"
        )
    if (
        isinstance(end_time, bool)
        or not math.isfinite(float(end_time))
        or float(end_time) <= 0
    ):
        raise ValueError(
            "End time must be a positive finite value in the model time unit"
        )
    with session._lock:
        session._check_model_edit(expected_revision, None)
        if any(root["role"] == "engine" for root in graph_roots(session)):
            raise ValueError("This model already has an Engine root")
        if (
            not session.document.resources[session._root_id]
            .unit_context()
            .get("global")
        ):
            raise ValueError("Declare model time units before creating an Engine")
        path = run_name + "_0001.rad"
        if path.casefold() in {value.casefold() for value in session._paths.values()}:
            raise ValueError(
                "The Engine filename collides with an existing native file"
            )
        raw = f"#RADIOSS ENGINE\n/RUN/{run_name}/1\n{float(end_time):20.12g}\n/END\n".encode(
            "ascii"
        )
        resource = DeckResource(raw, name=path, is_include=True)
        previous = load_feature(session, "files") or {
            "data": file_metadata(session),
            "files": {},
        }
        data = previous["data"]
        data["roots"].append(
            {"role": "engine", "resource_id": resource.id, "resources": [resource.id]}
        )
        data.setdefault("logical_paths", {}).update(
            {**session._paths, resource.id: path}
        )
        archive = FeatureArchive(session.document.id, "files", data, previous["files"])
        additions = (resource,) + (
            () if archive.id in session.document.resources else (archive,)
        )
        change = session.dispatcher.execute_many(
            {resource.id: resource.snapshot(), archive.id: archive.snapshot()},
            "Create Engine file",
            additions=additions,
            expected_revision=session.document.revision,
            kind="structure",
        )
        return {
            "resource_id": resource.id,
            "path": path,
            "change": change.to_dict() if change else None,
        }
