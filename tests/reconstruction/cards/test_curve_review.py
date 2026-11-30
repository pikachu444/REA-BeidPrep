"""Independent regressions from the native-card review of the curve editor."""
from io import BytesIO
from zipfile import ZipFile
import xml.etree.ElementTree as ET

import pytest
from PySide6.QtWidgets import QMainWindow

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.curves import CurveError, read_excel_xy
from caelab_prep.ui.reconstruction_curves import FunctionCurveDialog


pytestmark = pytest.mark.usefixtures("qt_widgets")


def host_with_curve(identifier=1):
    host = QMainWindow(); host.session = PrepSession()
    host.session.new_document("Curve review", {"mass": "kg", "length": "mm", "time": "ms"})
    host.refresh_document = lambda **kwargs: None
    identity = host.session.create_curve("Review", [(0., 0.), (1., 2.)], native_id=identifier)["card_id"]
    return host, identity


def test_large_native_function_identity_load_done_never_clamps():
    host, identity = host_with_curve(9000000001)
    before = host.session.document.tokens()
    dialog = FunctionCurveDialog(host, identity)
    assert dialog.native_id.value() == 9000000001
    assert dialog.finish() is not None
    assert host.session.document.tokens() == before
    assert host.session.card_text(identity).startswith("/FUNCT/9000000001\n")
    dialog.close(); host.close()


def test_duplicate_function_id_with_unit_suffix_and_leading_zeros_rejected():
    host, identity = host_with_curve()
    resource = host.session._model_resource(None)
    state, other = resource.inserted_state("/FUNCT/00017/4\nExisting function\n" + f"{0.:20g}{0.:20g}\n{1.:20g}{1.:20g}\n")
    host.session.dispatcher.execute(resource.id, state, "Review fixture", object_ids=(other,), kind="structure")
    dialog = FunctionCurveDialog(host, identity)
    before = host.session.document.tokens(); dialog.native_id.setValue(17)
    assert dialog.finish() is None
    assert "already exists" in dialog.status.text()
    assert host.session.document.tokens() == before
    dialog.close(); host.close()


def formula_workbook(path, *, cached):
    from openpyxl import Workbook
    workbook = Workbook(); sheet = workbook.active; sheet.title = "Cached"
    sheet.append(["=0", "=5"]); sheet.append(["=1", "=6"])
    stream = BytesIO(); workbook.save(stream); workbook.close()
    namespace = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(BytesIO(stream.getvalue())) as original, ZipFile(path, "w") as output:
        for item in original.infolist():
            raw = original.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml" and cached:
                root = ET.fromstring(raw)
                for cell, value in zip(root.findall(".//s:c", namespace), (0, 5, 1, 6)):
                    cell.find("s:v", namespace).text = str(value)
                raw = ET.tostring(root)
            output.writestr(item, raw)


def test_excel_formula_saved_values_are_imported_without_evaluating_formulas(tmp_path):
    path = tmp_path / "cached.xlsx"; formula_workbook(path, cached=True)
    assert read_excel_xy(path, sheet="Cached") == ((0., 5.), (1., 6.))


def test_excel_formula_missing_saved_values_is_not_silently_skipped(tmp_path):
    path = tmp_path / "missing.xlsx"; formula_workbook(path, cached=False)
    with pytest.raises(CurveError, match="saved numeric result"):
        read_excel_xy(path, sheet="Cached", skip_blank_rows=True)
