"""Material-owned native cards, reviewed before one structural transaction."""
from __future__ import annotations

from dataclasses import dataclass
import re

from . import CardDocument, CardError, CardRegistry, create_card
from .session import CardTarget, capture, creation_resource


FAMILIES = ("/FAIL", "/EOS", "/VISC", "/NONLOCAL", "/ALE/MAT", "/EULER/MAT")


def attachment_family(keyword):
    token = str(keyword).strip().split()[0].upper() if str(keyword).strip() else ""
    return next((stem for stem in FAMILIES if token == stem or token.startswith(stem + "/")), None)


def _native_id(header, stem):
    tail = header.strip().split()[0][len(stem):].strip("/").split("/")
    # Never fall through an invalid ID and accidentally interpret UNIT as MAT.
    slot = 0 if tail and re.fullmatch(r"[+-]?[0-9]+", tail[0]) else 1
    if len(tail) > slot and re.fullmatch(r"[+-]?[0-9]+", tail[slot]):
        return int(tail[slot])
    return None


def attachments(session, material_id, family=None):
    return tuple(item for item in session.list_cards()
                 if (stem := attachment_family(item['keyword'])) is not None
                 and (family is None or stem == family)
                 and _native_id(item['keyword'], stem) == material_id)


def material_identity(card):
    if not card.schema.keyword.startswith('/MAT/'):
        raise CardError('Select an existing material before attaching a material option.')
    fields = [f for f in card.fields if f.path.startswith('header.')
              and f.spec.reference == 'MAT' and f.spec.role == 'identity']
    if len(fields) != 1 or type(fields[0].value) is not int or fields[0].value <= 0:
        raise CardError('The material needs one valid positive native ID.')
    return fields[0].value


def _unique_material(session, material_id, source_card_id):
    matches = [x for x in session.list_cards() if x['keyword'].upper().startswith('/MAT/')
               and _native_id(x['keyword'], '/MAT') == material_id]
    if len(matches) != 1 or matches[0]['id'] != source_card_id:
        raise CardError('The native material ID is ambiguous. Resolve duplicate material definitions first.')


def _destination(session, material_resource_id, resource_id=None):
    from ..files.native import graph_roots
    source = session._model_resource(material_resource_id)
    owners = [root for root in graph_roots(session) if root['role'] == 'starter'
              and material_resource_id in root['resources']]
    if not source.is_include:
        if not owners or resource_id not in (None, source.id):
            raise CardError('A material in a Starter root keeps its attached cards in that file.')
        return source, True
    roots = list(dict.fromkeys(root['resource_id'] for root in owners))
    if resource_id is None:
        if len(roots) != 1:
            raise CardError('Choose the owning Starter root for this included material.')
        resource_id = roots[0]
    if resource_id not in roots:
        raise CardError('Choose a Starter root that includes the selected material.')
    return session._model_resource(resource_id), False


def _check_schema(schema):
    stem = attachment_family(schema.keyword)
    if stem is None or not schema.header_fields:
        raise CardError('This native type is not a material attachment.')
    first = schema.header_fields[0]
    if schema.header_references.get(first) != 'MAT' or schema.header_roles.get(first) == 'identity':
        raise CardError('This registered type does not declare its material reference in the keyword.')
    return stem, first


@dataclass(frozen=True)
class AttachmentDraft:
    material: CardTarget
    target: CardTarget
    material_id: int
    family: str
    candidate: CardDocument
    after_id: str | None
    existing: tuple[dict, ...]
    placement: str


def prepare_attachment(session, material_card_id, keyword, *, version=None,
                       resource_id=None, registry=None):
    registry = registry or CardRegistry.builtin()
    with session._lock:
        material = capture(session, material_card_id, version=version)
        source = CardDocument(material.source, registry.get(material.source.splitlines()[0], material.version), material.version)
        material_id = material_identity(source)
        _unique_material(session, material_id, material_card_id)
        schema = registry.get(keyword, material.version)
        stem, header = _check_schema(schema)
        existing = attachments(session, material_id, stem)
        if existing and stem != '/FAIL':
            raise CardError(f'Material {material_id} already has {stem}. A second card would replace its solver settings.')
        resource, adjacent = _destination(session, material.resource_id, resource_id)
        creation_resource(session, schema, resource.id)
        target = capture(session, resource_id=resource.id, version=material.version)
        candidate = create_card(schema, {'header.' + header: material_id},
                                version=material.version, newline=resource.newline, use_defaults=False)
        after_id = None
        after_end = False
        if adjacent:
            start = next(i for i, item in enumerate(resource.cards) if item.id == material_card_id)
            after_end = any(item.keyword.strip().upper() == '/END' for item in resource.cards[:start])
            if not after_end:
                after_id = material_card_id
                for item in resource.cards[start + 1:]:
                    following_stem = attachment_family(item.keyword)
                    if following_stem is None or _native_id(item.keyword, following_stem) != material_id:
                        break
                    after_id = item.id
        return AttachmentDraft(material, target, material_id, stem, candidate, after_id, existing,
            'Before /END. The source material is after /END and will not be read by the solver; repair its placement.' if after_end else
            'After this material and its contiguous attached cards.' if after_id is not None else
            'In the owning Starter root, before /END. The included material file is unchanged.')


def commit_attachment(session, draft, candidate=None):
    candidate = candidate if candidate is not None else draft.candidate
    stem, header = _check_schema(candidate.schema)
    if candidate.schema.keyword != draft.candidate.schema.keyword or stem != draft.family:
        raise CardError('Prepare a fresh attachment after changing its type.')
    if candidate.version != draft.target.version:
        raise CardError('Prepare a fresh attachment after changing its native format version.')
    if candidate.get('header.' + header) != draft.material_id or candidate.errors:
        raise CardError('The attachment must retain its material ID and contain valid native values.')
    with session._lock:
        session._check_model_edit(draft.target.revision, draft.target.document_id)
        if session.card_text(draft.material.card_id) != draft.material.source:
            raise CardError('The material changed. Prepare the attachment again.')
        _unique_material(session, draft.material_id, draft.material.card_id)
        if draft.family != '/FAIL' and attachments(session, draft.material_id, draft.family):
            raise CardError('A singleton material attachment already exists.')
        resource, adjacent = _destination(session, draft.material.resource_id, draft.target.resource_id)
        creation_resource(session, candidate.schema, resource.id)
        text = candidate.text
        if not text.endswith(('\n', '\r')):
            text += resource.newline
        state, identity = resource.inserted_state(text, after_id=draft.after_id if adjacent else None)
        change = session.dispatcher.execute(resource.id, state,
            f'Attach {candidate.schema.keyword} to material {draft.material_id}',
            object_ids=(draft.material.card_id, identity), expected_revision=draft.target.revision, kind='structure')
        return {'card_id': identity, 'resource_id': resource.id,
                'change': change.to_dict() if change else None}
