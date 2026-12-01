#!/usr/bin/env python3
"""Reuse a saved real Hybrid in Qt adoption/save/reopen/export and native run.

The physical probe is rigid translation of the complete generated mixed solid.
It measures mass, momentum, KE and spurious IE; affine/dynamics source tests
remain separate. No CAD meshing is performed and existing assets are preserved.
"""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from caelab_prep.application import PrepSession
from caelab_prep.application.generated_mesh_adoption import read_generated_solid_candidate
from caelab_prep.application.solver_capabilities import EXPERIMENTAL_PYRAMID_PROFILE_ID, select_solver_profile
from caelab_prep.reconstruction.results import read_history
from test_generated_solid_adoption import _native
from test_generated_mixed_solver import _starter_mass_center


def geometry_oracle(output, candidate, starter):
    from audit_pyramid_solver_recordings import _brick_integrals
    coordinates = {node.id: node.xyz for node in candidate.native.nodes}
    ids, families, volumes, first_moments, quadrature_ids, quadratures = [], [], [], [], [], []
    for cell in candidate.native.elements:
        xyz = np.array([coordinates[node] for node in cell.node_ids])
        if cell.element_type == 4:
            volume = float(np.linalg.det((xyz[1:] - xyz[0]).T)) / 6
            first = xyz.mean(axis=0) * volume
        else:
            if cell.element_type == 7: xyz = xyz[[0,1,2,3,4,4,4,4]]
            else: assert cell.element_type == 5
            volume, first, _, _, samples = _brick_integrals(xyz)
            quadrature_ids.append(cell.id); quadratures.append(samples)
        assert volume > 0
        ids.append(cell.id); families.append(cell.element_type)
        volumes.append(volume); first_moments.append(first)
    total = sum(volumes); center = np.sum(first_moments, axis=0) / total
    actual = _starter_mass_center(Path(starter).read_text())
    expected = np.r_[7.8e-9 * total, center]
    np.testing.assert_allclose(actual, expected, rtol=2e-4, atol=1e-12)
    np.testing.assert_allclose(total, candidate.mesh_volume, rtol=1e-9)
    np.savez_compressed(output / "geometry-oracle.npz", element_ids=np.array(ids), families=np.array(families),
        volumes=np.array(volumes), first_moments=np.array(first_moments),
        quadrature_ids=np.array(quadrature_ids), quadrature=np.array(quadratures))
    return {"method": "analytic Tet4 and independent 3x3x3 Q1/collapsed-Pyramid quadrature",
            "volume": total, "center": center.tolist(), "starter_expected_mass_center": expected.tolist(),
            "starter_actual_mass_center": list(actual)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--solver", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--inspect-existing", action="store_true", help="recompute geometry oracle; launch no GUI or solver")
    args = parser.parse_args()
    output = args.output.resolve()
    if args.inspect_existing:
        summary = json.loads((output / "summary.json").read_text())
        candidate = read_generated_solid_candidate(summary["candidate"])
        summary["independent_geometry"] = geometry_oracle(output, candidate, Path(summary["run"]) / "mixed_0000.out")
        (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary["independent_geometry"], indent=2))
        return
    if args.candidate is None or args.solver is None: parser.error("New runs need --candidate and --solver")
    output.mkdir(parents=True, exist_ok=False)
    os.environ["XDG_CONFIG_HOME"] = str(output / "settings")
    from PySide6.QtWidgets import QApplication, QScrollArea
    from caelab_prep.ui.mesh_workflow import MeshCandidateDialog, SolverExportDialog
    from caelab_prep.ui.reconstruction_runner import RunnerDialog
    app = QApplication.instance() or QApplication([])
    def pump(dialog):
        deadline = time.monotonic() + 60
        while dialog._task is not None:
            app.processEvents()
            if time.monotonic() > deadline: raise TimeoutError(dialog.error.text())
            time.sleep(.01)
        app.processEvents()
    candidate = read_generated_solid_candidate(args.candidate)
    originals = {asset.path: sha256(Path(asset.path).read_bytes()).hexdigest() for asset in candidate.native.assets}
    runtime = args.solver.resolve()
    selected = select_solver_profile(EXPERIMENTAL_PYRAMID_PROFILE_ID,
        runtime / "exec/starter_linux64_gf_db", runtime / "exec/engine_linux64_gf_db")
    session = PrepSession()
    session.new_document("Generated mixed rigid translation", {"mass": "Mg", "length": "mm", "time": "s"})
    material = session.create_material("Steel", 7.8e-9, 210000, .3)["card_id"]
    dialog = MeshCandidateDialog(session, enable_viewport=True, language="ko")
    dialog.resize(1140, 780)
    dialog.show(); dialog.open_candidate(args.candidate); pump(dialog)
    assert dialog.candidate is not None, dialog.error.text()
    assert not dialog.adopt_button.isEnabled()
    dialog.solver_selection.set_selection(selected)
    dialog.experimental_property_button.click()
    dialog.material.setCurrentIndex(dialog.material.findData(material))
    dialog.inspection_bar.color_buttons["element_family"].click()
    dialog.inspection_bar.axis_buttons["x"].click()
    dialog.inspection_bar.slice_slider.setValue(50)
    for scroll in dialog.findChildren(QScrollArea):
        if scroll.widget().isAncestorOf(dialog.solver_selection):
            scroll.ensureWidgetVisible(dialog.solver_selection)
    app.processEvents()
    assert dialog.viewport.section_slice()["axis"] == "x"
    assert dialog.inspection_bar.color_buttons["element_family"].isChecked()
    dialog.grab().save(str(output / "candidate-profile.png"))
    assert dialog.adopt(), dialog.error.text()
    pump(dialog); assert dialog.result is not None, dialog.error.text()
    adopted = dialog.result; dialog.close(); app.processEvents()
    counts = Counter(cell["type"] for cell in session.mesh_view()["cells"])
    assert set(counts) == {"hexahedron", "pyramid", "tetra"}
    group = session.create_node_group("All generated nodes", tuple(adopted["node_id_map"].values()))["card_id"]
    velocity = 100.
    session.create_initial_velocity("Rigid translation X", group, (velocity, 0., 0.))
    project = output / "generated.caeprep"; session.save_project(project)
    reopened = PrepSession(); reopened.open_project(project)
    assert Counter(cell["type"] for cell in reopened.mesh_view()["cells"]) == counts
    export = SolverExportDialog(reopened, solver_selection=selected)
    export.path.setText(str(output / "native" / "mixed_0000.rad"))
    export.end.setText("1e-6"); export.interval.setText("1e-7")
    assert export.apply(), export.error.text()
    nodes, cells, parts = _native(Path(export.result["starter_path"]).read_bytes())
    assert len(cells) == len(candidate.native.elements) and len(nodes) == len(candidate.native.nodes)
    for cell in candidate.native.elements:
        conn = tuple(adopted["node_id_map"][node] for node in cell.node_ids)
        if cell.element_type == 7: conn = (*conn[:4], *(conn[-1],) * 4)
        assert cells[adopted["element_id_map"][cell.id]][1] == conn
    runner = RunnerDialog(run_root=output / "runs")
    runner.starter.setText(export.result["starter_path"])
    runner.solver_root.setText(str(runtime))
    runner.starter_exe.setText(selected.starter_executable)
    runner.engine_exe.setText(selected.engine_executable)
    runner.solver_profile.set_profile_id(selected.profile_id)
    for key, field in runner.unit_fields.items(): field.setCurrentText(export.result["units"][key])
    runner.timeout.setValue(60)
    runner.show(); runner.start_button.click()
    assert runner.service is not None and runner.service.snapshot() is not None, runner.status.text()
    result = runner.service.wait(70)
    app.processEvents(); runner.refresh(); runner.grab().save(str(output / "completed-run.png"))
    assert result["state"] == "completed", result["error"]
    run = Path(result["workdir"])
    history = read_history(run / "mixedT01")
    curves = {curve.name: curve for curve in history.curves}
    mass = 7.8e-9 * float(json.loads(args.candidate.read_text())["mesh_volume"])
    expected = {"mass": mass, "x_momentum": mass * velocity, "kinetic_energy": .5 * mass * velocity**2}
    errors = {}
    for key, value in expected.items():
        actual = curves["radioss_th:global:" + key].values
        errors[key] = float(np.max(np.abs(actual / value - 1)))
        assert errors[key] < 2e-4, (key, errors[key])
    internal = curves["radioss_th:global:internal_energy"].values
    errors["spurious_internal_energy_over_initial_ke"] = float(np.max(np.abs(internal)) / expected["kinetic_energy"])
    assert errors["spurious_internal_energy_over_initial_ke"] < 2e-4, errors
    assert all(sha256(Path(path).read_bytes()).hexdigest() == digest for path, digest in originals.items())
    np.savez_compressed(output / "rigid-translation.npz", names=np.array(list(curves)),
        times=np.stack([c.time for c in history.curves]), values=np.stack([c.values for c in history.curves]))
    summary = {"candidate": str(args.candidate.resolve()), "original_asset_hashes": originals,
        "project": str(project), "native_export": export.result, "run": str(run), "counts": dict(counts),
        "nodes": len(nodes), "parts": len(parts), "all_connectivity_preserved": True,
        "starter_mass_and_center": _starter_mass_center((run / "mixed_0000.out").read_text()),
        "velocity": velocity, "physics_relative_errors": errors, "history_curves": len(history.curves),
        "scope": "Linux Qt saved-candidate adoption and native rigid translation; no new CAD meshing"}
    summary["independent_geometry"] = geometry_oracle(output, candidate, run / "mixed_0000.out")
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    runner.close(); app.processEvents()
    print(json.dumps(summary, indent=2))


if __name__ == "__main__": main()
