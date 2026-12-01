#!/usr/bin/env python3
"""Check the experimental Fortran module against independent 3-point quadrature.

Pass the compiled qa-tests/pyramid5_integrals_driver.F90 executable. No solver,
mesh exporter, support gate, or retained native result is modified here.
"""
from __future__ import annotations
import argparse
import importlib.util
import itertools
import json
from pathlib import Path
import subprocess

import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    path = Path(__file__).with_name("audit_pyramid_solver_recordings.py")
    spec = importlib.util.spec_from_file_location("integral_oracle", path)
    oracle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(oracle)
    corners = oracle._CORNERS.astype(int)
    rotations = []
    for axes in itertools.permutations(range(3)):
        for signs in itertools.product((-1, 1), repeat=3):
            matrix = np.eye(3, dtype=int)[list(axes)] * np.array(signs)[:, None]
            if round(np.linalg.det(matrix)) != 1:
                continue
            transformed = corners @ matrix.T
            rotations.append(np.array([np.where((corners == c).all(axis=1))[0][0] for c in transformed]))
    assert len(rotations) == 24
    square = np.array(((0,0,0),(1,0,0),(1,1,0),(0,1,0),(.5,.5,1.)), dtype=float)
    geometries = {"square": square,
        "affine": square @ np.array(((1,.3,.2),(0,1,.1),(0,0,1.7))).T,
        "irregular": np.array(((0,0,0),(1.4,0,0),(1.1,.9,0),(-.2,1.1,0),(.25,.2,1.3))),
        "warped_base": np.array(((0,0,0),(1.4,0,.05),(1.1,.9,-.05),(-.2,1.1,.02),(.25,.2,1.3)))}
    base = np.array((1,2,3,4,5,5,5,5))
    cases, arrays = [], {}
    for label, xyz in geometries.items():
        velocity = xyz @ np.array(((2,-1,0),(1,0,3),(0,.5,0))).T
        for index, permutation in enumerate(rotations):
            connection = base[permutation]
            text = " ".join(map(str, connection)) + "\n"
            text += "\n".join(" ".join(format(v, ".17g") for v in row) for row in np.vstack((xyz, velocity))) + "\n"
            run = subprocess.run([str(args.driver)], input=text, capture_output=True, text=True, check=True)
            lines = run.stdout.splitlines()
            assert lines[0].split() == ["T", "T"], run.stdout
            native = [np.fromstring(line, sep=" ") for line in lines[1:]]
            x, v = xyz[connection-1], velocity[connection-1]
            volume, first, ni, _, quadrature = oracle._brick_integrals(x)
            mass = ni * 2.75 * .3
            parts = np.zeros(20)
            parts[0] = mass.sum()
            parts[1:4] = mass @ x
            parts[4:7] = mass @ (x*x)[:, [[1,2],[2,0],[0,1]]].sum(axis=2)
            parts[7:10] = -mass @ (x[:, [0,1,2]] * x[:, [1,2,0]])
            parts[10:13] = mass @ v
            parts[13] = .5 * mass @ (v*v).sum(axis=1)
            weights = ni/volume
            moments = 8*np.concatenate((weights @ v, [weights @ (v*v).sum(axis=1)],
                weights @ x, weights @ (x*x), weights @ (x[:, [0,1,2]] * x[:, [1,2,0]])))
            expected = [np.r_[volume, ni], mass, parts, ni*.3*4.5, moments]
            for actual, target in zip(native, expected):
                np.testing.assert_allclose(actual, target, rtol=2e-12, atol=1e-13)
            case = f"{label}_{index}"
            arrays[f"{case}_native"] = np.concatenate(native)
            arrays[f"{case}_oracle"] = np.concatenate(expected)
            arrays[f"{case}_quadrature"] = np.asarray(quadrature)
            cases.append({"name": case, "connection": connection.tolist(), "volume": volume,
                          "center": (first/volume).tolist(), "apex_mass_fraction": float(mass[connection==5].sum()/mass.sum()),
                          "max_abs_error": float(np.max(np.abs(arrays[f"{case}_native"]-arrays[f"{case}_oracle"])))})
    # Invalid repeated-node sets must not select the Pyramid5 route.
    malformed = "1 2 3 5 5 5 5 4\n" + "\n".join(" ".join(map(str, p)) for p in np.vstack((square,np.zeros((5,3))))) + "\n"
    result = subprocess.run([str(args.driver)], input=malformed, capture_output=True, text=True, check=True)
    assert result.stdout.splitlines()[0].split()[0] == "F"
    inverted = "1 4 3 2 5 5 5 5\n" + malformed.split("\n",1)[1]
    result = subprocess.run([str(args.driver)], input=inverted, capture_output=True, text=True, check=True)
    assert result.stdout.splitlines()[0].split() == ["T", "F"]
    # Collapsed Q1 and the published rational Pyramid5 basis agree at interior
    # points, including points close to the apex. The apex value is a limit.
    for r,s,t in ((-.8,.3,-.9),(.4,-.5,.2),(.1,.2,.999999)):
        q1 = np.prod(1 + corners*np.array((r,s,t)), axis=1)/8
        z=(1+t)/2; x=r*(1-z); y=s*(1-z)
        rational = np.array((1-x-y-z+x*y/(1-z),1+x-y-z-x*y/(1-z),
                            1+x+y-z+x*y/(1-z),1-x+y-z-x*y/(1-z)))/4
        np.testing.assert_allclose(np.r_[q1[:4],q1[4:].sum()],np.r_[rational,z],rtol=1e-10,atol=1e-15)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output/"native-integrals.json").write_text(json.dumps({"cases": cases, "malformed_recognition": False, "inverted_valid": False,
        "rational_basis_equivalence": True, "method": "Independent 3x3x3 quadrature versus actual Fortran 2x2x2 integrals, 24 proper cube orientations per geometry"},indent=2)+"\n")
    np.savez(args.output/"native-integrals.npz",**arrays)
    print(json.dumps({"cases":len(cases),"max_abs_error":max(c["max_abs_error"] for c in cases)}))


if __name__ == "__main__":
    main()
