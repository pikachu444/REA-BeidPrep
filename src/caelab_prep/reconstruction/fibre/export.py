"""Separate Radioss solver-copy export of mapped orthotropic solid materials."""

from collections import defaultdict
from pathlib import Path
import json
import re
import numpy as np
from ...radioss.deck import DeckResource
from ...radioss.modeling import real, integer, title
from ..adoption import NativeIdAllocator
from ..sph.units import Units
from .mechanics import Orthotropy, HillYield
from .workflow import solid_part, WorkflowStamp


def _i(v):
    return f"{int(v):10d}" if int(v) == 0 else integer(int(v))


def _r(v):
    return real(float(v))


def _block(keyword, *rows):
    return "\n".join([keyword, *rows, ""])


def law93(
    material_id,
    material,
    hill,
    hardening,
    function_id,
    units,
    name,
    *,
    hardening_scale=1.0,
):
    e = np.array(material.young) * units.pressure(1e6)
    g = np.array(material.shear) * units.pressure(1e6)
    nu = material.poisson
    ratios = hill.ratios
    if not np.isfinite(hardening_scale) or hardening_scale <= 0:
        raise ValueError("Hardening scale must be finite and positive")
    yield_stress = hardening.curve.stress[1] * hardening_scale * units.pressure(1e6)
    return _block(
        f"/MAT/LAW93/{material_id}",
        title(name),
        _r(units.density(material.density)),
        "".join(_r(v) for v in (e[0], e[1], e[2], g[0], nu[0])),
        "".join(_r(v) for v in (g[1], g[2], nu[1], nu[2])),
        _i(1),
        _i(function_id) + " " * 10 + _r(hardening_scale) + _r(0),
        "".join(_r(v) for v in (yield_stress, 0, 0, 0, 0)),
        "".join(_r(ratios[i]) for i in (0, 1, 3)),
        "".join(_r(ratios[i]) for i in (2, 4, 5)),
    )


def orthbiquad(material_id, break_strains, factors=(1.0, 0.6, 0.5, 0.5)):
    b = np.asarray(break_strains, float)
    f = np.asarray(factors, float)
    if (
        b.ndim != 1
        or not 3 <= len(b) <= 10
        or not np.isfinite(b).all()
        or np.any(b <= 0)
    ):
        raise ValueError("ORTHBIQUAD requires 3..10 positive failure strains")
    if f.shape != (4,) or not np.isfinite(f).all() or np.any(f <= 0):
        raise ValueError("invalid failure factors")
    rows = [
        _r(0) + _i(0) + _i(2) + _i(len(b)) + " " * 20 + _i(0) + _r(0),
        _r(f[3] * min(b)) + _r(0) + _r(0) + " " * 10 + _i(0) + _r(0),
    ]
    rows.extend("".join(_r(v) for v in (f[0] * p, f[1] * p, p, f[2] * p, 0)) for p in b)
    return _block(f"/FAIL/ORTHBIQUAD/{material_id}", *rows)


def solid_property(property_id, name):
    return _block(
        f"/PROP/TYPE6/{property_id}",
        title(name),
        _i(24) + _i(1) + " " * 10 + "".join(_i(v) for v in (0, 1000, 0, 0, 0)) + _r(0),
        _r(0) * 3,
        _r(0) * 3 + _i(0) * 3,
        _r(0) * 4,
        _r(0) * 5,
        _i(0) * 3,
    )


def orientation_card(element_ids, node_counts, axes):
    rows = []
    for eid, count, q in zip(element_ids, node_counts, axes):
        if not np.allclose(q.T @ q, np.eye(3), atol=1e-8) or np.linalg.det(q) < 0:
            raise ValueError("material axes must be orthonormal and right-handed")
        values = np.r_[q[:, 0], q[:, 1]]
        rows.extend(
            [
                _i(eid) + _i(1) + _i(count) + _i(6) + _i(24),
                "".join(_r(v) for v in values[:5]),
                _r(values[5]),
            ]
        )
    return _block("/INIBRI/ORTHO", *rows)


def _groups(properties, tolerance):
    from .element_rules import alignment_groups

    return alignment_groups(properties["eigenvalues"], tolerance)


LIST_ROWS = {
    "/GRNOD/PART": 1,
    "/GRPART/PART": 1,
    "/SURF/PART": 1,
    "/SURF/PART/ALL": 1,
    "/SURF/PART/EXT": 1,
    "/TH/PART": 2,
}


def _family(keyword):
    return re.sub(r"/\d+(?:/\d+)*$", "", keyword.upper())


def _expand_lists(resource, part_expansion):
    replacements = {}
    changes = []
    for card in resource.cards:
        family = _family(card.keyword)
        if family not in LIST_ROWS:
            continue
        rows = list(card.data)[LIST_ROWS[family] :]
        if not rows:
            continue
        values = []
        for row in rows:
            text = resource.lines[row].rstrip("\r\n")
            if len(text) > 100:
                raise ValueError(
                    f"{card.keyword}: double-width part lists are not supported"
                )
            for start in range(0, len(text), 10):
                token = text[start : start + 10].strip()
                if token:
                    try:
                        values.append(int(token))
                    except ValueError:
                        raise ValueError(
                            f"{card.keyword}: invalid fixed-width part list"
                        ) from None
        additions = []
        for value in values:
            sign = -1 if value < 0 else 1
            additions.extend(sign * p for p in part_expansion.get(abs(value), ()))
        if additions:
            packed = [v for v in values if v]
            for v in additions:
                if v not in packed:
                    packed.append(v)
            text = (
                "\n".join(
                    "".join(f"{v:10d}" for v in packed[i : i + 10])
                    for i in range(0, len(packed), 10)
                )
                + "\n"
            )
            replacements[rows[0]] = text
            for row in range(rows[0] + 1, rows[-1] + 1):
                replacements[row] = ""
            changes.append(card.keyword)
    return replacements, changes


def _check_references(resource, part_ids, registry=None, version=2026):
    def has_part(rows):
        return any(
            any(f.reference == "PART" for f in row.fields) or has_part(row.rows)
            for row in rows
        )

    for card in resource.cards:
        family = _family(card.keyword)
        if family == "/INIBRI/ORTHO":
            raise ValueError(
                "existing INIBRI/ORTHO axes require an explicit replacement policy before fibre export"
            )
        if family in ("/PROP/TYPE14", "/PROP/SOLID"):
            # The optional last TYPE14 row is absent in legacy elastic decks.
            # Its sole PART reference is sphpart_ID, columns 11..20.
            if len(card.data) > 4:
                value = resource.lines[card.data[4]][10:20].strip()
                if value and int(value) in part_ids:
                    raise ValueError(
                        "solid property SPH replacement PART cannot be expanded into material groups"
                    )
            continue
        if registry is not None:
            from ..cards import CardDocument
            from ..cards.model import CardError

            try:
                schema = registry.get(card.keyword, version)
            except CardError:
                continue
            if not has_part(schema.rows):
                continue
            document = CardDocument(
                "".join(resource.lines[card.start : card.stop]), schema, version
            )
            for value in document.fields:
                if (
                    value.spec.reference == "PART"
                    and value.value is not None
                    and abs(int(value.value)) in part_ids
                    and family not in LIST_ROWS
                    and family not in ("/TETRA4", "/BRICK", "/TETRA10")
                ):
                    raise ValueError(
                        f"{card.keyword} contains a single or unsupported PART reference; it cannot be expanded into material groups"
                    )
        elif family in ("/ADMAS", "/ADMESH/SET", "/IMPDISP/FGEO"):
            raise ValueError(
                f"{card.keyword} needs the registered PART reference schema before group splitting"
            )


def export_fibre_model(
    session,
    path,
    assignments,
    *,
    expected_stamp=None,
    group_tolerance=0.02,
    registry=None,
    cancelled=None,
    progress=None,
):
    """Export all original files with mapped elements in new material groups.

    assignments maps native PART IDs to (CalibratedMaterial, OrientationMapping).
    Unmatched elements retain their original material. No session state is edited.
    """
    def check_cancelled():
        if cancelled and cancelled():
            raise InterruptedError("Fibre export cancelled. Output files were not changed.")

    def update(phase, **details):
        check_cancelled()
        if progress:
            progress({"phase": phase, **details})

    target = Path(path).expanduser().resolve()
    update("snapshot")
    if not assignments:
        raise ValueError("no fibre assignments are ready")
    with session._lock:
        stamp = expected_stamp or WorkflowStamp.capture(session)
        stamp.require_current(session)
        unit_record = session._model_resource(None).unit_context().get("global")
        if not unit_record:
            raise ValueError("the model must declare mass, length and time units")
        units = Units(unit_record["mass"], unit_record["length"], unit_record["time"])
        if registry is None:
            from ..cards import CardRegistry

            try:
                registry = CardRegistry.builtin()
            except FileNotFoundError:
                pass
        from ..sph.export import document_version

        version = document_version(session)
        for resource in session._deck_resources():
            _check_references(resource, set(assignments), registry, version)
        allocator = NativeIdAllocator(session)
        # Capture only native inputs. Material calculation must not hold the
        # model lock: the main window remains available while the worker runs.
        from .workflow import part_header_id
        from ..files.native import native_outputs

        parts = {}
        for part in assignments:
            check_cancelled()
            mesh = solid_part(session, int(part))
            resource, card = next(
                (r, c) for r in session._deck_resources() for c in r.cards
                if part_header_id(c.keyword) == int(part)
            )
            subset = (int(resource.lines[card.data[1]][20:30].strip() or 0)
                      if len(card.data) > 1 else 0)
            parts[part] = (mesh, subset)
        solid_ids = [int(c["id"]) for c in session.mesh_view()["cells"]
                     if c["type"] in ("tetra", "tetra10", "hexahedron")]
        outputs = native_outputs(session, target)

    new_cards = []
    expansion = {}
    element_parts = {}
    axis_ids = []
    axis_counts = []
    axes = []
    reports = []
    for part, (material, mapping) in assignments.items():
        from .curves import NativeHardeningCurve

        native_master = NativeHardeningCurve.from_measured(
            material.measured[0], material.moduli[0]
        )
        check_cancelled()
        mesh, subset = parts[part]
        lookup = {int(e): i for i, e in enumerate(mapping.element_ids)}
        if set(lookup) != set(map(int, mesh.element_ids)):
            raise ValueError(
                "mapping element inventory differs from the selected part"
            )
        ordered = [lookup[int(e)] for e in mesh.element_ids]
        usable = np.array([mapping.status[j] != "unmatched" for j in ordered])
        if not usable.any():
            raise ValueError(
                f"PART {part} has no mapped or neighbour-filled elements"
            )
        indices = np.flatnonzero(usable)
        props = material.element_properties(
            mapping.tensors[np.array(ordered)[usable]],
            check_cancelled=check_cancelled,
            progress=lambda done, total: update("materials", part_id=int(part),
                                                completed=done, total=total),
        )
        grouped = _groups(props, group_tolerance)
        function_id = allocator.reserve("FUNCT")[0]
        plastic = native_master.plastic_table()
        # Explicit flat continuation matches native table extrapolation and
        # keeps the final measured stress without inventing new hardening.
        if plastic[-1, 0] < 1.0:
            plastic = np.vstack((plastic, [1.0, plastic[-1, 1]]))
        new_cards.append(
            _block(
                f"/FUNCT/{function_id}",
                title(material.request.name + " hardening"),
                *(_r(x) + _r(y * units.pressure(1e6)) for x, y in plastic),
            )
        )
        property_id = allocator.reserve("PROP")[0]
        new_cards.append(solid_property(property_id, material.request.name))
        expansion[part] = []
        group_spreads = []
        for number, members in enumerate(grouped, 1):
            update("groups", part_id=int(part), completed=number - 1, total=len(grouped))
            pid = allocator.reserve("PART")[0]
            mid = allocator.reserve("MAT")[0]
            expansion[part].append(pid)
            mats = [props["materials"][j] for j in members]
            from .element_rules import average_group

            average, hill, spread, coupling = average_group(
                mats, [props["hill"][j] for j in members]
            )
            group_spreads.append(
                {
                    "part_id": pid,
                    "relative_stiffness_spread": spread,
                    "dropped_coupling_MPa": coupling,
                }
            )
            hardening_scale = float(np.mean(props["hardening_scale"][members]))
            name = f"{material.request.name} group {number}"
            new_cards += [
                _block(
                    f"/PART/{pid}",
                    title(name),
                    _i(property_id) + _i(mid) + _i(subset),
                ),
                law93(
                    mid,
                    average,
                    hill,
                    native_master,
                    function_id,
                    units,
                    name,
                    hardening_scale=hardening_scale,
                ),
                orthbiquad(mid, props["break_strains"][members].min(0)),
            ]
            for j in members:
                row = indices[j]
                eid = int(mesh.element_ids[row])
                element_parts[(int(part), eid)] = pid
                axis_ids.append(eid)
                axis_counts.append(len(mesh.connectivity[row]))
                axes.append(props["axes"][j])
        reports.append(
            {
                "part_id": part,
                "material": material.request.name,
                "confidence": material.confidence,
                "groups": len(grouped),
                "mapping": mapping.report(),
                "capped_elements": len(props["capped_indices"]),
                "unmatched_material": "original deck material retained",
                "group_statistics": group_spreads,
                "failure_model": props["failure_model"],
                "failure_reference_alignment": props["failure_reference_alignment"],
                "failure_reference_spectrum": props["failure_reference_spectrum"],
                "failure_reference_basis": props["failure_reference_basis"],
                "failure_reference_source": props["failure_reference_source"],
                "native_master_preparation": list(native_master.notes),
            }
        )
    if len(set(axis_ids)) != len(axis_ids):
        raise ValueError(
            "solid element IDs repeat across selected parts; orientation rows would be ambiguous"
        )
    from collections import Counter

    counts = Counter(solid_ids)
    if any(counts[eid] != 1 for eid in axis_ids):
        raise ValueError(
            "mapped solid IDs repeat elsewhere in the model; orientation rows would be ambiguous"
        )
    update("orientations", elements=len(axis_ids))
    new_cards.append(orientation_card(axis_ids, axis_counts, axes))
    check_cancelled()
    prepared = []
    list_changes = []
    seen = set()
    for destination, raw in outputs:
        update("native_files", file=destination.name)
        resource = DeckResource(
            raw, name=destination.name, is_include=destination != target
        )
        replacements, changes = _expand_lists(resource, expansion)
        list_changes.extend(changes)
        for card in resource.cards:
            check_cancelled()
            family = _family(card.keyword)
            if family not in ("/TETRA4", "/TETRA", "/TETRA10", "/BRICK"):
                continue
            try:
                part = int(card.keyword.strip("/").split("/")[1])
            except (ValueError, IndexError):
                continue
            if part not in assignments:
                continue
            if family == "/TETRA10":
                from ...radioss.tetra10 import records

                element_rows = [
                    (eid, (first, second))
                    for eid, _, first, second in records(resource.lines, card.data)
                ]
            else:
                element_rows = [
                    (int(resource.lines[row][:10]), (row,)) for row in card.data
                ]
            for eid, rows in element_rows:
                key = (part, eid)
                if key in element_parts:
                    if key in seen:
                        raise ValueError(
                            "an element appears more than once in the native source"
                        )
                    seen.add(key)
                    new_cards.append(
                        f'/{family.strip("/")}/{element_parts[key]}\n'
                        + "".join(resource.lines[row] for row in rows)
                    )
                    for row in rows:
                        replacements[row] = ""
        lines = [replacements.get(i, line) for i, line in enumerate(resource.lines)]
        prepared.append((destination, "".join(lines).encode("latin1")))
    if seen != set(element_parts):
        raise ValueError(
            "native element inventory changed or contains an unsupported formulation"
        )
    # Append generated cards only after every INCLUDE has been visited.
    root_index = next(i for i, (p, _) in enumerate(prepared) if p == target)
    root_lines = prepared[root_index][1].decode("latin1").splitlines(keepends=True)
    index = next(
        (i for i, line in enumerate(root_lines) if line.strip().upper() == "/END"),
        len(root_lines),
    )
    root_lines.insert(
        index,
        "# CAELAB fibre solver copy; source model unchanged\n" + "".join(new_cards),
    )
    prepared[root_index] = (target, "".join(root_lines).encode("latin1"))
    update("publishing", files=len(prepared))
    with session._lock:
        # A user may have edited or replaced the model while calculation ran.
        # Never publish a native copy with stale mesh/material references.
        stamp.require_current(session)
        session._write_output_batch(prepared, check_cancelled=check_cancelled)
    report = {
        "path": str(target),
        "files": [str(p) for p, _ in prepared],
        "elements": len(axis_ids),
        "parts": reports,
        "part_expansion": expansion,
        "expanded_lists": list_changes,
        "lowest_confidence": min(
            (r["confidence"] for r in reports),
            key={"low": 0, "medium": 1, "high": 2}.get,
        ),
        "weld_lines": "display only; no weld strength factor exported",
        "group_tolerance": group_tolerance,
    }
    return report
