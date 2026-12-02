#!/usr/bin/env python3
"""Read-only Tutorial12 input-precision diagnosis; no remapping or solver run.

Reconstruct the recorded original mapped NPY from public mapped values, and
require its complete file hash to match the retained original comparison.
This identifies the saved array values, not an internal vendor parser dtype.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import shutil
import time
import xml.etree.ElementTree as ET

import numpy as np

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.fibre.storage import atomic_json
from caelab_prep.reconstruction.fibre.tensors import principal_axes, matrices_from_moldflow
from diagnose_fibre_failure_reference import native, comparison, receipt
from run_fibre_failure_reference import verify_run_inputs


LAW_FIELDS = (
    "density", "E11", "E22", "E33", "G12", "nu12", "G13", "G23", "nu13", "nu23",
    "NL", "hardening_scale", "epsilon_t", "sigma_y", "QR1", "CR1", "QR2", "CR2",
    "R11", "R22", "R12", "R33", "R13", "R23",
)


def line_projectors(axes):
    axes = np.asarray(axes, dtype=np.float64)
    norm = np.linalg.norm(axes, axis=-1, keepdims=True)
    if not np.isfinite(axes).all() or np.any(norm == 0):
        raise ValueError("Every compared direction must be finite and nonzero")
    normalized = axes / norm
    return np.einsum("...i,...j->...ij", normalized, normalized)


def axes_report(axes, reference, identities):
    difference = np.max(np.abs(line_projectors(axes) - line_projectors(reference)), axis=(1, 2, 3))
    return {
        "maximum_line_projector_difference": float(difference.max()),
        "mean_element_maximum_difference": float(difference.mean()),
        "worst_element": int(identities[np.argmax(difference)]),
    }, difference


def source_xml_records(path, wanted):
    """Keep selected original lexical records; do not call the product mapper."""
    records, metadata = {}, {}
    data = None
    count = 0
    for event, node in ET.iterparse(path, events=("start", "end")):
        tag = node.tag.rsplit("}", 1)[-1]
        if event == "start":
            if tag == "Dataset":
                metadata["dataset"] = dict(node.attrib)
            elif tag == "Data":
                data = node
            continue
        if tag in ("DataType", "NumberOfComponents", "NumberOfBlocks", "NumberOfDependentVariables"):
            metadata[tag] = (node.text or "").strip()
        if tag == "ElementData":
            count += 1
            identity = int(node.attrib["ID"])
            if identity in wanted:
                if identity in records:
                    raise ValueError(f"Selected XML element repeats: {identity}")
                tokens = " ".join(child.text or "" for child in node
                    if child.tag.rsplit("}", 1)[-1] == "DeptValues").split()
                if len(tokens) != 6:
                    raise ValueError("Expected six original XML tensor components")
                records[identity] = tokens
            node.clear()
            if data is not None:
                data.clear()
    if set(records) != set(wanted):
        raise ValueError("Some mapped source element IDs are absent from the XML")
    metadata.update({"element_records": count, "selected_source_records": len(records),
                     "precision_declaration": None,
                     "precision_note": "ELDT identifies element data, not a floating-point storage type; values are decimal text"})
    return metadata, records


def grouping(path):
    """Preserve repeated BRICK block membership; never overwrite a repeated key."""
    session = PrepSession(); session.open_rad(path)
    members = defaultdict(list)
    traversal, bindings, properties, controls, empty = [], {}, {}, {}, []
    blocks = 0
    for resource in session._deck_resources():
        for card in resource.cards:
            key = card.keyword.upper()
            rows = [resource.lines[i].rstrip("\r\n") for i in card.data]
            if key.startswith("/BRICK/"):
                blocks += 1
                identity = int(key.split("/")[-1])
                if not rows:
                    empty.append(identity)
                for row in rows:
                    eid = int(row[:10]); members[identity].append(eid); traversal.append(eid)
            elif key.startswith("/PART/"):
                bindings[key] = [float(v) for row in rows[1:] for v in row.split()]
            elif key.startswith("/PROP/"):
                properties[key] = [float(v) for row in rows[1:] for v in row.split()]
            elif key.startswith(("/RBODY/", "/BCS/", "/IMPVEL/", "/GRNOD/", "/TH/")):
                controls[key] = rows
    return {"members": dict(members), "traversal": traversal, "bindings": bindings,
            "properties": properties, "controls": controls, "brick_blocks": blocks,
            "empty_brick_blocks": empty}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recovery", required=True, type=Path)
    parser.add_argument("--experiment", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    root = Path(__file__).resolve().parents[2]
    recovery, experiment = args.recovery.resolve(strict=True), args.experiment.resolve(strict=True)
    paths = {
        "mapping": recovery / "mapping-recovery-v1/mapping.npz",
        "xml": recovery / "public-reference/moldflow/orientation_4009.xml",
        "pat": recovery / "public-reference/moldflow/plate_mesh.pat",
        "historical_array_receipt": root / "docs/reconstruction/fibre-cutout-public-comparison.json",
        "historical_validation": root / "docs/reconstruction/fibre-tutorial-validation.json",
        "original_module_receipt": root / "tests/reconstruction/fibre/fixtures/cutout_oracle.json",
        "original_binary_receipt": root / "docs/research/beidprep-rea-20261130/findings.json",
        "original_windows_attempt": recovery / "windows-original-last/result.json",
        "reference": recovery / "public-reference/results/test_bar_fibre_0000.rad",
        "prepared": experiment / "preparation-v3/prepared.json",
        "execution": experiment / "run-v2/execution.json",
        "comparison": experiment / "run-v2/result.json",
        "script": Path(__file__),
        "tensors_source": root / "src/caelab_prep/reconstruction/fibre/tensors.py",
    }
    inputs = {key: receipt(path) for key, path in paths.items()}
    read = lambda key: json.loads(paths[key].read_text(encoding="utf-8"))
    prepared, execution = read("prepared"), read("execution")
    execution["workdir"] = str(experiment / "run-v2/runs" / execution["id"])
    executed = verify_run_inputs(execution, prepared)
    inputs.update({"executed_" + key: value for key, value in executed.items()})
    actual_path = Path(executed["test_bar_0000.rad"]["path"])
    actual, reference = native(actual_path), native(paths["reference"])
    inputs.update({"reference_resource_" + str(i): value for i, value in enumerate(reference["sources"])})
    public, _ = comparison(actual, reference)
    with np.load(paths["mapping"], allow_pickle=False) as data:
        element_ids, tensors, source_ids, status = (data[k].copy() for k in ("element_ids", "tensors", "source_ids", "status"))
    if len(np.unique(element_ids)) != len(element_ids) or set(element_ids) != set(reference["orientations"]):
        raise ValueError("Mapping and native axes do not cover exactly the same unique elements")
    if not np.all(status == "accepted"):
        raise ValueError("This precision diagnosis requires direct, unfilled mapped values")
    reconstructed = tensors.astype("<f4").astype("<f8")
    historical = read("historical_array_receipt")
    array_receipts = {}
    for name, values in (("original-mapping-solid_ids.npy", element_ids),
                         ("original-mapping-solid_a2.npy", reconstructed)):
        path = args.output / name
        np.save(path, values, allow_pickle=False)
        record = receipt(path)
        if record["sha256"] != historical["files"][name]:
            raise ValueError(f"Reconstructed array differs from the recorded original bytes: {name}")
        array_receipts[name] = record
    shutil.copy2(paths["historical_array_receipt"], args.output / "historical-array-receipt.json")
    metadata, records = source_xml_records(paths["xml"], set(map(int, source_ids)))
    selected = np.asarray([[float(v) for v in records[int(identity)]] for identity in source_ids])
    if not np.array_equal(matrices_from_moldflow(selected), tensors):
        raise ValueError("Mapped tensors differ from their exact decimal XML source records")
    atomic_json(args.output / "source-xml-records.json", {"metadata": metadata, "records": records})

    order = np.argsort(element_ids)
    ids = element_ids[order]
    arrays = {"element_ids": ids, "source_ids": source_ids[order], "tensors_binary64": tensors[order],
              "tensors_reconstructed_original": reconstructed[order]}
    original_axes = np.asarray([reference["orientations"][int(eid)] for eid in ids])
    actual_axes = np.asarray([actual["orientations"][int(eid)] for eid in ids])
    arrays.update(reference_axes=original_axes, executed_axes=actual_axes)
    variants = {}
    for label, values in (("binary64_input_eigh64", tensors), ("reconstructed_input_eigh64", reconstructed)):
        axes = principal_axes(values)
        if not axes.valid.all():
            raise ValueError("A tensor became invalid during the precision comparison")
        arrays[label + "_eigenvalues"] = axes.values[order]
        arrays[label + "_axes"] = np.swapaxes(axes.axes[order, :, :2], 1, 2)
        variants[label], arrays[label + "_error"] = axes_report(arrays[label + "_axes"], original_axes, ids)
    values32, axes32 = np.linalg.eigh(tensors.astype(np.float32))
    arrays["binary32_input_eigh32_axes"] = np.swapaxes(axes32[order, :, ::-1][:, :, :2], 1, 2)
    variants["binary32_input_eigh32"], arrays["binary32_input_eigh32_error"] = axes_report(
        arrays["binary32_input_eigh32_axes"], original_axes, ids)
    variants["executed_native_axes"], arrays["executed_native_error"] = axes_report(actual_axes, original_axes, ids)
    np.savez_compressed(args.output / "axes.npz", **arrays)
    group_a, group_b = grouping(actual_path), grouping(paths["reference"])
    exact = {key: group_a[key] == group_b[key] for key in ("members", "bindings", "properties", "controls")}
    if not all(exact.values()):
        raise ValueError(f"A non-material native input differs: {exact}")
    atomic_json(args.output / "groups.json", {"experiment": group_a, "reference": group_b})
    mids = np.asarray(sorted(reference["law"]))
    law_a = np.asarray([actual["law"][int(mid)] for mid in mids])
    law_b = np.asarray([reference["law"][int(mid)] for mid in mids])
    if law_a.shape[1] != len(LAW_FIELDS):
        raise ValueError("Unexpected LAW93 diagnostic field layout")
    np.savez_compressed(args.output / "law93.npz", material_ids=mids, actual=law_a, reference=law_b)
    law_report = {}
    for i, name in enumerate(LAW_FIELDS):
        error = np.abs(law_a[:, i] - law_b[:, i])
        nonzero = law_b[:, i] != 0
        relative = np.zeros(len(mids)); relative[nonzero] = error[nonzero] / np.abs(law_b[nonzero, i])
        worst = int(np.argmax(relative))
        law_report[name] = {"maximum_relative_nonzero": float(relative[worst]),
                            "material_at_maximum_relative": int(mids[worst]),
                            "maximum_absolute": float(error.max()),
                            "zero_field_mismatches": int(np.count_nonzero(error[~nonzero]))}
    old_result = read("comparison")
    changed_ids = set()
    deletion = {}
    for number in (7, 8, 9, 10):
        a = set(old_result["animation_frames"][f"test_barA{number:03}"]["eroded_ids"])
        b = set(old_result["reference_animation_frames"][str(number)]["eroded_ids"])
        deletion[str(number)] = {"reference_only": sorted(b - a), "experiment_only": sorted(a - b)}
        changed_ids.update(a ^ b)
    local = []
    for identity in sorted(changed_ids):
        row = int(np.flatnonzero(ids == identity)[0])
        local.append({"element_id": identity, "part_id": actual["cells"][identity][2],
            "source_element_id": int(source_ids[order[row]]),
            "tensor_decimal_input": tensors[order[row]].tolist(),
            "tensor_reconstructed_original": reconstructed[order[row]].tolist(),
            "public_axes": original_axes[row].tolist(),
            "executed_axes": actual_axes[row].tolist(),
            "reconstructed_axes": arrays["reconstructed_input_eigh64_axes"][row].tolist(),
            "executed_axis_error": float(arrays["executed_native_error"][row]),
            "reconstructed_axis_error": float(arrays["reconstructed_input_eigh64_error"][row])})
    atomic_json(args.output / "different-deletion-elements.json", {"by_frame": deletion, "elements": local})
    modules, binary, attempt = read("original_module_receipt"), read("original_binary_receipt"), read("original_windows_attempt")
    atomic_json(args.output / "precision-evidence.json", {
        "original_xml_module_receipt": modules["modules"]["moldflow.xml_reader"],
        "original_binary": {k: binary[k] for k in ("target", "installer_sha256", "application_sha256", "format_metadata")},
        "retained_windows_attempt": {"status": attempt["status"], "error": attempt.get("error"),
            "application_sha256": attempt["steps"]["launch"]["sha256"]},
        "xml_metadata": metadata, "historical_original_arrays_reconstructed_hash_exact": True,
        "supported_conclusion": "The recorded original final mapped array contains binary32-rounded values promoted to binary64",
        "not_established": ["Which internal read/processing stage first rounded the values", "Original calibration specimen profile", "Cause of the remaining force or deletion-ID difference"],
    })
    result = {"state": "completed", "scope": "Read-only input diagnosis; no product default or solved physics changed",
        "inputs": inputs, "reconstructed_arrays": array_receipts, "elements": len(ids), "groups": len(mids),
        "source_xml_values_exact": True, "axes": variants, "public_native_comparison": public,
        "group_contract": {"exact": exact, "global_brick_traversal_order_exact": group_a["traversal"] == group_b["traversal"],
            "experiment_brick_blocks": group_a["brick_blocks"], "reference_brick_blocks": group_b["brick_blocks"]},
        "law93_fields": law_report, "different_deletion_element_ids": sorted(changed_ids),
        "elapsed_s": time.monotonic() - started, "new_solver_runs": 0,
        "source_unchanged": all(receipt(record["path"])["sha256"] == record["sha256"] for record in inputs.values()),
        "product_default_changed": False, "physical_validation": False}
    if not result["source_unchanged"]:
        raise ValueError("An input changed during diagnosis")
    atomic_json(args.output / "result.json", result)
    print(json.dumps({"state": result["state"], "elapsed_s": result["elapsed_s"], "axes": variants,
                      "historical_npy_hash_exact": True, "source_unchanged": True}), flush=True)


if __name__ == "__main__":
    main()
