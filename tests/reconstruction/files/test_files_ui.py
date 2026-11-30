import json, time, zipfile
from pathlib import Path
import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox
from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_files import (
    install_files_actions,
    AppendDialog,
    ConversionDialog,
    UnitDialog,
)
from caelab_prep.reconstruction.files.project import stage_beid

pytestmark = pytest.mark.usefixtures("qt_widgets")
FIXTURES = Path(__file__).parent / "fixtures"


def finish(host, app):
    limit = time.monotonic() + 10
    while host._busy and time.monotonic() < limit:
        app.processEvents()
        QTest.qWait(10)
    app.processEvents()
    assert not host._busy
    assert host.operation_state.status == "succeeded", host.operation_state


def test_actual_qt_open_beid_ctrl_s_and_reopen_original_format(tmp_path, qt_widgets):
    path = tmp_path / "working.beid"
    path.write_bytes((FIXTURES / "independent-raw-original-writer.beid").read_bytes())
    host = MainWindow(enable_viewport=False)
    controller = install_files_actions(host)
    controller.open_beid(path)
    finish(host, qt_widgets)
    assert host._project_path == path and host.session.document.save_state.path == str(
        path
    )
    host.session.create_material("Working edit", 1e-9, 1000, 0.3)
    host.refresh_document()
    host.save_action.trigger()
    finish(host, qt_widgets)
    with zipfile.ZipFile(path) as archive:
        assert (
            "project.json" in archive.namelist()
            and "manifest.json" not in archive.namelist()
        )
    assert any(
        c["keyword"].startswith("/MAT/LAW1") for c in stage_beid(path).list_cards()
    )
    assert not host.session.document.dirty and host._project_path == path


def test_dirty_open_cancel_and_append_preview_apply_undo(
    tmp_path, qt_widgets, monkeypatch
):
    from test_append import make_model

    source = make_model("Source")
    path = tmp_path / "incoming.rad"
    source.export_rad(path)
    host = MainWindow(make_model("Host"), enable_viewport=False)
    controller = install_files_actions(host)
    before = host.session.document.id, host.session.document.tokens()
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Cancel
    )
    controller.open_beid(FIXTURES / "independent-raw-original-writer.beid")
    assert (
        host.session.document.id,
        host.session.document.tokens(),
    ) == before and not host._busy
    dialog = controller.append(path)
    assert isinstance(dialog, AppendDialog)
    dialog.preview()
    assert dialog.apply.isEnabled() and dialog.plan.offset == 20
    assert host.session.document.tokens() == before[1]
    dialog.commit()
    assert len(host.session.mesh_view()["cells"]) == 2
    host.session.undo()
    assert host.session.document.tokens() == before[1]


def test_actual_conversion_review_partial_gate_and_unit_dialog(tmp_path, qt_widgets):
    reference = json.loads(
        (FIXTURES / "independent-dyna-original-results.json").read_text()
    )["cases"][0]
    source = tmp_path / "partial.k"
    source.write_text(reference["input"].replace("*END", "*UNSUPPORTED\n1,2\n*END"))
    host = MainWindow(enable_viewport=False)
    controller = install_files_actions(host)
    controller.import_dyna(source)
    finish(host, qt_widgets)
    dialog = next(d for d in controller.dialogs if isinstance(d, ConversionDialog))
    assert not dialog.convert.isEnabled() and host.session.document is None
    dialog.partial.setChecked(True)
    dialog.commit()
    finish(host, qt_widgets)
    assert host._project_path is None and source.with_suffix(".rad").exists()
    unit = next(d for d in controller.dialogs if isinstance(d, UnitDialog))
    assert not unit.confirm.isEnabled()
    for key, value in {"mass": "Mg", "length": "mm", "time": "s"}.items():
        unit.fields[key].setCurrentIndex(unit.fields[key].findData(value))
    unit.accept()
    assert host.session.document.resources[host.session._root_id].unit_context()[
        "global"
    ] == {"mass": "Mg", "length": "mm", "time": "s"}


def test_export_review_needs_acknowledgement_and_rejects_stale(tmp_path):
    s = PrepSession()
    s.new_document("Missing definition", {"mass": "Mg", "length": "mm", "time": "s"})
    from caelab_prep.reconstruction.adoption import append_generated_cards

    append_generated_cards(s, ["/GRNOD/NODE/1\nDangling group\n       999\n"])
    host = MainWindow(s, enable_viewport=False)
    controller = install_files_actions(host)
    target = tmp_path / "review.rad"
    dialog = controller.review_export(target)
    assert dialog.needs_ack and not dialog.export.isEnabled()
    dialog.acknowledge.setChecked(True)
    assert dialog.export.isEnabled()
    s.create_material("Changed", 1e-9, 1000, 0.3)
    dialog.commit()
    assert "model changed" in dialog.status.text() and not target.exists()


def test_background_native_import_keeps_qt_event_loop_responsive_and_clears_project_path(
    tmp_path, qt_widgets
):
    from PySide6.QtCore import QTimer

    count = 20000
    path = tmp_path / "larger.rad"
    path.write_text(
        "/BEGIN\nIndependent larger file\n      2024\n                  Mg                  mm                   s\n                  Mg                  mm                   s\n/NODE\n"
        + "".join(
            f"{i:10d}{float(i):20g}{0.:20g}{0.:20g}\n" for i in range(1, count + 1)
        )
        + "/END\n"
    )
    s = PrepSession()
    s.new_document("Old project", {"mass": "Mg", "length": "mm", "time": "s"})
    s.save_project(tmp_path / "old.caeprep")
    host = MainWindow(s, enable_viewport=False)
    controller = install_files_actions(host)
    reports = []
    ticks = []
    controller.nativeProgress.connect(reports.append)
    timer = QTimer()
    timer.setInterval(1)
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start()
    host.open_rad_file(path)
    finish(host, qt_widgets)
    timer.stop()
    assert len(ticks) > 1 and {"reading", "parsing", "loaded"} <= {
        r["phase"] for r in reports
    }
    assert (
        len(s.mesh_view()["node_ids"]) == count and controller.native_progress is None
    )
    assert host._source_path == path and host._project_path is None
