"""Exact CAD inspection and native face selection, without model mutations."""
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import time
from types import SimpleNamespace
import numpy as np
import pytest
from caelab_prep.reconstruction.cad.face_metrics import washer_face_ids,filter_mesh_faces


ROOT=Path(__file__).resolve().parents[3]


@pytest.fixture(scope='module')
def cad_runtime():
    executable=Path(os.environ.get('CAELAB_CAD_PYTHON',ROOT.parent/'beidprep-reconstruction/cad-oracle-runtime/env/bin/python'))
    if not executable.is_file():pytest.skip('OCCT runtime unavailable')
    return executable


def run_occ(runtime,code,*args):
    result=subprocess.run([str(runtime),'-c',code,*map(str,args)],env={**os.environ,'PYTHONPATH':str(ROOT/'src')},capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    return result


def test_exact_circle_square_minimum_and_area_boundary(cad_runtime,tmp_path):
    target=tmp_path/'metrics.json'
    run_occ(cad_runtime,'''import json,math,sys
from OCC.Core.gp import gp_Ax2,gp_Pnt,gp_Dir,gp_Circ,gp_Elips
from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeFace,BRepBuilderAPI_MakePolygon
from caelab_prep.reconstruction.cad.face_metrics import inspect_faces
def circle(r):return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(),gp_Dir(0,0,1)),r)).Edge()).Wire()
def ellipse(a,b):return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Elips(gp_Ax2(gp_Pnt(),gp_Dir(0,0,1)),a,b)).Edge()).Wire()
def face(outer,inner):
    inner.Reverse();builder=BRepBuilderAPI_MakeFace(outer);builder.Add(inner);return builder.Face()
def polygon(points):
    b=BRepBuilderAPI_MakePolygon()
    for x,y in points:b.Add(gp_Pnt(x,y,0))
    b.Close();return b.Wire()
shapes=[face(circle(math.sqrt(5)*2),circle(2)),face(circle(6),circle(2)),face(circle(2),circle(.8)),face(circle(5),polygon([(-2,-2),(2,-2),(2,2),(-2,2)])),face(circle(math.sqrt(17)*2),circle(2)),face(circle(16),circle(15)),face(circle(16),circle(15.001)),face(circle(4.1),ellipse(4,1.2)),face(circle(4.1),ellipse(4,1.199))]
json.dump([inspect_faces(s)[0] for s in shapes],open(sys.argv[1],'w'))
''',target)
    rows=json.loads(target.read_text())
    for index,row in enumerate(rows):row['index']=index;assert not row['diagnostics']
    assert rows[0]['area']==pytest.approx(16*math.pi)
    assert rows[3]['inner_wires'][0]['radial_min']==pytest.approx(2,abs=1e-10)
    assert rows[3]['inner_wires'][0]['radial_max']==pytest.approx(math.sqrt(8))
    assert washer_face_ids(rows,[3,0,1,0,2])==[3,0]
    assert washer_face_ids(rows,[0],area_ratio=4-1e-7)==[]
    assert washer_face_ids(rows,[0],area_ratio=4)==[0]
    assert washer_face_ids(rows,[4],area_ratio=12)==[]
    assert washer_face_ids(rows,[4],area_ratio=20)==[4]
    assert washer_face_ids(rows,[5,6])==[5]
    assert washer_face_ids(rows,[7,8])==[7]


def test_mesh_filter_preserves_order_and_distinguishes_absent_mesh():
    assert filter_mesh_faces([3,2,3,1],[1,3])==[3,1]
    assert filter_mesh_faces([3,2,3,1],[1,3],meshed=False)==[2]
    with pytest.raises(ValueError):filter_mesh_faces([1],[],meshed=False)
    with pytest.raises(ValueError):washer_face_ids([], [0])


@pytest.fixture
def cad_dialog(cad_runtime,tmp_path,qt_widgets):
    from PySide6.QtWidgets import QApplication,QMainWindow
    from caelab_prep.application import PrepSession
    from caelab_prep.ui.reconstruction_cad_document import CadDocumentDialog
    source=tmp_path/'holed-box.brep'
    run_occ(cad_runtime,'''from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCC.Core.gp import gp_Ax2,gp_Pnt,gp_Dir
from caelab_prep.reconstruction.cad.io import write_brep
import sys
box=BRepPrimAPI_MakeBox(7,7,1).Shape()
tool=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(3.5,3.5,-1),gp_Dir(0,0,1)),2,3).Shape()
write_brep(BRepAlgoAPI_Cut(box,tool).Shape(),sys.argv[1])''',source)
    app=QApplication.instance() or QApplication([]);session=PrepSession();session.new_document('Face filters',{'mass':'kg','length':'mm','time':'s'})
    owner=QMainWindow();owner.session=session;owner.file_edits=SimpleNamespace(has_draft=lambda:False);owner.modeling=SimpleNamespace(active=False);owner._busy=False;owner.refresh_document=lambda **kwargs:None
    dialog=CadDocumentDialog(owner,worker=str(cad_runtime));dialog.show();dialog.import_files([source]);wait(app,dialog)
    assert dialog.job_status()['state']=='adopted',dialog.status.text()
    dialog.tabs.setCurrentWidget(dialog.face_selection);dialog.viewport.standard_view('top');app.processEvents()
    yield app,owner,dialog
    dialog.reject();owner.close();app.processEvents()


def wait(app,dialog):
    until=time.monotonic()+25
    while dialog.process is not None and time.monotonic()<until:app.processEvents();time.sleep(.01)
    assert dialog.process is None,dialog.status.text()


def test_actual_worker_read_only_filter_empty_and_stale(cad_dialog):
    app,owner,dialog=cad_dialog;control=dialog.face_selection;tokens=owner.session.document.tokens()
    control.select(range(control.count));assert control.count==7
    original=list(control.ids);control.filter();wait(app,dialog)
    assert dialog.job_status()['state']=='completed',dialog.status.text()
    assert len(control.ids)==2,control.message.text()
    report=dialog.jobs[dialog.latest_job]['report'];assert report['adoptable'] is False and report['bodies']==[]
    assert report['metadata']['source_sha256']==[control.key[1]]
    selected=list(control.ids);control.ratio.setValue(.01);control.filter();assert control.ids==selected and 'unchanged' in control.message.text()
    control.ratio.setValue(4);control.cache.clear();control.select(original);control.filter();control.select([0]);wait(app,dialog)
    assert control.ids==[0] and 'changed' in control.message.text()
    assert owner.session.document.tokens()==tokens
    assert hashlib.sha256(dialog.snapshot['files'][control.body['brep']]).hexdigest()==control.key[1]


def test_actual_region_multiface_controls_and_current_mesh_preview(cad_dialog):
    from PySide6.QtCore import Qt,QPoint
    from PySide6.QtTest import QTest
    app,owner,dialog=cad_dialog;control=dialog.face_selection;widget=dialog.viewport._widget;tokens=owner.session.document.tokens()
    dialog._picked({'part_id':1});assert control.ids==[0]
    control.mode.setCurrentText('Add');dialog._picked({'part_id':2});assert control.ids==[0,1]
    control.mode.setCurrentText('Replace');control.enabled.setChecked(True)
    QTest.mousePress(widget,Qt.LeftButton,Qt.NoModifier,QPoint(1,1));QTest.mouseMove(widget,QPoint(widget.width()-2,widget.height()-2));QTest.mouseRelease(widget,Qt.LeftButton,Qt.NoModifier,QPoint(widget.width()-2,widget.height()-2))
    assert control.ids==list(range(7)),control.message.text()
    control.enabled.setChecked(False);control.intent.setCurrentText('Meshed');before=list(control.ids);control.filter()
    assert control.ids==before and 'No selected faces match' in control.message.text()
    mesh=SimpleNamespace(report={'source_sha256':control.key[1]},face_ids=np.array([0,2]),quad_face_ids=np.array([4]))
    preview=SimpleNamespace(mesh=mesh,cad_uid=control.key[0],stamp=dialog._stamp(),_stamp=dialog._stamp)
    owner.reconstruction_cad_mesh_dialog=preview
    control.mesh_source.setCurrentText('Current mesh preview')
    control.filter();assert control.ids==[0,2,4]
    control.select(range(7));control.intent.setCurrentText('Unmeshed');control.filter();assert control.ids==[1,3,5,6]
    preview.stamp=('stale',);control.select(range(7));control.filter();assert control.ids==list(range(7))
    assert owner.session.document.tokens()==tokens
    del owner.reconstruction_cad_mesh_dialog


def test_actual_adopted_face_elements_delete_undo_save_reopen_filter(cad_dialog,tmp_path):
    from caelab_prep.reconstruction.adoption import adopt_generated_parts
    from caelab_prep.reconstruction.cad.archive import materialize
    from caelab_prep.reconstruction.shell_session import ShellEdit
    app,owner,dialog=cad_dialog;control=dialog.face_selection;s=owner.session
    points=np.asarray(dialog.viewport._buffers['points']);cells=dialog.viewport._cells
    triangles=[c for c in cells if c['part_id']==1][:2]+[c for c in cells if c['part_id']==2][:1]
    assert len(triangles)==3
    material=s.create_material('Own test material',1e-6,1000,.3)['card_id'];prop=s.create_shell_property('Own shell',1)['card_id']
    body,path=materialize(s,tmp_path/'cad-source',control.key[0])[0]
    binding={'cad_uid':body['uid'],'shape_path':str(path),'shape_sha256':control.key[1],'body_id':'solid:0','body_ids':['solid:0'],'face_ids':[0,1],'face_body_ids':{'0':['solid:0'],'1':['solid:0']},'ownership':'occt-topology','length_unit':'mm'}
    part={'name':'Two CAD faces in one PART','blocks':{'triangle':[[n-1 for n in c['nodes']] for c in triangles]},'material_id':material,'property_id':prop,'cad_binding':binding,'cad_face_ids':{'triangle':[0,0,1]}}
    result=adopt_generated_parts(s,points,[part],length_unit='mm');eids=result['parts'][0]['element_ids'];dialog.refresh()
    control.intent.setCurrentText('Meshed');control.select([0,1,2]);control.filter();assert control.ids==[0,1]
    def delete(eid):
        edit=ShellEdit(s);candidate=edit.prepare_delete([eid],delete_orphans=False);assert candidate.admissible,candidate.blocked;edit.commit(candidate);dialog.refresh()
    delete(eids[0]);control.select([0,1,2]);control.filter();assert control.ids==[0,1]
    assert '1 selected faces retain only part' in control.message.text()
    delete(eids[1]);control.select([0,1,2]);control.filter();assert control.ids==[1]
    control.intent.setCurrentText('Unmeshed');control.select([0,1,2]);control.filter();assert control.ids==[0,2]
    s.undo();dialog.refresh();control.select([0,1,2]);control.filter();assert control.ids==[2]
    s.redo();destination=tmp_path/'cad-selection.caeprep';s.save_project(destination);path.unlink();s.open_project(destination);dialog.refresh()
    control.select([0,1,2]);control.filter();assert control.ids==[0,2]
    cell=next(c for c in s.mesh_view()['cells'] if c['id']==eids[2]);resource=s._find_card(cell['card_id'])
    lines=s.card_text(cell['card_id']).splitlines(True);a,b,c=cell['nodes'];lines[1]=''.join(f'{n:10d}' for n in [cell['id'],b,a,c])+'\n'
    s.dispatcher.execute(resource.id,resource.replaced_state(cell['card_id'],''.join(lines)),'Change face connectivity',kind='structure');dialog.refresh()
    control.select([0,1,2]);control.filter();assert control.ids==[0,1,2] and 'unknown for 1' in control.message.text()
    s.undo();dialog.refresh()
    delete(eids[2]);control.select([0,1,2]);control.filter();assert control.ids==[0,1,2]
    # The same native PART survives all three element deletions.
    assert s._native_matches('PART',result['parts'][0]['part_id'])


def test_geometry_replacement_clears_face_selection_without_stale_highlight(cad_dialog):
    from caelab_prep.reconstruction.cad.archive import update_properties
    app,owner,dialog=cad_dialog;control=dialog.face_selection
    control.select([0,1]);assert dialog.viewport._highlight.GetVisibility()
    update_properties(owner.session,control.key[0],visible=False);dialog.refresh()
    assert control.ids==[0,1] and not dialog.viewport._highlight.GetVisibility()
    update_properties(owner.session,control.key[0],visible=True);dialog.refresh()
    assert dialog.viewport._highlight.GetVisibility()
    owner.session.new_document('Other CAD',{'mass':'kg','length':'mm','time':'s'});dialog.refresh()
    assert control.ids==[] and control.key is None
    assert not dialog.viewport._highlight.GetVisibility()
