"""Replay a complete saved brush mesh through actual Qt menus and VTK.

No CAD reader or mesher runs. Inputs are copied byte-for-byte, moved, and opened
with the product file picker. Each process has one live document; a separate
native readback process avoids charging a second document to the GUI workflow.
All workers share one wall-time budget and the same process-tree RSS limit.
"""
from __future__ import annotations

import argparse
from dataclasses import fields
from datetime import datetime, timezone
import gc
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import traceback
import weakref

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from complex_mesh_session_check import (Stages, capture, digest, session_snapshot,
    verify_native_readback, verify_project_reopen, write_json)


def saved_files(folder):
    return {str(p.relative_to(folder)): digest(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def source_identity():
    return {str(p.relative_to(ROOT)): digest(p) for p in sorted([
        Path(__file__), Path(__file__).with_name("complex_mesh_session_check.py"),
        *(ROOT / "src/caelab_prep").rglob("*.py")])}


def open_with_menu(host, report, folder, app):
    from PySide6.QtCore import QEventLoop, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog, QLineEdit
    action = host.reconstruction_cad_meshing_action
    entries = [entry for entry in host.menuBar().actions()
               if entry.menu() and action in entry.menu().actions()]
    if len(entries) != 1:
        raise RuntimeError("The CAD meshing action is missing from the actual menu bar.")
    menu = entries[0].menu()
    QTest.mouseClick(host.menuBar(), Qt.MouseButton.LeftButton,
                    pos=host.menuBar().actionGeometry(entries[0]).center())
    app.processEvents()
    if not menu.isVisible() or not menu.grab().save(str(folder / "mesh-menu.png")):
        raise RuntimeError("The actual Mesh menu did not open.")
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    app.processEvents()
    dialog = host.reconstruction_cad_mesh_dialog
    if dialog is None or not dialog.isVisible():
        raise RuntimeError("The menu did not open the CAD mesh dialog.")
    selected = {"actual_menu_click": True, "accepted": False}
    deadline = time.monotonic() + 15
    initialized = None

    def choose():
        nonlocal initialized
        picker = app.activeModalWidget()
        if time.monotonic() >= deadline:
            selected["error"] = "The actual Qt file picker did not accept the saved package."
            if picker is not None:
                picker.reject()
            return
        if isinstance(picker, QFileDialog) and picker is not initialized:
            initialized = picker
            picker.accepted.connect(lambda: selected.update(accepted=True))
            picker.setDirectory(str(report.parent))
            QTimer.singleShot(50, choose)
        elif isinstance(picker, QFileDialog):
            field = picker.findChild(QLineEdit, "fileNameEdit")
            if field is None:
                selected["error"] = "The actual Qt file picker has no filename field."
                picker.reject()
                return
            QTest.mouseClick(field, Qt.MouseButton.LeftButton)
            field.selectAll()
            QTest.keyClicks(field, str(report))
            selected["file_picker_png"] = picker.grab().save(str(folder / "file-picker.png"))
            picker.accept()
            if not selected["accepted"]:
                QTimer.singleShot(20, choose)
        else:
            QTimer.singleShot(20, choose)

    QTimer.singleShot(20, choose)
    QTest.mouseClick(dialog.open_button, Qt.MouseButton.LeftButton)
    if dialog.task is not None:
        loop, poll = QEventLoop(), QTimer()
        poll.timeout.connect(lambda: loop.quit() if dialog.task is None else None)
        poll.start(20)
        loop.exec()  # The parent supervisor enforces the complete 420-second budget.
        poll.stop()
    if not selected["accepted"] or not selected.get("file_picker_png"):
        raise RuntimeError(selected.get("error", "The real file selection was not observed."))
    if dialog.task is not None or dialog.mesh is None:
        raise RuntimeError(dialog.status.text())
    return dialog, selected


def verify_saved_arrays(mesh, package):
    import numpy as np
    compared = {}
    with np.load(package / "mesh.npz", allow_pickle=False) as saved:
        for field in fields(mesh):
            if field.name == "report":
                continue
            actual = getattr(mesh, field.name)
            if field.name not in saved.files:
                if len(actual):
                    raise ValueError(f"New array invented: {field.name}.")
                continue
            original = saved[field.name]
            if not np.array_equal(actual, original):
                raise ValueError(f"Saved array changed: {field.name}.")
            compared[field.name] = {"shape": list(actual.shape), "dtype": str(actual.dtype),
                "sha256": hashlib.sha256(memoryview(actual).cast("B") if actual.size else b"").hexdigest()}
    report = json.loads((package / "report.json").read_text())
    for key in ("dimension", "coordinate_unit", "face_count", "solid_count", "selected_face_ids",
                "cad_bodies", "cad_face_bodies", "cad_face_areas", "cad_body_volumes",
                "source_sha256", "thickness_mapping", "edge_count"):
        if mesh.report.get(key) != report.get(key):
            raise ValueError(f"CAD metadata changed: {key}.")
    if Path(mesh.report["source_path"]).parent != package:
        raise ValueError("The saved CAD source was not rebound to the moved package.")
    return {"arrays": compared, "all_saved_arrays_exact": True, "cad_ownership_and_measures_exact": True}


def verify_native_mesh(session, mesh, parts):
    """Compare every node/cell without allocating a second full projection."""
    import numpy as np
    from caelab_prep.radioss.modeling import real
    view = session.mesh_view()
    if len(view["node_ids"]) != len(mesh.points) or len(view["cells"]) != len(mesh.tetrahedra):
        raise ValueError("Native node or Tet counts changed.")
    maximum = 0.
    for first in range(0, len(mesh.points), 4096):
        stop = min(first + 4096, len(mesh.points))
        exact = np.array([[float(real(float(x))) for x in p] for p in mesh.points[first:stop]])
        if not np.array_equal(view["node_ids"][first:stop], np.arange(first + 1, stop + 1)):
            raise ValueError("Native node identities changed.")
        if not np.array_equal(view["points"][first:stop], exact):
            raise ValueError("Native coordinates differ from declared field serialization.")
        maximum = max(maximum, float(np.max(np.abs(exact - mesh.points[first:stop]))))
    bodies = sorted(set(map(int, mesh.body_ids)))
    if len(bodies) != len(parts):
        raise ValueError("CAD body/part count changed.")
    mapping = dict(zip(bodies, (part["part_id"] for part in parts)))
    # The whole brush is one body, so source row ordering is the adoption order.
    if bodies != [0]:
        raise ValueError("This observation requires the original whole single-body brush.")
    for index, cell in enumerate(view["cells"]):
        if (cell["type"] != "tetra" or cell["part_id"] != mapping[int(mesh.body_ids[index])]
                or tuple(cell["nodes"]) != tuple(int(n) + 1 for n in mesh.tetrahedra[index])):
            raise ValueError(f"Native connectivity/ownership changed at Tet {index}.")
    return {"all_nodes_and_tetrahedra_verified": True, "maximum_native_rounding_mm": maximum,
            "cad_body_to_native_part": mapping}


def protection(session, paths, attempted_path):
    from caelab_prep.cae_core import PrepError
    paths = [Path(path) for path in paths]
    if not all(session._protected(path) for path in paths):
        raise ValueError("A CAD source path is not protected.")
    before = digest(attempted_path)
    errors = {}
    for operation in ("save_project", "export_rad"):
        try:
            getattr(session, operation)(str(attempted_path))
        except PrepError as error:
            errors[operation] = error.code
        else:
            raise ValueError(f"{operation} allowed overwriting a source CAD.")
    if digest(attempted_path) != before:
        raise ValueError("The protected source CAD bytes changed.")
    return {"paths": list(map(str, paths)), "write_attempts_on_independent_copy": errors,
            "source_bytes_unchanged": True}


def settle_closed_preview(references):
    """Let the normal Qt deletion and its following ownership event finish."""
    from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    loop = QEventLoop()
    QTimer.singleShot(0, loop.quit)
    loop.exec()
    gc.collect()
    if any(reference() is not None for reference in references):
        raise RuntimeError("The closed CAD dialog or its VTK preview is still retained.")


def gui(folder, config, stages):
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from caelab_prep.application import PrepSession
    from caelab_prep.ui.main_window import MainWindow
    package = folder / "moved-package"
    with stages.step("gui_startup"):
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
        app = QApplication([])
        session = PrepSession()
        session.new_document("Brush housing", units={"mass": "Mg", "length": "mm", "time": "s"})
        material = session.create_material("Inspection material", 7.8e-9, 210000., .3)["card_id"]
        prop = session.create_solid_property("Inspection solid")["card_id"]
        host = MainWindow(session=session, settings=QSettings(str(folder / "gui.ini"), QSettings.IniFormat),
                          theme_mode="light", ui_language="en")
        host.resize(1440, 960)
        host.show()
        app.processEvents()
        before = session_snapshot(session)
    with stages.step("actual_menu_file_picker_load_quality_and_preview") as row:
        dialog, selection = open_with_menu(host, package / "report.json", folder, app)
        row["selection"] = selection
        row["vtk_cells"] = dialog.viewport._grid.GetNumberOfCells()
        row["quality_text"] = dialog.quality_warning.text()
        summary = dialog.quality_summary.tetrahedra
        if (summary is None or summary.count != 799662 or summary.below_threshold != 31794
                or "31,794/799,662" not in row["quality_text"]):
            raise ValueError("The saved Tet quality warning changed or was omitted.")
        row["quality"] = {"count": summary.count, "below_point_2": summary.below_threshold,
            "minimum_height_over_longest_edge": summary.minimum_quality, "cad_body_ids": list(summary.body_ids)}
        mesh = dialog.mesh
        for index in range(dialog.regions.rowCount()):
            for column, identity in ((2, material), (3, prop)):
                combo = dialog.regions.cellWidget(index, column)
                combo.setCurrentIndex(combo.findData(identity))
        del combo
        if not dialog.adopt_button.isEnabled():
            raise RuntimeError("The actual adoption button is disabled.")
        capture(dialog, dialog.viewport, folder / "candidate.png", app)
        row["generation_options_known"] = dialog._candidate_options is not None
    with stages.step("verify_loaded_arrays_and_cad_ownership") as row:
        row.update(verify_saved_arrays(mesh, package))
    adopted = []
    dialog.adopted.connect(adopted.append)
    with stages.step("gui_whole_adoption") as row:
        QTest.mouseClick(dialog.adopt_button, Qt.MouseButton.LeftButton)
        app.processEvents()
        if len(adopted) != 1:
            raise RuntimeError(dialog.status.text())
        row["adopted_parts"] = [{"part_id": part["part_id"], "elements": len(part["element_ids"])}
                                for part in adopted[0]["parts"]]
        closed_refs = (weakref.ref(dialog), weakref.ref(dialog.viewport), weakref.ref(dialog.viewport._grid))
        dialog.close()
        del dialog
        settle_closed_preview(closed_refs)
        row["closed_dialog_and_vtk_released"] = True
        capture(host, host.viewport, folder / "adopted.png", app)
    with stages.step("verify_native_coordinates_connectivity_and_source_protection") as row:
        row.update(verify_native_mesh(session, mesh, adopted[0]["parts"]))
        row["source_protection"] = protection(session,
            [mesh.report["source_original_path"], mesh.report["source_path"]], Path(mesh.report["source_path"]))
        after = session_snapshot(session)
        write_json(folder / "expected-session.json", after)
    del mesh
    adopted.clear()
    with stages.step("gui_undo"):
        host.undo_action.trigger()
        app.processEvents()
        if session_snapshot(session) != before:
            raise ValueError("Undo did not restore the complete preceding document.")
    with stages.step("gui_redo"):
        host.redo_action.trigger()
        app.processEvents()
        if session_snapshot(session) != after:
            raise ValueError("Redo changed adopted records, ownership or source assets.")
    with stages.step("save_project_and_move_external_package") as row:
        path = folder / "brush-housing.caeprep"
        session.save_project(str(path))
        row.update(project_bytes=path.stat().st_size, project_sha256=digest(path))
        package.rename(folder / "portable-saved-package")
        row["selected_source_path_absent"] = not package.exists()
    host._allow_close = True
    host.close()
    app.processEvents()


def reopen(folder, config, stages):
    from caelab_prep.application import PrepSession
    expected = json.loads((folder / "expected-session.json").read_text())
    with stages.step("fresh_process_project_reopen") as row:
        session = PrepSession()
        session.open_project(str(folder / "brush-housing.caeprep"))
        actual = session_snapshot(session)
        row.update(verify_project_reopen(actual, expected))
        paths = [binding["shape_path"] for binding in actual["cad_bindings"]]
        row["source_protection"] = protection(session, paths, Path(paths[0]))
    with stages.step("fresh_process_vtk_render") as row:
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from caelab_prep.ui.main_window import MainWindow
        app = QApplication([])
        host = MainWindow(session=session, settings=QSettings(str(folder / "reopen.ini"), QSettings.IniFormat),
                          theme_mode="light", ui_language="en")
        host.resize(1440, 960)
        host.show()
        app.processEvents()
        host.fit_action.trigger()
        capture(host, host.viewport, folder / "reopened.png", app)
        row["vtk_cells"] = host.viewport._grid.GetNumberOfCells()
    with stages.step("native_rad_export") as row:
        exported = session.export_rad(str(folder / "export" / "brush-housing_0000.rad"))
        row["files"] = [{"path": path, "bytes": Path(path).stat().st_size, "sha256": digest(path)}
                        for path in exported["files"]]
    host._allow_close = True
    host.close()
    app.processEvents()


def readback(folder, config, stages):
    from caelab_prep.application import PrepSession
    with stages.step("independent_native_rad_readback") as row:
        session = PrepSession()
        session.open_rad(str(folder / "export" / "brush-housing_0000.rad"))
        actual = session_snapshot(session)
        verify_native_readback(actual, json.loads((folder / "expected-session.json").read_text()))
        row.update(nodes=actual["nodes"], elements=actual["elements"],
                   all_native_records_and_cad_ownership_unchanged=True)


def supervise(folder, worker, timeout, memory_bytes):
    import psutil
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               MKL_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1", PYTHONFAULTHANDLER="1")
    (folder / "active-stage.json").unlink(missing_ok=True)
    started, last_notice, peak, reason, peaks = time.perf_counter(), 0., 0, None, {}
    with (folder / f"{worker}.log").open("w") as log:
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker", worker,
            "--output-directory", str(folder)], env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        root = psutil.Process(process.pid)
        while process.poll() is None:
            elapsed, rss = time.perf_counter() - started, 0
            try:
                for child in [root, *root.children(recursive=True)]:
                    try:
                        rss += child.memory_info().rss
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
            except psutil.NoSuchProcess:
                pass
            peak = max(peak, rss)
            active = folder / "active-stage.json"
            stage = json.loads(active.read_text())["name"] if active.exists() else "startup"
            peaks[stage] = max(peaks.get(stage, 0), rss)
            if elapsed - last_notice >= 30:
                progress = {"worker": worker, "stage": stage, "seconds": elapsed,
                            "rss_bytes": rss, "peak_tree_rss_bytes": peak}
                write_json(folder / "supervisor-progress.json", progress)
                print(json.dumps(progress), flush=True)
                last_notice = elapsed
            if elapsed > timeout:
                reason = "whole_wall_timeout"
            if peak > memory_bytes:
                reason = "tree_rss_limit"
            if reason:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                break
            time.sleep(.02)
        process.wait()
    path = folder / f"{worker}.json"
    result = json.loads(path.read_text()) if path.exists() else {"worker": worker, "stages": []}
    result.update(process_seconds=time.perf_counter() - started, peak_tree_rss_bytes=peak,
                  returncode=process.returncode, supervisor_stop=reason)
    if process.returncode or reason:
        result["status"] = "failed"
    for row in result["stages"]:
        row["peak_tree_rss_bytes"] = peaks.get(row["name"])
        if row["status"] == "running":
            row.update(status="interrupted", error=reason or "Worker exited before completing this stage.")
    write_json(path, result)
    print(json.dumps({"worker": worker, "status": result["status"], "seconds": result["process_seconds"],
                      "peak_tree_rss_bytes": peak, "supervisor_stop": reason}), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path)
    parser.add_argument("--output-directory", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=420.)
    parser.add_argument("--memory-gib", type=float, default=2.5)
    parser.add_argument("--worker", choices=("gui", "reopen", "readback"))
    args = parser.parse_args()
    folder = args.output_directory.resolve()
    if args.worker:
        stages = Stages(folder, args.worker)
        try:
            {"gui": gui, "reopen": reopen, "readback": readback}[args.worker](
                folder, json.loads((folder / "config.json").read_text()), stages)
            stages.result["status"] = "passed"
        except BaseException as error:
            stages.result.update(status="failed", error=f"{type(error).__name__}: {error}",
                                 traceback=traceback.format_exc())
        stages.save()
        return 0 if stages.result["status"] == "passed" else 1
    if not args.package:
        parser.error("A complete existing package is required.")
    package = args.package.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    source_before = source_identity()
    input_before = saved_files(package)
    report = json.loads((package / "report.json").read_text())
    original = Path(report.get("source_original_path", report["source_path"]))
    original_before = digest(original) if original.is_file() else None
    config = {"package": str(package), "source_sha256": report["source_sha256"],
              "whole_timeout_seconds": args.timeout, "tree_rss_limit_bytes": int(args.memory_gib * 1024**3),
              "threads": 1, "mesh_regenerated": False, "cad_reparsed": False,
              "python": sys.executable, "timestamp_utc": datetime.now(timezone.utc).isoformat(),
              "code_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "versions": {name: importlib.metadata.version(name) for name in ("PySide6", "vtk", "numpy")}}
    write_json(folder / "config.json", config)
    write_json(folder / "source-before.json", source_before)
    write_json(folder / "input-before.json", input_before)
    started = time.perf_counter()
    shutil.copytree(package, folder / "selected-package")
    (folder / "selected-package").rename(folder / "moved-package")
    workers = []
    for worker in ("gui", "reopen", "readback"):
        remaining = args.timeout - (time.perf_counter() - started)
        if remaining <= 0:
            break
        result = supervise(folder, worker, remaining, config["tree_rss_limit_bytes"])
        workers.append(result)
        if result["status"] != "passed":
            break
    source_stable = source_identity() == source_before
    input_stable = saved_files(package) == input_before
    original_stable = (digest(original) if original.is_file() else None) == original_before
    result = {"status": "passed" if len(workers) == 3 and all(r["status"] == "passed" for r in workers)
                  and source_stable and input_stable and original_stable else "failed",
              "seconds": time.perf_counter() - started, "source_stable": source_stable,
              "input_package_stable": input_stable, "original_cad_stable": original_stable,
              "peak_tree_rss_bytes": max((r["peak_tree_rss_bytes"] for r in workers), default=0),
              "workers": workers, "scope": "Linux Qt offscreen with actual VTK rendering; no Windows or solver acceptance claim."}
    write_json(folder / "result.json", result)
    print(json.dumps({k: v for k, v in result.items() if k != "workers"}), flush=True)
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
