import numpy as np
import pytest
pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint,QPointF,Qt,QTimer
from PySide6.QtGui import QImage,QPainter,QPen,QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QMainWindow,QDialog,QDialogButtonBox
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.cards import CardDocument,CardRegistry
from caelab_prep.reconstruction.curves import curve_points
from caelab_prep.ui.reconstruction_curves import FunctionCurveDialog,ExcelCurveDialog,DigitizerDialog,install_curves_action


@pytest.fixture
def context():
    app=QApplication.instance() or QApplication([]);host=QMainWindow();host.session=PrepSession();host.session.new_document("Functions",{"mass":"kg","length":"mm","time":"ms"});host.refresh_document=lambda **kwargs:None
    host.command_menus={"Model":host.menuBar().addMenu("Model")}
    identity=host.session.create_curve("Force history",[(0,0),(1,4),(2,2)])["card_id"]
    yield app,host,identity
    for d in list(getattr(host,"function_curve_dialogs",[])):d.close()
    host.close();app.processEvents()


def native_points(session,identity):return curve_points(CardDocument(session.card_text(identity),CardRegistry.builtin().get("/FUNCT",2026),2026))


def test_actual_table_clipboard_drag_done_single_undo_and_save_reopen(context,tmp_path):
    app,host,identity=context;s=host.session;before=s.document.tokens();revision=s.document.revision
    d=FunctionCurveDialog(host,identity);d.show();app.processEvents()
    QApplication.clipboard().setText("0\t0\n1\t8\n2\t4")
    d.table.table.setFocus();QTest.keyClick(d.table.table,Qt.Key.Key_V,Qt.KeyboardModifier.ControlModifier);app.processEvents()
    assert d.table.points()==((0,0),(1,8),(2,4)) and s.document.tokens()==before
    QTest.mouseClick(d.table.apply_button,Qt.MouseButton.LeftButton);app.processEvents()
    start=d.plot.data_position(1,8).toPoint();end=d.plot.data_position(1.25,6).toPoint()
    QTest.mousePress(d.plot,Qt.MouseButton.LeftButton,pos=start);QTest.mouseMove(d.plot,end);QTest.mouseRelease(d.plot,Qt.MouseButton.LeftButton,pos=end);app.processEvents()
    moved=d.table.points();assert moved[1][0]==pytest.approx(1.25,abs=.01) and moved[1][1]==pytest.approx(6,abs=.05)
    assert s.document.tokens()==before and s.document.revision==revision
    QTest.mouseClick(d.done_button,Qt.MouseButton.LeftButton);app.processEvents()
    assert d.result is not None and s.document.revision==revision+1
    np.testing.assert_allclose(native_points(s,identity),moved,rtol=1e-14)
    committed=s.card_text(identity);s.undo();assert s.document.tokens()==before;s.redo();assert s.card_text(identity)==committed
    path=tmp_path/"curve.caeprep";s.save_project(path);opened=PrepSession();opened.open_project(path)
    assert opened.card_text(identity)==committed;d.close()


def test_excel_native_dialog_preview_draft_cancel_and_invalid_cells(context,tmp_path):
    from openpyxl import Workbook
    app,host,identity=context;s=host.session;before=s.document.tokens();book=Workbook();sheet=book.active;sheet.title="Signals";sheet.append(["x","y"]);sheet.append([0,10]);sheet.append([1000,30]);path=tmp_path/"measured.xlsx";book.save(path);book.close()
    d=FunctionCurveDialog(host,identity);d.show();app.processEvents();observed=[]
    def operate_excel():
        modal=QApplication.activeModalWidget();assert isinstance(modal,ExcelCurveDialog)
        modal.set_workbook(path);modal.first_row.setValue(2);QTest.mouseClick(modal.preview_button,Qt.MouseButton.LeftButton)
        observed.append(modal.points);QTest.mouseClick(modal.buttons.button(QDialogButtonBox.StandardButton.Ok),Qt.MouseButton.LeftButton)
    QTimer.singleShot(0,operate_excel);QTest.mouseClick(d.excel_button,Qt.MouseButton.LeftButton);app.processEvents()
    assert observed==[((0,10),(1000,30))] and d.table.points()==observed[0] and s.document.tokens()==before
    d.table.table.item(1,1).setText("not numeric");assert d.finish() is None and s.document.tokens()==before
    QTest.mouseClick(d.buttons.button(QDialogButtonBox.StandardButton.Cancel),Qt.MouseButton.LeftButton);assert s.document.tokens()==before


def test_image_calibration_real_view_clicks_zoom_undo_and_done_draft_boundary(context,tmp_path):
    app,host,identity=context;s=host.session;before=s.document.tokens();d=FunctionCurveDialog(host,identity);d.show();app.processEvents()
    image=QImage(600,450,QImage.Format.Format_RGB32);image.fill("white");painter=QPainter(image);painter.setPen(QPen(QColor("black"),2));painter.drawLine(70,380,550,380);painter.drawLine(70,380,70,50);painter.setPen(QPen(QColor("blue"),3));painter.drawPolyline([QPoint(70,380),QPoint(310,215),QPoint(550,50)]);painter.end();path=tmp_path/"plot.png";assert image.save(str(path))
    captured=[]
    def operate_digitizer():
        modal=QApplication.activeModalWidget();assert isinstance(modal,DigitizerDialog);modal.load_image(path);modal.values["X2"].setText("2000");modal.values["Y2"].setText("40");app.processEvents()
        def click(x,y):QTest.mouseClick(modal.canvas.viewport(),Qt.MouseButton.LeftButton,pos=modal.canvas.mapFromScene(QPointF(x,y)));app.processEvents()
        for x,y in ((70,380),(550,380),(70,380),(70,50)):click(x,y)
        modal.canvas.scale(1.25,1.25)
        for x,y in ((70,380),(310,215),(550,50)):click(x,y)
        assert len(modal.pixels)==3;QTest.mouseClick(modal.undo_button,Qt.MouseButton.LeftButton);assert len(modal.pixels)==2;click(550,50)
        captured.append(modal.points);assert s.document.tokens()==before
        QTest.mouseClick(modal.buttons.button(QDialogButtonBox.StandardButton.Ok),Qt.MouseButton.LeftButton)
    QTimer.singleShot(0,operate_digitizer);QTest.mouseClick(d.digitizer_button,Qt.MouseButton.LeftButton);app.processEvents()
    np.testing.assert_allclose(captured[0],[(0,0),(1000,20),(2000,40)],rtol=.005,atol=4)
    assert s.document.tokens()==before and d.table.points()==captured[0]
    QTest.mouseClick(d.done_button,Qt.MouseButton.LeftButton);assert d.result and native_points(s,identity)==pytest.approx(np.array(captured[0]));s.undo();assert s.document.tokens()==before


def test_new_function_action_and_stale_draft_rejection(context):
    app,host,identity=context;action=install_curves_action(host);action.trigger();app.processEvents();d=host.function_curve_dialogs[-1]
    assert d.target.card_id is None;d.accept_points([(0,0),(2,10)]);before=host.session.document.tokens();host.session.create_curve("Another",[(0,0),(1,1)])
    changed=host.session.document.tokens();assert d.finish() is None and host.session.document.tokens()==changed
    d.close();fresh=FunctionCurveDialog(host);fresh.accept_points([(0,0),(2,10)]);previous=host.session.document.tokens();result=fresh.finish();assert result and len(host.session.list_cards())>0
    assert native_points(host.session,result["card_id"])==((0,0),(2,10));host.session.undo();assert host.session.document.tokens()==previous;fresh.close()
