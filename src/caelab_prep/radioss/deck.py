"""Conservative Radioss block reader: original bytes remain the authority.

Only explicitly described fields are writable. Unrecognized cards, comments,
line endings, ordering, and unedited fields are never reformatted.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from copy import copy
import hashlib
from itertools import accumulate
import json
import math
import re
from uuid import UUID, uuid4, uuid5

from ..cae_core.errors import PrepError
from ..reconstruction.meshing_process import cancellable_iter, check_cancelled
from .modeling import ELEMENT_ALIASES, condition_scalar_default, reject_default_zero


def number(value: str) -> float:
    return float(value.replace("D", "E").replace("d", "e"))


_INCLUDE = re.compile(r"^\s*#include\b(.*)$", re.I)
_FILE_DIRECTIVE = re.compile(r"^\s*#(?:include|enddata)\b", re.I)
_TEXT_LINES = re.compile(r"([^\n\r\v\f\x1c-\x1e\x85\u2028\u2029]*)(?:\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]|$)")


def _text_lines(text):
    """Iterate splitlines-compatible rows without retaining a second row list."""
    for match in _TEXT_LINES.finditer(text):
        if match.start() < len(text):
            yield match[1]


def _first_line(text):
    return next(_text_lines(text), "")


@dataclass(frozen=True)
class IncludeDirective:
    path: str
    header_row: int
    filename_row: int

    def replace_path(self, lines, path, *, preserve_quotes=True):
        row = self.filename_row
        line = lines[row]
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        start = _INCLUDE.match(body).start(1) if row == self.header_row else 0
        rest = body[start:]
        prefix = rest[:len(rest) - len(rest.lstrip())]
        token = rest.strip()
        if preserve_quotes and len(token) >= 2 and token[0] in ('"', "'") and token[-1] == token[0]:
            path = token[0] + path + token[0]
        if row == self.header_row and not prefix:
            prefix = " "
        lines[row] = body[:start] + prefix + path + ending


def _include_layout(lines, stop, *, cancel=None):
    references = []
    for index in cancellable_iter(range(stop), cancel):
        line = lines[index]
        if not line.lstrip().startswith("#") or not (match := _INCLUDE.match(line)):
            continue
        path = match[1].strip()
        filename_row = index
        if not path:
            for cursor in cancellable_iter(range(index + 1, stop), cancel):
                candidate = lines[cursor].strip()
                if candidate.startswith("/") or _FILE_DIRECTIVE.match(candidate):
                    break
                if candidate and not candidate.startswith("#"):
                    path = candidate
                    filename_row = cursor
                    break
        references.append(IncludeDirective(path.strip('"\''), index, filename_row))
    return tuple(references)


def _is_comment(line):
    return line.lstrip().startswith("#") and not _FILE_DIRECTIVE.match(line)


def _valid_retained_comments(text):
    if not isinstance(text, str):
        return False
    try:
        text.encode("latin1")
    except UnicodeError:
        return False
    return not text or (text.endswith(("\r", "\n")) and all(_is_comment(line) for line in text.splitlines()))


@dataclass(frozen=True)
class Card:
    id: str
    keyword: str
    start: int
    stop: int
    data: tuple[int, ...]
    title: str
    category: str


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    type: str
    line: int
    start: int
    stop: int
    minimum: float | None = None
    maximum: float | None = None
    strict_minimum: bool = False
    strict_maximum: bool = False
    blank_default: float | None = None
    zero_default: bool = False


class DeckResource:
    kind = "radioss-deck"

    def __init__(self, raw: bytes, *, resource_id: str | None = None, name: str = "model_0000.rad",
                 is_include: bool = False, cancel=None):
        check_cancelled(cancel)
        self.id = resource_id or str(uuid4())
        UUID(self.id)
        self.raw = bytes(raw)
        self._raw_digest = hashlib.sha256(self.raw).digest()
        self.name = name
        self.is_include = is_include
        self._restored_state_version = 5
        self._patches: dict[str, dict[str, object]] = {}
        self._created: list[dict[str, str]] = []
        self._deleted: set[str] = set()
        self._replaced: dict[str, str] = {}
        self._retained_comments: dict[str, str] = {}
        self._node_positions: dict[str, list[float]] = {}
        self._state_token_cache = None
        self._structure_token_cache = None
        self._source_lines = self.raw.decode("latin1").splitlines(keepends=True)
        self._parse_layout(self._source_lines, cancel=cancel)
        self._source_cards = tuple(self.cards)
        self._source_active_stop = self.active_stop
        if not self.cards and not is_include:
            raise PrepError("invalid_deck", "Radioss 블록 카드가 없는 파일입니다.", {"name": name})

    def _parse_layout(self, lines, card_ids=None, *, comment_boundaries=(), cancel=None):
        """Build the editing projection; explicit identities survive structural edits."""
        self.lines = list(lines)
        self.active_stop = next((i for i, line in cancellable_iter(enumerate(self.lines), cancel)
                                 if self.is_include and re.match(r"^\s*#enddata\b", line, re.I)), len(self.lines))
        self.include_directives = _include_layout(self.lines, self.active_stop, cancel=cancel)
        include_starts = [item.header_row for item in self.include_directives]
        filename_rows = {item.filename_row for item in self.include_directives}
        starts = [i for i in cancellable_iter(range(self.active_stop), cancel) if self.lines[i].startswith("/")]
        if card_ids is not None and len(card_ids) != len(starts):
            raise PrepError("invalid_project", "Card identity count does not match the deck layout.")
        self.cards, self.diagnostics = [], []
        for ordinal, start in cancellable_iter(enumerate(starts), cancel):
            stop = starts[ordinal + 1] if ordinal + 1 < len(starts) else self.active_stop
            if comment_boundaries:
                boundary = bisect_right(comment_boundaries, start)
                if boundary < len(comment_boundaries):
                    stop = min(stop, comment_boundaries[boundary])
            keyword = self.lines[start].strip()
            if include_starts:
                # Trailing INCLUDEs belong to the file, not the preceding
                # card. An interleaved INCLUDE can precede more native rows:
                # retain that complete span so inventory remains complete and
                # structural writers can reject unsupported interleaved edits.
                boundary = bisect_right(include_starts, start)
                if boundary < len(include_starts) and include_starts[boundary]<stop:
                    first=include_starts[boundary]
                    continuation=any(i not in filename_rows and self.lines[i].strip() and
                                     not self.lines[i].lstrip().startswith('#') for i in cancellable_iter(range(first+1,stop), cancel))
                    if not continuation:stop=first
            data = tuple(i for i in cancellable_iter(range(start + 1, stop), cancel)
                         if i not in filename_rows and self.lines[i].strip() and not self.lines[i].lstrip().startswith("#"))
            category = self._category(keyword)
            title = self.lines[data[0]].strip() if data and category not in ("Nodes", "Elements") else ""
            try:
                title = title.encode("latin1").decode("utf-8")
            except UnicodeError:
                pass
            identity = card_ids[ordinal] if card_ids is not None else str(uuid5(UUID(self.id), str(ordinal) + ":" + keyword))
            self.cards.append(Card(identity, keyword, start, stop, data, title, category))
        self._by_id = {card.id: card for card in self.cards}
        for card in cancellable_iter(self.cards, cancel):
            if card.keyword.upper().startswith("/TRANSFORM"):
                self.diagnostics.append({"severity": "warning", "code": "display_transform_not_applied",
                    "message": "변환 카드는 원문으로 보존합니다. 3D 표시는 변환 전 좌표일 수 있습니다.", "card_id": card.id})
            if card.keyword.upper().startswith("/BCS/") and not self._schema(card):
                self.diagnostics.append({"severity": "warning", "code": "bcs_layout_not_editable",
                    "message": "구속 카드의 고정 폭을 해석하지 못했습니다. 원문을 보존하며 편집하지 않습니다.", "card_id": card.id})

    @property
    def newline(self):
        for line in self._source_lines:
            if line.endswith("\r\n"): return "\r\n"
            if line.endswith("\n"): return "\n"
            if line.endswith("\r"): return "\r"
        return "\n"

    def _rebuild_layout(self, *, cancel=None):
        """Retain original spans and explicitly anchored insertions."""
        first = self._source_cards[0].start if self._source_cards else self._source_active_stop
        begins=[item for item in cancellable_iter(self._created, cancel) if _first_line(item.get('text','')).strip().upper()=='/BEGIN']
        insertion=min([first,*[item.header_row for item in _include_layout(self._source_lines,self._source_active_stop,cancel=cancel)]]) if begins else first
        chunks = ["".join(self._source_lines[:insertion])]
        detached_comments = []
        identities, inserted = [], False
        def retain(text):
            if text:
                detached_comments.append(len(chunks))
                chunks.append(text)

        following = {}
        for item in cancellable_iter(self._created, cancel):
            if "after" in item:
                following.setdefault(item["after"], []).append(item)

        def emit(items):
            # Iterative traversal also supports long, ordered attachment chains.
            pending = list(reversed(items))
            while pending:
                check_cancelled(cancel)
                item = pending.pop()
                if "comments" in item:
                    retain(item["comments"])
                else:
                    if chunks and chunks[-1] and not chunks[-1].endswith(("\n", "\r")):
                        chunks.append(self.newline)
                    chunks.append(item["text"])
                    identities.append(item["id"])
                pending.extend(reversed(following.get(item["id"], ())))

        emit(begins)
        if insertion<first:chunks.append(''.join(self._source_lines[insertion:first]))

        def insert():
            nonlocal inserted
            if self._created and chunks and chunks[-1] and not chunks[-1].endswith(("\n", "\r")):
                chunks.append(self.newline)
            emit([item for item in self._created if item not in begins and "after" not in item])
            inserted = True
        for ordinal, card in cancellable_iter(enumerate(self._source_cards), cancel):
            if card.keyword.upper() == "/END" and not inserted:
                insert()
            if card.id not in self._deleted:
                chunks.append(self._replaced[card.id] if card.id in self._replaced
                              else "".join(self._source_lines[card.start:card.stop]))
                identities.append(card.id)
            elif card.id in self._retained_comments:
                retain(self._retained_comments[card.id])
            elif not self.is_include or card.category in ("Nodes", "Elements"):
                retain(self._comment_text(self._source_lines[card.start + 1:card.stop]))
            emit(following.get(card.id, ()))
            next_start = self._source_cards[ordinal + 1].start if ordinal + 1 < len(self._source_cards) else self._source_active_stop
            if card.stop < next_start:
                chunks.append("".join(self._source_lines[card.stop:next_start]))
        if not inserted: insert()
        chunks.append("".join(self._source_lines[self._source_active_stop:]))
        lines = "".join(chunks).splitlines(keepends=True)
        check_cancelled(cancel)
        boundaries = ()
        if detached_comments:
            offsets = list(accumulate(map(len, chunks), initial=0))
            comment_offsets = {offsets[index] for index in detached_comments}
            # Retained comments belong to the file and must not enter adjacent card edits.
            boundaries = tuple(row for row, offset in enumerate(accumulate(map(len, lines), initial=0))
                               if offset in comment_offsets)
        self._parse_layout(lines, identities, comment_boundaries=boundaries, cancel=cancel)

    def _comment_text(self, lines):
        return "".join(line if line.endswith(("\r", "\n")) else line + self.newline
                       for line in lines if _is_comment(line))

    @staticmethod
    def _category(keyword: str) -> str:
        root = keyword.upper().split("/")[1]
        return {"NODE": "Nodes", "SHELL": "Elements", "SH3N": "Elements", "BRICK": "Elements",
                "QUAD": "Elements", "SH4N": "Elements", "SPHCEL": "Elements", "SPRING": "Elements", "PENTA6": "Elements", "PYRA5": "Elements",
                "TETRA4": "Elements", "TETRA": "Elements", "TETRA10": "Elements", "BEAM": "Elements", "TRUSS": "Elements",
                "MAT": "Materials", "PROP": "Properties", "PART": "Parts", "BCS": "Constraints",
                "INTER": "Contacts", "FUNCT": "Curves", "GRNOD": "Groups", "SURF": "Groups",
                "GRSH3N": "Groups", "GRSHEL": "Groups", "GRQUAD": "Groups", "GRBRIC": "Groups", "GRBEAM": "Groups", "GRTRUS": "Groups", "SKEW": "Coordinate systems",
                "PLOAD": "Loads", "CLOAD": "Loads", "INIVEL": "Initial conditions"}.get(root, "Other cards")

    def card(self, card_id: str) -> Card:
        try:
            return self._by_id[card_id]
        except KeyError:
            raise PrepError("card_not_found", "카드를 찾을 수 없습니다.", {"card_id": card_id}) from None

    def _schema(self, card: Card, *, strict=False) -> list[Field]:
        key = card.keyword.upper().split("/")
        data = card.data
        fields: list[Field] = []
        if len(key) > 2 and key[1] == "MAT" and key[2] in ("LAW1", "ELAST", "LAW36", "PLAS_TAB") and len(data) >= 3:
            fields = [Field("density", "밀도 (입력 덱 단위)", "float", data[1], 0, 20, 0, strict_minimum=True),
                      Field("young_modulus", "Young 계수 (입력 덱 단위)", "float", data[2], 0, 20, 0, strict_minimum=True),
                      Field("poisson_ratio", "Poisson 비", "float", data[2], 20, 40, -1, 0.5, True, True)]
        elif (len(key) in (3, 4) and key[1] == "PART" and key[2].isdigit()
              and (len(key) == 3 or key[3].isdigit()) and len(data) >= 2):
            fields = [Field("property_id", "Property ID", "int", data[1], 0, 10, 1),
                      Field("material_id", "Material ID", "int", data[1], 10, 20, 1)]
        elif len(key) > 1 and key[1] == "BCS" and len(data) >= 2:
            line = self.lines[data[1]].rstrip("\r\n")
            # /BCS uses fields of width 6 (Tra), 4 (Rot), then two width-10 IDs.
            if len(line) >= 10 and re.fullmatch(r"[01]{3}", line[:6].strip()) and re.fullmatch(r"[01]{3}", line[6:10].strip()):
                t = line[:6].index(line[:6].strip())
                r = 6 + line[6:10].index(line[6:10].strip())
                fields = [Field(name, label, "bool", data[1], position, position + 1)
                          for name, label, position in [("tx", "병진 X 고정", t), ("ty", "병진 Y 고정", t + 1),
                          ("tz", "병진 Z 고정", t + 2), ("rx", "회전 X 고정", r),
                          ("ry", "회전 Y 고정", r + 1), ("rz", "회전 Z 고정", r + 2)]]
        elif len(key) > 2 and key[1] == "INTER" and key[2] in ("TYPE24", "TYPE7") and len(data) >= 5:
            row = 4
            if key[2] == "TYPE7":
                try: curvature = int(self.lines[data[1]][80:90].strip() or "0")
                except ValueError: curvature = None
                if curvature not in (0, 1, 2, 3): return []
                if curvature in (1, 2): row = 5
            if len(data) > row:
                try:
                    default, zero_default = condition_scalar_default(card.keyword, "friction", [self.lines[index] for index in data])
                except PrepError:
                    return []
                fields = [Field("friction", "마찰 함수 배율" if zero_default else "마찰계수", "float", data[row], 20, 40, 0,
                                blank_default=default, zero_default=zero_default)]
        elif len(key) > 1 and key[1] == "FUNCT" and len(data) >= 2:
            for row, line in enumerate(data[1:]):
                fields += [Field(f"point_{row}_x", f"곡선 {row + 1}: X (입력 덱 단위)", "float", line, 0, 20),
                           Field(f"point_{row}_y", f"곡선 {row + 1}: Y (입력 덱 단위)", "float", line, 20, 40)]
        elif len(key) > 2 and key[1:3] == ["INIVEL", "TRA"] and len(data) >= 2:
            fields = [Field(name, label, "float", data[1], offset, offset + 20, blank_default=0.0)
                      for name, label, offset in [("vx", "초기 속도 X (입력 덱 단위)", 0),
                                                 ("vy", "초기 속도 Y (입력 덱 단위)", 20),
                                                 ("vz", "초기 속도 Z (입력 덱 단위)", 40)]]
        elif len(key) > 2 and key[1] == "PROP" and key[2] in ("SHELL", "TYPE1") and len(data) >= 4:
            fields = [Field("thickness", "두께 (입력 덱 단위)", "float", data[3], 20, 40, 0, strict_minimum=True)]
        elif len(key) > 2 and key[1] == "PROP" and key[2] in ("BEAM", "TYPE3") and len(data) >= 5:
            fields = [Field(name, label, "float", data[3], start, start+20, 0, strict_minimum=True)
                      for name, label, start in (("area", "Beam area", 0), ("iyy", "Beam IYY", 20),
                                                 ("izz", "Beam IZZ", 40), ("ixx", "Beam IXX", 60))]
        elif len(key) > 2 and key[1] == "PROP" and key[2] in ("TRUSS", "TYPE2") and len(data) >= 2:
            fields = [Field("area", "Truss area", "float", data[1], 0, 20, 0, strict_minimum=True),
                      Field("initial_gap", "Initial truss gap", "float", data[1], 20, 40, 0, blank_default=0.)]
        if strict:
            return fields
        valid = []
        for field in fields:
            try:
                self._read_field(field)
                valid.append(field)
            except (ValueError, IndexError):
                continue
        return valid

    def validate_elastic_slots(self, card_id):
        """Require valid stored and effective values for every elastic slot."""
        card = self.card(card_id)
        fields = self._schema(card, strict=True)
        if len(fields) != 3:
            raise PrepError("invalid_target_card", "The material card needs complete density, modulus and Poisson ratio rows.")
        patches = self._patches.get(card_id, {})
        for field in fields:
            try:
                stored = self._read_field(field)
                self._validated_value(field, stored)
                if field.name in patches:
                    self._validated_value(field, patches[field.name])
            except (ValueError, IndexError, PrepError):
                raise PrepError("invalid_target_card", "An existing elastic material slot is invalid.",
                                {"card_id": card_id, "field": field.name}) from None

    def _read_field(self, field: Field) -> object:
        text = self.lines[field.line].rstrip("\r\n")[field.start:field.stop].strip()
        if field.type == "bool":
            if text not in ("0", "1"):
                raise ValueError(text)
            return text == "1"
        if field.type == "int":
            return int(text)
        result = field.blank_default if not text and field.blank_default is not None else number(text)
        if field.zero_default and result == 0: result = field.blank_default
        if not math.isfinite(result):
            raise ValueError(text)
        return result

    def unit_context(self, card: Card | None = None) -> dict:
        units = None
        for item in self.cards:
            if item.keyword.upper() == "/BEGIN" and len(item.data) >= 3:
                tokens = self.lines[item.data[2]].split()
                if len(tokens) == 3:
                    units = dict(zip(("mass", "length", "time"), tokens))
                break
        parts = card.keyword.split("/") if card else []
        return {"basis": "input_deck", "global": units,
                "unit_id": parts[4] if len(parts) > 4 and parts[1].upper() == "MAT" else None}

    def card_fields(self, card_id: str) -> list[dict]:
        card = self.card(card_id)
        patches = self._patches.get(card_id, {})
        def effective(field):
            value = patches.get(field.name, self._read_field(field))
            return field.blank_default if field.zero_default and value == 0 else value
        return [{"name": f.name, "label": f.label, "type": f.type,
                 "value": effective(f), "writable": True,
                 "units": self.unit_context(card), "minimum": f.minimum, "maximum": f.maximum}
                for f in self._schema(card)]

    def _validated_value(self, field, value, *, _restore_default_zero=False):
        if field.type == "bool":
            if not isinstance(value, bool):
                raise PrepError("invalid_value", "구속 값은 true 또는 false여야 합니다.")
            return value
        if field.type == "int":
            if type(value) is not int:
                raise PrepError("invalid_value", "An integer native ID is required.")
            normalized = value
        else:
            try:
                if isinstance(value, bool): raise ValueError()
                normalized = float(value)
                if not math.isfinite(normalized): raise ValueError()
            except (TypeError, ValueError, OverflowError):
                raise PrepError("invalid_value", "유한한 수치가 필요합니다.", {"field": field.name}) from None
        if field.zero_default and not _restore_default_zero: reject_default_zero(normalized, field.name)
        if field.minimum is not None and (normalized < field.minimum or (field.strict_minimum and normalized == field.minimum)):
            raise PrepError("invalid_value", "허용 범위보다 작습니다.", {"field": field.name, "minimum": field.minimum})
        if field.maximum is not None and (normalized > field.maximum or (field.strict_maximum and normalized == field.maximum)):
            raise PrepError("invalid_value", "허용 범위보다 큽니다.", {"field": field.name, "maximum": field.maximum})
        text = str(normalized) if field.type == "int" else repr(normalized)
        if normalized != self._read_field(field) and len(text) > field.stop - field.start:
            raise PrepError("field_overflow", "솔버 필드 폭에 값을 기록할 수 없습니다.")
        return normalized

    def patched_state(self, card_id: str, name: str, value: object) -> dict:
        return self.fields_state(card_id, {name: value})

    def fields_state(self, card_id: str, values: dict, *, _restore_default_zero=False) -> dict:
        schema = {field.name: field for field in self._schema(self.card(card_id))}
        result = self.snapshot()
        patches = result["patches"]
        for name, value in values.items():
            field = schema.get(name)
            if field is None:
                raise PrepError("field_not_writable", "이 필드는 원문 보존 전용입니다.", {"card_id": card_id, "field": name})
            normalized = self._validated_value(field, value, _restore_default_zero=_restore_default_zero)
            if (not _restore_default_zero and field.zero_default and patches.get(card_id, {}).get(name) == 0
                    and normalized == field.blank_default):
                continue  # Preserve a legacy raw-zero patch whose effective value already matches.
            if normalized != self._read_field(field):
                patches.setdefault(card_id, {})[name] = normalized
            else:
                patches.get(card_id, {}).pop(name, None)
                if card_id in patches and not patches[card_id]: patches.pop(card_id)
        if self.card(card_id).keyword.upper().startswith("/FUNCT/") and values:
            from .modeling import curve_points
            merged = {name: patches.get(card_id, {}).get(name, self._read_field(field)) for name, field in schema.items()}
            curve_points([(merged.get(f"point_{i}_x"), merged.get(f"point_{i}_y")) for i in range(len(self.card(card_id).data) - 1)])
        return result

    def snapshot(self) -> dict:
        version = 6 if any("after" in item or item.get("comments") == "" for item in self._created) else 5
        return {"state_version": version, "patches": {key: dict(value) for key, value in self._patches.items()},
                "created": [dict(item) for item in self._created], "deleted": sorted(self._deleted),
                "replaced": dict(self._replaced), "retained_comments": dict(self._retained_comments),
                "node_positions": {key: list(value) for key, value in self._node_positions.items()}}

    def _position_rows(self, positions, *, cancel=None):
        if not isinstance(positions, dict):
            raise PrepError("invalid_project", "Node positions must be a sparse native-ID mapping.")
        if not positions:
            return {}
        rows = {}
        for card in cancellable_iter(self.cards, cancel):
            if card.keyword.upper() != "/NODE":
                continue
            for index in cancellable_iter(card.data, cancel):
                try:
                    identifier = str(int(self.lines[index][:10]))
                except ValueError:
                    continue
                if identifier in rows:
                    raise PrepError("ambiguous_reference", "Node coordinates require unique IDs in their resource.")
                rows[identifier] = index
        result = {}
        for identifier, xyz in cancellable_iter(positions.items(), cancel):
            if (not isinstance(identifier, str) or not identifier.isascii() or not identifier.isdecimal()
                    or str(int(identifier)) != identifier or int(identifier) < 1 or identifier not in rows
                    or not isinstance(xyz, (list, tuple)) or len(xyz) != 3
                    or any(type(value) not in (int, float) or not math.isfinite(value) for value in xyz)):
                raise PrepError("invalid_project", "Invalid sparse node identity or coordinates.")
            fields = [format(value, ".12g").rjust(20) for value in xyz]
            if any(len(field) != 20 for field in fields):
                raise PrepError("invalid_project", "Coordinates exceed the native fixed-width field.")
            index = rows[identifier]
            line = self.lines[index]
            # Preserve ID bytes, trailing native fields, comments and line endings.
            result[index] = line[:10] + "".join(fields) + line[70:]
        return result

    def node_positions_state(self, positions):
        """Prepare sparse absolute coordinates; application validates physical effects."""
        self._position_rows(positions)
        state = self.snapshot()
        state["node_positions"].update({key: list(value) for key, value in positions.items()})
        self.prepare_state(state)
        return state

    def prepare_state(self, state):
        candidate = copy(self)
        candidate.restore(state)
        return candidate.snapshot()

    def restore(self, state: dict, *, cancel=None) -> None:
        """Validate a candidate before replacing live state; legacy patch dictionaries still read."""
        check_cancelled(cancel)
        if not isinstance(state, dict):
            raise PrepError("invalid_project", "편집 패치 형식이 잘못됐습니다.")
        if "state_version" in state and type(state["state_version"]) is not int:
            raise PrepError("invalid_project", "Unsupported structural deck state.")
        original_version = state.get("state_version", 1)
        if "state_version" not in state:
            state = {"state_version": 2, "patches": state, "created": [], "deleted": []}
        if state.get("state_version") == 2 and set(state) == {"state_version", "patches", "created", "deleted"}:
            state = {**state, "state_version": 3, "replaced": {}}
        if state.get("state_version") == 3 and set(state) == {"state_version", "patches", "created", "deleted", "replaced"}:
            state = {**state, "state_version": 4, "node_positions": {}}
        fields_v4 = {"state_version", "patches", "created", "deleted", "replaced", "node_positions"}
        if state.get("state_version") == 4 and set(state) == fields_v4:
            state = {**state, "state_version": 5, "retained_comments": {}}
        if (type(state.get("state_version")) is not int or state["state_version"] not in (5, 6)
                or set(state) != fields_v4 | {"retained_comments"}
                or not isinstance(state["patches"], dict) or not isinstance(state["created"], list)
                or not isinstance(state["deleted"], list) or not isinstance(state["replaced"], dict)
                or not isinstance(state["node_positions"], dict) or not isinstance(state["retained_comments"], dict)):
            raise PrepError("invalid_project", "Unsupported structural deck state.")
        source_ids = {card.id for card in self._source_cards}
        created, used = [], set(source_ids)
        allowed_created_keys = ({"id", "text"}, {"id", "comments"}) if original_version >= 5 else ({"id", "text"},)
        if original_version >= 6:
            allowed_created_keys += ({"id", "text", "after"}, {"id", "comments", "after"})
        for item in cancellable_iter(state["created"], cancel):
            if (not isinstance(item, dict) or set(item) not in allowed_created_keys
                    or not all(isinstance(value, str) for value in item.values())):
                raise PrepError("invalid_project", "Invalid created card block.")
            try:
                UUID(item["id"])
                if "text" in item:
                    item["text"].encode("latin1")
            except (ValueError, UnicodeError):
                raise PrepError("invalid_project", "Invalid created card identity or encoding.") from None
            if item["id"] in used:
                raise PrepError("invalid_project", "Duplicate created card identity.")
            if "comments" in item:
                if ((not item["comments"] and original_version < 6)
                        or item["comments"] and not _valid_retained_comments(item["comments"])):
                    raise PrepError("invalid_project", "Invalid retained comments for a deleted created card.")
                created.append(dict(item))
                used.add(item["id"])
                continue
            header = _first_line(item["text"])
            starts, directive = 0, False
            for line in cancellable_iter(_text_lines(item["text"]), cancel):
                starts += int(line.startswith("/"))
                directive |= bool(_FILE_DIRECTIVE.match(line))
            if (not header.startswith("/") or starts != 1
                    or header.upper().strip() == "/END" or directive
                    or not item["text"].endswith(("\n", "\r"))):
                raise PrepError("invalid_project", "Invalid created card block boundaries.")
            if header.upper().strip()=='/BEGIN' and (self.is_include or
                    any(card.keyword.upper()=='/BEGIN' for card in self._source_cards) or
                    any(_first_line(previous.get('text','')).strip().upper()=='/BEGIN' for previous in created)):
                raise PrepError('invalid_project','A BEGIN card can only be added once to a root file that has none.')
            used.add(item["id"])
            created.append(dict(item))
        anchors = {item["id"]: item["after"] for item in created if "after" in item}
        end_ids = {card.id for card in self._source_cards if card.keyword.upper() == "/END"}
        for item in cancellable_iter(created, cancel):
            if "after" in item and (item["after"] not in used or item["after"] in end_ids
                    or _first_line(item.get("text", "")).strip().upper() == "/BEGIN"):
                raise PrepError("invalid_project", "Invalid created card placement anchor.")
        resolved = set()
        for identity in cancellable_iter(anchors, cancel):
            path = set()
            while identity in anchors and identity not in resolved:
                if identity in path:
                    raise PrepError("invalid_project", "Created card placement contains a cycle.")
                path.add(identity)
                identity = anchors[identity]
            resolved.update(path)
        if (any(not isinstance(item, str) or item not in source_ids for item in state["deleted"])
                or len(state["deleted"]) != len(set(state["deleted"]))):
            raise PrepError("invalid_project", "Invalid deleted card identities.")
        deleted = set(state["deleted"])
        retained_comments = state["retained_comments"]
        if any(card_id not in deleted or not _valid_retained_comments(text) for card_id, text in retained_comments.items()):
            raise PrepError("invalid_project", "Invalid retained comments for a deleted source card.")
        for card in cancellable_iter(self._source_cards, cancel):
            if card.id in deleted:
                text = "".join(self._source_lines[card.start:card.stop])
                if card.keyword.upper() in ("/BEGIN", "/END") or re.search(r"^\s*#include\b", text, re.I | re.M):
                    raise PrepError("invalid_project", "Cannot remove a document boundary or INCLUDE directive.")
        replaced = {}
        original_by_id = {card.id: card for card in self._source_cards}
        for card_id, text in cancellable_iter(state["replaced"].items(), cancel):
            if card_id not in original_by_id or card_id in deleted or not isinstance(text, str):
                raise PrepError("invalid_project", "Invalid replaced card identity.")
            self._validate_replacement(original_by_id[card_id].keyword, text)
            replaced[card_id] = text
        candidate = copy(self)
        candidate._created, candidate._deleted, candidate._patches, candidate._replaced = created, deleted, {}, replaced
        candidate._retained_comments = dict(retained_comments)
        candidate._state_token_cache = None
        structural_changed = (created != self._created or deleted != self._deleted or replaced != self._replaced
                              or state["node_positions"] != self._node_positions)
        if structural_changed:
            candidate._structure_token_cache = None
        if structural_changed or retained_comments != self._retained_comments:
            candidate._rebuild_layout(cancel=cancel)
        positions = candidate._position_rows(state["node_positions"], cancel=cancel)
        candidate.lines = list(candidate.lines)
        for index, line in cancellable_iter(positions.items(), cancel):
            candidate.lines[index] = line
        candidate._node_positions = {key: list(value) for key, value in state["node_positions"].items()}
        for card_id, values in cancellable_iter(state["patches"].items(), cancel):
            if not isinstance(values, dict):
                raise PrepError("invalid_project", "필드 패치 형식이 잘못됐습니다.")
            candidate._patches = candidate.fields_state(card_id, values, _restore_default_zero=True)["patches"]
        candidate._restored_state_version = original_version
        check_cancelled(cancel)
        self.__dict__.update(candidate.__dict__)

    def prepared_insertions(self, texts, *, card_ids=None, cancel=None):
        """Return private validated state and its parsed view for further checks."""
        check_cancelled(cancel)
        identities = list(card_ids) if card_ids is not None else [str(uuid4()) for _ in texts]
        if len(identities) != len(texts):
            raise PrepError("invalid_command", "Every inserted block needs one identity.")
        state = self.snapshot()
        state["created"].extend({"id": identity, "text": text} for identity, text in zip(identities, texts))
        candidate = copy(self)
        if cancel is None:
            candidate.restore(state)
        else:
            candidate.restore(state, cancel=cancel)
        return state, identities, candidate

    def inserted_states(self, texts, *, card_ids=None):
        """Prepare a batch in one resource; the dispatcher commits it once."""
        state, identities, _ = self.prepared_insertions(texts, card_ids=card_ids)
        return state, identities

    def inserted_state(self, text: str, *, card_id=None, after_id=None):
        state, identities = self.inserted_states([text], card_ids=[card_id or str(uuid4())])
        if after_id is not None:
            state["state_version"] = 6
            state["created"][-1]["after"] = after_id
            self.prepare_state(state)
        return state, identities[0]

    def renamed_state(self, card_id, text, *, new_id=None):
        """Replace a keyword at its exact position and retain following blocks.

        The caller supplies the complete replacement, including any comments it
        retains. Native IDs and reference semantics are checked by that caller.
        """
        identity = new_id or str(uuid4())
        previous = self.snapshot()
        old_index = next((i for i, item in enumerate(previous['created']) if item['id'] == card_id), None)
        old_item = previous['created'][old_index] if old_index is not None else None
        state = self.deleted_state(card_id)
        item = {'id': identity, 'text': text}
        if old_item is not None:
            if 'after' in old_item:
                item['after'] = old_item['after']
            state['created'] = [entry for entry in state['created'] if entry['id'] != card_id]
            state['created'].insert(old_index, item)
        else:
            state['retained_comments'][card_id] = ''
            item['after'] = card_id
            state['created'].append(item)
        for entry in state['created']:
            if entry['id'] != identity and entry.get('after') == card_id:
                entry['after'] = identity
        if any('after' in entry or entry.get('comments') == '' for entry in state['created']):
            state['state_version'] = 6
        self.prepare_state(state)
        return state, identity

    def deleted_state(self, card_id):
        card = self.card(card_id)
        state = self.snapshot()
        comments = self._comment_text(self.lines[card.start + 1:card.stop])
        if card.keyword.upper() == "/NODE":
            identifiers = {str(int(self.lines[row][:10])) for row in card.data}
            state["node_positions"] = {key: value for key, value in state["node_positions"].items() if key not in identifiers}
        created_index = next((index for index, item in enumerate(state["created"]) if item["id"] == card_id), None)
        if created_index is not None:
            old_item = state["created"][created_index]
            has_followers = any(item.get("after") == card_id for item in state["created"])
            if comments or has_followers:
                state["created"][created_index] = {"id": card_id, "comments": comments,
                    **({"after": old_item["after"]} if "after" in old_item else {})}
                if has_followers:
                    state["state_version"] = 6
            else:
                del state["created"][created_index]
        else:
            state["deleted"].append(card_id)
            state["retained_comments"][card_id] = comments
        state["patches"].pop(card_id, None)
        state["replaced"].pop(card_id, None)
        candidate = copy(self)
        candidate.restore(state)
        return state

    @staticmethod
    def _validate_replacement(keyword, text):
        try:
            lines = text.splitlines()
            text.encode("latin1")
        except (AttributeError, UnicodeError):
            raise PrepError("invalid_project", "Invalid replacement card encoding.") from None
        if (not lines or lines[0].strip() != keyword or not text.endswith(("\r", "\n"))
                or sum(line.startswith("/") for line in lines) != 1
                or any(re.match(r"^\s*#(?:include|enddata)\b", line, re.I) for line in lines)):
            raise PrepError("invalid_project", "Replacement must retain one native card identity and no file directives.")

    def replaced_state(self, card_id, text):
        card = self.card(card_id)
        self._validate_replacement(card.keyword, text)
        state = self.snapshot()
        if card.keyword.upper() == "/NODE":
            identifiers = {str(int(self.lines[row][:10])) for row in card.data}
            state["node_positions"] = {key: value for key, value in state["node_positions"].items() if key not in identifiers}
        created = next((item for item in state["created"] if item["id"] == card_id), None)
        if created is None:
            original = next(card for card in self._source_cards if card.id == card_id)
            original_text = "".join(self._source_lines[original.start:original.stop])
            if text == original_text: state["replaced"].pop(card_id, None)
            else: state["replaced"][card_id] = text
        else:
            created["text"] = text
        state["patches"].pop(card_id, None)
        candidate = copy(self)
        candidate.restore(state)
        return state

    def state_token(self) -> str:
        if self._state_token_cache is None:
            self._state_token_cache = hashlib.sha256(self._raw_digest + json.dumps(self.snapshot(), sort_keys=True).encode()).hexdigest()
        return self._state_token_cache

    def structure_token(self) -> str:
        if self._structure_token_cache is None:
            structure = {"created": self._created, "deleted": sorted(self._deleted),
                         "replaced": self._replaced, "node_positions": self._node_positions}
            self._structure_token_cache = hashlib.sha256(
                self._raw_digest + json.dumps(structure, sort_keys=True).encode()).hexdigest()
        return self._structure_token_cache

    def render(self, *, cancel=None) -> bytes:
        check_cancelled(cancel)
        if not self._patches and not self._created and not self._deleted and not self._replaced and not self._node_positions:
            return self.raw
        lines = list(self.lines)
        for card_id, values in cancellable_iter(self._patches.items(), cancel):
            schema = {f.name: f for f in self._schema(self.card(card_id))}
            for name, value in values.items():
                field = schema[name]
                line = lines[field.line]
                ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else "\r" if line.endswith("\r") else ""
                content = line[:-len(ending)] if ending else line
                text = (("1" if value else "0") if field.type == "bool" else
                        (str(value) if field.type == "int" else repr(float(value))).rjust(field.stop - field.start))
                lines[field.line] = content[:field.start] + text + content[field.stop:] + ending
        result = "".join(lines).encode("latin1")
        check_cancelled(cancel)
        return result

    def list_cards(self) -> list[dict]:
        return [{"id": c.id, "keyword": c.keyword, "title": c.title, "category": c.category,
                 "resource_id": self.id, "resource_name": self.name,
                 "writable": bool(self._schema(c)), "units": self.unit_context(c)} for c in self.cards]

    def includes(self) -> list[dict]:
        return [{"path": item.path, "line": item.header_row + 1} for item in self.include_directives]

    def mesh_projection(self, *, experimental_pyramid_mapping=False, experimental_solid_wedge_mapping=False) -> dict:
        # Sparse coordinate edits retain native node IDs and original raw bytes.
        nodes: dict[int, list[float]] = {}
        cells = []
        diagnostics = []
        part_element_kinds: dict[int, set[str]] = {}
        pyramid_ids = {int(match.group(1)) for line in self.lines
                       if (match := re.fullmatch(r"\s*# REA Pyramid5 element ([1-9]\d*)\s*", line))}
        wedge_ids = {int(match.group(1)) for line in self.lines
                     if (match := re.fullmatch(r"\s*# REA solid Wedge6 element ([1-9]\d*)\s*", line))}
        shapes = {"SHELL": ("quad", 4), "QUAD": ("quad", 4), "SH3N": ("triangle", 3), "BRICK": ("hexahedron", 8),
                  "TETRA4": ("tetra", 4), "TETRA10": ("tetra10", 10), "BEAM": ("line", 2), "TRUSS": ("line", 2),
                  "SPRING": ("line", 2), "SPHCEL": ("vertex", 1), "PENTA6": ("wedge",6), "PYRA5": ("pyramid",5)}
        for card in self.cards:
            key = card.keyword.upper().split("/")
            if key[1] == "NODE":
                for index in card.data:
                    line = self.lines[index].rstrip("\r\n")
                    try:
                        identifier = int(line[:10]); xyz = [number(line[p:p + 20].strip()) for p in (10, 30, 50)]
                        if not all(math.isfinite(v) for v in xyz):
                            raise ValueError()
                        if identifier in nodes:
                            diagnostics.append({"severity": "warning", "code": "duplicate_node_id", "message": f"중복 절점 ID {identifier}; 3D 표시가 부분적입니다."})
                        else:
                            nodes[identifier] = xyz
                    except ValueError:
                        diagnostics.append({"severity": "warning", "code": "node_display_parse", "message": "일부 절점 행을 표시하지 못했습니다.", "line": index + 1})
                continue
            formulation = ELEMENT_ALIASES.get(key[1], key[1])
            if formulation not in shapes:
                continue
            kind, count = shapes[formulation]
            token = key[2].strip() if len(key) > 2 else ""
            part = int(token) if token.isdecimal() else None
            if part is not None and (formulation != "BRICK" or not card.data):
                # The header still constrains property assignment when every
                # connectivity row is malformed or absent. QUAD/BEAM/TRUSS have
                # distinct mechanical formulations despite shared viewport shapes.
                part_kind = formulation if formulation in ("QUAD", "BEAM", "TRUSS") else kind
                part_element_kinds.setdefault(part, set()).add(part_kind)
            if not card.data:
                continue
            if formulation == "TETRA10":
                from .tetra10 import records
                offset = 0
                while offset < len(card.data):
                    index = card.data[offset]
                    line = self.lines[index]
                    offset += 1
                    if line[10:].strip():
                        diagnostics.append({"severity": "warning", "code": "element_display_parse",
                                            "message": "TETRA10 connectivity row has no element ID.",
                                            "line": index + 1, "part_id": part, "card_id": card.id, "resource_id": self.id})
                        continue
                    pair = (index,)
                    if offset < len(card.data) and self.lines[card.data[offset]][10:].strip():
                        pair += (card.data[offset],)
                        offset += 1
                    try:
                        (identifier, connectivity, _, _), = records(self.lines, pair)
                        cells.append({"id": identifier, "type": kind, "formulation": formulation,
                                      "nodes": list(connectivity), "part_id": part,
                                      "card_id": card.id, "resource_id": self.id})
                    except PrepError as exc:
                        diagnostics.append({"severity": "warning", "code": "element_display_parse",
                                            "message": str(exc), "line": index + 1, "part_id": part,
                                            "card_id": card.id, "resource_id": self.id})
                        token = line[:10].strip()
                        if re.fullmatch(r"[+-]?\d+", token) and (identifier := int(token)) > 0:
                            cells.append({"id": identifier, "type": kind, "formulation": formulation, "nodes": [],
                                          "part_id": part, "card_id": card.id, "resource_id": self.id, "parse_error": True})
            else:
                for index in card.data:
                    line = self.lines[index].rstrip("\r\n")
                    identifier = 0
                    try:
                        field = line[:10]
                        if "_" in field:
                            raise ValueError("Element ID must be a positive integer.")
                        identifier = int(field)
                        if identifier <= 0:
                            raise ValueError("Element ID must be a positive integer.")
                        connectivity = ([identifier] if formulation == "SPHCEL" else
                                        [int(line[p:p + 10]) for p in range(10, (count + 1) * 10, 10)])
                        cell_kind = kind
                        if formulation == "BRICK" and identifier in pyramid_ids and experimental_pyramid_mapping and identifier not in wedge_ids:
                            if len(set(connectivity[:4])) != 4 or len(set(connectivity[4:])) != 1 or connectivity[4] in connectivity[:4]:
                                raise ValueError("Marked Pyramid5 requires a distinct base and repeated apex.")
                            cell_kind, connectivity = "pyramid", connectivity[:5]
                        elif formulation == "BRICK" and identifier in pyramid_ids:
                            diagnostics.append({"severity": "warning", "code": "unverified_pyramid_mapping",
                                "message": "Pyramid5 marker has no valid model solver requirement; original BRICK connectivity is retained.",
                                "element_id": identifier, "part_id": part, "card_id": card.id, "resource_id": self.id})
                        if formulation == "BRICK" and identifier in wedge_ids:
                            if experimental_solid_wedge_mapping and identifier not in pyramid_ids:
                                from .solid_wedge import solid_wedge_nodes_from_native
                                connectivity = list(solid_wedge_nodes_from_native(connectivity))
                                cell_kind = "wedge"
                            else:
                                diagnostics.append({"severity": "warning", "code": "unverified_solid_wedge_mapping",
                                    "message": "Solid Wedge6 marker needs its matching model solver requirement; original BRICK connectivity is retained.",
                                    "element_id": identifier, "part_id": part, "card_id": card.id, "resource_id": self.id})
                        if part is not None and formulation == "BRICK":
                            # Geometric type is determined per row; a pure
                            # Pyramid part must not acquire a phantom Hex kind.
                            part_element_kinds.setdefault(part, set()).add(cell_kind)
                        cells.append({"id": identifier, "type": cell_kind, "formulation": key[1], "nodes": connectivity, "part_id": part,
                                      "card_id": card.id, "resource_id": self.id})
                    except ValueError:
                        if part is not None and formulation == "BRICK":
                            # An invalid row cannot establish a Pyramid mapping;
                            # retain the original BRICK constraint for editing.
                            part_element_kinds.setdefault(part, set()).add(kind)
                        diagnostics.append({"severity": "warning", "code": "element_display_parse",
                                            "message": "Invalid element connectivity." if identifier > 0 else "Invalid or missing element ID.",
                                            "line": index + 1, "part_id": part, "card_id": card.id, "resource_id": self.id})
                        if identifier > 0:
                            cells.append({"id": identifier, "type": kind, "formulation": key[1], "nodes": [],
                                          "part_id": part, "card_id": card.id, "resource_id": self.id, "parse_error": True})
        identifiers = sorted(nodes)
        # An element resource may refer to nodes in another INCLUDE resource.
        # Validate connectivity only after the document has assembled all resources.
        return {"points": [nodes[i] for i in identifiers], "node_ids": identifiers, "cells": cells,
                "diagnostics": diagnostics, "part_element_kinds": part_element_kinds}
