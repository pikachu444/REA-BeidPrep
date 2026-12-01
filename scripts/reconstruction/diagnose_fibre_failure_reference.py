#!/usr/bin/env python3
"""Compare supplied Tutorial12 cards and recovered mapping without a solver run.

Vendor inputs are not bundled. The existing calibrated material and all mapped
elements are reused; only a separate native copy is written. This diagnostic
never infers or applies a replacement failure reference.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import time

import numpy as np

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.fibre.export import export_fibre_model
from caelab_prep.reconstruction.fibre.mapping import OrientationMapping
from caelab_prep.reconstruction.fibre.storage import material_from_record, atomic_json
from caelab_prep.reconstruction.fibre.tutorial_validation import (
    history_tensile_trace, trace_statistics,
)


def receipt(path):
    path = Path(path).resolve(strict=True)
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": digest}


def _values(row, width=20):
    return [float(row[i:i + width].replace("D", "E") or 0)
            for i in range(0, len(row.rstrip("\r\n")), width)
            if row[i:i + width].strip()]


def native(path):
    path = Path(path).resolve(strict=True)
    base = path.parent
    session = PrepSession(); session.open_rad(path)
    law, failure, failure_c5, flags, sources = {}, {}, {}, {}, []
    functions, law_functions, orientations, orientation_flags = {}, {}, {}, {}
    for resource in session._deck_resources():
        for card in resource.cards:
            keyword = card.keyword.upper().split("/")
            rows = [resource.lines[row].rstrip("\r\n") for row in card.data]
            if keyword[:2] == ["", "FUNCT"]:
                functions[int(keyword[2])] = np.asarray([_values(row) for row in rows[1:]])
            if keyword[:3] == ["", "INIBRI", "ORTHO"]:
                if len(rows) % 3:
                    raise ValueError("Unsupported ORTHO record layout")
                for index in range(0, len(rows), 3):
                    header = _values(rows[index], 10)
                    identity = int(header[0])
                    orientation_flags[identity] = header[1:]
                    orientations[identity] = np.asarray(
                        _values(rows[index + 1]) + _values(rows[index + 2])).reshape(2, 3)
            if len(keyword) < 4:
                continue
            family = "/".join(keyword[:3])
            if family not in ("/MAT/LAW93", "/FAIL/ORTHBIQUAD"):
                continue
            identity = int(keyword[3])
            if family == "/MAT/LAW93":
                law_functions[identity] = int(rows[5][:10])
                # Ignore the material title and function identity, retain all
                # density, elastic, hardening-scale and Hill fields.
                law[identity] = np.r_[
                    _values(rows[1]), _values(rows[2]), _values(rows[3]),
                    _values(rows[4], 10), _values(rows[5][20:]),
                    _values(rows[6]), _values(rows[7]), _values(rows[8]),
                ]
            else:
                if len(rows) != 9 or int(rows[0][40:50]) != 7:
                    raise ValueError("This diagnostic requires seven-angle ORTHBIQUAD cards")
                failure[identity] = np.asarray([_values(row) for row in rows[2:]])
                failure_c5[identity] = float(rows[1][:20])
                flags[identity] = [float(rows[0][:20]), int(rows[0][20:30]),
                                   int(rows[0][30:40]), int(rows[0][40:50]),
                                   int(rows[0][50:80].strip() or 0),
                                   float(rows[0][80:100].strip() or 0),
                                   *_values(rows[1][20:60]),
                                   int(rows[1][60:80].strip() or 0),
                                   float(rows[1][80:100].strip() or 0)]
    for logical_path in session._paths.values():
        if logical_path:
            sources.append(receipt(base / logical_path))
    view = session.mesh_view()
    geometry = {int(identity): np.asarray(point) for identity, point in zip(view["node_ids"], view["points"])}
    cells = {int(cell["id"]): (cell["type"], tuple(cell["nodes"]), int(cell["part_id"]))
             for cell in view["cells"]}
    units = session._model_resource(None).unit_context().get("global")
    return {"law": law, "failure": failure, "failure_c5": failure_c5,
            "flags": flags, "geometry": geometry,
            "cells": cells, "units": units, "sources": sources,
            "hardening": {mid: functions[fid] for mid, fid in law_functions.items()},
            "orientations": orientations, "orientation_flags": orientation_flags}


def comparison(actual, reference):
    if actual["units"] != reference["units"]:
        raise ValueError("Native units differ")
    if actual["geometry"].keys() != reference["geometry"].keys():
        raise ValueError("Native node inventories differ")
    if actual["cells"] != reference["cells"]:
        raise ValueError("Native element connectivity, family or grouped ownership differs")
    if actual["orientation_flags"] != reference["orientation_flags"]:
        raise ValueError("Native per-element orientation inventory or flags differ")
    node_difference = max(np.max(np.abs(actual["geometry"][key] - point))
                          for key, point in reference["geometry"].items())
    if set(actual["law"]) != set(reference["law"]) or set(actual["failure"]) != set(reference["failure"]):
        raise ValueError("Native material group inventories differ")
    ids = sorted(reference["law"])
    result = {"units": reference["units"], "nodes": len(reference["geometry"]),
              "elements": len(reference["cells"]), "groups": len(ids),
              "connectivity_and_group_ownership_exact": True,
              "maximum_coordinate_difference": float(node_difference),
              "failure_flags_exact": actual["flags"] == reference["flags"]}
    arrays = {}
    for key in ("law", "failure", "failure_c5", "hardening"):
        a = np.asarray([actual[key][mid] for mid in ids])
        b = np.asarray([reference[key][mid] for mid in ids])
        delta = np.abs(a - b)
        nonzero = b != 0
        result[key] = {"maximum_relative_nonzero_field_difference": float((delta[nonzero] / np.abs(b[nonzero])).max()),
                       "maximum_absolute_field_difference": float(delta.max()),
                       "zero_field_mismatches": int(np.count_nonzero(delta[~nonzero]))}
        arrays[key + "_actual"] = a
        arrays[key + "_reference"] = b
        if key == "failure":
            result[key]["c3_relative_by_angle"] = dict(zip(
                (str(a) for a in range(0, 91, 15)),
                np.max(delta[:, :, 2] / np.abs(b[:, :, 2]), axis=0).tolist()))
    axes_a = np.asarray([actual["orientations"][eid] for eid in sorted(reference["orientations"])])
    axes_b = np.asarray([reference["orientations"][eid] for eid in sorted(reference["orientations"])])
    axes_a /= np.linalg.norm(axes_a, axis=2)[:, :, None]
    axes_b /= np.linalg.norm(axes_b, axis=2)[:, :, None]
    # A fibre axis has no arrowhead: compare each normalized line projector,
    # not signed eigenvector entries. These are a comparison, not an override.
    projectors_a = np.einsum("eai,eaj->eaij", axes_a, axes_a)
    projectors_b = np.einsum("eai,eaj->eaij", axes_b, axes_b)
    result["orientations"] = {
        "elements": len(axes_a), "flags_exact": True,
        "maximum_line_projector_difference": float(np.max(np.abs(projectors_a - projectors_b))),
        "maximum_signed_axis_difference": float(np.max(np.abs(axes_a - axes_b))),
    }
    return result, arrays


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("starter", "material", "mapping", "mapping-receipt", "reference", "previous", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--reference-history", type=Path)
    parser.add_argument("--existing-export", type=Path,
                        help="Read an already completed default export instead of writing it again")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    inputs = {key: receipt(getattr(args, key)) for key in
              ("starter", "material", "mapping", "mapping_receipt", "reference", "previous")}
    record = json.loads(args.material.read_text())
    material = material_from_record(record)
    if material.request.failure_reference_spectrum is not None:
        raise ValueError("Default-path diagnosis requires no separate failure reference")
    meta = json.loads(args.mapping_receipt.read_text())["mapping"]
    with np.load(args.mapping, allow_pickle=False) as data:
        mapping = OrientationMapping(
            *(data[key].copy() for key in ("element_ids", "tensors", "status", "source_ids", "reasons")),
            meta["distance_limit_mm"], meta["angle_limit_deg"], meta.get("provenance", {}))
    if args.existing_export:
        default = args.existing_export.resolve(strict=True)
        inputs["existing_export"] = receipt(default)
        export = {"path": str(default), "reused_existing_export": True}
    else:
        session = PrepSession(); session.open_rad(args.starter)
        default = args.output / "default" / args.starter.name
        export = export_fibre_model(session, default, {1: (material, mapping)},
                                   progress=lambda state: print(json.dumps(state), flush=True)
                                   if state["phase"] not in ("materials", "groups") else None)
    current, previous, reference = native(default), native(args.previous), native(args.reference)
    prior, _ = comparison(current, previous)
    public, arrays = comparison(current, reference)
    np.savez_compressed(args.output / "native_field_comparison.npz", **arrays)
    values = np.linalg.eigvalsh(mapping.tensors)[:, ::-1]
    result = {"scope": "Card, geometry and mapping diagnosis only; no solver rerun or inferred profile application",
              "inputs": inputs, "export": export, "against_previous_product_export": prior,
              "against_public_reference_export": public,
              "mapping": mapping.report(), "maximum_mapped_principal_value": float(values[:, 0].max()),
              "mapping_float32_sha256": hashlib.sha256(mapping.tensors.astype("<f4").tobytes()).hexdigest(),
              "source_unchanged": all(receipt(value["path"])["sha256"] == value["sha256"] for value in inputs.values()),
              "native_source_receipts": {name: obj["sources"] for name, obj in (("previous", previous), ("reference", reference))},
              "solver_runs": 0, "equivalence_verified": False}
    if args.reference_history:
        from caelab_prep.reconstruction.results import read_history

        history = read_history(args.reference_history, units={"mass": "Mg", "length": "mm", "time": "s"})
        trace = history_tensile_trace(history, force_channel="radioss_th:rbody:1:1:FY",
            lower_displacement_channel="radioss_th:node:2:104395:DY",
            upper_displacement_channel="radioss_th:node:2:104345:DY",
            gauge_length_mm=50, initial_area_mm2=40, force_sign=1)
        result["reference_history"] = {"file": receipt(args.reference_history),
                                        "first_3ms": trace_statistics(trace.window(0, .003))}
    result["elapsed_s"] = time.monotonic() - start
    atomic_json(args.output / "result.json", result)
    print(json.dumps({"elapsed_s": result["elapsed_s"], "previous": prior, "public": public}), flush=True)


if __name__ == "__main__":
    main()
