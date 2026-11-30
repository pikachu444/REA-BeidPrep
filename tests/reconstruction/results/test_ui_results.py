"""Native Qt events and rendered output, independent of the original UI oracle."""
import os
from pathlib import Path
import time

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("vtk")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMainWindow
from vtk.util.numpy_support import vtk_to_numpy

from caelab_prep.reconstruction.results import (HistoryCurve, HistoryDataset,
    Provenance, ResultField, ResultFrame, read_animation, read_history)
from caelab_prep.ui.reconstruction_results import ResultsDialog, install_results_actions


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def dialog(app):
    d=ResultsDialog();d.show();app.processEvents()
    yield d
    d.close();app.processEvents()


def frame():
    return ResultFrame(np.array([[0.,0,0],[1,0,0],[0,1,0],[0,0,1]]),((0,1,2,3),),np.array([10]),
        {"U":ResultField("U","node",[[.2,0,0]]*4,unit="mm",quantity="displacement",basis="global"),
         "stress":ResultField("stress","element",[[100.,0,0,0,0,0]],unit="MPa",components=("xx","yy","zz","xy","yz","zx"))},
        Provenance("/input/test.vtu","fixture","test","1"),node_ids=np.array([1,5,10,30]),element_ids=np.array([91]),length_unit="mm",geometry_state="reference")


def test_contour_tensor_deformation_pixels_and_escape_cleanup(dialog,app,tmp_path):
    d=dialog;f=frame();d.set_frame(f,reset_camera=True)
    d.field.setCurrentIndex(d.field.findData("stress"));d.component.setCurrentIndex(d.component.findData("von_mises"))
    d.warp.setValue(3);d.render_frame();app.processEvents()
    assert d._render_error is None,d.status.text()
    np.testing.assert_allclose(vtk_to_numpy(d._grid.GetPoints().GetData()),f.points+[.6,0,0])
    np.testing.assert_allclose(vtk_to_numpy(d._grid.GetCellData().GetScalars()),[100.])
    assert d.renderer.GetViewProps().GetNumberOfItems()==2
    path=tmp_path/"contour.png";d.save_frame_png(path)
    import matplotlib.image as mpimg
    pixels=mpimg.imread(path)
    assert len(np.unique(pixels[:,:,:3].reshape(-1,3),axis=0))>50,"Renderer returned an empty or uniform image"
    from PySide6.QtGui import QImage
    image=d.vtk_widget.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    qt_pixels=np.frombuffer(image.bits(),np.uint8).reshape(image.height(),image.bytesPerLine())[:,:image.width()*4].reshape(-1,4)
    assert len(np.unique(qt_pixels[:,:3],axis=0))>50,"Qt dialog did not display the actual VTK framebuffer"
    np.testing.assert_equal(f.points,frame().points)
    QTest.keyClick(d,Qt.Key.Key_Escape);app.processEvents()
    assert d._closed and not d.poll.isActive() and not d.play_timer.isActive()


def test_history_math_csv_xy_and_cursor_are_actual_values(dialog,app,tmp_path,monkeypatch):
    d=dialog;p=Provenance("/input/xT01","fixture","test","1")
    original=HistoryCurve("force",[0,.1,.4,1],[0,.01,.16,1],(p,),unit="N",time_unit="s",dimensions={"F":1})
    d.set_history(HistoryDataset((original,),p));d.curve_list.item(0).setSelected(True)
    d.math.setCurrentIndex(0);QTest.mouseClick(d.math_button,Qt.MouseButton.LeftButton);app.processEvents()
    np.testing.assert_allclose(d.curves[-1].values,[.1,.2,.8,1.4])
    assert d.statistics_table.rowCount()==2
    from PySide6.QtWidgets import QFileDialog
    path=tmp_path/"curves.csv";monkeypatch.setattr(QFileDialog,"getSaveFileName",lambda *a,**kw:(str(path),"CSV"))
    QTest.mouseClick(d.csv_button,Qt.MouseButton.LeftButton);app.processEvents()
    values=np.loadtxt(path,delimiter=",",skiprows=1)
    np.testing.assert_allclose(values[:,1],original.values);np.testing.assert_allclose(values[:,2],d.curves[1].values)
    d.x_curve.setCurrentIndex(1);app.processEvents()
    np.testing.assert_equal(d.axes.lines[0].get_xdata(),original.values)
    d.x_curve.setCurrentIndex(0);d.two_cursors.setChecked(True)
    from types import SimpleNamespace
    for t in (.1,.4):d._plot_click(SimpleNamespace(inaxes=d.axes,xdata=t))
    assert "Δt=0.3 s" in d.status.text() and "Δy=0.15 N" in d.status.text()
    d.math.setCurrentIndex(10);d.scale.setValue(.001);d.time_factor.setValue(1000)
    d.new_value_unit.setText("kN");d.new_time_unit.setText("ms")
    QTest.mouseClick(d.math_button,Qt.MouseButton.LeftButton);app.processEvents()
    assert d.checked_curves()==[d.curves[-1]]
    np.testing.assert_allclose(d.curves[-1].values,original.values*.001)
    np.testing.assert_allclose(d.curves[-1].time,original.time*1000)


def test_actions_open_the_native_dialog_and_reopen_after_escape(app):
    host=QMainWindow();host.command_menus={"View":host.menuBar().addMenu("View")}
    try:
        actions=install_results_actions(host);actions[1].trigger();app.processEvents()
        first=host.reconstruction_results_dialog
        assert first.isVisible() and first.tabs.currentIndex()==1
        QTest.keyClick(first,Qt.Key.Key_Escape);app.processEvents()
        assert host.reconstruction_results_dialog is None
        actions[0].trigger();app.processEvents()
        assert host.reconstruction_results_dialog is not first
    finally:
        if host.reconstruction_results_dialog:host.reconstruction_results_dialog.close()
        host.close();app.processEvents()


def test_public_animation_async_frame_playback_and_history(dialog,app):
    root=os.environ.get("BEIDPREP_PUBLIC_RESULTS")
    if not root:pytest.skip("Public actual OpenRadioss output corpus not configured")
    root=Path(root);d=dialog
    d.length_unit.setCurrentText("mm");d.time_unit.setCurrentText("ms");d.stress_unit.setCurrentText("GPa")
    d.load_frames([root/"columnA001",root/"columnA002"])
    def wait_for(predicate):
        deadline=time.monotonic()+10
        while not predicate() and time.monotonic()<deadline:app.processEvents();QTest.qWait(10)
        assert predicate(),d.status.text()
    wait_for(lambda:d.frame is not None and not d._loading)
    QTest.mouseClick(d.next,Qt.MouseButton.LeftButton)
    wait_for(lambda:d.frame_index==1 and not d._loading)
    assert d._render_error is None
    second=d.frame;d.warp.setValue(1);d.render_frame()
    np.testing.assert_allclose(vtk_to_numpy(d._grid.GetPoints().GetData()),second.points)
    QTest.mouseClick(d.play,Qt.MouseButton.LeftButton);wait_for(lambda:d.frame_index==0)
    d.play.setChecked(False);wait_for(lambda:not d._loading)
    d.load_history(root/"columnT01");wait_for(lambda:len(d.curves)==49)
    assert d.tabs.currentIndex()==1 and d._history_matches_frame(d.checked_curves())
    d.time_unit.setCurrentText("s")
    # Changing future-read declarations must not silently relabel loaded data.
    assert d.curves[0].time_unit=="ms"
    d.load_frames([root/"columnA001"],expected_hashes={root/"columnA001":"changed"})
    wait_for(lambda:not d._loading)
    assert d.frame is None and "SOURCE_CHANGED" in d.status.text()
