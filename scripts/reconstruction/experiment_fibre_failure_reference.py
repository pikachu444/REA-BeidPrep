#!/usr/bin/env python3
"""Controlled Tutorial12 failure-reference experiment, never a product default.

The reference spectrum is inferred from supplied public failure cards. It is
not a recovered specimen profile or an independently measured calibration.
Preparation and execution are separate commands; all outputs require new paths.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
from pathlib import Path
import shutil
import time

import numpy as np

from caelab_prep.application import PrepSession
from caelab_prep.radioss.deck import DeckResource
from caelab_prep.reconstruction.fibre.calibration import constants_from_stiffness, oriented_stiffness
from caelab_prep.reconstruction.fibre.element_rules import transfer_yield, equivalent_failure_curve
from caelab_prep.reconstruction.fibre.export import export_fibre_model
from caelab_prep.reconstruction.fibre.mapping import OrientationMapping
from caelab_prep.reconstruction.fibre.storage import atomic_json, material_from_record, material_record
from diagnose_fibre_failure_reference import native, comparison, receipt


def reference_curve(material, spectrum):
    local = constants_from_stiffness(
        oriented_stiffness(material.ud_stiffness, np.diag(spectrum)), material.density)
    hill, _ = transfer_yield(local, spectrum,
        predicted_moduli=material.candidate.predicted, yield_ratios=material.yield_ratios,
        specimen_anisotropy=material.specimen_anisotropy,
        offaxis_factor=1. if set(material.measured) == {0, 45, 90} else material.request.offaxis_yield_factor)
    return equivalent_failure_curve(
        {angle: float(curve.strain[-1]) for angle, curve in material.measured.items()},
        local, hill, master_peak_stress=float(material.master.curve.stress[-1]),
        master_modulus=material.master.modulus)


def failure_blocks(raw):
    resource = DeckResource(raw)
    blocks = {}; cursor = 0; remainder = []
    for card in resource.cards:
        if card.keyword.upper().startswith("/FAIL/ORTHBIQUAD/"):
            mid = int(card.keyword.split("/")[-1])
            blocks[mid] = "".join(resource.lines[card.start:card.stop])
            remainder.extend(resource.lines[cursor:card.start]); cursor = card.stop
    remainder.extend(resource.lines[cursor:])
    return blocks, "".join(remainder).encode("latin1")


def replace_failures(raw, replacements):
    resource = DeckResource(raw); pieces = []; cursor = 0; changed = []
    for card in resource.cards:
        if card.keyword.upper().startswith("/FAIL/ORTHBIQUAD/"):
            mid = int(card.keyword.split("/")[-1])
            pieces.extend(resource.lines[cursor:card.start]); pieces.append(replacements[mid])
            cursor = card.stop; changed.append(mid)
    pieces.extend(resource.lines[cursor:])
    if set(changed) != set(replacements):
        raise ValueError("Failure replacement does not cover exactly the existing groups")
    output = "".join(pieces).encode("latin1")
    if failure_blocks(output)[1] != failure_blocks(raw)[1]:
        raise AssertionError("A non-failure Starter byte changed")
    return output


def history_blocks(raw):
    resource = DeckResource(raw)
    return {card.keyword: "".join(resource.lines[card.start:card.stop])
            for card in resource.cards if card.keyword.startswith("/TH/")}


def add_reference_histories(raw, reference_raw):
    """Copy the measured reference's exact two output-only blocks."""
    blocks = history_blocks(reference_raw)
    if set(blocks) != {"/TH/RBODY/1", "/TH/NODE/2"}:
        raise ValueError("Reference does not have the exact Tutorial12 measurement blocks")
    existing = history_blocks(raw)
    if existing:
        if existing != blocks:
            raise ValueError("Existing measurement blocks differ from the reference")
        return raw
    resource = DeckResource(raw)
    ends = [card for card in resource.cards if card.keyword == "/END"]
    if len(ends) != 1:
        raise ValueError("A unique active /END is required for output-only insertion")
    row = ends[0].start
    output = ("".join(resource.lines[:row]) + "".join(blocks.values()) +
              "".join(resource.lines[row:])).encode("latin1")
    if history_blocks(output) != blocks:
        raise AssertionError("Reference measurement bytes were not preserved")
    return output


def measurement_contract(raw, reference_path, reference_history):
    from caelab_prep.reconstruction.results import read_history

    reference_raw = reference_path.read_bytes()
    blocks = history_blocks(raw)
    if blocks != history_blocks(reference_raw) or set(blocks) != {"/TH/RBODY/1", "/TH/NODE/2"}:
        raise ValueError("Measured experiment must retain exact reference TH/RBODY and TH/NODE blocks")
    resource = DeckResource(raw)
    controls = ("/RBODY/", "/BCS/", "/IMPVEL/", "/GRNOD/")
    def physical(data):
        deck = DeckResource(data)
        # Export provenance comments can follow the last load card. Compare
        # all native data rows exactly, without treating that comment as load.
        return {card.keyword: tuple(deck.lines[row] for row in card.data) for card in deck.cards
                if card.keyword.startswith(controls)}
    if physical(raw) != physical(reference_raw):
        raise ValueError("Grip, loading or node-group physical cards differ from the public reference")
    declared = {}
    for card in resource.cards:
        if card.keyword in blocks:
            rows = [resource.lines[index].strip() for index in card.data]
            declared[card.keyword] = {"title": rows[0], "variables": rows[1], "entities": rows[2:],
                "sha256": hashlib.sha256(blocks[card.keyword].encode("latin1")).hexdigest()}
    history = read_history(reference_history, units={"mass": "Mg", "length": "mm", "time": "s"})
    channels = sorted(curve.name for curve in history.curves)
    required = {"radioss_th:rbody:1:1:FY", "radioss_th:node:2:104395:DY", "radioss_th:node:2:104345:DY"}
    if not required <= set(channels):
        raise ValueError("Reference binary history lacks the declared measurement channels")
    return {"reference_blocks_exact": True, "grip_load_node_group_physics_exact": True,
            "declared_cards": declared, "expected_history_channels": channels,
            "expected_channel_basis": "same native output blocks, fixed solver, and retained public history layout"}


def prepare(args):
    from scipy.optimize import least_squares

    start = time.monotonic()
    root = args.recovery.resolve(strict=True)
    args.output.mkdir(parents=True, exist_ok=False)
    paths = {
        "starter": root / "public-reference/deck/test_bar_0000.rad",
        "engine": root / "public-reference/deck/test_bar_0001.rad",
        "material": root / "recovered-material.json",
        "mapping": root / "mapping-recovery-v1/mapping.npz",
        "mapping_receipt": root / "mapping-recovery-v1/result.json",
        "baseline": root / "windows-replica-artifact/test_bar_0000.rad",
        "reference": root / "public-reference/results/test_bar_fibre_0000.rad",
        "reference_include": root / "public-reference/results/test_bar_fibre.inc",
        "reference_history": root / "public-reference/results/test_bar_fibreT01",
    }
    inputs = {key: receipt(path) for key, path in paths.items()}
    material = material_from_record(json.loads(paths["material"].read_text(encoding="utf-8")))
    meta = json.loads(paths["mapping_receipt"].read_text(encoding="utf-8"))["mapping"]
    with np.load(paths["mapping"], allow_pickle=False) as data:
        mapping = OrientationMapping(
            *(data[key].copy() for key in ("element_ids", "tensors", "status", "source_ids", "reasons")),
            meta["distance_limit_mm"], meta["angle_limit_deg"], meta["provenance"])
    if not np.all(mapping.status == "accepted"):
        raise ValueError("This controlled experiment requires complete direct mapping")
    baseline, reference = native(paths["baseline"]), native(paths["reference"])
    comparison(baseline, reference)  # Same units, node inventory, connectivity and group ownership.
    spectra = np.linalg.eigvalsh(mapping.tensors)[:, ::-1]
    if spectra[:, 0].max() > material.alignment_cap:
        raise ValueError("This experiment does not change or approximate capped mappings")
    weights = np.clip((spectra[:, 0] - spectra[:, 1]) / material.specimen_anisotropy, 0, 1)
    part_material = {}
    resource = DeckResource(paths["baseline"].read_bytes())
    for card in resource.cards:
        if card.keyword.upper().startswith("/PART/"):
            row = resource.lines[card.data[1]]
            part_material[int(card.keyword.split("/")[-1])] = int(row[10:20])
    mids = sorted(reference["failure"])
    ownership = np.asarray([part_material[baseline["cells"][int(eid)][2]] for eid in mapping.element_ids])
    groups = [np.flatnonzero(ownership == mid) for mid in mids]
    if any(not len(group) for group in groups) or sum(map(len, groups)) != len(mapping.element_ids):
        raise ValueError("Incomplete exact element-to-material ownership")
    target = np.asarray([reference["failure"][mid][:, 2] for mid in mids])

    def predicted(spectrum):
        curve = reference_curve(material, spectrum)
        element = (1 - weights[:, None]) * curve[0] + weights[:, None] * curve
        return np.asarray([element[group].min(axis=0) for group in groups])

    old = material.element_properties(np.asarray([np.diag([.6, .3, .1])]))["failure_reference_spectrum"]
    old_cards = np.asarray([baseline["failure"][mid][:, 2] for mid in mids])
    prior_error = float(np.max(np.abs(predicted(old) / old_cards - 1)))
    if prior_error > 1e-10:
        raise ValueError(f"Recovered mapping/material cannot reproduce baseline transfer: {prior_error}")

    def spectrum(parameters):
        a, b = np.exp(parameters)
        raw = np.asarray([a + b + 1, b + 1, 1.])
        return raw / raw.sum()

    initial = np.log([(old[0] - old[1]) / old[2], (old[1] - old[2]) / old[2]])
    fit = least_squares(lambda values: (predicted(spectrum(values)) / target - 1).ravel(),
                        initial, max_nfev=100, ftol=1e-13, xtol=1e-13, gtol=1e-13)
    inferred = spectrum(fit.x)
    error = float(np.max(np.abs(predicted(inferred) / target - 1)))
    if not fit.success or error > 1e-7:
        raise ValueError(f"Reference-spectrum diagnostic fit did not converge: {fit.message}; {error}")
    provenance = (
        "EXPERIMENT ONLY: reference spectrum inferred by relative least squares from all 69 public Tutorial12 "
        "FAIL/ORTHBIQUAD seven-angle C3 curves using the unchanged product conversion and group weights; "
        f"public include SHA256 {inputs['reference_include']['sha256']}. "
        "Not a recovered original profile or an independent material measurement.")
    experimental = material.with_failure_reference(tuple(inferred), source=provenance)
    atomic_json(args.output / "experimental-material.json", material_record(experimental))
    fit_record = {
        "scope": provenance, "spectrum": inferred.tolist(), "optimizer": "scipy.optimize.least_squares",
        "parameterization": "descending positive simplex; two free parameters",
        "residuals": int(target.size), "evaluations": fit.nfev,
        "initial_spectrum": list(old), "baseline_transfer_max_relative_error": prior_error,
        "fit_max_relative_C3_error": error, "cost": fit.cost,
        "input_receipts": inputs, "physical_validation": False, "product_default_changed": False,
    }
    atomic_json(args.output / "fit.json", fit_record)
    print(json.dumps({"phase": "reference_inferred", "spectrum": inferred.tolist(), "error": error}), flush=True)
    session = PrepSession(); session.open_rad(paths["starter"])
    exported = args.output / "api-export/test_bar_0000.rad"
    export = export_fibre_model(session, exported, {1: (experimental, mapping)})
    blocks, _ = failure_blocks(exported.read_bytes())
    run_input = args.output / "input"; run_input.mkdir()
    starter = run_input / "test_bar_0000.rad"
    measured_baseline = add_reference_histories(paths["baseline"].read_bytes(), paths["reference"].read_bytes())
    (args.output / "baseline-with-measurements.rad").write_bytes(measured_baseline)
    starter.write_bytes(replace_failures(measured_baseline, blocks))
    measurements = measurement_contract(starter.read_bytes(), paths["reference"], paths["reference_history"])
    engine_raw = paths["engine"].read_bytes()
    engine = DeckResource(engine_raw)
    runs = [card for card in engine.cards if card.keyword.startswith("/RUN/")]
    if len(runs) != 1 or float(engine.lines[runs[0].data[0]]) != .02:
        raise ValueError("Unexpected original Engine run termination")
    row = runs[0].data[0]; lines = engine.lines.copy()
    lines[row] = f"{args.end_time:20.14g}\n"
    changed_engine = "".join(lines).encode("latin1")
    (run_input / "test_bar_0001.rad").write_bytes(changed_engine)
    observed = native(starter)
    against_previous, _ = comparison(observed, baseline)
    against_reference, _ = comparison(observed, reference)
    for key in ("law", "hardening", "orientations"):
        fields = against_previous[key]
        if any(value != 0 for name, value in fields.items() if "difference" in name):
            raise AssertionError(f"The controlled experiment changed {key}")
    for name, before, after in (
        ("starter", measured_baseline, starter.read_bytes()),
        ("measurements", paths["baseline"].read_bytes(), measured_baseline),
        ("engine", engine_raw, changed_engine),
    ):
        (args.output / f"{name}.diff").write_text("".join(difflib.unified_diff(
            before.decode("latin1").splitlines(True), after.decode("latin1").splitlines(True),
            fromfile=f"retained-baseline/{name}", tofile=f"experiment/{name}")))
    result = {
        "state": "prepared", "scope": provenance, "inputs": inputs,
        "experiment_inputs": {p.name: receipt(p) for p in run_input.iterdir()},
        "fit": fit_record, "api_export": export,
        "non_failure_starter_bytes_exact": True,
        "non_failure_comparison_basis": "retained product export plus the exact reference output-only measurement blocks",
        "measurement_contract": measurements,
        "engine_changes": {"end_time_s": {"previous": .02, "experiment": args.end_time},
            "reason": "Two extra 20-microsecond history intervals beyond 3 ms preserve the centered impulse derivative at the comparison endpoint",
            "all_other_bytes_exact": True},
        "against_baseline": against_previous, "against_public_reference": against_reference,
        "mapping_float32_sha256": hashlib.sha256(mapping.tensors.astype("<f4").tobytes()).hexdigest(),
        "source_unchanged": all(receipt(value["path"])["sha256"] == value["sha256"] for value in inputs.values()),
        "elapsed_s": time.monotonic() - start,
    }
    atomic_json(args.output / "prepared.json", result)
    print(json.dumps({"phase": "prepared", "elapsed_s": result["elapsed_s"],
                      "against_reference": against_reference}), flush=True)


def repair_measurements(args):
    """Reuse a completed inference/API export; add only omitted output channels."""
    previous = json.loads(args.repair_preparation.read_text(encoding="utf-8"))
    if previous["state"] != "prepared":
        raise ValueError("Only a complete prepared experiment can be reused")
    for item in {**previous["inputs"], **previous["experiment_inputs"]}.values():
        if receipt(item["path"])["sha256"] != item["sha256"]:
            raise ValueError("Prepared source changed before measurement repair")
    args.output.mkdir(parents=True, exist_ok=False)
    target = args.output / "input"; target.mkdir()
    baseline_path = Path(previous["inputs"]["baseline"]["path"])
    reference_path = Path(previous["inputs"]["reference"]["path"])
    history_path = Path(previous["inputs"]["reference_history"]["path"])
    baseline = add_reference_histories(baseline_path.read_bytes(), reference_path.read_bytes())
    original_experiment = Path(previous["experiment_inputs"]["test_bar_0000.rad"]["path"]).read_bytes()
    experiment = add_reference_histories(original_experiment, reference_path.read_bytes())
    if failure_blocks(baseline)[1] != failure_blocks(experiment)[1]:
        raise AssertionError("Output repair changed a non-failure physical input")
    (target / "test_bar_0000.rad").write_bytes(experiment)
    shutil.copy2(previous["experiment_inputs"]["test_bar_0001.rad"]["path"], target / "test_bar_0001.rad")
    (args.output / "baseline-with-measurements.rad").write_bytes(baseline)
    for name, a, b in (("starter", baseline, experiment),
                       ("measurements", original_experiment, experiment)):
        (args.output / f"{name}.diff").write_text("".join(difflib.unified_diff(
            a.decode("latin1").splitlines(True), b.decode("latin1").splitlines(True),
            fromfile="retained/" + name, tofile="measured/" + name)))
    result = {**previous,
        "experiment_inputs": {p.name: receipt(p) for p in target.iterdir()},
        "measurement_contract": measurement_contract(experiment, reference_path, history_path),
        "measurement_repair": {"prior_preparation": receipt(args.repair_preparation),
            "inference_rerun": False, "api_export_rerun": False,
            "engine_bytes_exact": True, "physical_input_bytes_exact": True},
        "non_failure_comparison_basis": "retained product export plus the exact reference output-only measurement blocks"}
    atomic_json(args.output / "prepared.json", result)
    print(json.dumps({"phase": "measurements_repaired", "measurement_contract": result["measurement_contract"]}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--recovery", type=Path)
    source.add_argument("--repair-preparation", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--end-time", type=float, default=.00304)
    args = parser.parse_args()
    if not .00304 <= args.end_time <= .0031:
        parser.error("This limited experiment ends between 3.04 and 3.1 ms")
    if args.repair_preparation:
        repair_measurements(args)
    else:
        prepare(args)


if __name__ == "__main__":
    main()
