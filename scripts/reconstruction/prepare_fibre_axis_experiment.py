#!/usr/bin/env python3
"""Prepare, but never run, an axis-only Tutorial12 compatibility experiment.

The prior inferred failure reference remains an experimental input. Only the
two ORTHO vector rows per element change; every other Starter byte and the
complete 3.04 ms Engine are preserved. No product precision default changes.
"""
from __future__ import annotations

import argparse
import difflib
import json
from pathlib import Path
import shutil
import time

import numpy as np

from caelab_prep.radioss.deck import DeckResource
from caelab_prep.radioss.modeling import real
from caelab_prep.reconstruction.fibre.storage import atomic_json
from caelab_prep.reconstruction.fibre.tensors import principal_axes
from diagnose_fibre_failure_reference import native, comparison, receipt
from diagnose_fibre_input_precision import axes_report
from experiment_fibre_failure_reference import measurement_contract
from run_fibre_failure_reference import verify_run_inputs


def axis_rows(raw):
    deck = DeckResource(raw)
    rows = {}
    for card in deck.cards:
        if card.keyword.upper().rstrip("/") != "/INIBRI/ORTHO":
            continue
        if len(card.data) % 3:
            raise ValueError("Expected one-layer TYPE6 ORTHO triples")
        for offset in range(0, len(card.data), 3):
            header, first, second = card.data[offset:offset + 3]
            values = [int(deck.lines[header][i:i + 10]) for i in range(0, 50, 10)]
            if values[1:] != [1, 8, 6, 24] or values[0] in rows:
                raise ValueError("Expected unique one-layer Hex8 TYPE6/Isolid24 axes")
            rows[values[0]] = (first, second)
    if not rows:
        raise ValueError("The input contains no supported explicit axes")
    return deck, rows


def without_axis_values(raw):
    deck, rows = axis_rows(raw)
    excluded = {row for pair in rows.values() for row in pair}
    return "".join(line for i, line in enumerate(deck.lines) if i not in excluded).encode("latin1")


def replace_axes(raw, element_ids, frames):
    deck, rows = axis_rows(raw)
    ids = list(map(int, element_ids))
    frames = np.asarray(frames, dtype=float)
    if len(set(ids)) != len(ids) or set(ids) != set(rows) or frames.shape != (len(ids), 3, 3):
        raise ValueError("Replacement axes must cover exactly the unique existing elements")
    if (not np.isfinite(frames).all()
            or not np.allclose(np.swapaxes(frames, 1, 2) @ frames, np.eye(3), rtol=0, atol=1e-12)
            or np.any(np.linalg.det(frames) <= 0)):
        raise ValueError("Replacement axes must be finite orthonormal right-handed frames")
    lines = deck.lines.copy()
    for identity, frame in zip(ids, frames):
        first, second = rows[identity]
        values = np.r_[frame[:, 0], frame[:, 1]]
        for row, part in ((first, values[:5]), (second, values[5:])):
            ending = "\r\n" if lines[row].endswith("\r\n") else "\n"
            lines[row] = "".join(real(float(value)) for value in part) + ending
    result = "".join(lines).encode("latin1")
    if without_axis_values(result) != without_axis_values(raw):
        raise AssertionError("A non-axis Starter byte changed")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diagnostic", required=True, type=Path, help="Completed precision-diagnosis folder")
    parser.add_argument("--prepared", required=True, type=Path, help="Original completed failure-reference preparation")
    parser.add_argument("--existing-run", required=True, type=Path, help="Completed baseline run.json; never rerun")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    inputs = {name: receipt(path) for name, path in (
        ("diagnostic", args.diagnostic / "result.json"), ("parent_preparation", args.prepared),
        ("existing_run", args.existing_run), ("script", Path(__file__)),
        ("historical_array_receipt", args.diagnostic / "historical-array-receipt.json"))}
    diagnostic = json.loads((args.diagnostic / "result.json").read_text(encoding="utf-8"))
    historical = json.loads((args.diagnostic / "historical-array-receipt.json").read_text(encoding="utf-8"))
    prepared = json.loads(args.prepared.read_text(encoding="utf-8"))
    run = json.loads(args.existing_run.read_text(encoding="utf-8"))
    # The selected record's adjacent files, not an unrelated old absolute path,
    # are the actual completed run reused by this preparation.
    run["workdir"] = str(args.existing_run.resolve(strict=True).parent)
    if diagnostic["state"] != "completed" or run["state"] != "completed":
        raise ValueError("Both the diagnosis and baseline native run must be complete")
    baseline_files = verify_run_inputs(run, prepared)
    inputs.update({"baseline_" + key: value for key, value in baseline_files.items()})
    restored = {}
    for name in ("original-mapping-solid_ids.npy", "original-mapping-solid_a2.npy"):
        path = args.diagnostic / name
        actual = receipt(path)
        if (actual["sha256"] != historical["files"][name]
                or actual["sha256"] != diagnostic["reconstructed_arrays"][name]["sha256"]):
            raise ValueError("Reconstructed array no longer matches the recorded original bytes")
        inputs[name] = actual
        restored[name] = np.load(path, allow_pickle=False)
    ids = restored["original-mapping-solid_ids.npy"]
    axes = principal_axes(restored["original-mapping-solid_a2.npy"])
    if not axes.valid.all():
        raise ValueError("The reconstructed array contains invalid orientations")
    baseline = Path(baseline_files["test_bar_0000.rad"]["path"])
    raw = baseline.read_bytes()
    changed = replace_axes(raw, ids, axes.axes)
    target = args.output / "input"; target.mkdir()
    starter = target / "test_bar_0000.rad"; starter.write_bytes(changed)
    engine = target / "test_bar_0001.rad"
    shutil.copy2(baseline_files[engine.name]["path"], engine)
    reference_path = Path(prepared["inputs"]["reference"]["path"])
    reference_history = Path(prepared["inputs"]["reference_history"]["path"])
    contract = measurement_contract(changed, reference_path, reference_history)
    if contract != prepared["measurement_contract"]:
        raise ValueError("The axis-only input changed the original measurement contract")
    actual, before, reference = native(starter), native(baseline), native(reference_path)
    against_before, _ = comparison(actual, before)
    against_reference, _ = comparison(actual, reference)
    for field in ("law", "failure", "failure_c5", "hardening"):
        if any(value != 0 for key, value in against_before[field].items() if "difference" in key or "mismatch" in key):
            raise AssertionError(f"Axis-only preparation changed {field}")
    if actual["units"] != {"mass": "Mg", "length": "mm", "time": "s"}:
        raise ValueError("The original Tutorial12 unit system changed")
    ordered = sorted(map(int, ids))
    vector_a = np.asarray([actual["orientations"][eid] for eid in ordered])
    vector_b = np.asarray([reference["orientations"][eid] for eid in ordered])
    axis_comparison, _ = axes_report(vector_a, vector_b, np.asarray(ordered))
    if axis_comparison["maximum_line_projector_difference"] > 1e-9:
        raise ValueError("Reconstructed original axes do not reproduce the public directions at their decimal precision")
    (args.output / "axis-only.diff").write_text("".join(difflib.unified_diff(
        raw.decode("latin1").splitlines(True), changed.decode("latin1").splitlines(True),
        fromfile="completed-failure-experiment/test_bar_0000.rad", tofile="axis-only/test_bar_0000.rad")), encoding="utf-8")
    before_lines, after_lines = raw.splitlines(keepends=True), changed.splitlines(keepends=True)
    result = {
        "state": "prepared", "experiment_kind": "axis_only_reconstructed_original_mapping",
        "scope": "Experimental cause isolation, not a product default or physical calibration",
        "inputs": inputs, "parent_prepared": prepared,
        "experiment_inputs": {path.name: receipt(path) for path in (starter, engine)},
        "source_basis": "Original final mapped NPY bytes reconstructed from public XML and verified against the retained original file hashes",
        "direction_basis": "Dimensionless first and second orthotropy axes expressed in the unchanged global model frame; third axis is their cross product",
        "sign_comparison": "Normalized line projectors compare unoriented axes; production principal_axes keeps a right-handed frame",
        "non_axis_starter_bytes_exact": without_axis_values(raw) == without_axis_values(changed),
        "engine_bytes_exact": engine.read_bytes() == Path(baseline_files[engine.name]["path"]).read_bytes(),
        "changed_axis_data_rows": sum(a != b for a, b in zip(before_lines, after_lines)),
        "starter_line_count_exact": len(before_lines) == len(after_lines),
        "elements": len(ids), "against_baseline": against_before, "against_public_reference": against_reference,
        "axis_comparison": axis_comparison, "measurement_contract": contract,
        "new_solver_runs": 0, "product_default_changed": False,
        "source_unchanged": all(receipt(value["path"])["sha256"] == value["sha256"] for value in inputs.values()),
        "elapsed_s": time.monotonic() - started,
        "proposed_execution": {"end_time_s": .00304, "threads": 1, "processes": 1,
            "solver_timeout_s": 180, "whole_timeout_s": 210, "process_tree_rss_limit_bytes": int(2.5 * 1024**3),
            "previous_comparable_whole_s": 88.884908238, "previous_comparable_rss_bytes": 287526912,
            "execution_authorized_by_this_preparation": False},
    }
    if not all(result[key] for key in ("non_axis_starter_bytes_exact", "engine_bytes_exact", "starter_line_count_exact", "source_unchanged")):
        raise AssertionError("The axis-only input contract changed")
    atomic_json(args.output / "prepared-axis.json", result)
    print(json.dumps({"state": "prepared", "elapsed_s": result["elapsed_s"], "changed_axis_data_rows": result["changed_axis_data_rows"],
        "non_axis_starter_bytes_exact": True, "engine_bytes_exact": True, "axes": axis_comparison, "new_solver_runs": 0}), flush=True)


if __name__ == "__main__":
    main()
