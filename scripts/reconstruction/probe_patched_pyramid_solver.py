#!/usr/bin/env python3
"""Run only small affine cases against an explicitly supplied experimental solver.

This is a research probe. It never changes the product support gate or writes
an adopted model. Input decks match the retained unsupported-element fixtures.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import numpy as np


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solver", type=Path, required=True)
    parser.add_argument("--converter", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--kind", choices=("pyramid", "mixed", "skewed_mixed"), action="append")
    parser.add_argument("--mode", choices=("extension", "shear"), action="append")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "src"))
    probe = load("generated_pyramid_probe", root / "tests/test_generated_mixed_solver.py")
    audit = load("pyramid_recording_audit", Path(__file__).with_name("audit_pyramid_solver_recordings.py"))
    binaries = (args.solver / "exec/starter_linux64_gf_db",
                args.solver / "exec/engine_linux64_gf_db", args.converter)
    assert all(p.is_file() for p in binaries)
    args.output.mkdir(parents=True, exist_ok=True)
    manifest = {"scope": "Experimental full-integration Pyramid5 solver source patch; product gate unchanged",
                "solver_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.solver, text=True).strip(),
                "solver_diff_sha256": hashlib.sha256(subprocess.check_output(["git", "diff", "HEAD"], cwd=args.solver)).hexdigest(),
                "binaries": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in binaries}, "cases": []}
    arrays = {}
    checks = [probe.test_isolid17_mass_energy_and_all_integration_point_stresses,
              probe.test_isolid17_pyramid_mean_stress_matches_physical_stress,
              probe.test_isolid17_pyramid_volume_matches_deformed_geometry,
              probe.test_isolid17_initial_mass_center_matches_geometry,
              probe.test_isolid17_pyramid_internal_energy_density_matches_physical_density]
    for kind in args.kind or ("pyramid", "mixed", "skewed_mixed"):
        for mode in args.mode or ("extension", "shear"):
            folder = args.output / f"patched-i17-{kind}-{mode}"
            folder.mkdir(exist_ok=False)
            result = probe._run(folder, (args.solver, binaries), kind, mode, 17)
            # Calling the original assertions does not alter their strict xfail
            # status for the pinned shipping solver in the normal test suite.
            failures = []
            for check in checks:
                try:
                    check((mode, result))
                except AssertionError as exc:
                    failures.append({"check": check.__name__, "error": str(exc)})
            report, quadrature, nodal = audit.audit(folder)
            nodes, elements = audit._input_geometry(folder / "patch_0000.rad")
            expected_ke, expected_momentum = 0., np.zeros(3)
            for _, topology, connection in elements:
                xyz = np.array([nodes[n] for n in connection])
                if topology == "BRICK":
                    masses = audit._brick_integrals(xyz)[2] * probe._RHO
                else:
                    volume = abs(np.linalg.det((xyz[1:] - xyz[0]).T)) / 6
                    masses = np.full(4, probe._RHO * volume / 4)
                velocity = np.zeros_like(xyz)
                velocity[:, 0] = 10 * xyz[:, 0 if mode == "extension" else 1]
                expected_ke += .5 * np.dot(masses, (velocity * velocity).sum(axis=1))
                expected_momentum += masses @ velocity
            rows = result[0]
            last = rows[-1]
            report["row_sum_mass_kinetic_energy"] = expected_ke
            report["native_kinetic_energy"] = last["KINETIC ENERGY"]
            report["row_sum_mass_momentum"] = expected_momentum.tolist()
            report["native_momentum"] = [last[f"{axis}-MOMENTUM"] for axis in "XYZ"]
            if not np.isclose(last["KINETIC ENERGY"], expected_ke, rtol=2e-6, atol=1e-14):
                failures.append({"check": "row_sum_mass_kinetic_energy", "error": str(report["native_kinetic_energy"])})
            if not np.allclose(report["native_momentum"], expected_momentum, rtol=2e-6, atol=1e-14):
                failures.append({"check": "row_sum_mass_momentum", "error": str(report["native_momentum"])})
            report["failures"] = failures
            arrays[f"{kind}_{mode}_quadrature"] = quadrature
            arrays[f"{kind}_{mode}_nodal_mass"] = nodal
            manifest["cases"].append(report)
            (args.output / "native-probe.json").write_text(json.dumps(manifest, indent=2) + "\n")
            np.savez(args.output / "independent-integrals.npz", **arrays)
            print(json.dumps({"kind": kind, "mode": mode, "failures": failures,
                              "mass_ratio": report["native_mass_ratio"],
                              "center": report["native_mass_center_mm"],
                              "pyramid": report["pyramids"]}), flush=True)
    assert not any(c["failures"] for c in manifest["cases"]), "Native physics checks failed; see preserved raw results"


if __name__ == "__main__":
    main()
