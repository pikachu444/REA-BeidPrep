"""Verify the actual exported mixed mesh with free-interior affine patches.

Usage: PYTHONPATH=src python scripts/reconstruction/probe_calculix_mixed.py
       PACKAGE CCX_EXECUTABLE NEW_OUTPUT_DIRECTORY
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from time import monotonic

import numpy as np

from caelab_prep.application.pyramid_free import load_pyramid_free_candidate, write_calculix_include
from caelab_prep.application.mesher_solver_gate import _ccx_coordinate
from caelab_prep.reconstruction.meshing_process import OwnedMeshingProcess


def _read_dat(path):
    displacement, stress, mode = {}, {}, None
    for line in path.read_text().splitlines():
        if "displacements (" in line:
            mode = "displacement"
        elif "stresses (" in line:
            mode = "stress"
        values = line.split()
        if not values or not values[0].isdigit():
            continue
        if mode == "displacement" and len(values) == 4:
            displacement[int(values[0])] = [float(x) for x in values[1:]]
        elif mode == "stress" and len(values) == 8:
            stress[int(values[0]), int(values[1])] = [float(x) for x in values[2:]]
    return displacement, stress


def probe(package, solver, output):
    output.mkdir(parents=True, exist_ok=False)
    candidate = load_pyramid_free_candidate(package)
    captured = candidate.save(output)
    include = write_calculix_include(candidate, output / "mesh.inp")
    a = candidate.arrays
    boundary = np.unique(np.concatenate((a["triangles"].ravel(), a["quads"].ravel())))
    interior = np.setdiff1d(np.arange(len(a["points"])), boundary)
    if not len(interior):
        raise ValueError("The patch needs unconstrained interior nodes")
    young, poisson, strain = 210000., .3, .001
    expected_ids = {int(i) for name in ("tetrahedra", "hexahedra", "wedges") for i in a[name + "_ids"]}
    expected_integration_points = len(a["tetrahedra"]) + 8 * len(a["hexahedra"]) + 2 * len(a["wedges"])
    results = []
    for mode in ("extension", "shear"):
        started = monotonic()
        displacement = np.zeros_like(a["points"])
        expected_stress = np.zeros(6)
        if mode == "extension":
            displacement[:] = a["points"] * [strain, -poisson * strain, -poisson * strain]
            expected_stress[0] = young * strain
        else:
            displacement[:, 0] = 2 * strain * a["points"][:, 1]
            expected_stress[3] = young / (2 * (1 + poisson)) * 2 * strain
        lines = ["*HEADING", "REA exported mixed-mesh affine patch", f"*INCLUDE,INPUT={include.name}",
                 "*MATERIAL,NAME=STEEL", "*ELASTIC", f"{young},{poisson}", "*DENSITY", "7.8e-9",
                 "*SOLID SECTION,ELSET=PART_1,MATERIAL=STEEL", "*NSET,NSET=ALLNODES"]
        lines.extend(",".join(map(str, a["node_ids"][start:start + 16])) for start in range(0, len(a["node_ids"]), 16))
        lines += ["*STEP", "*STATIC", "*BOUNDARY"]
        lines.extend(f"{int(a['node_ids'][i])},{axis+1},{axis+1},{_ccx_coordinate(float(displacement[i,axis]))}"
                     for i in boundary for axis in range(3))
        lines += ["*NODE PRINT,NSET=ALLNODES", "U", "*EL PRINT,ELSET=PART_1", "S", "*END STEP"]
        deck = output / (mode + ".inp")
        deck.write_text("\n".join(lines) + "\n")
        env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", NUMBER_OF_CPUS="1")
        # Resolve INCLUDE relative to the saved deck without changing the host's cwd.
        run = OwnedMeshingProcess([solver, "-i", mode], env=env, cwd=output, timeout=45).run(
            log_path=output / (mode + ".log"))
        if run.returncode:
            raise ValueError(f"CalculiX {mode} failed: {run.stdout[-2000:]}")
        actual_u, actual_s = _read_dat(deck.with_suffix(".dat"))
        if set(actual_u) != set(map(int, a["node_ids"])) or {key[0] for key in actual_s} != expected_ids:
            raise ValueError("CalculiX did not return every node and element")
        if len(actual_s) != expected_integration_points:
            raise ValueError("Missing or duplicate CalculiX integration-point stresses")
        u = np.array([actual_u[int(i)] for i in a["node_ids"]])
        stress = np.array(list(actual_s.values()))
        error_u = float(np.max(np.abs(u - displacement)))
        error_s = float(np.max(np.abs(stress - expected_stress)) / np.max(np.abs(expected_stress)))
        if not np.isfinite(u).all() or not np.isfinite(stress).all() or error_u > 2e-8 or error_s > 2e-4:
            raise ValueError(f"Affine patch disagreement: displacement {error_u:g}, relative stress {error_s:g}")
        results.append(dict(mode=mode, max_displacement_error_mm=error_u, max_relative_stress_error=error_s,
                            integration_points=len(actual_s), seconds=monotonic() - started))
        report = dict(accepted=len(results) == 2, source_package=str(captured), cells=candidate.element_count,
                      nodes=len(a["points"]), free_interior_nodes=len(interior), results=results)
        pending = output / "report.json.pending"
        pending.write_text(json.dumps(report, indent=2) + "\n")
        pending.replace(output / "report.json")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("solver", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(probe(args.package, args.solver.resolve(), args.output.resolve()), indent=2))
