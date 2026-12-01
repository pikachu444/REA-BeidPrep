#!/usr/bin/env python3
"""Recheck retained affine solver patches without launching a solver.

The quadrature integrates geometry and shape functions, not a remeshed or
tetrahedralized replacement model. Native unsupported-element gates are untouched.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
from pathlib import Path
import re

import numpy as np


_CORNERS = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
                     [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]], dtype=float)


def _brick_integrals(xyz):
    """Exact degree-adequate quadrature for trilinear geometry and mass moments."""
    abscissae, weights = np.polynomial.legendre.leggauss(3)
    volume, first, nodal = 0., np.zeros(3), np.zeros(8)
    samples = []
    for indices in itertools.product(range(3), repeat=3):
        r = abscissae[list(indices)]
        factors = 1 + _CORNERS * r
        shape = factors.prod(axis=1) / 8
        derivative = np.column_stack([
            _CORNERS[:, axis] * factors[:, [i for i in range(3) if i != axis]].prod(axis=1) / 8
            for axis in range(3)])
        jacobian = float(np.linalg.det(xyz.T @ derivative))
        assert jacobian > 0, "A quadrature point has nonpositive Jacobian."
        dv = jacobian * float(weights[list(indices)].prod())
        point = shape @ xyz
        volume += dv
        first += point * dv
        nodal += shape * dv
        samples.append([*r, jacobian, dv, *point])
    center_volume = 8 * float(np.linalg.det(xyz.T @ (_CORNERS / 8)))
    return volume, first, nodal, center_volume, samples


def _input_geometry(path):
    nodes, elements, keyword = {}, [], ""
    for line in path.read_text().splitlines():
        if line.startswith("/"):
            keyword = line.split("/")[1]
            continue
        if not line.strip() or line.startswith("#"):
            continue
        if keyword == "NODE":
            nodes[int(line[:10])] = [float(line[i:i+20]) for i in (10, 30, 50)]
        elif keyword in ("BRICK", "TETRA4"):
            fields = [int(line[i:i+10]) for i in range(0, len(line), 10) if line[i:i+10].strip()]
            assert len(fields) == (9 if keyword == "BRICK" else 5)
            elements.append((fields[0], keyword, fields[1:]))
    return nodes, elements


def _variables(row, group, eid):
    values = [(int(match[1]), value) for key, value in row.items()
              if (match := re.fullmatch(rf"{re.escape(group)}\s+{eid}\s+var (\d+)", key))]
    return [v for _, v in sorted(values)]


def _mass_center(text):
    section = text.split("TOTAL MASS AND MASS CENTER", 1)[1].split("TOTAL INERTIA", 1)[0]
    for line in section.splitlines():
        fields = line.split()
        if len(fields) == 4:
            try:
                return list(map(float, fields))
            except ValueError:
                pass
    raise ValueError("Missing Starter mass/center row")


def audit(folder):
    starter_log = (folder / "starter.log").read_text()
    assert "NORMAL TERMINATION" in starter_log and "0 ERROR(S)" in starter_log and "0 WARNING(S)" in starter_log
    assert "NORMAL TERMINATION" in (folder / "engine.log").read_text()
    # This auditor is for the fixed affine patch, not arbitrary material inputs.
    deck = (folder / "patch_0000.rad").read_text().splitlines()
    material = deck.index("/MAT/LAW1/1")
    assert float(deck[material+2]) == 7.8e-9
    assert tuple(map(float, deck[material+3].split())) == (210000., .3)
    nodes, elements = _input_geometry(folder / "patch_0000.rad")
    with (folder / "patchT01.csv").open() as stream:
        rows = [{k: float(v) for k, v in row.items() if k and v} for row in csv.DictReader(stream)]
    starter_text = (folder / "patch_0000.out").read_text()
    solver_mass, *solver_center = _mass_center(starter_text)
    last = rows[-1]
    assert len(rows) >= 8 and last["time"] >= 8e-6
    mode = "shear" if "shear" in folder.name else "extension"
    rho, young, poisson = 7.8e-9, 210000., .3
    modulus = young / (2 * (1 + poisson)) if mode == "shear" else young * (1-poisson) / ((1+poisson)*(1-2*poisson))
    strain = 10 * last["time"]
    volume, moment = 0., np.zeros(3)
    equal_mass_moment = np.zeros(3)
    details, samples, node_rows = [], [], []
    for eid, kind, connection in elements:
        xyz = np.array([nodes[n] for n in connection])
        if kind == "BRICK":
            v, first, nodal, center_v, cell_samples = _brick_integrals(xyz)
            samples.extend([[eid, *sample] for sample in cell_samples])
            for local, (nid, integral) in enumerate(zip(connection, nodal)):
                node_rows.append([eid, local+1, nid, rho*integral, rho*v/8])
            equal_mass_moment += v * xyz.mean(axis=0)
        else:
            v = abs(float(np.linalg.det((xyz[1:] - xyz[0]).T))) / 6
            first, center_v = v * xyz.mean(axis=0), v
            nodal = np.full(4, v/4)
            equal_mass_moment += first
        volume += v
        moment += first
        if kind != "BRICK" or len(set(connection)) != 5:
            continue
        deformed = xyz + np.array([_variables(last, "Nodes", nid)[:3] for nid in connection])
        deformed_v = _brick_integrals(deformed)[0]
        solids = _variables(last, "Solids", eid)
        # Native TH orders variables by its internal identifier, not input order.
        has_density = len(solids) == 7
        assert len(solids) in (6, 7)
        ips = _variables(last, "Integration points", eid)
        apex = max(set(connection), key=connection.count)
        detail = {"element": eid, "volume": v, "center_volume": center_v,
                  "center_volume_ratio": center_v/v, "deformed_volume_from_node_displacements": deformed_v,
                  "native_volume": solids[6 if has_density else 5],
                  "native_volume_ratio": solids[6 if has_density else 5]/deformed_v,
                  "native_mean_stress_ratio": solids[3 if mode == "shear" else 0]/(modulus*strain),
                  "native_energy_density_ratio": solids[4]/(.5*modulus*strain**2),
                  "integration_point_stress_ratios": [s/(modulus*strain) for s in ips],
                  "predicted_mean_ratio": v/center_v, "predicted_th_volume_ratio": (center_v/v)**2,
                  "shape_integral_apex_mass_fraction": sum(w for n,w in zip(connection,nodal) if n == apex)/v,
                  "equal_corner_apex_mass_fraction": connection.count(apex)/8}
        if has_density:
            detail["native_density_ratio"] = solids[5] / (rho*v/deformed_v)
        details.append(detail)
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in
              (folder / name for name in ("patch_0000.rad", "patch_0001.rad", "patch_0000.out", "patchT01", "patchT01.csv"))}
    result = {"folder": str(folder), "mode": mode, "raw_sha256": hashes,
              "geometry_volume_mm3": volume, "physical_mass_Mg": rho*volume,
              "native_mass_Mg": solver_mass, "native_mass_ratio": solver_mass/(rho*volume),
              "physical_mass_center_mm": (moment/volume).tolist(), "native_mass_center_mm": solver_center,
              "equal_corner_predicted_center_mm": (equal_mass_moment/volume).tolist(),
              "native_total_energy_ratio": last["INTERNAL ENERGY"]/(.5*modulus*strain**2*volume),
              "pyramids": details}
    return result, np.array(samples), np.array(node_rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recordings", type=Path, required=True, help="Original pytest-results directory")
    parser.add_argument("--options", type=Path, help="Optional property-probe directory")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    folders = [p for p in sorted(args.recordings.glob("mixed-i17-*0")) if not p.is_symlink()]
    assert len(folders) == 6, "Expected all six original full-integration patches."
    if args.options:
        folders.extend(p for p in sorted(args.options.glob("isolid*"))
                       if p.is_dir() and "NORMAL TERMINATION" in (p / "starter.log").read_text())
    reports, arrays = [], {}
    for index, folder in enumerate(folders):
        report, samples, nodal = audit(folder)
        reports.append(report)
        arrays[f"case{index}_quadrature"] = samples
        arrays[f"case{index}_nodal_mass"] = nodal
    args.output.mkdir(parents=True, exist_ok=True)
    output = {"scope": "Independent raw-output recheck; no solver execution or mesh modification.",
              "quadrature_columns": ["element", "r", "s", "t", "detJ", "weighted_dV", "x", "y", "z"],
              "nodal_mass_columns": ["element", "corner", "node", "rho_integral_Ni", "equal_corner_mass"],
              "cases": reports}
    (args.output / "source-audit.json").write_text(json.dumps(output, indent=2) + "\n")
    np.savez(args.output / "independent-integrals.npz", **arrays)
    print(json.dumps({"cases": len(reports), "output": str(args.output)}, indent=2))


if __name__ == "__main__":
    main()
