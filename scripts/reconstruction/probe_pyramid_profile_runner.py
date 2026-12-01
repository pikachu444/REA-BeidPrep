#!/usr/bin/env python3
"""Exercise the explicit native profile through the product runner, or reread raw.

This is a runner/reader check on the shared three-element physical fixture.
It is not evidence of generated mesh admission or GUI adoption.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from caelab_prep.application.solver_capabilities import (
    EXPERIMENTAL_PYRAMID_PROFILE_ID, requirement_comment,
    requirement_for_selection, select_solver_profile,
)
from caelab_prep.reconstruction.results import read_history
from caelab_prep.reconstruction.runner import RunRequest, RunService
from test_generated_mixed_solver import _deck, _mass_center, _reals, _starter_mass_center


def inspect(output, whole, resumed, selection):
    histories = [read_history(Path(row["workdir"]) / "patchT02") for row in (whole, resumed)]
    a, b = histories
    assert [curve.name for curve in a.curves] == [curve.name for curve in b.curves]
    for x, y in zip(a.curves, b.curves):
        np.testing.assert_equal(x.time, y.time)
        np.testing.assert_equal(x.values, y.values)
    curves = {curve.name: curve for curve in a.curves}
    time = curves["radioss_th:global:internal_energy"].time[-1]
    strain = time * 10
    modulus = 210000 * (1 - .3) / ((1 + .3) * (1 - 2 * .3))
    total_volume = 1 + 1 / 3 + 1 / 8
    expected = {
        "radioss_th:global:mass": 7.8e-9 * total_volume,
        "radioss_th:global:internal_energy": .5 * modulus * strain**2 * total_volume,
        **{f"radioss_th:brick:1:{eid}:SX": modulus * strain for eid in (1, 2, 3)},
        "radioss_th:brick:1:1:var11": 1 + strain,
        "radioss_th:brick:1:2:var11": (1 + strain) / 3,
        "radioss_th:brick:1:3:var11": (1 + strain) / 8,
    }
    physics = {}
    for name, value in expected.items():
        actual = float(curves[name].values[-1])
        error = actual / value - 1
        assert abs(error) < 2e-4, (name, actual, value, error)
        physics[name] = {"actual": actual, "expected": value, "relative_error": error}
    mass_center = _starter_mass_center((Path(whole["workdir"]) / "patch_0000.out").read_text())
    np.testing.assert_allclose(mass_center, [7.8e-9 * total_volume, *_mass_center("mixed")], rtol=2e-4)
    summary = {
        "whole_run": whole["workdir"], "resumed_run": resumed["workdir"],
        "curves": len(a.curves), "all_restarted_history_values_identical": True,
        "whole_stages": [(s["name"], s["run_number"]) for s in whole["stages"]],
        "resumed_stages": [(s["name"], s["run_number"]) for s in resumed["stages"]],
        "selection": selection, "physics": physics,
        "starter_mass_and_center": mass_center, "actual_last_time": float(time),
        "scope": "explicit profile / native runner / resume / product TH reader; mesh adoption excluded",
    }
    np.savez_compressed(output / "history-oracle.npz", names=np.array(list(curves)),
                        times=np.stack([c.time for c in a.curves]),
                        values=np.stack([c.values for c in a.curves]),
                        expected_names=np.array(list(expected)), expected=np.array(list(expected.values())))
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solver", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--inspect-existing", action="store_true", help="read prior summary/raw; launch no solver")
    args = parser.parse_args()
    if importlib.util.find_spec("meshioplusplus") is None:
        parser.error("The product history reader requires meshioplusplus before launching the solver.")
    output = args.output.resolve()
    if args.inspect_existing:
        prior = json.loads((output / "summary.json").read_text())
        whole, resumed = [json.loads((Path(prior[key]) / "run.json").read_text())
                          for key in ("whole_run", "resumed_run")]
        inspect(output, whole, resumed, prior["selection"])
        return
    if args.solver is None:
        parser.error("--solver is required for a new run")
    runtime = args.solver.resolve()
    selection = select_solver_profile(EXPERIMENTAL_PYRAMID_PROFILE_ID,
        runtime / "exec/starter_linux64_gf_db", runtime / "exec/engine_linux64_gf_db")
    source = output / "input"
    source.mkdir(parents=True, exist_ok=False)
    deck, _, _ = _deck("mixed", "extension", 17)
    deck = deck.replace(_reals(1e-5, 1e-4), _reals(2e-5, 2e-4))
    comment = requirement_comment(requirement_for_selection(selection))
    (source / "patch_0000.rad").write_text(deck.replace("#RADIOSS STARTER\n", "#RADIOSS STARTER\n" + comment + "\n", 1))
    for number, end in ((1, 1e-5), (2, 2e-5)):
        (source / f"patch_{number:04d}.rad").write_text(
            f"#RADIOSS ENGINE\n/RUN/patch/{number}\n{end}\n/TFILE/4\n1e-6\n")
    request = RunRequest(str(source / "patch_0000.rad"), selection.starter_executable,
        selection.engine_executable, solver_root=str(runtime), solver_selection=selection,
        timeout=30, units={"mass": "Mg", "length": "mm", "time": "s"},
        engine_inputs=tuple(str(source / f"patch_{n:04d}.rad") for n in (1, 2)))
    service = RunService(output / "runs")
    try:
        service.start(request)
        whole = service.wait(40)
        assert whole["state"] == "completed", whole["error"]
        service.start(replace(request, starter=str(source / "patch_0002.rad"),
            engine_inputs=(), restart_from=whole["workdir"]))
        resumed = service.wait(40)
        assert resumed["state"] == "completed", resumed["error"]
        inspect(output, whole, resumed, selection.to_dict())
    finally:
        assert service.close()


if __name__ == "__main__":
    main()
