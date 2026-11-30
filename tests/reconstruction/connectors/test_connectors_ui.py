import numpy as np
import pytest
from PySide6.QtWidgets import QTableWidgetItem
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_connectors import ConnectorsDialog
from caelab_prep.reconstruction.connectors.service import line_plan,adopt_plan
from test_core import session
from test_bolts import rings
pytestmark=pytest.mark.usefixtures('qt_widgets')


def dialog(s=None,preview=False):
    s=s or session();w=MainWindow(s,enable_viewport=False);return s,w,ConnectorsDialog(w,enable_preview=preview)


def fill_beam(d):
    d.nodes.setText('1,2');d.orientation.setText('3')
    for k,v in dict(area=2,iyy=3,izz=4,ixx=5,rho=7.8e-6,e=210,nu=.3).items():d.values[k].setText(str(v))


def test_blank_physics_gate_preview_create_undo_export(tmp_path):
    s,w,d=dialog();before=s.document.tokens();d.nodes.setText('1,2')
    with pytest.raises(ValueError):d.generate_sync()
    assert s.document.tokens()==before and not d.create_button.isEnabled()
    fill_beam(d);plan=d.generate_sync();assert s.document.tokens()==before
    path=d.export_to(tmp_path/'beam.inc');assert '/BEAM/' in path.read_text()
    assert d.adopt();s.undo();assert s.document.tokens()==before;s.redo()
    d.mode.setCurrentText('Truss');assert d.part.count()==1
    d.mode.setCurrentText('Beam');assert d.part.count()==2
    d.part.setCurrentIndex(1);assert d.generate_sync();d.close()


def test_weighted_dofs_and_epoch_gate():
    s,w,d=dialog();d.mode.setCurrentText('RBE3');d.master.setText('1')
    d.sets.setItem(0,0,QTableWidgetItem('2,3'));d.sets.setItem(0,1,QTableWidgetItem('.5'));d.sets.setItem(0,2,QTableWidgetItem('123'))
    d.add_set();d.sets.setItem(1,0,QTableWidgetItem('4'));plan=d.generate_sync()
    assert '   111 000' in ''.join(plan.texts)
    s.new_document('Another',{'mass':'kg','length':'mm','time':'ms'});before=s.document.tokens()
    assert d.adopt() is None and s.document.tokens()==before;d.close()


def test_fastener_review_discovery_stale_and_undo(tmp_path):
    s,w,d=dialog(rings());d.mode.setCurrentText('Bolts / rivets');groups=d.discover();assert len(groups)==1
    d.dmax.setValue(31)
    with pytest.raises(ValueError,match='Discover again'):d.generate_sync()
    d.discover();d.select_groups(False)
    with pytest.raises(ValueError,match='No meshed'):d.generate_sync()
    d.select_groups(True);plan=d.generate_sync();before=s.document.tokens();d.export_to(tmp_path/'bolt.inc')
    assert d.adopt();s.undo();assert s.document.tokens()==before
    d.discovery.setCurrentIndex(1)
    with pytest.raises(ValueError,match='Discover again'):d.generate_sync()
    d.close()


def test_actual_vtk_connector_preview(qt_widgets):
    s,w,d=dialog(rings(),True);d.mode.setCurrentText('Bolts / rivets');d.discover();plan=d.generate_sync();d.show()
    for _ in range(5):qt_widgets.processEvents()
    image=d.preview.grab().toImage();colors={image.pixel(x,y) for y in range(0,image.height(),3) for x in range(0,image.width(),3)}
    assert len(colors)>30
    actors=d.preview.renderer.GetActors();assert actors.GetNumberOfItems()>=2
    d.close()
