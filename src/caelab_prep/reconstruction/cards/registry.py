"""Versioned card registry with explicit public-format provenance."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
import json

from .model import CardError, CardSchema, Condition, FieldSpec, RowSpec, VersionRange


def _version(value):
    if value is None:
        return VersionRange()
    if value == "never":
        return VersionRange(1, 0)
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise CardError("Version ranges must have an inclusive first and last version.")
    return VersionRange(*value)


def _condition(value):
    if not value:
        return None
    if "all" in value or "any" in value:
        op = "all" if "all" in value else "any"
        return Condition(operation=op, children=tuple(_condition(v) for v in value[op]))
    return Condition(value["field"], value["operator"], value.get("value"))


def _field(value):
    allowed = {"name", "start", "width", "kind", "default", "reference", "choices", "suggested_values", "minimum",
               "maximum", "unit", "alignment", "negative_semantics", "code", "role", "solver_ignored", "readonly"}
    args = {key: item for key, item in value.items() if key in allowed}
    if "choices" in args:
        args["choices"] = tuple(args["choices"])
    if "suggested_values" in args:
        args["suggested_values"] = tuple(args["suggested_values"])
    return FieldSpec(**args, version=_version(value.get("versions")), condition=_condition(value.get("when")),
                     value_versions={str(k): _version(v) for k, v in value.get("value_versions", {}).items()})


def _row(value):
    return RowSpec(key=value["key"], fields=tuple(_field(item) for item in value.get("fields", [])),
                   repeats=value.get("repeats", 1), condition=_condition(value.get("when")),
                   version=_version(value.get("versions")), rows=tuple(_row(item) for item in value.get("rows", [])),
                   blank_line=value.get("blank_line", False), optional=value.get("optional", False),
                   format=value.get("format", "fixed"),
                   optional_version=_version(value["optional_versions"]) if "optional_versions" in value else None)


def schema_from_mapping(value: Mapping) -> CardSchema:
    layouts = tuple((_version(layout["versions"]), schema_from_mapping({**value, **layout, "layouts": []}))
                    for layout in value.get("layouts", []))
    return CardSchema(keyword=value["keyword"], rows=tuple(_row(item) for item in value.get("rows", [])),
                      header_fields=tuple(value.get("header_fields", [])), header_kinds=value.get("header_kinds", {}),
                      aliases=tuple(value.get("aliases", [])), stage=value.get("stage", "starter"),
                      sources=tuple(value.get("sources", [])), calculations=value.get("calculations", {}),
                      version=_version(value.get("versions")), header_references=value.get("header_references", {}),
                      header_roles=value.get("header_roles", {}), skip_blank_lines=value.get("skip_blank_lines", False),
                      readonly_headers=tuple(value.get("readonly_headers", ())), header_tail=value.get("header_tail", ""),
                      header_widths=value.get("header_widths", {}), layouts=layouts)


class CardRegistry:
    def __init__(self, schemas: Iterable[CardSchema]):
        self._schemas = {}
        for schema in schemas:
            keyword = schema.keyword.upper()
            if keyword in self._schemas:
                raise CardError(f"Duplicate native card keyword {keyword}.")
            self._schemas[keyword] = schema
        self._lookup = dict(self._schemas)
        for schema in self._schemas.values():
            for alias in schema.aliases:
                if alias.upper() in self._schemas:
                    continue
                if alias.upper() in self._lookup and self._lookup[alias.upper()] != schema:
                    raise CardError(f"Ambiguous card alias {alias}.")
                self._lookup[alias.upper()] = schema
        self._keys = tuple(sorted(self._lookup, key=len, reverse=True))

    @classmethod
    def from_file(cls, path: str | Path):
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(schema_from_mapping(item) for item in value["cards"])

    @classmethod
    def builtin(cls):
        return cls.from_file(Path(__file__).with_name("radioss_formats.json"))

    def keywords(self, stage: str | None = None):
        return tuple(sorted(keyword for keyword, schema in self._schemas.items()
                            if stage is None or schema.stage in (stage, "both")))

    def get(self, header: str, version: int | None = None) -> CardSchema:
        words = header.strip().split()
        if not words:
            raise CardError("A card keyword is required.")
        keyword = words[0].upper()
        for key in self._keys:
            if keyword == key or keyword.startswith(key + "/"):
                schema = self._lookup[key].at_version(version)
                try:
                    schema.split_header(header)
                except CardError:
                    continue
                if schema.version.contains(version):
                    return schema
        raise CardError(f"No registered native format for {words[0]!r} at version {version!r}.")

    def __len__(self):
        return len(self._schemas)
