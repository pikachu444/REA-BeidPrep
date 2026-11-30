"""Elementwise native shell thickness from explicit, length-unit-matched data.

The /SHELL and /SH3N element rows set physical reference thickness and mass.
/INISHE/THICK and /INISH3/THICK are separate initial-state values and retain
the precomputed reference mass. Geometry interpolation and unit conversion are
the caller's responsibility; no missing thickness is guessed or substituted.
"""
from __future__ import annotations
from collections.abc import Mapping
import numpy as np

from ..cae_core import PrepError
from ..radioss.modeling import integer, real


_KEYWORDS = {"quad": "/INISHE/THICK", "triangle": "/INISH3/THICK"}
_CORNERS = {"quad": 4, "triangle": 3}
_EXCLUDED_PROPERTIES = {"TYPE11", "SH_SANDW", "TYPE16", "SH_FABR"}
_SHELL_PROPERTIES = {"TYPE1", "SHELL", "TYPE9", "SH_ORTH", "TYPE10", "SH_COMP", "TYPE19"}


def _numeric_values(values):
    try:
        data = np.asarray(values)
        if data.dtype.kind not in "iuf":
            raise ValueError("real numeric values required")
        return data.astype(float, copy=False)
    except (TypeError, ValueError, OverflowError) as exc:
        raise PrepError("invalid_thickness", "Thickness values must be real numbers.") from exc


def _validated(blocks, element_ids, thickness, property_keyword, *, initial_state):
    words = str(property_keyword).upper().strip("/").split("/")
    family = words[1] if len(words) > 1 and words[0] == "PROP" else words[0]
    if initial_state and family in _EXCLUDED_PROPERTIES:
        raise PrepError("incompatible_thickness_property", "Elementwise thickness cannot be initialized for TYPE11 or TYPE16 properties.")
    if family not in _SHELL_PROPERTIES | _EXCLUDED_PROPERTIES:
        raise PrepError("incompatible_thickness_property", "Elementwise thickness requires a compatible shell property.")
    if not isinstance(blocks, Mapping) or not blocks:
        raise PrepError("invalid_thickness_mesh", "Supply triangle or quad element blocks.")
    counts = {}
    for kind, values in blocks.items():
        cells = np.asarray(values)
        if kind not in _KEYWORDS or cells.ndim != 2 or cells.shape[1] != _CORNERS[kind] or cells.dtype.kind not in "iu":
            raise PrepError("invalid_thickness_mesh", "Thickness blocks must be triangle or quad connectivity arrays.")
        if len(cells):
            counts[kind] = len(cells)
    count = sum(counts.values())
    if not count:
        raise PrepError("invalid_thickness_mesh", "No shell elements were supplied.")
    identifiers = np.asarray(element_ids)
    if identifiers.shape != (count,) or identifiers.dtype.kind not in "iu" or np.any(identifiers <= 0) or np.any(identifiers > 9999999999) or len(np.unique(identifiers)) != count:
        raise PrepError("invalid_thickness_ids", "Supply one distinct positive native element ID of at most ten digits per shell.")
    if isinstance(thickness, Mapping):
        if set(thickness) != set(counts):
            raise PrepError("invalid_thickness", "Supply thickness values for every nonempty shell family.")
        arrays = []
        for kind, size in counts.items():
            value = _numeric_values(thickness[kind])
            if value.shape != (size,):
                raise PrepError("invalid_thickness", "Each thickness array must match its shell count.")
            arrays.append(value)
        values = np.concatenate(arrays)
    else:
        values = _numeric_values(thickness)
    if values.shape != (count,) or not np.isfinite(values).all() or np.any(values <= 0):
        raise PrepError("invalid_thickness", "Supply one positive finite thickness per shell in the model's length unit.")
    return counts, identifiers, values


def thickness_cards(blocks, element_ids, thickness, *, property_keyword, unit_id=None, newline="\n"):
    """Write initial-state thickness cards, without changing reference mass.

Flat IDs and thickness values follow blocks' insertion order. A kind-to-array
thickness mapping is accepted with exact family coverage. These reference
rows must be managed with their elements during remeshing. For CAD physical
reference thickness use apply_shell_thickness instead.
"""
    counts, identifiers, values = _validated(blocks, element_ids, thickness, property_keyword, initial_state=True)
    if newline not in ("\n", "\r\n"):
        raise PrepError("invalid_newline", "Choose a native line ending.")
    if unit_id is not None and (type(unit_id) is not int or not 1 <= unit_id <= 9999999999):
        raise PrepError("invalid_thickness_unit", "A supplied native unit ID must be a positive integer of at most ten digits.")
    suffix = "" if unit_id is None else f"/{unit_id}"
    result, offset = [], 0
    for kind, size in counts.items():
        rows = [_KEYWORDS[kind]+suffix]
        rows.extend(integer(int(identifier)) + " "*20 + real(float(value))
                    for identifier, value in zip(identifiers[offset:offset+size], values[offset:offset+size]))
        result.append(newline.join(rows)+newline)
        offset += size
    return result


def apply_shell_thickness(texts, blocks, element_ids, thickness, *, property_keyword):
    """Return source blocks with each selected SHELL/SH3N Thick field replaced.

Only native columns 81–100 of matching generated element rows change. Native
IDs, connectivity, orthotropy angle, comments, line endings and unrelated rows
remain intact. Every supplied ID must appear exactly once in its own family.
This writes physical reference thickness, including its effect on initial mass.
"""
    counts, identifiers, values = _validated(blocks, element_ids, thickness, property_keyword, initial_state=False)
    if not isinstance(texts, (tuple, list)) or any(not isinstance(text, str) for text in texts):
        raise PrepError("invalid_thickness_source", "Supply the generated native text blocks.")
    expected, offset = {}, 0
    for kind, count in counts.items():
        native = "SHELL" if kind == "quad" else "SH3N"
        for identifier, value in zip(identifiers[offset:offset+count], values[offset:offset+count]):
            expected[int(identifier)] = native, float(value)
        offset += count
    found, result = set(), []
    for text in texts:
        family, changed = None, []
        for line in text.splitlines(keepends=True):
            stripped = line.strip()
            if stripped.startswith("/"):
                family = stripped.split("/")[1].upper()
            elif family in {"SHELL", "SH3N"} and stripped and not stripped.startswith(("#", "$", "!")):
                try:
                    identifier = int(line[:10])
                except ValueError as exc:
                    raise PrepError("invalid_thickness_source", "A shell row has an invalid native element identity.") from exc
                if identifier in expected:
                    native, value = expected[identifier]
                    if native != family or identifier in found:
                        raise PrepError("invalid_thickness_source", "A selected element is duplicated or belongs to a different shell family.")
                    found.add(identifier)
                    body = line.rstrip("\r\n")
                    ending = line[len(body):]
                    if len(body) < (50 if family == "SHELL" else 40):
                        raise PrepError("invalid_thickness_source", "A generated shell row has incomplete connectivity.")
                    line = body[:80].ljust(80) + real(value) + body[100:] + ending
            changed.append(line)
        result.append("".join(changed))
    if found != set(expected):
        raise PrepError("invalid_thickness_source", "Some selected element IDs have no generated shell row.")
    return result
