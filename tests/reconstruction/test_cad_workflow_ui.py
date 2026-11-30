from pathlib import Path
import json
import os
import subprocess
import time
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_cad import CadDialog

pytestmark=pytest.mark.usefixtures('qt_widgets')

def wait_for(predicate,seconds=20):
    limit=time.monotonic()+seconds
    while not predicate() and time.monotonic()<limit:
        QApplication.processEvents();time.sleep(.01)
    assert predicate()


def test_report_has_display_mesh_and_failures_are_visible(tmp_path,qt_widgets):
    points=np.array([[0,0,0],[1,0,0],[0,1,0]],dtype=float)
    np.savez(tmp_path/'preview.npz',positions=points,triangles=np.array([[0,1,2]]),face_ids=np.array([0]),thickness=np.array([2.]),display_only=True)
    report={'schema_version':1,'status':'partial','solids':[{'source_solid_index':0,'status':'candidate','wall_count':1,'output_face_count':1,'regions':[],
        'previews':{'midsurface':{'file':'preview.npz','display_only':True}}},{'source_solid_index':1,'status':'failed','error':'unpaired region'}]}
    (tmp_path/'report.json').write_text(json.dumps(report))
    w=MainWindow(enable_viewport=False);d=CadDialog(w,enable_preview=True);d.load_report(tmp_path/'report.json')
    assert d.solids.rowCount()==2 and d.viewport._grid.GetNumberOfCells()==1
    assert 'partial' in d.status.text()
    d.solids.selectRow(1);assert 'unpaired region' in d.details.toPlainText()
    d.close();d.deleteLater()


def test_missing_worker_restores_controls_without_loading_old_report(tmp_path,qt_widgets):
    source=tmp_path/'fake.step';source.write_text('test')
    (tmp_path/'report.json').write_text('{"status":"candidate"}')
    w=MainWindow(enable_viewport=False);d=CadDialog(w,worker=str(tmp_path/'missing-python'),enable_preview=False)
    d.source.setText(str(source));d.output.setText(str(tmp_path));d.run()
    wait_for(lambda:d.process is None)
    assert d.run_button.isEnabled() and d.report is None
    d.close();d.deleteLater()


def test_actual_occt_worker_and_qt_preview(tmp_path,qt_widgets):
    executable=os.environ.get('CAELAB_CAD_PYTHON')
    if not executable:pytest.skip('OCCT worker interpreter must be configured for this integration test')
    source=tmp_path/'plate.brep'
    subprocess.run([executable,'-c','from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox; from OCC.Core.BRepTools import breptools; import sys; breptools.Write(BRepPrimAPI_MakeBox(80,60,3).Shape(),sys.argv[1])',str(source)],check=True)
    w=MainWindow(enable_viewport=False);d=CadDialog(w,worker=executable,enable_preview=True)
    d.source.setText(str(source));d.output.setText(str(tmp_path/'results'));d.run()
    wait_for(lambda:d.process is None,30)
    assert d.report is not None,d.status.text()
    assert d.report['status']=='candidate',d.report
    assert d.viewport._grid.GetNumberOfCells()>0
    entry=d.report['solids'][0]
    assert entry['previews']['midsurface']['display_only']
    assert entry['face_properties'][0]['thickness']==pytest.approx(3)
    d.close();d.deleteLater()
