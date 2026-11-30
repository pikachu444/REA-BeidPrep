"""Native-card drafts and one-command application to the shared document."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from ...cae_core import PrepError
from .document import CardDocument
from .model import CardError
from .registry import CardRegistry


@dataclass(frozen=True)
class CardTarget:
    document_id: str
    revision: int
    resource_id: str
    card_id: str | None
    source: str
    version: int
    readonly: bool = False


def is_readonly(resource):
    first = resource.raw.decode("latin1").splitlines()[0] if resource.raw else ""
    return resource.is_include and (resource.name.lower().endswith(".sta") or first.startswith("#RADIOSS STATE FILE"))


def declared_version(session):
    """The first main-file BEGIN sets the read version, including for includes."""
    with session._lock:
        root = session._model_resource(None)
        for card in root.cards:
            if card.keyword.upper() == "/BEGIN":
                rows = [line for line in root.lines[card.start + 1:card.stop]
                        if not line.lstrip().startswith(("#", "$"))]
                try:
                    return int(rows[1][:10])
                except (IndexError, ValueError):
                    return None
    return None


def capture(session, card_id=None, *, resource_id=None, version=None):
    with session._lock:
        document = session._require()
        resource = session._find_card(card_id) if card_id else session._model_resource(resource_id)
        version = version if version is not None else declared_version(session)
        if version is None:
            raise CardError("This deck does not declare a readable version. Choose the card layout version.")
        text = session.card_text(card_id) if card_id else ""
        return CardTarget(document.id, document.revision, resource.id, card_id, text, version, is_readonly(resource))


def creation_resource(session, schema, resource_id=None):
    """Resolve an explicit native file role before preparing a new card."""
    from ..files.native import graph_roots
    roots = [root for root in graph_roots(session) if root["role"] == schema.stage]
    if not roots:
        raise CardError(f"Create or open a {schema.stage.title()} file before adding this card.")
    if resource_id is None:
        resource_id = roots[0]["resource_id"]
    if not any(resource_id in root["resources"] for root in roots):
        raise CardError(f"{schema.keyword} requires a {schema.stage.title()} file.")
    resource = session._model_resource(resource_id)
    if is_readonly(resource):
        raise CardError("Solver-written initial-state includes are read-only.")
    return resource


def commit(session, target: CardTarget, candidate: CardDocument):
    """Apply a prepared card, preserving unrelated resource bytes and one Undo."""
    if candidate.errors:
        raise CardError("Repair invalid field values before applying this card.")
    with session._lock:
        session._check_model_edit(target.revision, target.document_id)
        resource = session._model_resource(target.resource_id)
        if target.readonly or is_readonly(resource):
            raise CardError("Solver-written initial-state includes are read-only.")
        if target.card_id is not None and session.card_text(target.card_id) != target.source:
            raise CardError("The source card changed. Reload its current values.")
        if candidate.text == target.source:
            return {"card_id": target.card_id, "resource_id": resource.id, "change": None}
        text = candidate.text
        if not text.endswith(("\r", "\n")):
            text += resource.newline
        if target.card_id is None:
            creation_resource(session, candidate.schema, target.resource_id)
            state, identity = resource.inserted_state(text)
        elif text.splitlines()[0].strip() == resource.card(target.card_id).keyword:
            state = resource.replaced_state(target.card_id, text)
            identity = target.card_id
        else:
            state, identity = resource.renamed_state(target.card_id, text)
        change = session.dispatcher.execute(resource.id, state, "Edit native card " + candidate.keyword,
            object_ids=tuple(dict.fromkeys(x for x in (target.card_id, identity) if x)),
            expected_revision=target.revision, kind="structure")
        return {"card_id": identity, "resource_id": resource.id,
                "change": change.to_dict() if change else None}


def commit_type_change(session, target: CardTarget, candidate: CardDocument, *, allow_unit_loss=False):
    """A type replacement retains the native MAT/PROP reference identity."""
    if type(allow_unit_loss) is not bool:
        raise CardError('Unit-loss acknowledgement must be an explicit boolean.')
    if target.card_id is None:
        raise CardError("Load an existing material or property before changing its type.")
    registry = CardRegistry.builtin()
    source = CardDocument(target.source, registry.get(target.source.splitlines()[0], target.version), target.version)
    family = source.schema.keyword.split('/')[1]
    if family not in ('MAT', 'PROP') or not candidate.schema.keyword.startswith('/' + family + '/'):
        raise CardError("Choose a type in the same material or property family.")
    def identifier(card):
        values = [field.value for field in card.fields if field.path.startswith('header.')
                  and field.spec.reference == family and field.spec.role == 'identity']
        if len(values) != 1 or type(values[0]) is not int or values[0] <= 0:
            raise CardError("The card requires one positive native identity.")
        return values[0]
    if identifier(source) != identifier(candidate) or candidate.version != target.version:
        raise CardError("A type change must retain the native ID and declared format version.")
    old_units = [field.value for field in source.fields if field.path.startswith('header.') and field.spec.reference == 'UNIT']
    new_units = [field.value for field in candidate.fields if field.path.startswith('header.') and field.spec.reference == 'UNIT']
    supports_unit = any(candidate.schema.header_references.get(name) == 'UNIT'
                        for name in candidate.schema.header_fields)
    if supports_unit and old_units != new_units:
        raise CardError('A type change must retain the optional UNIT reference and its absence.')
    if not supports_unit and any(value is not None for value in old_units) and not allow_unit_loss:
        raise CardError('The target has no UNIT reference. Explicitly review its removal before applying.')
    return commit(session, target, candidate)


def check_references(session, registry=None, *, version=None):
    """Check declared native namespaces; report unmodeled cards separately.

    This never treats an arbitrary integer as an identity or reference, and it
    does not replace the solver's input validation.
    """
    registry = registry or CardRegistry.builtin()
    version = version if version is not None else declared_version(session)
    identities, references = defaultdict(list), []
    unmodeled, parse_errors = [], []
    with session._lock:
        for item in session.list_cards():
            try:
                schema = registry.get(item["keyword"], version)
                card = CardDocument(session.card_text(item["id"]), schema, version)
            except CardError as exc:
                unmodeled.append({"card_id": item["id"], "keyword": item["keyword"], "reason": str(exc)})
                continue
            parse_errors.extend({"card_id": item["id"], "path": path, "message": error} for path, error in card.errors)
            for value in card.fields:
                namespace = value.spec.reference
                identifier = value.value
                if not namespace or not isinstance(identifier, int) or value.error or identifier == 0:
                    continue
                if identifier < 0:
                    if value.spec.negative_semantics in ("subtract", "reverse"):
                        identifier = -identifier
                    else:
                        continue
                item_ref = {"resource_id": item["resource_id"], "card_id": item["id"], "path": value.path,
                            "namespace": namespace, "native_id": identifier}
                if value.spec.role == "identity":
                    identities[(namespace, identifier)].append(item_ref)
                else:
                    references.append(item_ref)
    known_namespaces = {namespace for namespace, identifier in identities}
    # These namespaces have explicit definitions in the registry even when the
    # model currently has none, so absence really is a missing reference.
    known_namespaces.update(("NODE", "ELEM", "MAT", "PROP", "PART", "GRNOD", "GRPART", "GRBEAM", "GRBRIC",
                            "GRSH3N", "GRSHEL", "SURF", "FUNCT", "SKEW", "UNIT", "SUBSET"))
    duplicates = [items for items in identities.values() if len(items) > 1]
    missing = [item for item in references if item["namespace"] in known_namespaces
               and (item["namespace"], item["native_id"]) not in identities]
    unchecked = [item for item in references if item["namespace"] not in known_namespaces]
    return {"duplicates": duplicates, "missing": missing, "unchecked_references": unchecked,
            "unmodeled_cards": unmodeled, "parse_errors": parse_errors,
            "identity_count": sum(map(len, identities.values())), "reference_count": len(references)}
