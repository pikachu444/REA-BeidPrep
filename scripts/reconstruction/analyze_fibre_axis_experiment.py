#!/usr/bin/env python3
"""Compare two already completed fibre experiments; never launch a solver."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import time

import numpy as np

from caelab_prep.reconstruction.fibre.storage import atomic_json
from diagnose_fibre_failure_reference import receipt


def deletion_events(path):
    pattern = re.compile(r"DELETE SOLID ELEMENT NUMBER \(ORTHBIQUAD\) el#\s+(\d+) AT TIME :\s+([\d.E+-]+)")
    return [(int(match[1]), float(match[2])) for match in pattern.finditer(path.read_text(encoding="utf-8"))]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path, help="Completed failure-reference run-v2 folder")
    parser.add_argument("--axis", required=True, type=Path, help="Completed axis-only run-v1 folder")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--image-output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    if args.image_output.exists():
        raise FileExistsError(args.image_output)
    started = time.monotonic()
    values, inputs, events = {}, {}, {}
    for key, folder in (("baseline", args.baseline), ("axis", args.axis)):
        record = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        execution = json.loads((folder / "execution.json").read_text(encoding="utf-8"))
        if record["state"] != "completed" or execution["state"] != "completed":
            raise ValueError("Both native experiments must be completed")
        with np.load(folder / "traces.npz", allow_pickle=False) as data:
            values[key] = {name: data[name].copy() for name in data.files}
        values[key + "_record"] = record
        workdir = folder / "runs" / execution["id"]
        events[key] = deletion_events(workdir / "engine.log")
        for path in (folder / "result.json", folder / "traces.npz", folder / "execution.json", workdir / "engine.log"):
            inputs[f"{key}/{path.name}"] = receipt(path)
    old, new = values["baseline"], values["axis"]
    for name in ("reference_time", "reference_stress", "reference_strain"):
        if not np.array_equal(old[name], new[name]):
            raise ValueError("The two analyses do not use the same complete reference samples")
    if len(new["reference_time"]) != 150:
        raise ValueError("Expected all 150 original comparison times")
    times = new["reference_time"]
    reference = new["reference_stress"] * 40
    before = old["observed_stress_at_reference_time"] * 40
    after = new["observed_stress_at_reference_time"] * 40
    change = after - before
    report = {}
    for key, observed in (("baseline", before), ("axis", after)):
        delta = observed - reference
        report[key] = {"RMSE_N": float(np.sqrt(np.mean(delta**2))),
            "normalized_RMSE_percent_of_reference_peak": float(100 * np.sqrt(np.mean(delta**2)) / np.max(reference)),
            "maximum_absolute_difference_N": float(np.max(np.abs(delta)))}
    old_frames = values["baseline_record"]["animation_frames"]
    new_frames = values["axis_record"]["animation_frames"]
    if set(old_frames) != set(new_frames):
        raise ValueError("Native animation frame inventories differ")
    frame_comparison = {key: {"deleted_ids_exact": old_frames[key]["eroded_ids"] == new_frames[key]["eroded_ids"],
        "time_exact": old_frames[key]["time_s"] == new_frames[key]["time_s"],
        "deleted_count": new_frames[key]["eroded_count"],
        "baseline_only_ids": sorted(set(old_frames[key]["eroded_ids"]) - set(new_frames[key]["eroded_ids"])),
        "axis_only_ids": sorted(set(new_frames[key]["eroded_ids"]) - set(old_frames[key]["eroded_ids"]))}
        for key in sorted(new_frames)}
    if len(events["baseline"]) != len(events["axis"]):
        raise ValueError("Native deletion event counts differ; do not align them positionally")
    ids_equal = [x[0] for x in events["baseline"]] == [x[0] for x in events["axis"]]
    event_time_delta = (max(abs(a[1] - b[1]) for a, b in zip(events["baseline"], events["axis"])) if ids_equal else None)
    old_events, new_events = dict(events["baseline"]), dict(events["axis"])
    if len(old_events) != len(events["baseline"]) or len(new_events) != len(events["axis"]):
        raise ValueError("An element has more than one printed deletion event")
    common_ids = sorted(old_events.keys() & new_events.keys())
    different_times = [{"element_id": eid, "baseline_time_s": old_events[eid], "axis_time_s": new_events[eid]}
                       for eid in common_ids if old_events[eid] != new_events[eid]]
    atomic_json(args.output / "deletion-events.json", events)
    np.savez_compressed(args.output / "comparison.npz", time_s=times, reference_force_N=reference,
                        baseline_force_N=before, axis_force_N=after, axis_minus_baseline_N=change)
    result = {"scope": "Same inferred failure reference and physics; only axes restored from recorded original mapped array",
        "inputs": inputs, "samples": len(times), "reference_samples_exact": True, "force": report,
        "axis_minus_baseline": {"RMSE_N": float(np.sqrt(np.mean(change**2))),
            "maximum_absolute_difference_N": float(np.max(np.abs(change))),
            "time_at_maximum_change_s": float(times[np.argmax(np.abs(change))]),
            "normalized_RMSE_percentage_point_change": report["axis"]["normalized_RMSE_percent_of_reference_peak"] - report["baseline"]["normalized_RMSE_percent_of_reference_peak"]},
        "frames": frame_comparison,
        "engine_deletion_events": {"count": len(events["axis"]), "element_order_exact": ids_equal,
            "maximum_printed_time_difference_s": event_time_delta,
            "common_element_count": len(common_ids),
            "baseline_only_ids": sorted(old_events.keys() - new_events.keys()),
            "axis_only_ids": sorted(new_events.keys() - old_events.keys()),
            "common_element_maximum_printed_time_difference_s": max(abs(old_events[i] - new_events[i]) for i in common_ids),
            "common_elements_with_different_printed_times": different_times,
            "baseline_first_printed_time_s": events["baseline"][0][1], "axis_first_printed_time_s": events["axis"][0][1]},
        "source_unchanged": all(receipt(v["path"])["sha256"] == v["sha256"] for v in inputs.values()),
        "new_solver_runs": 0, "product_default_changed": False, "physical_validation": False,
        "elapsed_s": time.monotonic() - started}
    atomic_json(args.output / "result.json", result)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    milliseconds = times * 1000
    fig, axes = plt.subplots(3, 1, figsize=(9, 7.8), sharex=True, layout="constrained",
                             gridspec_kw={"height_ratios": [2.1, 1, 1]})
    axes[0].plot(milliseconds, reference, color="#245a81", lw=2.2, label="Public reference software result")
    axes[0].plot(milliseconds, before, color="#c25524", lw=1.5, ls="--", label="Experimental inferred failure reference")
    axes[0].plot(milliseconds, after, color="#087c68", lw=1.1, label="Same experiment + restored original axes")
    axes[0].set_title("Restoring original axes did not close the response difference\n6,080 Hex8; reference-derived failure input remains experimental", loc="left", fontsize=11)
    axes[0].set_ylabel("Fixed-grip force (N)")
    axes[0].legend(loc="upper left", frameon=False, fontsize=9)
    axes[1].plot(milliseconds, before-reference, color="#c25524", lw=1.7, ls="--")
    axes[1].plot(milliseconds, after-reference, color="#087c68", lw=1.1)
    axes[1].set_ylabel("Residual to reference (N)")
    axes[1].text(.02, .95, f"Same 150 unshifted reference times\nNormalized force RMSE: {report['baseline']['normalized_RMSE_percent_of_reference_peak']:.5f}% → {report['axis']['normalized_RMSE_percent_of_reference_peak']:.5f}%", transform=axes[1].transAxes, va="top", fontsize=9)
    axes[2].plot(milliseconds, change, color="#087c68", lw=1.2)
    axes[2].set_ylabel("Axis-only change (N)")
    axes[2].set_xlabel("Physical time (ms)")
    changed_frames = sum(not value["deleted_ids_exact"] for value in frame_comparison.values())
    axes[2].text(.02, .94, f"Maximum change: {np.max(np.abs(change)):.5f} N\nDeletion IDs differ in {changed_frames}/{len(frame_comparison)} saved frames", transform=axes[2].transAxes, va="top", fontsize=9)
    for ax in axes:
        ax.grid(axis="y", alpha=.18); ax.spines[["top", "right"]].set_visible(False)
    for ax in axes[1:]:
        ax.axhline(0, color="#666666", lw=.6)
    axes[-1].set_xlim(0, 3)
    args.image_output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.image_output, dpi=160)
    print(json.dumps({"force": report, "axis_minus_baseline": result["axis_minus_baseline"],
        "all_frame_deleted_ids_exact": all(v["deleted_ids_exact"] for v in frame_comparison.values()),
        "events": result["engine_deletion_events"], "image": str(args.image_output)}), flush=True)


if __name__ == "__main__":
    main()
