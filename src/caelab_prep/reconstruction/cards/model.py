"""Independent fixed-column card model. Solver syntax belongs to schema data."""
from __future__ import annotations

from dataclasses import dataclass, field
from math import ceil, floor, isfinite
from typing import Any, Mapping
import ast
import operator
import re


class CardError(ValueError):
    """An input card or proposed edit violates its declared native format."""


class LayoutChange(CardError):
    """An edit changes the active rows and needs an explicit structural draft."""


def native_text(value):
    """Represent UTF-8 native bytes in the deck resource's lossless Latin-1 view."""
    return value.encode("utf-8").decode("latin1")


def display_text(value):
    try:
        return value.encode("latin1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


@dataclass(frozen=True)
class VersionRange:
    first: int | None = None
    last: int | None = None

    def contains(self, version: int | None) -> bool:
        if self.first is not None and self.last is not None and self.first > self.last:
            return False
        if self.first is None and self.last is None:
            return True
        if version is None:
            raise CardError("A deck version is required for this field layout.")
        return (self.first is None or version >= self.first) and (self.last is None or version <= self.last)


def _number(value):
    if value is None or value == "":
        return 0
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return value
    return value


@dataclass(frozen=True)
class Condition:
    variable: str = ""
    operation: str = "=="
    value: Any = None
    children: tuple["Condition", ...] = ()

    def evaluate(self, values: Mapping[str, Any]) -> bool:
        if self.operation in ("all", "any"):
            checks = (child.evaluate(values) for child in self.children)
            return all(checks) if self.operation == "all" else any(checks)
        actual = _number(values.get(self.variable))
        if self.operation in ("in", "not in"):
            result = actual in tuple(_number(item) for item in self.value)
            return result if self.operation == "in" else not result
        compare = {"==": operator.eq, "!=": operator.ne, ">": operator.gt,
                   ">=": operator.ge, "<": operator.lt, "<=": operator.le}.get(self.operation)
        if compare is None:
            raise CardError(f"Unknown schema comparison {self.operation!r}.")
        try:
            return bool(compare(actual, _number(self.value)))
        except TypeError as exc:
            raise CardError(f"Cannot compare field {self.variable!r}.") from exc


def evaluate_count(expression: int | str, values: Mapping[str, Any]) -> int:
    """Evaluate the small arithmetic language used by array counts, without eval."""
    if isinstance(expression, int):
        result = expression
    else:
        tree = ast.parse(expression, mode="eval")

        def visit(node):
            if isinstance(node, ast.Expression):
                return visit(node.body)
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
                return node.value
            if isinstance(node, ast.Name):
                if node.id not in values:
                    raise CardError(f"Array size depends on missing field {node.id!r}.")
                return _number(values[node.id])
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                return visit(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
            operations = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
                          ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
            if isinstance(node, ast.BinOp) and type(node.op) in operations:
                return operations[type(node.op)](visit(node.left), visit(node.right))
            functions = {"ceil": ceil, "floor": floor, "min": min, "max": max, "int": int}
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in functions and not node.keywords:
                return functions[node.func.id](*(visit(arg) for arg in node.args))
            raise CardError("Unsupported array-size expression.")

        try:
            result = visit(tree)
        except (ZeroDivisionError, OverflowError, TypeError) as exc:
            raise CardError("Invalid array-size expression.") from exc
    if isinstance(result, bool) or not isinstance(result, (int, float)) or not isfinite(result) or result < 0 or int(result) != result:
        raise CardError("An array count must be a nonnegative integer.")
    return int(result)


@dataclass(frozen=True)
class FieldSpec:
    name: str
    start: int
    width: int
    kind: str = "real"
    default: Any = None
    reference: str | None = None
    choices: tuple[Any, ...] = ()
    suggested_values: tuple[Any, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    version: VersionRange = field(default_factory=VersionRange)
    condition: Condition | None = None
    unit: str = ""
    alignment: str = "right"
    negative_semantics: str = "literal"
    code: str = ""
    value_versions: Mapping[Any, VersionRange] = field(default_factory=dict)
    role: str = "value"
    solver_ignored: bool = False
    readonly: bool = False

    def __post_init__(self):
        if self.start < 0 or self.width <= 0 or self.kind not in ("integer", "real", "text", "blank", "id"):
            raise CardError(f"Invalid field declaration: {self.name}.")

    @property
    def stop(self):
        return self.start + self.width

    def options_at(self, version):
        return tuple(value for value in self.suggested_values
                     if str(value) not in self.value_versions or self.value_versions[str(value)].contains(version))

    def parse(self, text: str):
        token = text.strip()
        if self.kind == "blank":
            return None
        if self.kind == "text":
            if self.code == "dof6" and token:
                return dof6(token)
            if self.code == "bits3" and token:
                if re.fullmatch(r"[01]{1,3}", token) is None:
                    raise CardError(f"{self.name} requires a three-digit 0/1 direction code.")
                return token
            return display_text(text.rstrip())
        if not token:
            return None
        try:
            if self.kind in ("integer", "id"):
                if re.fullmatch(r"[+-]?\d+", token) is None:
                    raise ValueError
                return int(token)
            token = token.replace("D", "e").replace("d", "e")
            if "e" not in token.lower():
                token = re.sub(r"(?<=\d)([+-]\d+)$", r"e\1", token)
            result = float(token)
            if not isfinite(result):
                raise ValueError
            return result
        except ValueError as exc:
            raise CardError(f"{self.name}: invalid {self.kind} value {text!r}.") from exc

    def format(self, value: Any, *, version: int | None = None) -> str:
        if value is None:
            return " " * self.width
        if self.kind == "blank":
            raise CardError(f"{self.name} is a reserved column.")
        if self.kind == "text":
            if not isinstance(value, str) or any(char in value for char in "\r\n"):
                raise CardError(f"{self.name} requires single-line text.")
            token = native_text(value)
            if self.code == "dof6" and value.strip():
                bits = dof6(value)
                token = bits[:3] + " " + bits[3:]
            if self.code == "bits3" and value.strip():
                token = self.parse(value)
        elif self.kind in ("integer", "id"):
            if isinstance(value, bool) or not isinstance(value, int):
                raise CardError(f"{self.name} requires an integer.")
            token = str(value)
        else:
            try:
                finite = isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)
            except OverflowError:
                finite = False
            if not finite:
                raise CardError(f"{self.name} requires a finite number.")
            token = repr(value) if isinstance(value, float) else str(value)
            if len(token) > self.width:
                for precision in range(16, 0, -1):
                    candidate = format(value, f".{precision}g")
                    if len(candidate) <= self.width:
                        token = candidate
                        break
        if self.choices and value not in self.choices:
            raise CardError(f"{self.name} must be one of {self.choices!r}.")
        availability = self.value_versions.get(str(value))
        if availability is not None and not availability.contains(version):
            raise CardError(f"{self.name}={value} is unavailable in deck version {version}.")
        if self.minimum is not None and value < self.minimum:
            raise CardError(f"{self.name} must be at least {self.minimum}.")
        if self.maximum is not None and value > self.maximum:
            raise CardError(f"{self.name} must be at most {self.maximum}.")
        if len(token) > self.width:
            raise CardError(f"{self.name} does not fit its {self.width}-character field.")
        return token.ljust(self.width) if (self.kind == "text" and not self.code) or self.alignment == "left" else token.rjust(self.width)


def dof6(value: str) -> str:
    """Normalize six native translation/rotation bits without losing their order."""
    bits = "".join(value.split())
    if re.fullmatch(r"[01]{6}", bits) is None:
        raise CardError("A DOF code requires six 0/1 digits in native order.")
    return bits


@dataclass(frozen=True)
class RowSpec:
    key: str
    fields: tuple[FieldSpec, ...] = ()
    repeats: int | str | None = 1  # None means through the end of this card.
    condition: Condition | None = None
    version: VersionRange = field(default_factory=VersionRange)
    rows: tuple["RowSpec", ...] = ()
    blank_line: bool = False
    optional: bool = False
    format: str = "fixed"
    optional_version: VersionRange | None = None

    def is_optional(self, version):
        return self.optional or bool(self.optional_version and self.optional_version.contains(version))


@dataclass(frozen=True)
class CardSchema:
    keyword: str
    rows: tuple[RowSpec, ...]
    header_fields: tuple[str, ...] = ()
    header_kinds: Mapping[str, str] = field(default_factory=dict)
    aliases: tuple[str, ...] = ()
    stage: str = "starter"
    sources: tuple[str, ...] = ()
    calculations: Mapping[str, str] = field(default_factory=dict)
    version: VersionRange = field(default_factory=VersionRange)
    header_references: Mapping[str, str] = field(default_factory=dict)
    header_roles: Mapping[str, str] = field(default_factory=dict)
    skip_blank_lines: bool = False
    readonly_headers: tuple[str, ...] = ()
    header_tail: str = ""
    header_widths: Mapping[str, int] = field(default_factory=dict)
    layouts: tuple[tuple[VersionRange, "CardSchema"], ...] = ()

    def __post_init__(self):
        if not self.keyword.startswith(("/", "#")):
            raise CardError("Native keywords must begin with '/' or '#'.")

    def split_header(self, header: str) -> tuple[str, dict[str, Any]]:
        words = header.strip().split()
        if not words:
            raise CardError("A native card keyword is required.")
        token = header.rstrip("\r\n").strip() if self.header_tail else words[0]
        candidates = sorted((self.keyword, *self.aliases), key=len, reverse=True)
        for keyword in candidates:
            if token.upper() == keyword.upper() or token.upper().startswith(keyword.upper() + "/"):
                suffix = token[len(keyword):].lstrip("/")
                parts = suffix.split("/", len(self.header_fields) - 1) if suffix and self.header_tail else suffix.split("/") if suffix else []
                if len(parts) > len(self.header_fields):
                    continue
                values = {}
                for name, value in zip(self.header_fields, parts):
                    if self.header_kinds.get(name, "id") == "text":
                        values[name] = display_text(value.rstrip())
                    elif re.fullmatch(r"[+-]?\d+", value) is None:
                        raise CardError(f"Header field {name} requires an integer.")
                    else:
                        values[name] = int(value)
                return token[:len(keyword)], values
        raise CardError(f"Header does not match {self.keyword}.")

    def at_version(self, version):
        if version is not None:
            for interval, schema in self.layouts:
                if interval.contains(version):
                    return schema
        return self

    def format_header(self, name, value):
        if name == self.header_tail:
            return FieldSpec(name, 0, self.header_widths[name], "text").format(value)
        if self.header_kinds.get(name) == "text":
            if not isinstance(value, str) or not value or re.search(r"[/\s#]", value):
                raise CardError(f"Header field {name} requires one keyword token.")
            return native_text(value)
        if isinstance(value, bool) or not isinstance(value, int) or len(str(value)) > self.header_widths.get(name, 10):
            raise CardError(f"Header field {name} requires an integer of at most {self.header_widths.get(name, 10)} characters.")
        return str(value)
