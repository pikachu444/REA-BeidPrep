#!/usr/bin/env python3
"""Reproduce Tutorial 12 with user-supplied files and explicit material inputs.

No vendor model, measured curve, built-in profile or executable is bundled.
The output directory must be new. Solver runs use a separately selected root.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import tempfile
import time
import numpy as np

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.reconstruction.files.native import open_native, export_native
from caelab_prep.reconstruction.fibre.calibration import calibrate
from caelab_prep.reconstruction.fibre.mapping import map_part
from caelab_prep.reconstruction.fibre.moldflow import read_pat, read_orientation_xml
from caelab_prep.reconstruction.fibre.storage import (
    atomic_json,
    material_record,
    request_from_record,
    store_project_workflow,
    load_project_workflow,
)
from caelab_prep.reconstruction.fibre.export import export_fibre_model
from caelab_prep.reconstruction.fibre.workflow import (
    solid_part,
    model_key,
    WorkflowStamp,
)
from caelab_prep.reconstruction.fibre.tutorial_validation import (
    file_receipts,
    history_tensile_trace,
    trace_statistics,
    compare_statistics,
    compare_time_traces,
)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tutorial-dir",
        required=True,
        type=Path,
        help="User-downloaded 12_Fibre_module folder",
    )
    parser.add_argument(
        "--material",
        required=True,
        type=Path,
        help="Explicit material_record JSON, or library entry JSON; its request is recalibrated",
    )
    parser.add_argument("--source-unit", required=True, choices=("m", "mm"))
    parser.add_argument("--output", required=True, type=Path, help="New output folder")
    parser.add_argument("--part-id", type=int, default=1)
    parser.add_argument(
        "--solver-root",
        type=Path,
        help="Explicit OpenCourant/OpenRadioss folder; omit for export only",
    )
    parser.add_argument(
        "--run-root",
        type=Path,
        default=Path(tempfile.gettempdir()) / "beidprep-fibre-runs",
    )
    parser.add_argument(
        "--reference-history",
        type=Path,
        help="Public tutorial reference T01; software output, not physical test",
    )
    args = parser.parse_args(argv)
    if args.reference_history and not args.solver_root:
        parser.error(
            "--reference-history requires --solver-root; export-only does not produce a history"
        )
    root = args.tutorial_dir.resolve(strict=True)
    paths = {
        "starter": root / "deck/test_bar_0000.rad",
        "engine": root / "deck/test_bar_0001.rad",
        "PAT": root / "moldflow/plate_mesh.pat",
        "orientation": root / "moldflow/orientation_4009.xml",
        "material_inputs": args.material,
    }
    weld = root / "moldflow/weld_lines_1722.nod"
    if weld.exists():
        paths["weld"] = weld
    initial = file_receipts(paths)
    import json

    record = json.loads(args.material.read_text(encoding="utf8"))
    if record.get("kind") == "fibre-material":
        record = record["material"]
    request = request_from_record(record["request"])
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    receipt = {
        "schema": 1,
        "input_files": initial,
        "steps": {},
        "state": "running",
        "case": "Tutorial 12 PA6 GF50 two-gate plate / tensile bar",
        "reference_kind": "reference_software",
        "original_equivalence": False,
        "scope_note": "Input material provenance and optional specimen profile are explicit. Missing original default profile is not silently reconstructed.",
    }
    start = time.monotonic()

    def step(name, **data):
        receipt["steps"][name] = {
            "elapsed_from_start_s": time.monotonic() - start,
            **data,
        }
        atomic_json(output / "receipt.json", receipt)
        print(name, flush=True)

    try:
        material = calibrate(request)
        atomic_json(output / "material.json", material_record(material))
        step(
            "calibration",
            confidence=material.confidence,
            reasons=material.reasons,
            moduli_MPa=material.moduli,
            aspect_ratio=material.candidate.aspect_ratio,
        )
        session = PrepSession()
        open_native(session, paths["starter"])
        original_key = model_key(session)
        target = solid_part(session, args.part_id)
        source = read_pat(paths["PAT"], unit=args.source_unit)
        orientation = read_orientation_xml(paths["orientation"])
        mapping = map_part(
            target, source, orientation, distance_factor=1, angle_limit=30, fill=True
        )
        step(
            "mapping",
            target_nodes=len(target.node_ids),
            target_elements=len(target.element_ids),
            source_nodes=len(source.node_ids),
            source_elements=len(source.element_ids),
            report=mapping.report(),
        )
        np.savez_compressed(
            output / "mapping.npz",
            element_ids=mapping.element_ids,
            tensors=mapping.tensors,
            status=mapping.status,
            source_ids=mapping.source_ids,
            reasons=mapping.reasons,
        )
        source_names = {
            "PAT": "source/mesh.pat",
            "orientation": "source/orientation.xml",
            "weld": "source/weld.nod",
        }
        stored_sources = {
            source_names[key]: p.read_bytes()
            for key, p in paths.items()
            if key in source_names
        }
        store_project_workflow(
            session,
            part_id=args.part_id,
            step=3,
            material=material,
            mapping=mapping,
            inputs={
                "pat_unit": args.source_unit,
                "distance_factor": 1,
                "normal_angle": 30,
                "fill_neighbours": True,
            },
            source_files=stored_sources,
            expected_revision=session.document.revision,
        )
        del stored_sources
        session.undo()
        if load_project_workflow(session) is not None:
            raise RuntimeError("Workflow did not undo as one operation.")
        session.redo()
        session.save_project(output / "tutorial.caeprep")
        reopened = PrepSession()
        reopened.open_project(output / "tutorial.caeprep")
        restored = load_project_workflow(reopened)
        if model_key(reopened) != original_key or not np.array_equal(
            restored["mapping"].tensors, mapping.tensors
        ):
            raise RuntimeError("Project reopen changed the model or orientation field.")
        step(
            "project",
            one_undo_redo=True,
            reopened_mapping_exact=True,
            bytes=(output / "tutorial.caeprep").stat().st_size,
        )
        native = output / "native"
        native.mkdir()
        exported = export_fibre_model(
            reopened,
            native / "test_bar_0000.rad",
            {args.part_id: (restored["material"], restored["mapping"])},
            expected_stamp=WorkflowStamp.capture(reopened),
        )
        if model_key(reopened) != original_key:
            raise RuntimeError("Separate fibre export changed the working model.")
        step("export", report=exported)
        measured = PrepSession()
        open_native(measured, native / "test_bar_0000.rad")
        # Public tutorial geometry: rigid grips 1/2 and a 50 mm extensometer.
        node_ids = set(measured.mesh_view()["node_ids"])
        if not {104395, 104345} <= node_ids:
            raise ValueError(
                "This tutorial measurement setup needs nodes 104395 and 104345."
            )
        append_generated_cards(
            measured,
            [
                "/TH/RBODY/1\nTutorial grip reactions\n       DEF\n         1         2\n",
                "/TH/NODE/2\nTutorial 50 mm extensometer\n        DX        DY        DZ\n    104395         0lower\n    104345         0upper\n",
            ],
            label="Add explicit tutorial measurement channels",
        )
        measured_dir = output / "solver-input"
        measured_dir.mkdir()
        export_native(measured, measured_dir / "test_bar_0000.rad")
        step(
            "measurements",
            gauge_length_mm=50,
            initial_area_mm2=40,
            lower_node=104395,
            upper_node=104345,
            rigid_grips=[1, 2],
        )
        if args.solver_root:
            from caelab_prep.reconstruction.runner.service import (
                RunService,
                RunRequest,
                TERMINAL,
            )

            from caelab_prep.reconstruction.runtime_install import inspect_runtime

            selected_runtime = inspect_runtime(args.solver_root)
            solver = Path(selected_runtime['root'])
            service = RunService(args.run_root)
            try:
                identity = service.start(
                    RunRequest(
                        str(measured_dir / "test_bar_0000.rad"),
                        selected_runtime['starter'],
                        selected_runtime['engine'],
                        solver_root=str(solver),
                        threads=1,
                        processes=1,
                        timeout=3600,
                        units={"mass": "Mg", "length": "mm", "time": "s"},
                        environment={
                            "OPENBLAS_NUM_THREADS": "1",
                            "OMP_NUM_THREADS": "1",
                        },
                    )
                )
                while True:
                    run = service.wait(0.5)
                    if run["state"] in TERMINAL:
                        break
                step("solver", run_id=identity, record=run)
                if run["state"] != "completed":
                    raise RuntimeError(f"Solver {run['state']}: {run.get('error','')}")
                if args.reference_history:
                    from caelab_prep.reconstruction.results.readers import read_history

                    histories = {
                        "independent": Path(run["workdir"]) / "test_barT01",
                        "reference": args.reference_history,
                    }
                    step("history_files", files=file_receipts(histories))
                    traces = {}
                    statistics = {}
                    for label, path in histories.items():
                        history = read_history(
                            path, units={"mass": "Mg", "length": "mm", "time": "s"}
                        )
                        trace = history_tensile_trace(
                            history,
                            force_channel="radioss_th:rbody:1:1:FY",
                            lower_displacement_channel="radioss_th:node:2:104395:DY",
                            upper_displacement_channel="radioss_th:node:2:104345:DY",
                            gauge_length_mm=50,
                            initial_area_mm2=40,
                            force_sign=1,
                        ).window(0, 0.003)
                        traces[label] = trace
                        statistics[label] = trace_statistics(trace)
                        if label == "independent":
                            np.savetxt(
                                output / "independent-trace.csv",
                                np.column_stack(
                                    (trace.time, trace.strain, trace.stress)
                                ),
                                delimiter=",",
                                header="time_s,engineering_strain,engineering_stress_MPa",
                                comments="",
                            )
                    step(
                        "comparison",
                        statistics=statistics,
                        metrics=compare_statistics(
                            statistics["independent"],
                            statistics["reference"],
                            reference_kind="reference_software",
                        ),
                        trace=compare_time_traces(
                            traces["independent"], traces["reference"]
                        ),
                    )
            finally:
                service.close()
        receipt["inputs_unchanged"] = file_receipts(paths) == initial
        if not receipt["inputs_unchanged"]:
            raise RuntimeError("An input changed during validation.")
        receipt["state"] = "completed"
    except BaseException as exc:
        receipt["state"] = "failed"
        receipt["error"] = str(exc)
        raise
    finally:
        receipt["elapsed_s"] = time.monotonic() - start
        atomic_json(output / "receipt.json", receipt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
