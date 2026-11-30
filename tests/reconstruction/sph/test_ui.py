import numpy as np
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_sph import SPHDialog

pytestmark=pytest.mark.usefixtures('qt_widgets')

def setup():
    s=PrepSession();s.new_document('SPH UI',{'mass':'kg','length':'mm','time':'ms'})
    w=MainWindow(s,enable_viewport=False);return s,w,SPHDialog(w,enable_preview=False)


def test_preview_create_undo_export_reopen(tmp_path):
    s,w,d=setup();before=s.document.tokens()
    d.corner.setText('2, 2, 2');d.spacing.setValue(.5)
    cloud=d.generate_sync();assert len(cloud.points)==64 and s.document.tokens()==before
    assert d.adopt_button.isEnabled();include=d.export_to(tmp_path/'particles.inc')
    assert '/SPHCEL/' in include.read_text()
    result=d.adopt();assert result and result['particle_count']==64
    s.undo();assert s.document.tokens()==before
    s.redo();path=tmp_path/'particles.caeprep';s.save_project(path)
    opened=PrepSession();opened.open_project(path)
    assert len(opened.mesh_view()['node_ids'])==64
    d.close()


def test_stale_and_edit_invalidation():
    s,w,d=setup();d.generate_sync();d.spacing.setValue(2)
    assert d.candidate is None and not d.adopt_button.isEnabled()
    d.generate_sync();s.create_material('Other material',1e-6,100,.3)
    before=s.document.tokens();assert d.adopt() is None and s.document.tokens()==before
    assert 'changed' in d.status.text().lower();d.close()


def test_nasa_preview_and_bundle(tmp_path):
    s,w,d=setup();d.mode.setCurrentText('NASA');d.case.setCurrentIndex(12)
    cloud=d.generate_sync();assert len(cloud.points)==34320
    paths=d.export_to(tmp_path);assert len(paths)==2
    result=d.adopt();assert result and '/RWALL/PARAL/' in '\n'.join(c['keyword'] for c in s.list_cards())
    d.close()


def test_new_document_rejects_old_candidate():
    s,w,d=setup();d.generate_sync()
    s.new_document('Other document',{'mass':'kg','length':'mm','time':'ms'});before=s.document.tokens()
    assert d.adopt() is None and s.document.tokens()==before
    d.close()


def test_real_vtk_preview_visible_in_qt_grab(qt_widgets):
    s=PrepSession();s.new_document('SPH pixels',{'mass':'kg','length':'mm','time':'ms'})
    w=MainWindow(s,enable_viewport=False);d=SPHDialog(w,enable_preview=True)
    d.mode.setCurrentText('Sphere');d.radius.setValue(2);d.spacing.setValue(.5);cloud=d.generate_sync();d.show()
    for _ in range(5):qt_widgets.processEvents()
    image=d.preview.grab().toImage()
    colors={image.pixel(x,y) for y in range(0,image.height(),3) for x in range(0,image.width(),3)}
    assert len(colors)>30
    assert d.preview.actor.GetMapper().GetInput().GetNumberOfPoints()==len(cloud.points)
    d.close()
