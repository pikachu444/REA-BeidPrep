"""Lossless card reads and atomic edits, independent of any GUI or solver process."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping
import re

from .model import CardError, CardSchema, FieldSpec, LayoutChange, evaluate_count, native_text
from . import freeform


def _ending(line):
    text = line.rstrip("\r\n")
    return text, line[len(text):]


def _comment(text):
    return text.lstrip().startswith(("#", "$"))


@dataclass(frozen=True)
class FieldValue:
    path: str
    spec: FieldSpec
    line: int
    start: int
    stop: int
    text: str
    value: Any = None
    error: str | None = None
    free_index: int = -1
    free_count: int = 1
    free_offset: int = 0

    @property
    def effective_value(self):
        return self.spec.default if self.value is None and self.error is None else self.value


@dataclass(frozen=True)
class RowValue:
    path: str
    line: int
    fields: tuple[FieldValue, ...]
    format: str = "fixed"


def _refresh_calculations(schema, context):
    pending = dict(schema.calculations)
    while pending:
        resolved = []
        for name, expression in pending.items():
            try:
                context[name] = evaluate_count(expression, context)
                resolved.append(name)
            except CardError:
                pass
        if not resolved:
            break
        for name in resolved:
            del pending[name]


def _rows(specs, context, version, counts, prefix="", available=None):
    for spec in specs:
        if not spec.version.contains(version) or spec.condition and not spec.condition.evaluate(context):
            continue
        key = prefix + spec.key
        if spec.is_optional(version) and available is not None and not available(key):
            continue
        count = counts(key, len(spec.rows) or 1) if spec.repeats is None else evaluate_count(spec.repeats, context)
        for index in range(count):
            path = f"{key}[{index}]"
            if spec.rows:
                yield from _rows(spec.rows, context, version, counts, path + ".", available)
            else:
                active = tuple(f for f in spec.fields if f.version.contains(version)
                               and (f.condition is None or f.condition.evaluate(context)))
                yield path, active, spec.format


class CardDocument:
    def __init__(self, text: str, schema: CardSchema, version: int | None = None, *, preserve_blank_rows=False):
        if not isinstance(text, str):
            raise TypeError("A card source must be text; decode its file explicitly.")
        schema = schema.at_version(version)
        self.text, self.schema, self.version = text, schema, version
        self.preserve_blank_rows = preserve_blank_rows
        if not schema.version.contains(version):
            raise CardError(f"{schema.keyword} is unavailable in this deck version.")
        self.lines = tuple(text.splitlines(keepends=True))
        if not self.lines:
            raise CardError("A card requires a keyword line.")
        self.keyword, header_values = schema.split_header(self.lines[0])
        self._context = dict(header_values)
        self._header = self._read_header(header_values)
        self._fields = {value.path: value for value in self._header}
        data_lines = [i for i in range(1, len(self.lines)) if not _comment(self.lines[i])]
        if schema.skip_blank_lines and not preserve_blank_rows:
            # A declared title is a physical row, including an empty title.
            title_line = data_lines[0] if data_lines and schema.rows and any(f.kind == "text" for f in schema.rows[0].fields) else None
            data_lines = [i for i in data_lines if self.lines[i].strip() or i == title_line]
        cursor = 0
        rows = []
        self.repeat_counts = {}

        def remaining(key, group_width=1):
            remaining_lines = len(data_lines) - cursor
            if remaining_lines % group_width:
                raise CardError(f"Incomplete repeated row group {key}.")
            count = remaining_lines // group_width
            self.repeat_counts[key] = count
            return count

        for path, specs, row_format in _rows(schema.rows, self._context, version, remaining,
                                 available=lambda key: cursor < len(data_lines)):
            if cursor >= len(data_lines):
                raise CardError(f"{schema.keyword}: missing row {path}.")
            line_number = data_lines[cursor]
            cursor += 1
            raw, _ = _ending(self.lines[line_number])
            values = []
            spans = []
            tokens, list_end = freeform.tokenize(raw, sum(s.kind != "blank" for s in specs)) if row_format == "free" else ([], 0)
            for spec in specs:
                if spec.kind == "blank":
                    continue
                if any(spec.start < end and start < spec.stop for start, end in spans):
                    raise CardError(f"The schema overlaps fields in row {path}.")
                spans.append((spec.start, spec.stop))
                free_index = len(values) if row_format == "free" else -1
                free_token = (tokens[free_index] if free_index < len(tokens) else freeform.Token("", list_end, list_end, 0)) if row_format == "free" else None
                start, stop = (free_token.start, free_token.stop) if free_token else (spec.start, spec.stop)
                token = free_token.text if free_token else raw[start:stop]
                try:
                    parsed, error = spec.parse(token), None
                except CardError as exc:
                    parsed, error = None, str(exc)
                value = FieldValue(f"{path}.{spec.name}", spec, line_number, start, stop,
                                   token, parsed, error, free_index,
                                   free_token.count if free_token else 1, free_token.offset if free_token else 0)
                if value.path in self._fields:
                    raise CardError(f"Duplicate schema field path {value.path}.")
                self._fields[value.path] = value
                values.append(value)
                self._context[spec.name] = value.effective_value
            rows.append(RowValue(path, line_number, tuple(values), row_format))
            _refresh_calculations(schema, self._context)
        self.rows = tuple(rows)
        self.unmodeled_lines = tuple(data_lines[cursor:])

    def _read_header(self, values):
        text, _ = _ending(self.lines[0])
        cursor = text.find(self.keyword) + len(self.keyword)
        fields = []
        for name in self.schema.header_fields:
            if name not in values:
                break
            cursor += 1
            kind = self.schema.header_kinds.get(name, "id")
            match = re.match(r".*" if name == self.schema.header_tail else r"[^/\s]+" if kind == "text" else r"[+-]?\d+", text[cursor:])
            if match is None:
                raise CardError("Invalid numeric keyword suffix.")
            width = len(match.group())
            spec = FieldSpec(name, cursor, self.schema.header_widths.get(name, max(width, 10)), kind,
                             reference=self.schema.header_references.get(name),
                             role=self.schema.header_roles.get(name, "value"), readonly=name in self.schema.readonly_headers)
            fields.append(FieldValue("header." + name, spec, 0, cursor, cursor + width,
                                     match.group(), values[name]))
            cursor += width
        return tuple(fields)

    @property
    def fields(self):
        return tuple(self._fields.values())

    @property
    def errors(self):
        return tuple((value.path, value.error) for value in self.fields if value.error)

    def get(self, path: str, *, effective=False):
        value = self._fields[path]
        if value.error:
            raise CardError(value.error)
        return value.effective_value if effective else value.value

    def values(self, *, effective=False):
        return {value.path: value.effective_value if effective else value.value for value in self.fields}

    def edit(self, changes: Mapping[str, Any], *, allow_layout_change=False) -> "CardDocument":
        if not changes:
            return self
        unknown = changes.keys() - self._fields.keys()
        if unknown:
            raise CardError(f"Unknown or inactive field path(s): {', '.join(sorted(unknown))}.")
        changes = {path: value for path, value in changes.items()
                   if self._fields[path].error or value != self._fields[path].value}
        if not changes:
            return self
        rendered = {}
        for path, value in changes.items():
            bound = self._fields[path]
            if bound.spec.readonly:
                raise CardError(f"{bound.spec.name} belongs to the run-file identity; change it through file management.")
            if path.startswith("header."):
                rendered[path] = self.schema.format_header(bound.spec.name, value)
            else:
                rendered[path] = (freeform.render(bound.spec, value, self.version) if bound.free_index >= 0 else
                                  bound.spec.format(value, version=self.version))
        replacements = {}
        for path, replacement in rendered.items():
            bound = self._fields[path]
            if bound.free_index >= 0:
                continue
            replacements.setdefault(bound.line, []).append((bound.start, bound.stop, replacement))
        for row in self.rows:
            if row.format == "free":
                raw, ending = _ending(self.lines[row.line])
                patches = freeform.patches(raw, row.fields, changes, self.version)
                if patches:
                    replacements[row.line] = patches
        lines = list(self.lines)
        free_lines = {row.line for row in self.rows if row.format == "free"}
        for line_number, patches in replacements.items():
            raw, ending = _ending(lines[line_number])
            for start, stop, replacement in sorted(patches, reverse=True):
                if len(raw) < stop:
                    raw = raw.ljust(stop)
                raw = raw[:start] + replacement + raw[stop:]
            if line_number in free_lines:
                freeform.validate_length(raw)
            lines[line_number] = raw + ending
        # A field can control later rows. Build the resulting logical layout
        # before interpreting any old bytes as newly activated fields.
        all_values = self.values()
        all_values.update(changes)
        planned = self._planned_rows(all_values)
        old_layout = [(row.path, tuple(value.spec.name for value in row.fields)) for row in self.rows]
        new_layout = [(path, tuple(spec.name for spec in specs if spec.kind != "blank")) for path, specs, row_format in planned]
        if old_layout != new_layout:
            if not allow_layout_change:
                raise LayoutChange("This edit changes active rows or columns; review a structural draft before applying it.")
            return self.rebuild(all_values)
        return CardDocument("".join(lines), self.schema, self.version, preserve_blank_rows=self.preserve_blank_rows)

    def _planned_rows(self, values):
        context = {name: values.get("header." + name) for name in self.schema.header_fields}
        result = []
        for path, specs, row_format in _rows(self.schema.rows, context, self.version,
                                 lambda key, group_width: self.repeat_counts.get(key, 0),
                                 available=lambda key: any(row.path.startswith(key + "[") for row in self.rows)):
            result.append((path, specs, row_format))
            for spec in specs:
                value = values.get(f"{path}.{spec.name}", spec.default)
                context[spec.name] = spec.default if value is None else value
            _refresh_calculations(self.schema, context)
        return result

    def rebuild(self, values: Mapping[str, Any], *, repeat_counts: Mapping[str, int] | None = None,
                optional_rows: Mapping[str, bool] | None = None) -> "CardDocument":
        """Explicit structural edit, retaining every comment and known unchanged row."""
        if any(_ending(self.lines[i])[0].strip() for i in self.unmodeled_lines):
            raise CardError("A structural edit cannot relocate unmodeled data rows.")
        combined = self.values()
        combined.update(values)
        for value in self._header:
            if value.spec.readonly and combined.get(value.path) != value.value:
                raise CardError(f"{value.spec.name} belongs to the run-file identity; change it through file management.")
        counts = dict(self.repeat_counts)
        counts.update(repeat_counts or {})
        options = dict(optional_rows or {})
        for row in self.schema.rows:
            if row.is_optional(self.version):
                options.setdefault(row.key, any(item.path.startswith(row.key + "[") for item in self.rows)
                                   or any(path.startswith(row.key + "[") for path in values))
        candidate = create_card(self.schema, combined, version=self.version, repeat_counts=counts,
                                newline=next((_ending(line)[1] for line in self.lines if _ending(line)[1]), "\n"),
                                keyword=self.keyword, _allow_inactive=set(self._fields), optional_rows=options)
        old_rows = {row.path: row for row in self.rows}
        old_values = self.values()
        header = candidate.lines[0]
        old_header_names = {value.path for value in self._header}
        new_header_names = {value.path for value in candidate._header}
        if old_header_names == new_header_names:
            raw, ending = _ending(self.lines[0])
            for bound in sorted(self._header, key=lambda value: value.start, reverse=True):
                value = combined.get(bound.path)
                if value != bound.value:
                    raw = raw[:bound.start] + self.schema.format_header(bound.spec.name, value) + raw[bound.stop:]
            header = raw + ending
        output = [header]
        consumed_comments = set()
        old_data_lines = {row.line for row in self.rows}
        ordered_data_lines = sorted(old_data_lines)
        previous_by_line = dict(zip(ordered_data_lines, [0] + ordered_data_lines[:-1]))
        def retained(index):
            return _comment(self.lines[index]) or (self.schema.skip_blank_lines and index not in old_data_lines and not self.lines[index].strip())
        for row in candidate.rows:
            old = old_rows.get(row.path)
            if old is not None:
                previous = previous_by_line[old.line]
                for i in range(previous + 1, old.line):
                    if retained(i) and i not in consumed_comments:
                        output.append(self.lines[i]); consumed_comments.add(i)
                raw, ending = _ending(self.lines[old.line])
                old_fields = {value.path: value for value in old.fields}
                current_fields = {value.path: value for value in row.fields}
                if old.format == "free":
                    changes = {path: value.value for path, value in current_fields.items()
                               if path not in old_fields or value.value != old_values[path]}
                    for start, stop, replacement in sorted(freeform.patches(raw, old.fields, changes, self.version), reverse=True):
                        raw = raw[:start] + replacement + raw[stop:]
                    freeform.validate_length(raw)
                    output.append(raw + ending)
                    continue
                for path, value in old_fields.items():
                    if path not in current_fields:
                        raw = raw.ljust(value.stop)
                        raw = raw[:value.start] + " " * (value.stop - value.start) + raw[value.stop:]
                for path, value in sorted(current_fields.items(), key=lambda item: item[1].start):
                    if path not in old_fields or value.value != old_values[path]:
                        raw = raw.ljust(value.stop)
                        raw = raw[:value.start] + value.spec.format(value.value, version=self.version) + raw[value.stop:]
                output.append(raw + ending)
                continue
            output.append(candidate.lines[row.line])
        output.extend(self.lines[i] for i in range(1, len(self.lines))
                      if retained(i) and i not in consumed_comments)
        # A former last row may now be internal after an insertion.
        newline = next((_ending(line)[1] for line in self.lines if _ending(line)[1]), "\n")
        output = [line if _ending(line)[1] else line + newline for line in output[:-1]] + output[-1:]
        # Preserve the source's final-newline choice.
        if not _ending(self.lines[-1])[1] and output:
            output[-1] = _ending(output[-1])[0]
        return CardDocument("".join(output), self.schema, self.version, preserve_blank_rows=True)


def create_card(schema: CardSchema, values: Mapping[str, Any], *, version: int | None = None,
                repeat_counts: Mapping[str, int] | None = None, newline="\n", keyword: str | None = None,
                _allow_inactive=frozenset(), use_defaults=True, optional_rows: Mapping[str, bool] | None = None) -> CardDocument:
    schema = schema.at_version(version)
    if newline not in ("\n", "\r\n", "\r"):
        raise CardError("Invalid line ending.")
    header = keyword or schema.keyword
    context = {}
    for name in schema.header_fields:
        value = values.get("header." + name)
        if value is None:
            break
        context[name] = value
        header += "/" + schema.format_header(name, value)
    lines = [header + newline]
    seen = {"header." + name for name in context}
    counts = repeat_counts or {}
    for path, specs, row_format in _rows(schema.rows, context, version,
                             lambda key, group_width: evaluate_count(counts.get(key, 0), context),
                             available=lambda key: (optional_rows or {}).get(key, True)):
        width = max((spec.stop for spec in specs), default=0)
        raw = [" "] * width
        free_values = []
        for spec in specs:
            if spec.kind == "blank":
                continue
            key = f"{path}.{spec.name}"
            value = values.get(key, spec.default if use_defaults else None)
            if row_format == "free":
                free_values.append(freeform.render(spec, value, version))
            else:
                raw[spec.start:spec.stop] = spec.format(value, version=version)
            context[spec.name] = spec.default if value is None else value
            seen.add(key)
        rendered = " ".join(free_values) if row_format == "free" else "".join(raw)
        if row_format == "free":
            freeform.validate_length(rendered)
        lines.append(rendered + newline)
        _refresh_calculations(schema, context)
    unused = set(values) - seen - set(_allow_inactive)
    if unused:
        raise CardError(f"Unknown or inactive field paths: {sorted(unused)!r}.")
    return CardDocument("".join(lines), schema, version, preserve_blank_rows=True)
