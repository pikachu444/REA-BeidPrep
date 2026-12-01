"""Replay a completed saved-boundary result through the actual Mesh menu.

No meshing is performed. The original measurement and boundary stay unchanged;
the file pickers select copied packages. Native arrays/part ownership, real VTK
preview, one Undo/Redo, project reopen and RAD readback are checked separately.
"""
from __future__ import annotations

import argparse
from collections import Counter
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from complex_mesh_session_check import (Stages, capture, digest, session_snapshot,
                                       verify_native_readback, write_json)


def wait_task(dialog, milliseconds=150000):
    from PySide6.QtCore import QEventLoop, QTimer
    if dialog._task is not None:
        loop = QEventLoop()
        poll, limit = QTimer(), QTimer()
        poll.timeout.connect(lambda: loop.quit() if dialog._task is None else None)
        limit.setSingleShot(True)
        limit.timeout.connect(loop.quit)
        poll.start(20)
        limit.start(milliseconds)
        loop.exec()
        poll.stop()
        limit.stop()
    if dialog._task is not None:
        raise TimeoutError("The GUI task did not finish within its observation budget.")


def select_file(button, path, screenshot, app):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog, QLineEdit
    result, seen = {}, []
    deadline = time.monotonic() + 10
    def choose():
        picker = app.activeModalWidget()
        if time.monotonic() > deadline:
            result["error"] = "The actual file picker did not accept the package."
            if isinstance(picker, QFileDialog): picker.reject()
            return
        if not isinstance(picker, QFileDialog):
            QTimer.singleShot(20, choose)
            return
        if not seen:
            seen.append(picker)
            picker.accepted.connect(lambda: result.update(accepted=True))
            picker.setDirectory(str(path.parent))
            QTimer.singleShot(50, choose)
            return
        field = picker.findChild(QLineEdit, "fileNameEdit")
        field.setText(str(path))
        result["screenshot"] = picker.grab().save(str(screenshot))
        picker.accept()
        if not result.get("accepted"): QTimer.singleShot(20, choose)
    QTimer.singleShot(20, choose)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    if not result.get("accepted") or not result.get("screenshot"):
        raise RuntimeError(result.get("error", "No completed real file selection was observed."))
    return result


def verify_native(session, candidate, adopted):
    from caelab_prep.radioss.modeling import real
    view = session.mesh_view()
    native = candidate.native
    points = dict(zip(map(int, view["node_ids"]), view["points"]))
    if len(points) != len(native.nodes) or len(view["cells"]) != len(native.elements):
        raise ValueError("A physical node or element was omitted.")
    for node in native.nodes:
        actual = points[adopted["node_id_map"][node.id]]
        if tuple(actual) != tuple(float(real(value)) for value in node.xyz):
            raise ValueError("A native coordinate differs from the declared numeric field format.")
    cards = {card["id"]: card for card in session.list_cards()}
    part_ids = {key: int(cards[value]["keyword"].split("/")[2])
                for key, value in adopted["part_id_map"].items()}
    cells = {cell["id"]: cell for cell in view["cells"]}
    for cell in native.elements:
        actual = cells[adopted["element_id_map"][cell.id]]
        if (actual["type"] != "tetra" or actual["part_id"] != part_ids[cell.part_uuid] or
                tuple(actual["nodes"]) != tuple(adopted["node_id_map"][n] for n in cell.node_ids)):
            raise ValueError("A native cell family, connectivity or original part owner changed.")
    return {"every_native_node_and_tet_checked": True,
            "part_tets": {str(part_ids[p.uuid]): len(p.element_ids) for p in native.parts}}


def gui(folder, config, stages):
    from PySide6.QtCore import QSettings, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from caelab_prep.application import PrepSession
    from caelab_prep.cae_core.errors import PrepError
    from caelab_prep.ui.main_window import MainWindow
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
    app = QApplication([])
    with stages.step("copy_original_packages_without_editing_them") as row:
        boundary = folder / "selected-boundary"
        saved = folder / "selected-result"
        shutil.copytree(config["boundary"], boundary)
        shutil.copytree(Path(config["candidate"]).parent, saved)
        row.update(boundary=str(boundary), candidate=str(saved / "report.json"))
    with stages.step("gui_startup"):
        session = PrepSession()
        session.new_document("Saved Framework boundary", {"mass": "Mg", "length": "mm", "time": "s"})
        material = session.create_material("Steel", 7.8e-9, 210000., .3)["card_id"]
        prop = session.create_solid_property("Solid")["card_id"]
        host = MainWindow(session=session, settings=QSettings(str(folder / "gui.ini"), QSettings.IniFormat),
                          theme_mode="light", ui_language="en")
        host.resize(1440, 960)
        host.show()
        app.processEvents()
        before, revision = session_snapshot(session), session.describe()["revision"]
    failures, observed = [], {}
    def interact():
        dialog = host.mesh_workflow.dialog
        try:
            dialog.resize(1440, 960)
            dialog.output.setText(str(folder / "recovered"))
            with stages.step("actual_boundary_file_picker_and_loader") as row:
                row["file_picker"] = select_file(dialog._browse_buttons[0], boundary / "archive.json",
                                                   folder / "boundary-picker.png", app)
                wait_task(dialog)
                if dialog.archive is None: raise RuntimeError(dialog.error.text())
                m = dialog.archive.mesh
                row.update(solids=m.report["solid_count"], faces=m.report["face_count"], triangles=len(m.triangles),
                           original_surface_settings=dialog.archive.options)
            with stages.step("actual_result_file_picker_sdk_check_and_vtk_preview") as row:
                row["file_picker"] = select_file(dialog.open_button, saved / "report.json",
                                                   folder / "result-picker.png", app)
                wait_task(dialog)
                candidate = dialog.candidate
                if candidate is None: raise RuntimeError(dialog.error.text())
                if {c.element_type for c in candidate.native.elements} != {4}:
                    raise ValueError("This real Framework check requires its explicit pure Tet fallback.")
                if len(candidate.native.parts) != m.report["solid_count"]:
                    raise ValueError("The candidate omitted an original solid.")
                row.update(nodes=len(candidate.native.nodes), cells=len(candidate.native.elements),
                           parts=len(candidate.native.parts), counts={"Tet4": len(candidate.native.elements), "Hex8": 0, "Pyramid5": 0},
                           source_namespace=candidate.report["preparation"].get("source_namespace"),
                           output_namespace=candidate.report["preparation"].get("output_namespace"),
                           report=str(candidate.report_path), sdk_checked=True)
                for box, value in ((dialog.material, material), (dialog.section, prop)):
                    box.setCurrentIndex(box.findData(value))
                capture(dialog, dialog.viewport, folder / "candidate.png", app)
                row["vtk_cells"] = dialog.viewport._grid.GetNumberOfCells()
                if row["vtk_cells"] != len(candidate.native.elements):
                    raise ValueError("VTK omitted physical elements.")
                observed["candidate"] = candidate
            with stages.step("review_each_original_part") as row:
                row["selected_parts"] = []
                for index, part in enumerate(candidate.native.parts, 1):
                    dialog.local_entity.setCurrentIndex(index)
                    app.processEvents()
                    selection = dialog.viewport._selection
                    if selection["ids"] != list(part.element_ids):
                        raise ValueError("Part selection did not select exactly its retained elements.")
                    row["selected_parts"].append({"name": part.name, "tetrahedra": len(part.element_ids)})
                capture(dialog, dialog.viewport, folder / "selected-part.png", app)
                dialog.local_entity.setCurrentIndex(0)
            with stages.step("gui_whole_candidate_adopt") as row:
                if not dialog.adopt_button.isEnabled(): raise RuntimeError(dialog.adopt_button.toolTip())
                QTest.mouseClick(dialog.adopt_button, Qt.MouseButton.LeftButton)
                wait_task(dialog)
                if dialog.result is None: raise RuntimeError(dialog.error.text())
                if session.describe()["revision"] != revision + 1:
                    raise ValueError("Whole-candidate adoption did not form exactly one command.")
                row["verification"] = verify_native(session, candidate, dialog.result)
                row["snapshot"] = observed["after"] = session_snapshot(session)
        except BaseException as error:
            failures.append(error)
            dialog.reject()
    with stages.step("real_mesh_menu_entry") as row:
        action = host.mesh_workflow.netgen_boundary_action
        entries = [entry for entry in host.menuBar().actions()
                   if entry.menu() and action in entry.menu().actions()]
        if len(entries) != 1: raise ValueError("The new entry is absent from the actual menu.")
        menu = entries[0].menu()
        QTest.mouseClick(host.menuBar(), Qt.MouseButton.LeftButton,
                         pos=host.menuBar().actionGeometry(entries[0]).center())
        capture_menu = menu.grab().save(str(folder / "mesh-menu.png"))
        QTimer.singleShot(0, interact)
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
        if failures: raise failures[0]
        row.update(menu_label=entries[0].text(), action_label=action.text(), screenshot=capture_menu)
    with stages.step("adopted_workspace_render"):
        capture(host, host.viewport, folder / "adopted.png", app)
    candidate = observed["candidate"]
    with stages.step("original_selected_and_captured_source_protection") as row:
        request = json.loads((candidate.report_path.parent / "request.json").read_text())
        paths = [Path(candidate.report["source_original_path"]), next(boundary.glob("source.*")),
                 next(candidate.report_path.parent.glob("source.*")),
                 next((candidate.report_path.parent / "boundary-input").glob("source.*"))]
        if not all(session._protected(p) for p in paths):
            raise ValueError("An original, selected or captured CAD path is not protected.")
        # Exercise actual write barriers only against our disposable copies;
        # the public benchmark original is never a write target.
        for path in paths[1:]:
            original = digest(path)
            for write in (session.save_project, session.export_rad):
                try: write(path)
                except PrepError as error:
                    if error.code != "source_overwrite": raise
                else: raise ValueError("A protected CAD write was incorrectly permitted.")
            if digest(path) != original: raise ValueError("A protected CAD changed.")
        row.update(paths=[str(p) for p in paths], original_input_paths=request["original_input_paths"],
                   all_original_paths_preserved=True, disposable_copy_write_barriers_passed=True)
        write_json(folder / "protected-paths.json", {"paths": [str(p) for p in paths]})
    with stages.step("gui_undo"):
        host.undo_action.trigger()
        app.processEvents()
        if session_snapshot(session) != before: raise ValueError("Undo changed the preceding document.")
    with stages.step("gui_redo"):
        host.redo_action.trigger()
        app.processEvents()
        if session_snapshot(session) != observed["after"]: raise ValueError("Redo changed native content.")
    with stages.step("save_project_and_move_completed_bundle") as row:
        session.save_project(folder / "framework.caeprep")
        write_json(folder / "expected-session.json", observed["after"])
        moved = folder / "portable-completed-result"
        candidate.report_path.parent.rename(moved)
        row.update(project_bytes=(folder / "framework.caeprep").stat().st_size, completed_bundle=str(moved))
        # Preserve replay inputs in one zip, then remove their working paths.
        for path in (boundary, saved):
            shutil.make_archive(str(path) + "-replay", "zip", path)
            shutil.rmtree(path)
        row["external_selection_paths_removed"] = True
    host._allow_close = True
    host.close()
    app.processEvents()


def reopen(folder, config, stages):
    from caelab_prep.application import PrepSession
    from caelab_prep.application.netgen_hybrid import read_saved_netgen_hybrid_candidate
    from caelab_prep.reconstruction.cad_mesh_archive import CadMeshArchive
    expected = json.loads((folder / "expected-session.json").read_text())
    with stages.step("fresh_process_reopen_project_and_protected_paths") as row:
        session = PrepSession()
        session.open_project(folder / "framework.caeprep")
        if session_snapshot(session) != expected: raise ValueError("Project reopen changed physical native content.")
        paths = json.loads((folder / "protected-paths.json").read_text())["paths"]
        if not all(session._protected(Path(p)) for p in paths): raise ValueError("Source path protection was lost.")
        row.update(snapshot=expected, protected_paths=len(paths),
                   source_assets_scope="Original CAD and boundary assets are in the portable result bundle, not embedded by generated-solid adoption.")
    with stages.step("fresh_process_reopen_moved_candidate_and_boundary") as row:
        moved = folder / "portable-completed-result"
        candidate = read_saved_netgen_hybrid_candidate(moved / "report.json", folder)
        archive = CadMeshArchive.load(moved / "boundary-input")
        row.update(nodes=len(candidate.native.nodes), cells=len(candidate.native.elements),
                   parts=len(candidate.native.parts), faces=archive.mesh.report["face_count"],
                   fixed_triangles=len(archive.mesh.triangles), source_sha256=archive.mesh.report["source_sha256"])
    del candidate, archive
    with stages.step("fresh_process_vtk_render") as row:
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from caelab_prep.ui.main_window import MainWindow
        app = QApplication([])
        window = MainWindow(session=session, settings=QSettings(str(folder / "reopen.ini"), QSettings.IniFormat),
                            theme_mode="light", ui_language="en")
        window.resize(1440, 960)
        window.show()
        app.processEvents()
        window.fit_action.trigger()
        capture(window, window.viewport, folder / "reopened.png", app)
        row["vtk_cells"] = window.viewport._grid.GetNumberOfCells()
    with stages.step("native_rad_export_and_readback") as row:
        target = folder / "export" / "framework_0000.rad"
        exported = session.export_rad(target)
        readback = PrepSession()
        readback.open_rad(target)
        verify_native_readback(session_snapshot(readback), expected)
        row.update(files=[{"path": p, "sha256": digest(p)} for p in exported["files"]],
                   all_native_records_and_part_ownership_unchanged=True)
    window._allow_close = True
    window.close()
    app.processEvents()


def source_identity():
    return {str(p.relative_to(ROOT)): digest(p) for p in sorted([Path(__file__), *(ROOT / "src/caelab_prep").rglob("*.py")])}


def supervise(folder, worker, timeout, memory_bytes):
    import psutil
    started, peak, reason, peaks = time.perf_counter(), 0, None, {}
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               MKL_NUM_THREADS="1", PYTHONFAULTHANDLER="1")
    with (folder / f"{worker}.log").open("w") as log:
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker", worker,
            "--output-directory", str(folder)], env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        root = psutil.Process(process.pid)
        while process.poll() is None:
            tree = [root, *root.children(recursive=True)]
            rss = 0
            for child in tree:
                try: rss += child.memory_info().rss
                except psutil.NoSuchProcess: pass
            peak = max(peak, rss)
            active = folder / "active-stage.json"
            if active.exists():
                name = json.loads(active.read_text())["name"]
                peaks[name] = max(peaks.get(name, 0), rss)
            if time.perf_counter() - started > timeout: reason = "wall_timeout"
            if rss > memory_bytes: reason = "tree_rss_limit"
            if reason:
                for child in reversed(tree):
                    try: child.kill()
                    except psutil.NoSuchProcess: pass
                break
            time.sleep(.02)
        process.wait()
    path = folder / f"{worker}.json"
    result = json.loads(path.read_text()) if path.exists() else {"stages": [], "status": "failed"}
    result.update(process_seconds=time.perf_counter()-started, peak_tree_rss_bytes=peak,
                  returncode=process.returncode, supervisor_stop=reason)
    if process.returncode or reason: result["status"] = "failed"
    for row in result["stages"]:
        row["peak_tree_rss_bytes"] = peaks.get(row["name"])
        if row["status"] == "running": row["status"] = "interrupted"
    write_json(path, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--boundary-package", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--output-directory", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=180.)
    parser.add_argument("--memory-gib", type=float, default=2.5)
    parser.add_argument("--worker", choices=("gui", "reopen"))
    args = parser.parse_args()
    folder = args.output_directory.resolve()
    if args.worker:
        stages = Stages(folder, args.worker)
        try:
            (gui if args.worker == "gui" else reopen)(folder, json.loads((folder / "config.json").read_text()), stages)
            stages.result["status"] = "passed"
        except BaseException as error:
            stages.result.update(status="failed", error=str(error), traceback=traceback.format_exc())
        stages.save()
        return 0 if stages.result["status"] == "passed" else 1
    if not args.boundary_package or not args.candidate: parser.error("Both saved input paths are required.")
    folder.mkdir(parents=True, exist_ok=False)
    boundary = args.boundary_package.resolve()
    if boundary.is_file(): boundary = boundary.parent
    config = {"boundary": str(boundary), "candidate": str(args.candidate.resolve()), "meshing_performed": False}
    write_json(folder / "config.json", config)
    before = source_identity()
    result = {"scope": "Real Mesh menu/file pickers, unchanged saved candidate, VTK, whole adoption, Undo/Redo, project and portable bundle reopen, RAD readback. No meshing or solver execution; Linux offscreen Qt, not Windows.",
              "config": config, "per_worker_wall_limit": args.timeout, "tree_rss_limit_bytes": int(args.memory_gib*1024**3),
              "versions": {name: importlib.metadata.version(name) for name in ("numpy", "PySide6", "vtk", "gmsh")},
              "source_files_before": before, "workers": []}
    for worker in ("gui", "reopen"):
        observed = supervise(folder, worker, args.timeout, result["tree_rss_limit_bytes"])
        result["workers"].append(observed)
        write_json(folder / "result.json", result)
        if observed["status"] != "passed": break
    result["changed_product_files"] = [p for p, value in source_identity().items() if before.get(p) != value]
    result["status"] = "passed" if len(result["workers"]) == 2 and all(w["status"] == "passed" for w in result["workers"]) else "failed"
    write_json(folder / "result.json", result)
    print(json.dumps({"status": result["status"], "output": str(folder), "source_stable": not result["changed_product_files"]}))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
