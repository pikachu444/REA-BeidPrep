"""Bounded typed card reads and provenance-checked atomic native creation."""
from __future__ import annotations

from collections import defaultdict
from copy import copy
from dataclasses import asdict
import json
import math

from ...cae_core import PrepError
from ...radioss.modeling import native_identity
from .document import CardDocument, create_card
from .model import CardError
from .registry import CardRegistry
from .session import creation_resource, declared_version


def obj(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


TEXT = {"type": "string"}
VERSION = {"type": "integer", "minimum": 1, "maximum": 9999}
PROVENANCE = {"oneOf": [obj({"kind": {"const": "user"}}, ("kind",)),
    obj({"kind": {"const": "document"}, "card_id": TEXT, "path": TEXT}, ("kind", "card_id", "path"))]}
SUPPLIED = obj({"value": {"type": ["string", "number", "null"]}, "provenance": PROVENANCE}, ("value", "provenance"))
COUNT = obj({"value": {"type": "integer", "minimum": 0}, "provenance": PROVENANCE}, ("value", "provenance"))
CREATE = obj({"keyword": TEXT, "values": {"type": "object", "additionalProperties": SUPPLIED},
              "repeat_counts": {"type": "object", "additionalProperties": COUNT},
              "resource_id": TEXT, "version": VERSION}, ("keyword", "values"))


def validate(value, schema, where="parameters"):
    """Validate the explicit JSON-schema subset used by these action contracts."""
    if "oneOf" in schema:
        accepted = 0
        for alternative in schema["oneOf"]:
            try: validate(value, alternative, where); accepted += 1
            except CardError: pass
        if accepted != 1: raise CardError(f"{where}: supply exactly one supported provenance shape.")
        return
    if "const" in schema and value != schema["const"]:
        raise CardError(f"{where}: unexpected discriminator.")
    kinds = schema.get("type", [])
    kinds = [kinds] if isinstance(kinds, str) else kinds
    checks = {"object": lambda: isinstance(value, dict), "array": lambda: isinstance(value, list),
              "string": lambda: isinstance(value, str), "null": lambda: value is None,
              "integer": lambda: type(value) is int,
              "number": lambda: type(value) is int or (type(value) is float and math.isfinite(value))}
    if kinds and not any(checks[kind]() for kind in kinds):
        raise CardError(f"{where}: wrong value type.")
    if isinstance(value, dict):
        if set(schema.get("required", ())) - value.keys(): raise CardError(f"{where}: required fields are missing.")
        properties = schema.get("properties", {})
        for key, item in value.items():
            declaration = properties.get(key, schema.get("additionalProperties", True))
            if declaration is False: raise CardError(f"{where}: unknown parameter {key!r}.")
            if isinstance(declaration, dict): validate(item, declaration, where + "." + key)
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", math.inf):
            raise CardError(f"{where}: array size is outside the permitted range.")
        for item in value: validate(item, schema.get("items", {}), where + "[]")
    if type(value) in (int, float):
        if value < schema.get("minimum", -math.inf) or value > schema.get("maximum", math.inf):
            raise CardError(f"{where}: number is outside the permitted range.")


class CardsAutomation:
    actions = {
        "cards.search": {"read_level": "structure", "write": False, "long": False},
        "cards.describe_type": {"read_level": "local", "write": False, "long": False},
        "cards.read": {"read_level": "full", "write": False, "long": False},
        "cards.create_batch": {"read_level": "full", "write": True, "long": False},
    }
    schemas = {
        "cards.search": obj({"query": TEXT, "keyword": TEXT, "offset": {"type": "integer", "minimum": 0},
                             "limit": {"type": "integer", "minimum": 1, "maximum": 5}}),
        "cards.describe_type": obj({"keyword": TEXT, "version": VERSION}, ("keyword",)),
        "cards.read": obj({"card_id": TEXT, "version": VERSION,
                           "fields": {"type": "array", "items": TEXT, "maxItems": 100},
                           "offset": {"type": "integer", "minimum": 0},
                           "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, ("card_id",)),
        "cards.create_batch": obj({"cards": {"type": "array", "items": CREATE, "minItems": 1, "maxItems": 100}}, ("cards",)),
    }

    def __init__(self, host, policy):
        self.host, self.session, self.policy = host, host.session, policy
        self.registry = CardRegistry.builtin()

    def dispatch(self, action, params):
        try:
            if action not in self.actions: raise CardError("Unknown card action.")
            json.dumps(params, allow_nan=False)
            validate(params, self.schemas[action])
            with self.session._lock:
                return getattr(self, action.split(".")[1])(**params)
        except (CardError, KeyError, TypeError, ValueError) as exc:
            raise PrepError("card_request", str(exc)) from None

    def search(self, query="", keyword="", offset=0, limit=5):
        matches = [item for item in self.session.list_cards()
                   if query.casefold() in (item["keyword"] + " " + item["title"]).casefold()
                   and (not keyword or item["keyword"].upper() == keyword.upper() or item["keyword"].upper().startswith(keyword.upper() + "/"))]
        return {"items": [{key: item[key] for key in ("id", "keyword", "title", "resource_id")}
                          for item in matches[offset:offset + limit]],
                "match_count": min(100, len(matches)), "count_capped": len(matches) > 100,
                "next_offset": offset + limit if offset + limit < len(matches) else None}

    def describe_type(self, keyword, version=2026):
        schema = self.registry.get(keyword, version)
        result = asdict(schema)
        # Native format tags are not executable implementation code.
        def rename(value):
            if isinstance(value, dict):
                if "code" in value: value["format_tag"] = value.pop("code")
                for nested in value.values(): rename(nested)
            elif isinstance(value, (list, tuple)):
                for nested in value: rename(nested)
        rename(result)
        return {"keyword": schema.keyword, "version": version, "schema": result}

    def _read(self, identity, version=None):
        version = declared_version(self.session) if version is None else version
        if version is None: raise CardError("Choose a native layout version for this undeclared deck.")
        source = self.session.card_text(identity)
        return CardDocument(source, self.registry.get(source.splitlines()[0], version), version)

    def read(self, card_id, version=None, fields=None, offset=0, limit=100):
        card = self._read(card_id, version)
        if fields is not None:
            selected = {field.path: field for field in card.fields}
            if set(fields) - selected.keys(): raise CardError("A requested field is missing or inactive.")
            values = [selected[path] for path in fields]
        else:
            values = list(card.fields)
        page = values[offset:offset + limit]
        return {"card_id": card_id, "keyword": card.keyword, "version": card.version,
                "revision": self.session.document.revision,
                "fields": [{"field": field.path, "value": field.value, "error": field.error,
                            "default": field.spec.default, "namespace": field.spec.reference, "role": field.spec.role}
                           for field in page], "field_count": len(values),
                "next_offset": offset + limit if offset + limit < len(values) else None}

    def _value(self, wrapper):
        provenance = wrapper["provenance"]
        value = wrapper["value"]
        if provenance["kind"] == "document":
            actual = self._read(provenance["card_id"]).get(provenance["path"])
            if type(actual) is bool or actual != value:
                raise CardError("A supplied document value no longer matches its source field.")
        return value

    @staticmethod
    def _facts(card, identity):
        definitions, references = [], []
        for field in card.fields:
            namespace, value = field.spec.reference, field.value
            if not namespace or type(value) is not int or value == 0 or field.error: continue
            if value < 0:
                if field.spec.negative_semantics in ("subtract", "reverse"): value = -value
                else: continue
            fact = (namespace, value, identity, field.path)
            (definitions if field.spec.role == "identity" else references).append(fact)
        native = native_identity(card.lines[0])
        if native is not None and not any(fact[:2] == native for fact in definitions):
            definitions.append((*native, identity, "header"))
        return definitions, references

    def create_batch(self, cards):
        session = self.session
        document = session._require()
        session._check_model_edit(document.revision, document.id)
        if getattr(self.host, "_busy", False): raise CardError("Finish the current file operation first.")
        edits = getattr(self.host, "file_edits", None)
        if edits is not None and edits.has_draft(): raise CardError("Finish the current file draft first.")
        if getattr(getattr(self.host, "modeling", None), "active", False): raise CardError("Finish the current modeling operation first.")
        revision = document.revision
        staged, created = {}, []
        existing = defaultdict(list)
        for item in session.list_cards():
            try:
                current = self._read(item["id"])
                definitions, references = self._facts(current, item["id"])
            except CardError:
                native = native_identity(item["keyword"])
                definitions = [(*native, item["id"], "header")] if native else []
            for fact in definitions: existing[fact[:2]].append(fact)
        new_definitions, new_references = [], []
        for request in cards:
            version = request.get("version", declared_version(session))
            if version is None: raise CardError("Choose the native version for the new cards.")
            schema = self.registry.get(request["keyword"], version)
            resource = creation_resource(session, schema, request.get("resource_id"))
            if request["keyword"].upper() not in {key.upper() for key in (schema.keyword, *schema.aliases)}:
                raise CardError("Supply header IDs as provenance-checked header fields, not keyword suffixes.")
            values = {key: self._value(value) for key, value in request["values"].items()}
            counts = {key: self._value(value) for key, value in request.get("repeat_counts", {}).items()}
            for name in schema.header_fields[:1]:
                if schema.header_references.get(name) != "UNIT" and values.get("header." + name) is None:
                    raise CardError(f"Supply the required header field {name} explicitly.")
            candidate = create_card(schema, values, version=version, repeat_counts=counts,
                                    newline=resource.newline, keyword=request["keyword"], use_defaults=False)
            if candidate.errors: raise CardError("A new card contains invalid native values.")
            actual = CardDocument(candidate.text, schema, version)
            if actual.errors or any(path not in actual.values() for path in values):
                raise CardError("The supplied fields do not form readable native data rows.")
            for field in actual.fields:
                if field.spec.role == "identity" and field.value is not None:
                    if type(field.value) is not int or field.value <= 0:
                        raise CardError(f"{field.path}: a native identity must be a positive integer.")
            draft = staged.setdefault(resource.id, copy(resource))
            state, identity = draft.inserted_state(candidate.text)
            draft.restore(state)
            definitions, references = self._facts(actual, identity)
            new_definitions.extend(definitions); new_references.extend(references)
            created.append((resource.id, identity, candidate))
        for fact in new_definitions:
            if existing[fact[:2]]: raise CardError(f"Duplicate native identity {fact[0]} {fact[1]}.")
            existing[fact[:2]].append(fact)
        for namespace, identifier, identity, field in new_references:
            found = existing.get((namespace, identifier), ())
            if len(found) != 1:
                raise CardError(f"{field}: {namespace} {identifier} must resolve to exactly one native identity.")
        # Every candidate and cross-card reference is checked before this one
        # history command. There is no write while checking provenance or IDs.
        change = session.dispatcher.execute_many({key: value.snapshot() for key, value in staged.items()},
            "Create native card batch", object_ids=tuple(identity for resource, identity, candidate in created),
            expected_revision=revision, kind="structure")
        if hasattr(self.host, "refresh_document"): self.host.refresh_document(rebuild_viewport=True)
        readback = []
        for resource_id, identity, candidate in created:
            actual = self._read(identity, candidate.version)
            readback.append({"card_id": identity, "resource_id": resource_id, "keyword": actual.keyword,
                             "values": actual.values()})
        return {"cards": readback, "revision": document.revision, "change": change.to_dict() if change else None}
