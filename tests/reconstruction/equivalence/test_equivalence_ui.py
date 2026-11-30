from pathlib import Path
import sys
import numpy as np
import pytest
from PySide6.QtCore import QPoint,Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_equivalence import EquivalenceDialog

sys.path.insert(0,str(Path(__file__).parent))
from test_equivalence_session import model


@pytest.fixture
def equivalence_window(tmp_path,qt_widgets):
    session,_=model(tmp_path)
    host=MainWindow(session,enable_viewport=True);host._allow_close=True;host.resize(900,700);host.show()
    host.refresh_document(rebuild_viewport=True);QApplication.processEvents()
    dialog=EquivalenceDialog(host);dialog.show();QApplication.processEvents()
    yield host,dialog
    dialog.close();host.close();QApplication.processEvents()


def test_actual_qt_preview_apply_and_visible_render(equivalence_window):
    host,dialog=equivalence_window
    revision=host.session.document.revision
    dialog.check_all(Qt.Checked)
    candidate=dialog.preview()
    assert candidate and candidate.remap=={4:1} and dialog.apply_button.isEnabled()
    assert host.session.document.revision==revision
    QApplication.processEvents();dialog.preview_view._widget.update();QApplication.processEvents()
    image=dialog.preview_view._widget.grab().toImage().convertToFormat(__import__('PySide6.QtGui',fromlist=['QImage']).QImage.Format_RGBA8888)
    pixels=np.frombuffer(image.bits(),np.uint8).reshape(image.height(),image.bytesPerLine())[:,:image.width()*4].reshape(-1,4)
    assert len(np.unique(pixels[:,:3],axis=0))>15
    QTest.mouseClick(dialog.apply_button,Qt.LeftButton);QApplication.processEvents()
    assert 4 not in host.session.mesh_view()['node_ids']
    host.session.undo();assert 4 in host.session.mesh_view()['node_ids']


def test_m_c_keys_during_live_drag_preserve_gesture(equivalence_window):
    host,dialog=equivalence_window
    dialog.begin_drag(4)
    QTest.keyClick(host.viewport._widget,Qt.Key_C)
    assert dialog.midpoint.isChecked() and dialog._dragging
    QTest.keyClick(host.viewport._widget,Qt.Key_M)
    assert not dialog.merge.isChecked() and dialog._dragging
    QTest.keyClick(host.viewport._widget,Qt.Key_Escape)
    assert not dialog._dragging and 4 in host.session.mesh_view()['node_ids']


def screen_point(viewport,xyz):
    r=viewport._renderer;r.SetWorldPoint(*xyz,1);r.WorldToDisplay();x,y,z=r.GetDisplayPoint()
    width,height=viewport._widget.GetRenderWindow().GetSize();widget=viewport._widget
    return QPoint(round(x*widget.width()/width),round(widget.height()-1-y*widget.height()/height))


def test_native_mouse_drag_release_merges_with_one_undo(equivalence_window):
    host,dialog=equivalence_window
    host.viewport.standard_view('top');host.viewport.fit_view();QApplication.processEvents()
    dialog.drag.setChecked(True)
    widget=host.viewport._widget
    start=screen_point(host.viewport,(1.,0.,0.));end=screen_point(host.viewport,(0.,0.,0.))
    before=host.session.document.revision
    QTest.mousePress(widget,Qt.LeftButton,Qt.NoModifier,start)
    assert dialog._dragging and dialog._drag_node==2
    QTest.mouseMove(widget,end,20)
    QTest.mouseRelease(widget,Qt.LeftButton,Qt.NoModifier,end)
    QApplication.processEvents()
    assert host.session.document.revision==before+1,dialog.status.text()
    assert 2 not in host.session.mesh_view()['node_ids']
    host.session.undo();assert 2 in host.session.mesh_view()['node_ids']


def test_scope_mouse_left_right_and_box_are_preview_only(equivalence_window):
    host,dialog=equivalence_window
    host.viewport.standard_view('top');host.viewport.fit_view();QApplication.processEvents()
    dialog.scope_pick.setChecked(True);widget=host.viewport._widget;before=host.session.document.revision
    inside=screen_point(host.viewport,(-.2,-.2,0.))
    QTest.mouseClick(widget,Qt.LeftButton,Qt.NoModifier,inside)
    assert dialog.checked_parts()==[1]
    QTest.mouseClick(widget,Qt.RightButton,Qt.NoModifier,inside)
    assert dialog.checked_parts()==[]
    QTest.mousePress(widget,Qt.LeftButton,Qt.NoModifier,QPoint(4,4))
    QTest.mouseMove(widget,QPoint(widget.width()-5,widget.height()-5),20)
    QTest.mouseRelease(widget,Qt.LeftButton,Qt.NoModifier,QPoint(widget.width()-5,widget.height()-5))
    assert dialog.checked_parts()==[1]
    assert host.session.document.revision==before
    dialog.mesh_size.setValue(80.)
    assert dialog.short.value()==8.


def test_actual_preview_accepts_cross_family_numeric_id_collision(equivalence_window):
    from caelab_prep.reconstruction.adoption import append_generated_cards
    host,dialog=equivalence_window
    append_generated_cards(host.session,['/SHELL/1\n'+''.join(f'{n:10}' for n in (11,2,3,5,6))+'\n'],label='Repeated numeric ID fixture')
    QApplication.processEvents();dialog.check_all(Qt.Checked)
    candidate=dialog.preview()
    assert candidate and candidate.admissible,dialog.status.text()
    assert ('SHELL',11) in candidate.cells and ('SH3N',11) in candidate.cells
    assert dialog.preview_view._grid.GetNumberOfCells()==3
    dialog.protect_unchecked.setChecked(True)
    assert dialog.candidate is None and not dialog.apply_button.isEnabled()


def test_particle_merge_actual_preview_apply_and_undo(tmp_path,qt_widgets):
    from test_equivalence_session import particle_model
    session,_=particle_model(tmp_path,overrides=True)
    host=MainWindow(session,enable_viewport=True);host._allow_close=True;host.resize(900,700);host.show()
    host.refresh_document(rebuild_viewport=True);QApplication.processEvents()
    dialog=EquivalenceDialog(host);dialog.show();QApplication.processEvents()
    try:
        dialog.check_all(Qt.Checked);candidate=dialog.preview()
        assert candidate and candidate.admissible,dialog.status.text()
        assert '2 particle rows remain at node 1' in dialog.status.text()
        assert dialog.preview_view._grid.GetNumberOfCells()==2
        assert dialog.preview_view._grid.GetNumberOfPoints()==1
        revision=session.document.revision
        QTest.mouseClick(dialog.apply_button,Qt.LeftButton);QApplication.processEvents()
        assert session.document.revision==revision+1
        assert len(session.mesh_view()['cells'])==2
        assert list(session.mesh_view()['node_ids'])==[1]
        session.undo();assert sorted(session.mesh_view()['node_ids'])==[1,4]
    finally:
        dialog.close();host.close();QApplication.processEvents()
