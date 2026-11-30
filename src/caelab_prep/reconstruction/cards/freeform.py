"""Explicit Fortran list-directed numeric rows, retaining original token spans."""
from dataclasses import dataclass, replace
import re

from .model import CardError


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    stop: int
    count: int = 1
    offset: int = 0


def tokenize(raw, limit):
    # Numeric engine rows contain no quoted text. A slash ends the input list;
    # comment tails remain outside all editable token spans.
    end = next((i for i, char in enumerate(raw) if char in "!$#/"), len(raw))
    content = raw[:end]
    values = []
    start = 0
    chunks = content.split(",")
    for number, chunk in enumerate(chunks):
        matches = list(re.finditer(r"\S+", chunk))
        if not matches and len(chunks) > 1:
            values.append(Token("", start, start))
        for match in matches:
            token = match.group()
            repeated = re.fullmatch(r"(\d+)\*(.*)", token)
            count, text = (int(repeated[1]), repeated[2]) if repeated else (1, token)
            if count < 1:
                raise CardError("A list-directed repetition count must be positive.")
            for offset in range(min(count, max(0, limit - len(values)))):
                values.append(Token(text, start + match.start(), start + match.end(), count, offset))
        start += len(chunk) + 1
        if len(values) >= limit:
            break
    return values[:limit], end


def render(spec, value, version):
    if value is None:
        return "1*"  # One null value preserves this field's position in the list.
    return replace(spec, width=max(40, len(str(value)))).format(value, version=version).strip()


def validate_length(raw):
    end = next((i for i, char in enumerate(raw) if char in "!$#/"), len(raw))
    if len(raw[:end].rstrip()) > 100:
        raise CardError("An Engine data line must fit within 100 characters.")


def patches(raw, fields, changes, version):
    groups = {}
    missing = []
    for bound in fields:
        if bound.free_count == 0:
            missing.append(bound)
        else:
            groups.setdefault((bound.start, bound.stop), []).append(bound)
    result = []
    for (start, stop), group in groups.items():
        altered = [value for value in group if value.path in changes]
        if not altered:
            continue
        count = group[0].free_count
        original = group[0].text
        replacements = {value.free_offset: render(value.spec, changes[value.path], version) for value in altered}
        pieces = []
        cursor = 0
        for offset in sorted(replacements):
            if offset > cursor:
                run = offset - cursor
                pieces.append((f"{run}*{original}" if run > 1 else original or "1*"))
            pieces.append(replacements[offset]); cursor = offset + 1
        if cursor < count:
            run = count - cursor
            pieces.append(f"{run}*{original}" if run > 1 else original or "1*")
        result.append((start, stop, " ".join(pieces)))
    modified_missing = [bound for bound in missing if bound.path in changes]
    if modified_missing:
        last = max(bound.free_index for bound in modified_missing)
        parts = [render(bound.spec, changes.get(bound.path), version) for bound in missing if bound.free_index <= last]
        at = missing[0].start
        prefix = "" if at == 0 or raw[at - 1].isspace() else " "
        suffix = " " if at < len(raw) else ""
        result.append((at, at, prefix + " ".join(parts) + suffix))
    return result
