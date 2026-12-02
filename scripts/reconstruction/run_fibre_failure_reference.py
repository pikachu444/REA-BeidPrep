#!/usr/bin/env python3
"""Run or reread one prepared reference-spectrum or axis-only ablation.

This is a diagnostic experiment, not a new calibrated default or a physical
validation. The pinned original serial solver pair and all prepared inputs are
checked before execution. Existing completed runs can be analyzed without rerun.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import numpy as np

from caelab_prep.reconstruction.fibre.storage import atomic_json
from caelab_prep.reconstruction.fibre.tutorial_validation import (
    history_tensile_trace, trace_statistics, compare_time_traces,
)
from caelab_prep.reconstruction.results import read_history, read_animation
from caelab_prep.reconstruction.runner.service import RunService, RunRequest, TERMINAL
from diagnose_fibre_failure_reference import receipt
from experiment_fibre_failure_reference import measurement_contract


UNITS = {"mass": "Mg", "length": "mm", "time": "s"}


def trace(path):
    return history_tensile_trace(read_history(path, units=UNITS),
        force_channel="radioss_th:rbody:1:1:FY",
        lower_displacement_channel="radioss_th:node:2:104395:DY",
        upper_displacement_channel="radioss_th:node:2:104345:DY",
        gauge_length_mm=50, initial_area_mm2=40, force_sign=1)


def animation(path):
    frame = read_animation(path, units=UNITS)
    physical = frame.element_namespaces == frame.element_namespace_names.index("radioss:3D")
    if int(physical.sum()) != 6080 or not np.all(frame.element_id_coverage[physical]):
        raise ValueError("Animation does not preserve all 6080 physical solid identities")
    alive = frame.fields["radioss:alive"]
    if not alive.coverage[physical].all() or not np.isin(alive.values[physical], [0, 1]).all():
        raise ValueError("Incomplete or unknown solid alive flags")
    eroded = physical & (alive.values[:, 0] == 0)
    return {"file": receipt(path), "time_s": frame.time,
            "physical_solids": int(physical.sum()),
            "display_links": int(frame.display_link_mask().sum()),
            "eroded_count": int(eroded.sum()),
            "eroded_ids": sorted(map(int, frame.element_ids[eroded]))}


def verify_run_inputs(run, prepared):
    """Bind completed output to the exact prepared Starter and Engine copies."""
    verified = {}
    for name in ("test_bar_0000.rad", "test_bar_0001.rad"):
        expected = prepared["experiment_inputs"].get(name)
        path = Path(run["workdir"]) / name
        if expected is None or not path.is_file():
            raise ValueError(f"Completed run lacks the prepared input: {name}")
        actual = receipt(path)
        if actual["sha256"] != expected["sha256"]:
            raise ValueError(f"Completed run input differs from the prepared experiment: {name}")
        verified[name] = actual
    return verified


def checked_preparation(prepared):
    """Retain the distinct invariant of each explicitly prepared experiment."""
    if prepared["state"] != "prepared":
        raise ValueError("Input preparation is incomplete")
    context = prepared
    if prepared.get("experiment_kind") == "axis_only_reconstructed_original_mapping":
        from prepare_fibre_axis_experiment import without_axis_values

        parent = prepared["parent_prepared"]
        if (parent["state"] != "prepared" or not parent["non_failure_starter_bytes_exact"]
                or not prepared["non_axis_starter_bytes_exact"] or not prepared["engine_bytes_exact"]):
            raise ValueError("Axis-only preparation is incomplete")
        context = {**prepared, "inputs": {**parent["inputs"], **prepared["inputs"]}}
        for name in ("test_bar_0000.rad", "test_bar_0001.rad"):
            previous = prepared["inputs"]["baseline_" + name]
            if previous["sha256"] != parent["experiment_inputs"][name]["sha256"]:
                raise ValueError("Axis-only baseline differs from the completed failure experiment")
            old = Path(previous["path"]).read_bytes()
            new = Path(prepared["experiment_inputs"][name]["path"]).read_bytes()
            if name.endswith("_0000.rad"):
                if without_axis_values(old) != without_axis_values(new):
                    raise ValueError("Axis-only experiment changed a non-axis Starter byte")
            elif old != new:
                raise ValueError("Axis-only experiment changed an Engine byte")
    elif not prepared.get("non_failure_starter_bytes_exact"):
        raise ValueError("Failure-reference preparation is incomplete")
    checked = {**context["inputs"], **context["experiment_inputs"]}
    if not all(receipt(value["path"])["sha256"] == value["sha256"] for value in checked.values()):
        raise ValueError("An input changed after experiment preparation")
    return context, checked


def analyze(run, prepared, output, reference_frames):
    verified_inputs = verify_run_inputs(run, prepared)
    work = Path(run["workdir"])
    channels = sorted(curve.name for curve in read_history(work / "test_barT01", units=UNITS).curves)
    expected_channels = prepared["measurement_contract"]["expected_history_channels"]
    explicit = lambda names: [name for name in names if not name.startswith("radioss_th:global:")]
    if explicit(channels) != explicit(expected_channels) or not set(expected_channels) <= set(channels):
        raise ValueError("Actual explicit history layout differs from the checked reference output contract")
    observed = trace(work / "test_barT01")
    reference_path = Path(prepared["inputs"]["reference_history"]["path"])
    reference = trace(reference_path).window(0, .003)
    if observed.time[-1] <= .003:
        raise ValueError("History lacks the post-window samples required for the original centered derivative")
    comparison = compare_time_traces(observed, reference)
    if comparison["samples"] != len(reference.time):
        raise ValueError("The experiment does not cover every original 0–3 ms reference time")
    comparison["RMSE_N"] = 40 * comparison["RMSE_MPa"]
    comparison["max_absolute_difference_N"] = 40 * comparison["max_absolute_difference_MPa"]
    statistics = trace_statistics(observed.window(0, .003))
    reference_statistics = trace_statistics(reference)
    statistics["peak_force_N"] = 40 * statistics["peak_stress_MPa"]
    reference_statistics["peak_force_N"] = 40 * reference_statistics["peak_stress_MPa"]
    comparison["peak_force_difference_percent"] = 100 * (
        statistics["peak_force_N"] / reference_statistics["peak_force_N"] - 1)
    np.savez_compressed(output / "traces.npz", observed_time=observed.time,
        observed_strain=observed.strain, observed_stress=observed.stress,
        reference_time=reference.time, reference_strain=reference.strain,
        reference_stress=reference.stress,
        observed_stress_at_reference_time=np.interp(reference.time, observed.time, observed.stress))
    frames = {path.name: animation(path) for path in sorted(work.glob("test_barA[0-9][0-9][0-9]"))}
    original_frames = {}
    old = reference_path.parent
    for number in (6, 7, 8, 9, 10):
        path = old / f"test_bar_fibreA{number:03}"
        if not path.is_file():
            path = reference_frames / path.name
        original_frames[str(number)] = animation(path)
    first = next((value for value in frames.values() if value["eroded_count"]), None)
    previous = [value for value in frames.values() if first and value["time_s"] < first["time_s"]]
    onset = {"basis": "saved animation frames; no exact event time inferred",
             "last_intact_time_s": previous[-1]["time_s"] if previous else None,
             "first_eroded_time_s": first["time_s"] if first else None,
             "first_eroded_count": first["eroded_count"] if first else None}
    deletion_comparison = {}
    for number, ref in original_frames.items():
        observed_frame = frames.get(f"test_barA{int(number):03}")
        if observed_frame is None:
            continue
        a, b = set(observed_frame["eroded_ids"]), set(ref["eroded_ids"])
        deletion_comparison[number] = {
            "observed_time_s": observed_frame["time_s"], "reference_time_s": ref["time_s"],
            "observed_count": len(a), "reference_count": len(b),
            "same_eroded_ids": a == b, "intersection": len(a & b), "union": len(a | b),
        }
    return {"comparison_window_s": [0, .003], "reference_kind": "public software result",
        "statistics": statistics, "reference_statistics": reference_statistics,
        "force_comparison": comparison, "observed_onset": onset,
        "animation_frames": frames, "reference_animation_frames": original_frames,
        "same_index_deletion_comparison": deletion_comparison,
        "history": receipt(work / "test_barT01"),
        "verified_run_input_receipts": verified_inputs,
        "history_layout": {"explicit_channels_exact": True, "observed": channels,
            "reference": expected_channels,
            "additional_automatic_global_channels": sorted(set(channels) - set(expected_channels))},
        "physical_validation": False, "unique_profile_identified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--runtime-receipt", type=Path, required=True)
    parser.add_argument("--reference-frames", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--existing-run", type=Path,
                        help="Analyze this completed RunService run.json without launching the solver")
    parser.add_argument("--timeout", type=float, default=180.)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    prepared = json.loads(args.prepared.read_text(encoding="utf-8"))
    prepared, checked = checked_preparation(prepared)
    expected = measurement_contract(
        Path(prepared["experiment_inputs"]["test_bar_0000.rad"]["path"]).read_bytes(),
        Path(prepared["inputs"]["reference"]["path"]),
        Path(prepared["inputs"]["reference_history"]["path"]))
    if prepared.get("measurement_contract") != expected:
        raise ValueError("Preparation lacks the exact reference measurement contract")
    runtime = json.loads(args.runtime_receipt.read_text(encoding="utf-8"))
    old = json.loads((Path(__file__).resolve().parents[1] / "evaluation/solver_tutorial12_linux.json").read_text(encoding="utf-8"))["solver"]
    for role in ("starter", "engine"):
        actual = receipt(runtime["runtime"][role])
        if actual["sha256"] != old["executables"][Path(actual["path"]).name]:
            raise ValueError("Selected solver does not match the recorded original executable")
    if runtime["official_archive_sha256"] != old["archive_sha256"]:
        raise ValueError("Official solver archive provenance differs")
    start = time.monotonic()
    if args.existing_run:
        run = json.loads(args.existing_run.read_text(encoding="utf-8"))
    else:
        service = RunService(args.output / "runs")
        try:
            identity = service.start(RunRequest(
                prepared["experiment_inputs"]["test_bar_0000.rad"]["path"],
                runtime["runtime"]["starter"], runtime["runtime"]["engine"],
                solver_root=runtime["runtime"]["root"], threads=1, processes=1,
                timeout=args.timeout, units=UNITS,
                environment={"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}))
            last = 0.
            while True:
                run = service.wait(.5)
                now = time.monotonic()
                if now - last > 15 or run["state"] in TERMINAL:
                    event = {"run_id": identity, "state": run["state"], "elapsed_s": now - start,
                             "workdir": run["workdir"], "stages": run.get("stages", [])}
                    atomic_json(args.output / "progress.json", event)
                    print(json.dumps(event), flush=True); last = now
                if run["state"] in TERMINAL:
                    break
        finally:
            service.close()
    atomic_json(args.output / "execution.json", run)
    if run["state"] != "completed":
        raise RuntimeError(f"Solver did not complete: {run['state']}: {run.get('error')}")
    result = analyze(run, prepared, args.output, args.reference_frames)
    result.update({"state": "completed", "elapsed_s": time.monotonic() - start,
        "experiment_kind": prepared.get("experiment_kind", "inferred_failure_reference"),
        "prepared_receipt": receipt(args.prepared), "runtime_receipt": receipt(args.runtime_receipt),
        "new_solver_runs": 0 if args.existing_run else 1,
        "source_unchanged": all(receipt(value["path"])["sha256"] == value["sha256"] for value in checked.values())})
    atomic_json(args.output / "result.json", result)
    print(json.dumps({"state": "completed", "comparison": result["force_comparison"],
                      "onset": result["observed_onset"]}), flush=True)


if __name__ == "__main__":
    main()
