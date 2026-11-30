"""Typed native ID offsets, explicit collision checks and one-Undo append."""

from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4
from hashlib import sha256
import re
from ...application.feature_archives import FeatureArchive, load_feature
from ...radioss.modeling import native_identity
from ..cards import CardRegistry, CardDocument
from ..cards.model import CardError
from .native import stage_native, readonly_ids


@dataclass(frozen=True)
class AppendPlan:
    document_id: str
    revision: int
    epoch: str
    source: str
    offset: int
    cards: tuple[str, ...]
    definitions: tuple[tuple[str, int, int], ...]
    files: dict[str, bytes]


def _version(session):
    root = session.document.resources[session._root_id]
    card = next((c for c in root.cards if c.keyword.upper() == "/BEGIN"), None)
    return int(root.lines[card.data[1]][:10]) if card and len(card.data) >= 2 else 2026


def _documents(session, registry):
    version = _version(session)
    documents = []
    definitions = {}
    references = []
    for resource in session._deck_resources():
        for card in resource.cards:
            if card.keyword.upper() in ("/BEGIN", "/END"):
                continue
            if card.keyword.upper().startswith(("/SUBMODEL", "/SUBDOMAIN")):
                raise ValueError("Nested solver ID-offset scopes cannot be appended")
            # File directives belong to the source file graph, not the copied
            # native card. The original files remain in the append archive.
            omitted = {d.header_row for d in resource.include_directives}
            omitted.update(
                d.filename_row
                for d in resource.include_directives
                if d.filename_row is not None
            )
            text = "".join(
                resource.lines[i]
                for i in range(card.start, card.stop)
                if i not in omitted
            )
            try:
                schema = registry.get(card.keyword, version)
                document = CardDocument(text, schema, version)
            except CardError as exc:
                raise ValueError(
                    f"{resource.name} {card.keyword}: no complete typed offset contract ({exc})"
                ) from exc
            if document.errors:
                raise ValueError(
                    f"{card.keyword}: invalid fields prevent a verified ID offset"
                )
            if any(
                document.lines[i].strip()
                and not document.lines[i].lstrip().startswith(("#", "$"))
                for i in document.unmodeled_lines
            ):
                raise ValueError(
                    f"{card.keyword}: unmodeled rows prevent a complete reference offset"
                )
            fields = []
            fallback = native_identity(card.keyword)
            for value in document.fields:
                ns = value.spec.reference
                role = value.spec.role
                if (
                    fallback
                    and value.path.startswith("header.")
                    and value.value == fallback[1]
                    and role == "value"
                ):
                    ns, role = fallback[0], "identity"
                    fallback = None
                if (
                    ns
                    and role in ("identity", "reference")
                    and value.value not in (None, 0)
                ):
                    identifier = int(value.value)
                    if identifier < 0 and value.spec.negative_semantics == "literal":
                        continue
                    identifier = abs(identifier)
                    key = (ns, identifier)
                    fields.append((value, ns, role))
                    if role == "identity":
                        if key in definitions:
                            raise ValueError(f"duplicate source {ns} ID {identifier}")
                        definitions[key] = (resource.id, card.id)
                    else:
                        references.append((key, card.keyword, value.path))
            documents.append((document, fields))
    return documents, definitions, references


def plan_append(session, path, *, offset=None, registry=None):
    registry = registry or CardRegistry.builtin()
    source = stage_native(path, include_engine=False)
    if readonly_ids(source):
        raise ValueError("Initial-state files cannot be ID-offset or appended")
    if any(d.get("unresolved_include") for d in source._diagnostics):
        raise ValueError("Resolve every source include before appending")
    with session._lock:
        session._check_model_edit(None, None)

        def units(s):
            return s.document.resources[s._root_id].unit_context().get("global")

        if not units(source) or units(source) != units(session):
            raise ValueError(
                "Append requires equal explicitly declared mass, length and time units"
            )
        incoming, definitions, references = _documents(source, registry)
        _, existing, _ = _documents(session, registry)
        if offset is None:
            offset = max((value for _, value in existing), default=0)
        if type(offset) is not int or offset < 0:
            raise ValueError("ID offset must be a nonnegative integer")
        mapping = {key: value + offset for key in definitions for _, value in [key]}
        if any(value > 9999999999 for value in mapping.values()):
            raise ValueError("Offset would overflow a ten-column native ID")
        collisions = [
            (ns, target)
            for (ns, _), target in mapping.items()
            if (ns, target) in existing
        ]
        if collisions:
            raise ValueError(
                "ID offset collides with existing native definitions: "
                + str(collisions[:10])
            )
        missing = [
            (key, card, field)
            for key, card, field in references
            if key not in definitions
        ]
        if missing:
            raise ValueError(
                "Incoming references do not resolve inside the source: "
                + str(missing[:10])
            )
        cards = []
        for document, fields in incoming:
            edits = {
                value.path: (-1 if int(value.value) < 0 else 1)
                * mapping[ns, abs(int(value.value))]
                for value, ns, _ in fields
            }
            cards.append(document.edit(edits).text)
        files = {source._paths[r.id]: r.raw for r in source._deck_resources()}
        return AppendPlan(
            session.document.id,
            session.document.revision,
            session._document_epoch,
            str(Path(path).resolve()),
            offset,
            tuple(cards),
            tuple((ns, old, new) for (ns, old), new in sorted(mapping.items())),
            files,
        )


def apply_append(session, plan):
    with session._lock:
        if (
            session.document.id,
            session.document.revision,
            session._document_epoch,
        ) != (plan.document_id, plan.revision, plan.epoch):
            raise ValueError(
                "Append plan is stale; inspect against the current model again"
            )
        target = session._model_resource(None)
        state, identities = target.inserted_states(plan.cards)
        previous = load_feature(session, "file-appends") or {
            "data": {"schema": 1, "entries": []},
            "files": {},
        }
        token = str(uuid4())
        records = []
        files = dict(previous["files"])
        for logical, raw in plan.files.items():
            member = f"{token}/{logical}"
            files[member] = raw
            records.append(
                {"path": logical, "member": member, "sha256": sha256(raw).hexdigest()}
            )
        data = previous["data"]
        data["entries"].append(
            {
                "id": token,
                "source": plan.source,
                "offset": plan.offset,
                "id_map": [list(row) for row in plan.definitions],
                "files": records,
                "card_ids": list(identities),
            }
        )
        archive = FeatureArchive(session.document.id, "file-appends", data, files)
        additions = () if archive.id in session.document.resources else (archive,)
        change = session.dispatcher.execute_many(
            {target.id: state, archive.id: archive.snapshot()},
            "Append model with explicit ID offset",
            additions=additions,
            expected_revision=plan.revision,
            kind="structure",
        )
        session._source_paths.add(plan.source)
        session._source_paths.update(
            str((Path(plan.source).parent / logical).resolve())
            for logical in plan.files
        )
        return {
            "offset": plan.offset,
            "card_ids": identities,
            "id_map": plan.definitions,
            "change": change.to_dict() if change else None,
        }
