from pathlib import Path
import sys
import numpy as np
import pytest
from caelab_prep.reconstruction.selection import screen_points,points_in_polygon,select_region,grow_shells
from caelab_prep.cae_core import PrepError
sys.path.insert(0,str(Path(__file__).parents[1]))
from test_node_morph import opened_grid


def test_polygon_boundary_crossing_and_enclosing_region():
    p=np.array([[0,0],[4,0],[4,4],[0,4],[1,1],[2,2],[3,1]],float)
    square=np.array([[1,1],[3,1],[3,3],[1,3]],float)
    np.testing.assert_array_equal(points_in_polygon(p,square),[False,False,False,False,True,True,True])
    for cell in ([0,1,2,3],(0,1,2,3)):
        node,e=select_region(p,[cell],square,criterion='touching');assert e.tolist()==[True]
        assert select_region(p,[cell],square,criterion='inside')[1].tolist()==[False]
    narrow=[[1.9,-1],[2.1,-1],[2.1,5],[1.9,5]]
    assert select_region(p,[[0,1,2,3]],narrow,criterion='touching')[1][0]
    assert not select_region(p,[[0,1,2,3]],square,criterion='touching',valid=np.zeros(len(p),bool))[1][0]


def test_projection_and_adjacency_threshold_component_parts():
    projected,valid=screen_points([[-1,-1,0],[1,1,0],[0,0,2]],np.eye(4),100,80)
    np.testing.assert_array_equal(projected[:2],[[0,80],[100,0]]);assert valid.tolist()==[True,True,False]
    p=np.array([[0,0,0],[1,0,0],[1,1,0],[0,1,0],[2,0,0],[2,1,0],[3,0,1],[3,1,1]],float)
    cells=[[0,1,2,3],[1,4,5,2],[4,6,7,5]]
    assert grow_shells(p,cells,[0],angle=35)==[0,1]
    assert grow_shells(p,cells,[0],angle=50)==[0,1,2]
    assert grow_shells(p,cells,[0],angle=89,parts=[1,2,2])==[0]
    assert grow_shells(p,cells,[0],angle=89,one_ring=True)==[0,1]
    assert grow_shells(p,cells,[0],by_part=True,parts=[1,1,2])==[0,1]


def test_qualified_selection_atomic_stamp_and_one_event(tmp_path):
    s=opened_grid(tmp_path);view=s.mesh_view();cells=view['cells'][:2]
    refs=[{'resource_id':c['resource_id'],'entity_kind':'element','local_id':c['id'],'formulation':c['formulation']} for c in cells]
    stamp={k:s.describe()[k] for k in ('document_id','document_epoch','revision')};events=[];s.subscribe(events.append)
    result=s.select_references('element',refs,stamp=stamp)
    assert len(events)==1 and result['ids']==[c['id'] for c in cells]
    with pytest.raises(PrepError):s.select_references('element',[*refs,dict(refs[0],local_id=999999)])
    assert len(events)==1 and s.selection()==result
    with pytest.raises(PrepError):s.select_references('element',refs,stamp=dict(stamp,revision=999))
    assert len(events)==1


def test_native_qt_region_gesture_hidden_parts_and_cancel(tmp_path,qt_widgets):
    from PySide6.QtCore import Qt,QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_selection import RegionSelectionDialog
    s=opened_grid(tmp_path);w=MainWindow(s);w._allow_close=True;w.resize(1200,850);w.show();w.refresh_document(rebuild_viewport=True)
    v=w.viewport;v.standard_view('top');QApplication.processEvents()
    d=RegionSelectionDialog(w);d.show();QApplication.processEvents();widget=v._widget
    def screen(x,y):
        v._renderer.SetWorldPoint(x,y,0,1);v._renderer.WorldToDisplay();a,b,_=v._renderer.GetDisplayPoint();rw,rh=widget.GetRenderWindow().GetSize()
        return QPoint(round(a*widget.width()/rw),round((1-b/rh)*widget.height()))
    before=s.document.tokens();a,b=screen(-1,-1),screen(51,51)
    QTest.mousePress(widget,Qt.LeftButton,Qt.NoModifier,a);QTest.mouseMove(widget,b,10);QTest.mouseRelease(widget,Qt.LeftButton,Qt.NoModifier,b);QApplication.processEvents()
    assert len(s.selection()['ids'])==25,d.status.text()
    assert s.document.tokens()==before
    d.shape.setCurrentText('Circle');centre,edge=screen(50,50),screen(80,50)
    QTest.mousePress(widget,Qt.LeftButton,Qt.NoModifier,centre);QTest.mouseMove(widget,edge,10);QTest.mouseRelease(widget,Qt.LeftButton,Qt.NoModifier,edge)
    assert len(s.selection()['ids'])==32,d.status.text()
    d.shape.setCurrentText('Lasso')
    QTest.mousePress(widget,Qt.LeftButton,Qt.NoModifier,a)
    for point in (screen(51,-1),b,screen(-1,51),a):QTest.mouseMove(widget,point,10)
    QTest.mouseRelease(widget,Qt.LeftButton,Qt.NoModifier,a)
    assert len(s.selection()['ids'])==25,d.status.text()
    d.shape.setCurrentText('Rectangle')
    selected=s.selection();QTest.mousePress(widget,Qt.LeftButton,Qt.NoModifier,a);QTest.mouseMove(widget,b,10);QTest.keyClick(widget,Qt.Key_Escape);assert not d.dragging and s.selection()==selected
    # Hiding the owning part excludes all its elements from region selection.
    hidden=next(key for key in v._part_data if key[1]=='/PART/1');v.hide_parts([hidden]);v.render()
    d.apply_region([[0,0],[widget.width(),0],[widget.width(),widget.height()],[0,widget.height()]])
    ids=set(s.selection()['ids']);assert ids and all(c['part_id']==2 for c in v._cells if c['id'] in ids)
    d.close();w.close();QApplication.processEvents()
