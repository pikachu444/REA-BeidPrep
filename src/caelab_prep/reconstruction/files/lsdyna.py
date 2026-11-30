"""Explicit LS-DYNA mesh/elastic-subset conversion with no inferred units."""

from dataclasses import dataclass, asdict
from pathlib import Path
from collections import defaultdict
from hashlib import sha256
import math, re
from ...radioss.modeling import material_block, shell_block, solid_block, integer, real
from ...application.feature_archives import FeatureArchive
from .native import stage_native, install_staged
from ..cards.model import native_text


@dataclass
class Conversion:
    text: str
    nodes: int
    elements: int
    parts: int
    unsupported: list[dict]
    warnings: list[str]
    source: str
    source_sha256: str
    requires_units: bool = True


def _fields(line, widths):
    if "," in line:
        return [s.strip() for s in line.split(",")]
    result = []
    start = 0
    for width in widths:
        result.append(line[start : start + width].strip())
        start += width
    return result


def _integer(value, *, zero=False):
    if not re.fullmatch(r"[+]?\d+", str(value).strip()):
        raise ValueError("expected an unsigned integer ID")
    value = int(value)
    if not (0 if zero else 1) <= value <= 9999999999:
        raise ValueError("native ID outside ten-column range")
    return value


def _float(value):
    result = float(value.replace("D", "E").replace("d", "e"))
    if not math.isfinite(result):
        raise ValueError("nonfinite numeric field")
    return result


def convert_lsdyna(path, *, allow_unsupported=False):
    source = Path(path).expanduser().resolve()
    raw_source = source.read_bytes()
    lines = raw_source.decode("utf8", errors="strict").splitlines()
    blocks = []
    current = None
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("$"):
            continue
        if stripped.startswith("*"):
            current = [stripped.split()[0].upper(), number, []]
            blocks.append(current)
        elif current is not None:
            current[2].append((number, line))
        else:
            raise ValueError(f"line {number}: data before the first LS-DYNA keyword")
    nodes = {}
    parts = {}
    elements = defaultdict(list)
    sections = {}
    materials = {}
    unsupported = []
    warnings = []
    seen_elements = set()
    for keyword, line_number, rows in blocks:
        try:
            if keyword in ("*KEYWORD", "*END", "*TITLE"):
                continue
            if keyword == "*NODE":
                for number, line in rows:
                    values = _fields(line, [8, 16, 16, 16])
                    identity = _integer(values[0])
                    point = tuple(_float(v or "0") for v in values[1:4])
                    if identity in nodes:
                        raise ValueError(f"duplicate node {identity}")
                    nodes[identity] = point
            elif keyword == "*PART":
                if len(rows) != 2:
                    raise ValueError("PART requires exactly a title and assignment row")
                values = _fields(rows[1][1], [10] * 8)
                pid = _integer(values[0])
                if pid in parts:
                    raise ValueError(f"duplicate part {pid}")
                if any(v and _float(v) != 0 for v in values[3:]):
                    raise ValueError(
                        "PART equation-of-state, hourglass and other optional assignments require a separate conversion contract"
                    )
                parts[pid] = {
                    "name": rows[0][1].strip(),
                    "section": _integer(values[1] or "0", zero=True),
                    "material": _integer(values[2] or "0", zero=True),
                }
            elif keyword in ("*MAT_ELASTIC", "*MAT_001"):
                if len(rows) != 1:
                    raise ValueError(
                        "only the single-row isotropic elastic material is supported"
                    )
                values = _fields(rows[0][1], [10] * 8)
                mid = _integer(values[0])
                if mid in materials:
                    raise ValueError(f"duplicate material {mid}")
                materials[mid] = material_block(
                    mid, f"LS-DYNA elastic {mid}", *(_float(v) for v in values[1:4])
                )
                if any(v and _float(v) != 0 for v in values[4:]):
                    raise ValueError(
                        "optional elastic fields require a separate conversion contract"
                    )
            elif keyword == "*SECTION_SHELL":
                if len(rows) != 2:
                    raise ValueError("shell section requires its two standard rows")
                values = _fields(rows[0][1], [10] * 8)
                sid = _integer(values[0])
                thickness = [_float(v) for v in _fields(rows[1][1], [10] * 4) if v]
                if sid in sections:
                    raise ValueError(f"duplicate section {sid}")
                if any(v and _float(v) != 0 for v in _fields(rows[1][1], [10] * 8)[4:]):
                    raise ValueError(
                        "Optional shell section fields require a separate conversion contract"
                    )
                if not thickness or min(thickness) <= 0:
                    raise ValueError("positive shell thickness is required")
                if max(thickness) - min(thickness) > 1e-9 * max(thickness):
                    raise ValueError(
                        "nonuniform shell section thickness is not supported"
                    )
                sections[sid] = ("shell", thickness[0])
                warnings.append(
                    f'Section {sid}: Radioss QEPH shell profile replaces LS-DYNA formulation {values[1] or "default"}.'
                )
            elif keyword == "*SECTION_SOLID":
                if len(rows) != 1:
                    raise ValueError(
                        "Only a single standard solid section row is supported"
                    )
                values = _fields(rows[0][1], [10] * 8)
                sid = _integer(values[0])
                if sid in sections:
                    raise ValueError(f"duplicate section {sid}")
                if any(v and _float(v) != 0 for v in values[2:]):
                    raise ValueError(
                        "Optional solid section fields require a separate conversion contract"
                    )
                sections[sid] = ("solid", None)
                warnings.append(
                    f'Section {sid}: explicit Radioss Lagrangian solid profile replaces LS-DYNA formulation {values[1] or "default"}.'
                )
            elif keyword in ("*ELEMENT_SHELL", "*ELEMENT_SHELL_THICKNESS"):
                position = 0
                while position < len(rows):
                    values = _fields(rows[position][1], [8] * 6)
                    position += 1
                    eid, pid = map(_integer, values[:2])
                    conn = [_integer(v) for v in values[2:] if v and int(v)]
                    conn = list(dict.fromkeys(conn))
                    if len(conn) not in (3, 4):
                        raise ValueError(
                            "shell connectivity must have 3 or 4 distinct nodes"
                        )
                    thickness = None
                    if keyword.endswith("_THICKNESS"):
                        if position >= len(rows):
                            raise ValueError("per-element thickness row is missing")
                        thickness_values = [
                            _float(v) for v in _fields(rows[position][1], [16] * 4) if v
                        ]
                        position += 1
                        if not thickness_values or min(thickness_values) <= 0:
                            raise ValueError("positive element thickness is required")
                        thickness = sum(thickness_values) / len(thickness_values)
                    if eid in seen_elements:
                        raise ValueError(f"duplicate element ID {eid}")
                    seen_elements.add(eid)
                    elements[("SH3N" if len(conn) == 3 else "SHELL", pid)].append(
                        (eid, conn, thickness)
                    )
            elif keyword in (
                "*ELEMENT_SOLID",
                "*ELEMENT_SOLID_TET4",
                "*ELEMENT_SOLID_TET10",
            ):
                position = 0
                while position < len(rows):
                    values = _fields(rows[position][1], [8] * 12)
                    position += 1
                    eid, pid = map(_integer, values[:2])
                    node_values = [v for v in values[2:] if v]
                    if not node_values:
                        if position >= len(rows):
                            raise ValueError("solid connectivity row is missing")
                        node_values = [
                            v for v in _fields(rows[position][1], [8] * 10) if v
                        ]
                        position += 1
                    conn = list(
                        dict.fromkeys(_integer(v) for v in node_values if int(v))
                    )
                    if len(conn) not in (4, 6, 8, 10):
                        raise ValueError(
                            "solid requires Tet4, Penta6, Hex8 or Tet10 connectivity"
                        )
                    family = {4: "TETRA4", 6: "PENTA6", 8: "BRICK", 10: "TETRA10"}[
                        len(conn)
                    ]
                    if eid in seen_elements:
                        raise ValueError(f"duplicate element ID {eid}")
                    seen_elements.add(eid)
                    elements[family, pid].append((eid, conn, None))
            else:
                unsupported.append(
                    {"keyword": keyword, "line": line_number, "rows": len(rows)}
                )
        except (ValueError, IndexError) as exc:
            raise ValueError(f"{source.name}:{line_number} {keyword}: {exc}") from exc
    if unsupported and not allow_unsupported:
        raise ValueError(
            "Unsupported LS-DYNA cards: "
            + ", ".join(row["keyword"] for row in unsupported)
        )
    if not nodes:
        raise ValueError("the input contains no supported nodes")
    for (family, pid), cells in elements.items():
        if pid not in parts:
            raise ValueError(f"element block refers to missing PART {pid}")
        for eid, conn, _ in cells:
            if any(n not in nodes for n in conn):
                raise ValueError(f"element {eid} refers to missing nodes")
    out = [
        "#RADIOSS STARTER",
        "/BEGIN",
        native_text(source.stem),
        f"{2026:10d}",
        "",
        "",
        "/NODE",
    ]
    out.extend(
        integer(n) + "".join(real(v) for v in point) for n, point in nodes.items()
    )
    props = {}
    for pid, p in parts.items():
        section = p["section"]
        prop = 0
        if section in sections:
            kind, thickness = sections[section]
            families = {f for f, part in elements if part == pid}
            if (
                kind == "shell"
                and families - {"SH3N", "SHELL"}
                or kind == "solid"
                and families & {"SH3N", "SHELL"}
            ):
                raise ValueError("section dimension differs from its elements")
            prop = section
            if kind == "shell":
                text = shell_block(prop, f"Converted shell section {prop}", thickness)
            else:
                text = solid_block(
                    prop,
                    f"Converted solid section {prop}",
                    element_family=(
                        "tetra10"
                        if "TETRA10" in families
                        else "hexa8" if "BRICK" in families else "tetra4"
                    ),
                )
            if prop in props and props[prop] != text:
                raise ValueError(
                    "a shared section requires incompatible native profiles"
                )
            props[prop] = text
        else:
            warnings.append(
                f"Part {pid} has no converted property; assign a suitable section before solving."
            )
        if p["material"] not in materials:
            warnings.append(
                f'Part {pid} material {p["material"]} has no converted material definition.'
            )
        out.extend(
            [
                f"/PART/{pid}",
                native_text(p["name"])[:100],
                f'{prop:10d}{p["material"]:10d}{0:10d}',
            ]
        )
    out.extend(text.rstrip("\n") for text in materials.values())
    out.extend(text.rstrip("\n") for text in props.values())
    for (family, pid), cells in sorted(elements.items()):
        out.append(f"/{family}/{pid}")
        for eid, conn, thickness in cells:
            packed = "".join(integer(n) for n in conn)
            if family == "TETRA10":
                out.extend([integer(eid), packed])
            else:
                row = integer(eid) + packed
                if thickness is not None:
                    row = row.ljust(80) + real(thickness)
                out.append(row)
    out.extend(["/END", ""])
    return Conversion(
        "\n".join(out),
        len(nodes),
        len(seen_elements),
        len(parts),
        unsupported,
        warnings,
        str(source),
        sha256(raw_source).hexdigest(),
    )


def import_lsdyna(
    session,
    path,
    *,
    output_path=None,
    allow_unsupported=False,
    expected_source_hash=None,
    progress=None,
    cancelled=None,
    **install_options,
):
    import tempfile

    result = convert_lsdyna(path, allow_unsupported=allow_unsupported)
    if (
        expected_source_hash is not None
        and result.source_sha256 != expected_source_hash
    ):
        raise ValueError("The source file changed after conversion review")
    if cancelled and cancelled():
        raise InterruptedError("Conversion cancelled")
    target = Path(output_path) if output_path else Path(path).with_suffix(".rad")
    if target.resolve() == Path(path).resolve():
        raise ValueError("converted output cannot overwrite the source")
    with tempfile.TemporaryDirectory(prefix="caelab-dyna-") as folder:
        temporary = Path(folder) / target.name
        temporary.write_text(result.text, encoding="latin1")
        staged = stage_native(temporary, include_engine=False)
    archive = next(
        r
        for r in staged.document.resources.values()
        if isinstance(r, FeatureArchive) and r.feature == "files"
    )
    raw_source = Path(path).read_bytes()
    if sha256(raw_source).hexdigest() != result.source_sha256:
        raise ValueError("The source file changed during conversion")
    state = archive.snapshot()
    state["data"]["requires_units"] = True
    state["data"]["conversion"] = asdict(result) | {
        "text": None,
        "source_sha256": sha256(raw_source).hexdigest(),
    }
    source_member = "conversion/" + Path(path).name
    state["files"][source_member] = raw_source
    archive.restore(state)
    staged._source_path = str(Path(path).resolve())
    staged._source_paths = {str(Path(path).resolve()), str(target.resolve())}
    staged._diagnostics.extend(
        {"severity": "warning", "code": "conversion_warning", "message": message}
        for message in result.warnings
    )
    staged._diagnostics.extend(
        {
            "severity": "warning",
            "code": "unsupported_source_keyword",
            "message": row["keyword"],
            "line": row["line"],
        }
        for row in result.unsupported
    )
    if cancelled and cancelled():
        raise InterruptedError("Conversion cancelled")
    # Conversion bytes are written only after complete parsing and validation.
    with session._lock:
        expected = install_options.get("expected_document")
        revision = install_options.get("expected_revision")
        if expected is not None and (
            session.document is None or session.document.id != expected
        ):
            raise ValueError("The document changed while converting the source")
        if (
            revision is not None
            and session.document is not None
            and session.document.revision != revision
        ):
            raise ValueError("The model was edited while converting the source")
        if session._protected(target.resolve()):
            raise ValueError(
                "Converted output cannot overwrite an open protected source file"
            )
        existed = target.exists()
        previous = target.read_bytes() if existed else None
        session._write_output_batch([(target.resolve(), result.text.encode("latin1"))])
        try:
            install_staged(session, staged, **install_options)
        except Exception:
            if existed:
                session._write_output_batch([(target.resolve(), previous)])
            else:
                target.unlink(missing_ok=True)
            raise
    return result
