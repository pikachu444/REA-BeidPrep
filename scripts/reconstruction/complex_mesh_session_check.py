"""Measure saved real CAD meshes through the Qt/session/native-file path.

No mesh generation is called. By default the benchmark NPZ is replayed at the CAD
dialog's completed-worker boundary. --through-saved-package instead opens a
relocated legacy Save package through the real menu, button and Qt file picker.
The real adoption button and history actions run in either mode.
The missing ownership metadata is reread from the exact source CAD, then
checked against saved CAD measures. A separate process reopens the project.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


def write_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


class Stages:
    def __init__(self, folder, worker):
        self.folder, self.worker = folder, worker
        self.result = {"worker": worker, "pid": os.getpid(), "stages": [], "status": "running"}

    def save(self):
        write_json(self.folder / f"{self.worker}.json", self.result)

    @contextmanager
    def step(self, name):
        row = {"name": name, "status": "running"}
        self.result["stages"].append(row)
        self.save()
        write_json(self.folder / "active-stage.json", {"name": name, "pid": os.getpid()})
        started = time.perf_counter()
        try:
            yield row
            row["status"] = "passed"
        except BaseException as exc:
            row.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            raise
        finally:
            row["seconds"] = time.perf_counter() - started
            self.save()


def restore_candidate(npz_path, measurement_path, source):
    """Rebuild metadata, never mesh connectivity, from recorded observations."""
    import numpy as np
    from caelab_prep.reconstruction.cad_meshing import CadMesh, _audit
    from caelab_prep.reconstruction.netgen_fill import _runtime
    measurement = json.loads(measurement_path.read_text())
    request = json.loads(measurement_path.with_suffix(".request.json").read_text())
    recorded = json.loads((measurement_path.parent / "run-metadata.json").read_text())
    if measurement["status"] != "generated" or measurement["method"] != "tet":
        raise ValueError("A completed original Tet observation is required.")
    # Recompute the original signature with its original runtime provenance.
    # Current development/runtime identities must not replace that evidence.
    model = request["model"]
    payload = {"source": digest(source), "path": str(Path(model["path"]).resolve()),
               "size_mm": float(model["size_mm"]), "method": "tet",
               "brep_unit": model.get("brep_unit", "mm"), "threads": 1,
               "timeout": measurement["wall_timeout_seconds"],
               "memory_bytes": measurement["tree_rss_limit_bytes"],
               "execution": recorded["execution_context"]}
    signature = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    if signature != measurement["execution_signature"] or signature != request["execution_signature"]:
        raise ValueError("The CAD source does not match the original measured execution signature.")
    python, environment, prefix = _runtime()
    probe = '''import sys,json
sys.path.insert(0,sys.argv[1])
from caelab_prep.reconstruction.cad_mesh_pipeline import CadTopology
t=CadTopology({'path':sys.argv[2],'dimension':3})
print(json.dumps({'face_count':t.face_count,'solid_count':t.solid_count,'cad_bodies':t.cad_bodies,'cad_face_bodies':t.cad_face_bodies,'cad_face_areas':[float(f.mass) for f in t.complete.faces],'cad_body_volumes':[float(s.mass) for s in t.complete.solids]}))'''
    process = subprocess.run([python, "-c", probe, str(ROOT / "src"), str(source)],
                             env=environment, text=True, capture_output=True, check=True, timeout=30)
    topology = json.loads(process.stdout.strip().splitlines()[-1])
    with np.load(npz_path, allow_pickle=False) as saved:
        arrays = {key: saved[key].copy() for key in ("points", "triangles", "face_ids", "tetrahedra",
                  "body_ids", "boundary_edges", "quads", "quad_face_ids")}
        for key in ("cad_face_areas", "cad_body_volumes"):
            if not np.allclose(saved[key], topology[key], rtol=1e-10, atol=1e-8):
                raise ValueError(f"Reread CAD {key} differs from the saved measurement.")
        if any(saved[key].size for key in ("hexahedra", "wedges", "pyramids")):
            raise ValueError("The Tet-only replay cannot omit another volume family.")
    report = dict(topology, dimension=3, selected_face_ids=list(range(topology["face_count"])),
                  source_path=str(source), source_sha256=digest(source), coordinate_unit="mm",
                  netgen_version=measurement["engine"], display_only=False,
                  recovered_from_measurement=str(measurement_path))
    mesh = CadMesh(**arrays, report=report)
    _audit(mesh)
    expected = measurement["metrics"]
    if len(mesh.points) != expected["stored_points"] or len(mesh.tetrahedra) != expected["tetrahedra"]:
        raise ValueError("Stored mesh counts differ from their measurement.")
    return mesh, {"model": model, "measurement_seconds": measurement["seconds"],
                  "original_execution_signature": signature, "source_signature_verified": True,
                  "npz_sha256": digest(npz_path), "measurement_sha256": digest(measurement_path),
                  "source_sha256": report["source_sha256"], "source": str(source),
                  "topology_runtime": {"python": python, "prefix": prefix},
                  "mesh_generated_in_this_check": False, "nodes": len(mesh.points),
                  "tetrahedra": len(mesh.tetrahedra), "boundary_triangles": len(mesh.triangles),
                  "cad_faces": topology["face_count"], "cad_solids": topology["solid_count"]}


def session_snapshot(session):
    from caelab_prep.reconstruction.cad_bindings import model_bindings
    from caelab_prep.application.feature_archives import load_feature
    summary = session.describe()
    raw = [r.render() for r in session._deck_resources()]
    archive = load_feature(session, "cad-mesh-sources")
    sources = ({key: hashlib.sha256(value).hexdigest() for key, value in archive["files"].items()}
               if archive else {})
    return {"nodes": summary["node_count"], "elements": summary["element_count"],
            "card_keywords": dict(Counter(card["keyword"] for card in session.list_cards())),
            "native_content_sha256": hashlib.sha256(b"".join(sorted(raw))).hexdigest(),
            "cad_bindings": model_bindings(session), "archived_assets": sources}


def verify_mesh(session, mesh, parts):
    import numpy as np
    from caelab_prep.radioss.modeling import real
    view = session.mesh_view()
    expected_points = np.array([[float(real(float(x))) for x in point] for point in mesh.points])
    if not np.array_equal(view["node_ids"], np.arange(1, len(mesh.points) + 1)):
        raise ValueError("Node identities changed or nodes were omitted.")
    if not np.array_equal(view["points"], expected_points):
        raise ValueError("Native coordinates differ from the declared field serialization.")
    if len(view["cells"]) != len(mesh.tetrahedra) or any(cell["type"] != "tetra" for cell in view["cells"]):
        raise ValueError("Tet connectivity changed or elements were omitted.")
    bodies = sorted(set(map(int, mesh.body_ids)))
    if len(bodies) != len(parts):
        raise ValueError("A CAD body was omitted or duplicated during adoption.")
    actual = {}
    for cell in view["cells"]:
        actual.setdefault(cell["part_id"], []).append(cell["nodes"])
    ownership = []
    for body, part in zip(bodies, parts):
        expected = mesh.tetrahedra[mesh.body_ids == body] + 1
        if not np.array_equal(actual.pop(part["part_id"], []), expected):
            raise ValueError(f"CAD body {body} connectivity or native part ownership changed.")
        ownership.append({"cad_body": body, "native_part": part["part_id"], "tetrahedra": len(expected)})
    if actual:
        raise ValueError("Unexpected native parts were introduced.")
    return {"every_node_verified": True, "every_tet_connectivity_verified": True,
            "maximum_native_rounding_mm": float(np.max(np.abs(expected_points - mesh.points))),
            "body_to_part": ownership}


def verify_rebound_sources(actual, expected):
    checked = 0
    rebound = 0
    for current, previous in zip(actual["cad_bindings"], expected["cad_bindings"]):
        if "shape_path" not in current and "shape_path" not in previous:
            continue
        path = Path(current.get("shape_path", ""))
        if not path.is_file() or digest(path) != current["shape_sha256"]:
            raise ValueError("Reopened CAD source bytes do not match their preserved source identity.")
        checked += 1
        rebound += current.get("shape_path") != previous.get("shape_path")
    return {"verified_source_bindings": checked, "rebound_source_paths": rebound}


def verify_project_reopen(actual, expected):
    def portable(snapshot):
        return dict(snapshot, cad_bindings=[{k: v for k, v in binding.items() if k != "shape_path"}
                                           for binding in snapshot["cad_bindings"]])
    if portable(actual) != portable(expected):
        raise ValueError("Fresh-process reopen changed mesh, cards, binding or archived source bytes.")
    return verify_rebound_sources(actual, expected)


def verify_native_readback(actual, expected):
    # Importing a native deck creates a new document/resource namespace. CAD
    # source/body/face references and all physical native records must persist.
    for key in ("nodes", "elements", "card_keywords", "native_content_sha256"):
        if actual[key] != expected[key]:
            raise ValueError(f"Native export readback changed {key}.")
    def bindings(snapshot):
        return [{k: v for k, v in binding.items() if k not in {"resource_id", "shape_path"}}
                for binding in snapshot["cad_bindings"]]
    if bindings(actual) != bindings(expected):
        raise ValueError("Native export readback changed CAD binding content.")
    # A native analysis deck retains mesh/ownership and CAD identity comments,
    # not the project's embedded CAD assets. Source-byte recovery is checked
    # on .caeprep reopening; a standalone RAD file need not carry those assets.


def capture(widget, viewport, target, application):
    widget.show()
    application.processEvents()
    if viewport is not None:
        viewport.render()
        application.processEvents()
        if viewport._render_failed or viewport._grid.GetNumberOfCells() == 0:
            raise RuntimeError("VTK did not retain and render the complete mesh.")
    if not widget.grab().save(str(target)):
        raise RuntimeError("Qt screenshot could not be saved.")


def relocated_legacy_package(folder, mesh):
    """Reproduce the old Save layout without modifying any benchmark input."""
    from dataclasses import fields
    source = Path(mesh.report["source_path"])
    former_input = folder / "former-input"
    former_input.mkdir()
    old_source = former_input / source.name
    shutil.copyfile(source, old_source)
    package = folder / "former-package"
    package.mkdir()
    arrays = {field.name: getattr(mesh, field.name) for field in fields(mesh) if field.name != "report"}
    import numpy as np
    np.savez_compressed(package / "mesh.npz", **arrays)
    shutil.copyfile(old_source, package / ("source" + source.suffix.lower()))
    report = dict(mesh.report, source_path=str(old_source))
    write_json(package / "report.json", report)
    moved = folder / "relocated-package"
    package.rename(moved)
    shutil.rmtree(former_input)
    return moved / "report.json", {"former_source_absent": not old_source.exists(),
                                   "former_package_absent": not package.exists(),
                                   "packaged_source_sha256": digest(moved / ("source" + source.suffix.lower())),
                                   "request_options": "Legacy package: not recorded; defaults are not measured settings."}


def open_package_through_ui(window, path, folder, app):
    """Use the production action and a real, visible Qt file dialog."""
    from PySide6.QtCore import QEventLoop, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog, QLineEdit
    window.reconstruction_cad_meshing_action.trigger()
    app.processEvents()
    dialog = window.reconstruction_cad_mesh_dialog
    selected = {"accepted": False}
    deadline = time.monotonic() + 10
    initialized_picker = None

    def accepted():
        selected["accepted"] = True

    def choose():
        nonlocal initialized_picker
        picker = app.activeModalWidget()
        if time.monotonic() >= deadline:
            selected["error"] = "The real Qt file picker did not accept the saved package."
            if picker is not None:
                picker.reject()
            return
        if isinstance(picker, QFileDialog) and picker is not initialized_picker:
            initialized_picker = picker
            picker.accepted.connect(accepted)
            picker.setDirectory(str(path.parent))
            # QFileSystemModel loads the directory asynchronously. Selecting
            # before that update can clear the filename and leave a modal open.
            QTimer.singleShot(50, choose)
        elif isinstance(picker, QFileDialog):
            filename = picker.findChild(QLineEdit, "fileNameEdit")
            if filename is None:
                selected["error"] = "The Qt file picker has no filename field."
                picker.reject()
                return
            QTest.mouseClick(filename, Qt.MouseButton.LeftButton)
            filename.selectAll()
            QTest.keyClicks(filename, str(path))
            selected["screenshot_saved"] = picker.grab().save(str(folder / "file-picker.png"))
            picker.accept()
            if not selected["accepted"]:
                QTimer.singleShot(20, choose)
        else:
            QTimer.singleShot(20, choose)

    QTimer.singleShot(20, choose)
    QTest.mouseClick(dialog.open_button, Qt.MouseButton.LeftButton)
    if dialog.task is not None:
        # Use the application's event-loop behavior. Repeated QTest.qWait can
        # starve the Python worker of the GIL and inflate a large-file timing.
        loop = QEventLoop()
        poll = QTimer()
        poll.timeout.connect(lambda: loop.quit() if dialog.task is None else None)
        limit = QTimer()
        limit.setSingleShot(True)
        limit.timeout.connect(loop.quit)
        poll.start(20)
        limit.start(90000)
        loop.exec()
        poll.stop()
        limit.stop()
    if not selected["accepted"] or not selected.get("screenshot_saved"):
        raise RuntimeError(selected.get("error", "The actual file selection was not observed."))
    if dialog.task is not None or dialog.mesh is None:
        raise RuntimeError(dialog.status.text())
    return dialog, selected


def gui_worker(folder, config, stages):
    with stages.step("recover_saved_candidate") as row:
        mesh, provenance = restore_candidate(Path(config["npz"]), Path(config["measurement"]), Path(config["source"]))
        row["provenance"] = provenance
        write_json(folder / "source-provenance.json", provenance)
    if config.get("through_saved_package"):
        with stages.step("prepare_relocated_legacy_package") as row:
            package, relocation = relocated_legacy_package(folder, mesh)
            row.update(relocation)
    with stages.step("gui_startup"):
        from PySide6.QtCore import Qt, QSettings
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from caelab_prep.application import PrepSession
        from caelab_prep.ui.main_window import MainWindow
        from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
        if config.get("through_saved_package"):
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
        app = QApplication([])
        session = PrepSession()
        session.new_document(provenance["model"]["id"] + " session check", {"mass": "Mg", "length": "mm", "time": "s"})
        material = session.create_material("Preserved steel", 7.8e-9, 210000, .3)["card_id"]
        prop = session.create_solid_property("Preserved solid")["card_id"]
        window = MainWindow(session=session, settings=QSettings(str(folder / "gui.ini"), QSettings.IniFormat),
                            theme_mode="light", ui_language="en")
        window.resize(1440, 960)
        window.show()
        app.processEvents()
        before = session_snapshot(session)
    with stages.step("gui_candidate_preview") as row:
        if config.get("through_saved_package"):
            import numpy as np
            from dataclasses import fields
            dialog, selection = open_package_through_ui(window, package, folder, app)
            for field in fields(mesh):
                if field.name != "report" and not np.array_equal(getattr(mesh, field.name), getattr(dialog.mesh, field.name)):
                    raise ValueError(f"Opening the saved package changed {field.name}.")
            for name in ("dimension", "coordinate_unit", "face_count", "solid_count", "selected_face_ids",
                         "cad_bodies", "cad_face_bodies", "cad_face_areas", "cad_body_volumes",
                         "source_sha256", "thickness_mapping", "edge_count"):
                if dialog.mesh.report.get(name) != mesh.report.get(name):
                    raise ValueError(f"Opening the saved package changed CAD metadata: {name}.")
            restored_source = Path(dialog.mesh.report["source_path"])
            if restored_source.parent != package.parent or not restored_source.is_file():
                raise ValueError("Recovered CAD source was not rebound to the relocated package.")
            row.update(file_picker=selection, restored_source=str(restored_source), all_saved_arrays_unchanged=True,
                       cad_ownership_and_measures_unchanged=True,
                       completion_callback_injected=False)
        else:
            dialog = CadMeshingDialog(window, source=config["source"], enable_preview=True)
            dialog.dimension.setCurrentIndex(dialog.dimension.findData(3))
            dialog.size.setValue(provenance["model"]["size_mm"])
            dialog.structured.setChecked(False)
            dialog.stamp = dialog._stamp()
            # Historical mode: replay only the worker-completion boundary.
            dialog.cancel_event.clear()
            dialog._finished(mesh, None)
            if dialog.mesh is not mesh:
                raise RuntimeError(dialog.status.text())
        for index in range(dialog.regions.rowCount()):
            for column, identity in ((2, material), (3, prop)):
                combo = dialog.regions.cellWidget(index, column)
                combo.setCurrentIndex(combo.findData(identity))
        capture(dialog, dialog.viewport, folder / "candidate.png", app)
        row["vtk_cells"] = dialog.viewport._grid.GetNumberOfCells()
        row["adopt_button_enabled"] = dialog.adopt_button.isEnabled()
        if not row["adopt_button_enabled"]:
            raise RuntimeError("Actual GUI adoption button remained disabled.")
    adopted = []
    dialog.adopted.connect(adopted.append)
    with stages.step("gui_adopt") as row:
        QTest.mouseClick(dialog.adopt_button, Qt.MouseButton.LeftButton)
        app.processEvents()
        if len(adopted) != 1:
            raise RuntimeError(dialog.status.text())
        row["snapshot"] = session_snapshot(session)
        row["verification"] = verify_mesh(session, mesh, adopted[0]["parts"])
        after = row["snapshot"]
        dialog.close()
        capture(window, window.viewport, folder / "adopted.png", app)
    with stages.step("gui_undo") as row:
        window.undo_action.trigger()
        app.processEvents()
        row["snapshot"] = session_snapshot(session)
        if row["snapshot"] != before:
            raise ValueError("Undo did not restore the complete pre-adoption cards and assets.")
    with stages.step("gui_redo") as row:
        window.redo_action.trigger()
        app.processEvents()
        row["snapshot"] = session_snapshot(session)
        if row["snapshot"] != after:
            raise ValueError("Redo did not restore the complete adopted cards and assets.")
    with stages.step("save_project") as row:
        path = folder / (config.get("artifact_stem", "v6-engine") + ".caeprep")
        session.save_project(str(path))
        row.update(path=str(path), bytes=path.stat().st_size, sha256=digest(path))
        write_json(folder / "expected-session.json", after)
    if config.get("through_saved_package"):
        with stages.step("remove_external_package_before_reopen") as row:
            archived = Path(shutil.make_archive(str(folder / "legacy-package-for-replay"), "zip", package.parent))
            shutil.rmtree(package.parent)
            row.update(package_directory_absent=not package.parent.exists(),
                       replay_archive=str(archived), replay_archive_bytes=archived.stat().st_size)
    with stages.step("gui_shutdown"):
        window._allow_close = True
        window.close()
        app.processEvents()


def reopen_worker(folder, config, stages):
    from caelab_prep.application import PrepSession
    expected = json.loads((folder / "expected-session.json").read_text())
    with stages.step("fresh_process_open_project") as row:
        session = PrepSession()
        session.open_project(str(folder / (config.get("artifact_stem", "v6-engine") + ".caeprep")))
        row["snapshot"] = session_snapshot(session)
        row["source_recovery"] = verify_project_reopen(row["snapshot"], expected)
    with stages.step("fresh_process_gui_render") as row:
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from caelab_prep.ui.main_window import MainWindow
        app = QApplication([])
        window = MainWindow(session=session, settings=QSettings(str(folder / "reopen.ini"), QSettings.IniFormat),
                            theme_mode="light", ui_language="en")
        window.showNormal()
        window.resize(1440, 960)
        app.processEvents()
        window.fit_action.trigger()
        capture(window, window.viewport, folder / "reopened.png", app)
        row["vtk_cells"] = window.viewport._grid.GetNumberOfCells()
        row["fit_action_used"] = True
    with stages.step("native_export") as row:
        target = folder / "export" / (config.get("artifact_stem", "v6-engine") + "_0000.rad")
        row["export"] = session.export_rad(str(target))
        row["files"] = [{"name": str(path), "bytes": Path(path).stat().st_size, "sha256": digest(path)}
                        for path in row["export"]["files"]]
    with stages.step("native_export_readback") as row:
        readback = PrepSession()
        readback.open_rad(str(target))
        actual = session_snapshot(readback)
        row["snapshot"] = actual
        verify_native_readback(actual, expected)
        row["resource_namespace"] = "New import resource IDs are allowed; physical CAD/native values were compared."
    window._allow_close = True
    window.close()
    app.processEvents()


def worker_main(folder, worker):
    config = json.loads((folder / "config.json").read_text())
    stages = Stages(folder, worker)
    try:
        (gui_worker if worker == "gui" else reopen_worker)(folder, config, stages)
        stages.result["status"] = "passed"
    except BaseException as exc:
        stages.result.update(status="failed", error=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc())
    stages.save()
    return 0 if stages.result["status"] == "passed" else 1


def source_identity():
    files = [Path(__file__), *list((ROOT / "src/caelab_prep").rglob("*.py"))]
    return {str(path.relative_to(ROOT)): digest(path) for path in sorted(files)}


def supervise(folder, worker, *, timeout, memory_bytes):
    import psutil
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               MKL_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1", PYTHONFAULTHANDLER="1")
    command = [sys.executable, str(Path(__file__).resolve()), "--worker", worker, "--output-directory", str(folder)]
    peaks, samples, peak, reason = {}, {}, 0, None
    (folder / "active-stage.json").unlink(missing_ok=True)
    started = time.perf_counter()
    with (folder / f"{worker}.log").open("w") as log:
        process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        root = psutil.Process(process.pid)
        while process.poll() is None:
            try:
                tree = [root, *root.children(recursive=True)]
                rss = 0
                for child in tree:
                    try:
                        rss += child.memory_info().rss
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                peak = max(peak, rss)
                active = folder / "active-stage.json"
                stage = json.loads(active.read_text())["name"] if active.exists() else "worker_startup"
                peaks[stage] = max(peaks.get(stage, 0), rss)
                samples[stage] = samples.get(stage, 0) + 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            if time.perf_counter() - started > timeout:
                reason = "wall_timeout"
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
    result_path = folder / f"{worker}.json"
    result = json.loads(result_path.read_text()) if result_path.exists() else {"worker": worker, "stages": []}
    result.update(returncode=process.returncode, process_seconds=time.perf_counter() - started,
                  peak_tree_rss_bytes=peak, supervisor_stop=reason)
    if reason or process.returncode:
        result["status"] = "failed"
    for row in result["stages"]:
        if row["status"] == "running":
            row.update(status="interrupted", seconds=None,
                       error=reason or f"Worker exited {process.returncode} before this stage completed.")
        row.update(peak_tree_rss_bytes=peaks.get(row["name"]), rss_samples=samples.get(row["name"], 0))
    write_json(result_path, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--npz", type=Path)
    parser.add_argument("--measurement", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--through-saved-package", action="store_true", help="Open a relocated legacy Save package through the real product menu and Qt file picker; do not inject a completion result.")
    parser.add_argument("--reopen-from", type=Path, help="Reuse an earlier completed GUI/save batch and measure only fresh-process reopen/export.")
    parser.add_argument("--output-directory", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--memory-gib", type=float, default=2.5)
    parser.add_argument("--worker", choices=("gui", "reopen"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = args.output_directory.resolve()
    if args.worker:
        return worker_main(folder, args.worker)
    if args.npz is None and args.reopen_from is None:
        parser.error("--npz or --reopen-from is required")
    if args.timeout <= 0 or args.memory_gib <= 0:
        parser.error("Limits must be positive")
    folder.mkdir(parents=True, exist_ok=False)
    if args.reopen_from:
        previous = args.reopen_from.resolve()
        prior_gui = json.loads((previous / "gui.json").read_text())
        if prior_gui["status"] != "passed":
            raise ValueError("The earlier GUI/save worker must have completed successfully.")
        config = json.loads((previous / "config.json").read_text())
        project_name = config.get("artifact_stem", "v6-engine") + ".caeprep"
        for name in (project_name, "expected-session.json", "source-provenance.json"):
            shutil.copy2(previous / name, folder / name)
    else:
        measurement = (args.measurement or args.npz.with_suffix(".json")).resolve()
        source = (args.source or Path(json.loads(measurement.read_text())["actual_source_path"])).resolve()
        stem = json.loads(measurement.read_text())["model"]
        if not stem or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in stem):
            raise ValueError("The measurement model ID cannot be used as an artifact name.")
        config = {"npz": str(args.npz.resolve()), "measurement": str(measurement), "source": str(source), "artifact_stem": stem,
                  "through_saved_package": args.through_saved_package}
    write_json(folder / "config.json", config)
    before = source_identity()
    result = {"schema": "caelab-complex-mesh-session-check/1", "started_utc": datetime.now(timezone.utc).isoformat(),
              "input": config, "platform": platform.platform(), "python": sys.version,
              "package_versions": {name: importlib.metadata.version(name) for name in ("numpy", "PySide6", "vtk", "psutil")},
              "wall_limit_seconds_total": args.timeout, "tree_rss_limit_bytes": int(args.memory_gib * 1024**3),
              "rss_sample_interval_seconds": .02, "rss_scope": "Sum of RSS for the dedicated worker and all descendants; shared pages may be counted more than once; short peaks may be missed.",
              "scope": "Saved CAD Tet arrays replayed at completed-worker boundary; real Qt preview/adoption/history, project save, fresh-process reopen, native RAD export/readback. No meshing or solver execution.",
              "source_files_before": before, "workers": []}
    if config.get("through_saved_package"):
        result["scope"] = "Saved CAD Tet arrays and source metadata repackaged in the legacy Save layout; original test input removed and package moved; real menu action, Qt file picker, archive loader, preview/adoption/history, project save, fresh-process reopen and native RAD export/readback. No meshing, solver execution, Windows or native desktop input."
    if args.reopen_from:
        result["scope"] = "Only fresh-process reopening of an earlier completed GUI/save batch, CAD source byte checks, rendering and native RAD export/readback. Menu/file-picker loading, adoption, history and project saving belong to the separately linked prior GUI batch and are not repeated here. No meshing or solver execution."
    workers = ("reopen",) if args.reopen_from else ("gui", "reopen")
    if args.reopen_from:
        result["prior_gui_batch"] = {"path": str(previous), "gui_result_sha256": digest(previous / "gui.json"),
                                     "project_sha256": digest(folder / project_name)}
    started = time.perf_counter()
    for worker in workers:
        remaining = args.timeout - (time.perf_counter() - started)
        if remaining <= 0:
            result["workers"].append({"worker": worker, "status": "not_started", "reason": "wall_timeout"})
            break
        observed = supervise(folder, worker, timeout=remaining, memory_bytes=result["tree_rss_limit_bytes"])
        result["workers"].append(observed)
        write_json(folder / "result.json", result)
        if observed["status"] != "passed":
            break
    result["source_files_changed_during_run"] = [name for name, value in source_identity().items() if before.get(name) != value]
    result["status"] = "passed" if len(result["workers"]) == len(workers) and all(w["status"] == "passed" for w in result["workers"]) else "failed"
    result["measurement_source_stable"] = not result["source_files_changed_during_run"]
    write_json(folder / "result.json", result)
    print(json.dumps({"status": result["status"], "result": str(folder / "result.json"),
                      "source_stable": result["measurement_source_stable"]}))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
