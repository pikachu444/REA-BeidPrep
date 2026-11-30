import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QThreadPool
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import adopt_generated_mesh
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_fibre import FibreDialog

pytestmark = pytest.mark.usefixtures("qt_widgets")


def fixture_session():
    s = PrepSession()
    s.new_document("Fibre workflow", {"mass": "Mg", "length": "mm", "time": "s"})
    m = s.create_material("Original", 1.2e-9, 2800, 0.35)["card_id"]
    p = s.create_solid_property("Solid")["card_id"]
    adopted = adopt_generated_mesh(
        s,
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 1]],
        {"tetra": [[0, 1, 2, 3], [1, 2, 3, 4]]},
        length_unit="mm",
        material_id=m,
        property_id=p,
    )
    return s, adopted["part_id"]


def files(tmp_path, session):
    view = session.mesh_view()
    lines = ["25 0 0 1", "Independent synthetic validation mesh"]
    for nid, p in zip(view["node_ids"], view["points"]):
        lines.extend([f"1 {nid} 0 2", " ".join(map(str, p)), "1G 6 0 0 000000"])
    for c in view["cells"]:
        lines.extend(
            [f"2 {c['id']} 5 2", "4 0 1 0 0 0 0", " ".join(map(str, c["nodes"]))]
        )
    lines.append("99 0 0 0")
    pat = tmp_path / "mesh.pat"
    pat.write_text("\n".join(lines))
    xml = tmp_path / "orientation.xml"
    xml.write_text(
        '<MoldflowXMLDocument><Dataset Name="Orientation" ID="4009"><DataType>ELDT</DataType><NumberOfComponents>6</NumberOfComponents><Block>'
        + "".join(
            f'<ElementData ID="{c["id"]}"><DeptValues>0.73 0.24 0.03 0 0 0</DeptValues></ElementData>'
            for c in view["cells"]
        )
        + "</Block></Dataset></MoldflowXMLDocument>"
    )
    return pat, xml


def prepare(dialog, part, material, pat, xml):
    dialog.part.setCurrentIndex(dialog.part.findData(part))
    assert dialog.select_part() is not None
    dialog.set_material(material)
    dialog.pat_path.setText(str(pat))
    dialog.xml_path.setText(str(xml))
    dialog.pat_unit.setCurrentIndex(dialog.pat_unit.findData("mm"))


def test_real_qt_mapping_project_archive_export_and_reopen(
    tmp_path, fibre_material, qt_widgets
):
    s, part = fixture_session()
    pat, xml = files(tmp_path, s)
    host = MainWindow(s, enable_viewport=False)
    d = FibreDialog(host, enable_preview=False, library_directory=tmp_path / "library")
    assert not d.tabs.isTabEnabled(2) and not d.export_button.isEnabled()
    prepare(d, part, fibre_material, pat, xml)
    before = [r.render() for r in s._deck_resources()]
    mapping = d.map_sync()
    assert mapping.status.tolist() == ["accepted", "accepted"]
    assert d.mapping_table.model().rowCount() == 2
    assert d.tabs.currentIndex() == 3 and d.export_button.isEnabled()
    result = d.save_project_state()
    assert result is not None, d.status.text()
    assert [r.render() for r in s._deck_resources()] == before
    project = tmp_path / "fibre.caeprep"
    s.save_project(project)
    exported = d.export_to(tmp_path / "result" / "fibre_0000.rad")
    assert exported["elements"] == 2
    reopened = PrepSession()
    reopened.open_project(project)
    host2 = MainWindow(reopened, enable_viewport=False)
    restored = FibreDialog(
        host2, enable_preview=False, library_directory=tmp_path / "library"
    )
    assert restored.mapping is not None and restored.material is not None
    assert restored.mapping.status.tolist() == ["accepted", "accepted"]
    assert restored.pat_unit.currentData() == "mm" and restored.pat_path.text()
    assert restored.map_sync().status.tolist() == ["accepted", "accepted"]
    assert restored.export_to(tmp_path / "second" / "fibre_0000.rad")["elements"] == 2
    d.close()
    restored.close()
    host._allow_close = True
    host2._allow_close = True
    host.close()
    host2.close()


def test_actual_vtk_fibre_lines_and_cancelled_async_result(
    tmp_path, fibre_material, qt_widgets
):
    s, part = fixture_session()
    pat, xml = files(tmp_path, s)
    host = MainWindow(s, enable_viewport=False)
    d = FibreDialog(host, enable_preview=True, library_directory=tmp_path / "library")
    prepare(d, part, fibre_material, pat, xml)
    d.resize(1200, 800)
    d.show()
    QApplication.processEvents()
    d.map_sync()
    QApplication.processEvents()
    assert d.preview.renderer.GetActors().GetNumberOfItems() == 2
    assert d.grab().width() > 1000
    d.line_scale.setValue(3)
    QApplication.processEvents()
    assert d.preview.renderer.GetActors().GetNumberOfItems() == 2
    d.map_async()
    d.cancel()
    QThreadPool.globalInstance().waitForDone(30000)
    QApplication.processEvents()
    assert d.mapping is None
    d.close()
    host._allow_close = True
    host.close()


def test_real_qt_design_check_and_busy_model_gate(tmp_path, fibre_material, qt_widgets):
    s, part = fixture_session()
    pat, xml = files(tmp_path, s)
    host = MainWindow(s, enable_viewport=False)
    d = FibreDialog(host, enable_preview=False, library_directory=tmp_path / "library")
    prepare(d, part, fibre_material, pat, xml)
    d.map_sync()
    nodes = d.mesh.node_ids
    d.check_constraints.setPlainText("\n".join(f"{n} 1 1 1" for n in nodes[:4]))
    d.check_loads.setPlainText(f"{nodes[4]} 0.01 0 0")
    d.design_check()
    assert QThreadPool.globalInstance().waitForDone(30000)
    QApplication.processEvents()
    assert d.check_result.status == "converged", d.status.text()
    assert (
        len(d.check_result.steps) == 10
        and "maximum displacement" in d.check_summary.text()
    )
    d.external_design_check()
    assert "unit system" in d.status.text()
    host._busy = True
    with pytest.raises(ValueError, match="active model"):
        d.export_to(tmp_path / "busy.rad")
    host._busy = False
    s.new_document("Changed document", {"mass": "Mg", "length": "mm", "time": "s"})
    with pytest.raises(ValueError, match="open model changed"):
        d.export_to(tmp_path / "stale.rad")
    assert not (tmp_path / "stale.rad").exists()
    d.close()
    host._allow_close = True
    host.close()


def test_loaded_optional_curve_can_be_removed(tmp_path, fibre_material, qt_widgets):
    from dataclasses import replace

    s, part = fixture_session()
    host = MainWindow(s, enable_viewport=False)
    d = FibreDialog(host, enable_preview=False, library_directory=tmp_path / "library")
    request = replace(
        fibre_material.request,
        curves={
            0: fibre_material.request.curves[0],
            90: fibre_material.request.curves[0],
        },
    )
    d._populate_material(request)
    assert set(d.request().curves) == {0, 90}
    d.curve_enabled[90].setChecked(False)
    assert set(d.request().curves) == {0}
    d.close()
    host._allow_close = True
    host.close()


def test_material_edit_invalidates_and_library_replace_is_explicit(
    tmp_path, fibre_material, qt_widgets
):
    s, part = fixture_session()
    host = MainWindow(s, enable_viewport=False)
    d = FibreDialog(host, enable_preview=False, library_directory=tmp_path / "library")
    d.part.setCurrentIndex(d.part.findData(part))
    d.select_part()
    d.set_material(fibre_material)
    d.save_library()
    identity = d.material_reference["id"]
    assert d.material_reference["revision"] == 1
    d.material_name.setText("Edited material")
    assert d.material is None and not d.export_button.isEnabled()
    d.calibrate_sync()
    d.save_library()
    assert (
        d.material_reference["id"] == identity and d.material_reference["revision"] == 2
    )
    loaded, _ = d.library.load(identity)
    assert loaded.request.name == "Edited material"
    d.close()
    host._allow_close = True
    host.close()
