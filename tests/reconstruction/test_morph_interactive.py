"""Real Qt/VTK interaction, including rendered preview and release/Undo."""
from pathlib import Path
import sys
import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from caelab_prep.ui.main_window import MainWindow
sys.path.insert(0,str(Path(__file__).parents[1]))
from test_node_morph import opened_grid, points

pytestmark = pytest.mark.usefixtures("qt_widgets")


def test_numeric_preview_cancel_commit_undo(tmp_path,qt_widgets):
    s = opened_grid(tmp_path)
    w = MainWindow(s,enable_viewport=False)
    s.select_entity("node",225)
    w.interactive_morph_action.trigger()
    dialog = w.interactive_morph_dialog
    assert dialog.metric.currentData() == "distance"
    assert dialog.fade.value() == 1.25 and dialog.rings.value() == 5
    before = points(s)
    dialog.offsets[2].setValue(2)
    dialog.preview_button.click()
    assert dialog.gesture is not None,dialog.status.text()
    assert points(s) == before
    dialog.cancel_button.click()
    assert dialog.gesture is None and points(s) == before
    dialog.preview_button.click(); dialog.apply_button.click()
    assert points(s)[225][2] == 2
    assert points(s)[226][2] > 0
    s.undo(); assert points(s) == before
    dialog.close()


def test_vtk_mouse_drag_and_escape(tmp_path,qt_widgets):
    s = opened_grid(tmp_path)
    w = MainWindow(s,enable_viewport=True)
    w.resize(1100,800); w.show(); QApplication.processEvents()
    v = w.viewport
    assert v is not None
    v.standard_view("top")
    v._widget.GetRenderWindow().Render()
    s.select_entity("node",225)
    w.interactive_morph_action.trigger(); QApplication.processEvents()
    dialog = w.interactive_morph_dialog
    r = v._renderer; r.SetWorldPoint(*points(s)[225],1); r.WorldToDisplay()
    x,y,_ = r.GetDisplayPoint()
    width,height = v._widget.GetRenderWindow().GetSize()
    click = QPoint(round(x*v._widget.width()/width),round(v._widget.height()-1-y*v._widget.height()/height))
    before = points(s); revision = s.document.revision
    QTest.mousePress(v._widget,Qt.MouseButton.LeftButton,pos=click)
    assert dialog._dragging,dialog.status.text()
    QTest.mouseMove(v._widget,click+QPoint(20,10))
    assert points(s) == before
    assert not np.allclose(v._grid.GetPoint(v._node_index[225]),before[225])
    QTest.mouseRelease(v._widget,Qt.MouseButton.LeftButton,pos=click+QPoint(20,10))
    assert s.document.revision == revision+1
    moved = points(s); assert moved[225] != before[225]
    s.undo(); w.refresh_document(rebuild_viewport=True)
    assert points(s) == before
    r.SetWorldPoint(*before[225],1); r.WorldToDisplay()
    x,y,_=r.GetDisplayPoint()
    click=QPoint(round(x*v._widget.width()/width),round(v._widget.height()-1-y*v._widget.height()/height))
    QTest.mousePress(v._widget,Qt.MouseButton.LeftButton,pos=click)
    QTest.mouseMove(v._widget,click+QPoint(10,10))
    QTest.keyClick(v._widget,Qt.Key.Key_Escape)
    assert dialog.gesture is None and points(s)==before
    np.testing.assert_allclose(v._grid.GetPoint(v._node_index[225]),before[225])
    dialog.close()
