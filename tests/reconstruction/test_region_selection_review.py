"""Independent projection, native identity, and real Qt selection regressions."""
from pathlib import Path
import sys
import numpy as np
import pytest
from caelab_prep.reconstruction.selection import projected_region,screen_points,circle_polygon,select_region
sys.path.insert(0,str(Path(__file__).parents[1]))
from test_node_morph import opened_grid


def test_perspective_uses_world_centre_and_clips_partial_faces():
    matrix=np.eye(4);matrix[3,2]=1
    p=np.array([[0,0,0],[4,0,1],[0,4,1]],float)
    polygon=[[89,9],[91,9],[91,11],[89,11]]
    # Mean of projected vertices is (83.3,16.7), projected centre is (90,10).
    assert projected_region(p,[[0,1,2]],polygon,matrix,100,100)[1].tolist()==[True]
    p=np.array([[-.8,-.8,-2],[.8,-.8,-2],[0,.8,0]])
    region=[[48,48],[52,48],[52,52],[48,52]]
    assert projected_region(p,[[0,1,2]],region,np.eye(4),100,100,criterion='touching')[1].tolist()==[True]
    p[:,2]=-2
    assert projected_region(p,[[0,1,2]],region,np.eye(4),100,100,criterion='touching')[1].tolist()==[False]


def test_entire_element_inside_concave_lasso_requires_all_edges_inside():
    polygon=[[0,0],[4,0],[4,4],[3,4],[3,1],[1,1],[1,4],[0,4]]
    # All endpoints are inside the two U arms; the top edge crosses the gap.
    p=np.array([[.5,.5],[3.5,.5],[3.5,3],[.5,3]])
    assert select_region(p,[[0,1,2,3]],polygon,criterion='inside')[1].tolist()==[False]
    p=np.array([[0,0],[1,0],[1,4],[0,4]])
    assert select_region(p,[[0,1,2,3]],polygon,criterion='inside')[1].tolist()==[True]


@pytest.mark.parametrize('kind',['nan_size','nan_centre','bad_segments','float_ids','unknown_empty'])
def test_invalid_selection_inputs_are_rejected(kind):
    with pytest.raises(ValueError):
        if kind=='nan_size':screen_points([[0,0,0]],np.eye(4),float('nan'),10)
        elif kind=='nan_centre':circle_polygon([float('nan'),0],1)
        elif kind=='bad_segments':circle_polygon([0,0],1,2)
        elif kind=='float_ids':select_region([[0,0]],[[.5]],[[0,0],[1,0],[0,1]])
        else:select_region([[0,0]],[],[[0,0],[1,0],[0,1]],criterion='unknown')


@pytest.fixture
def native_region(tmp_path,qt_widgets):
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_selection import RegionSelectionDialog
    s=opened_grid(tmp_path);w=MainWindow(s);w._allow_close=True;w.resize(1200,850);w.show();w.refresh_document(rebuild_viewport=True)
    w.viewport.standard_view('top');QApplication.processEvents()
    d=RegionSelectionDialog(w);d.show();QApplication.processEvents()
    yield s,w,d
    d.close();w.close();QApplication.processEvents()


def _screen(viewport,x,y,z=0):
    from PySide6.QtCore import QPoint
    viewport._renderer.SetWorldPoint(x,y,z,1);viewport._renderer.WorldToDisplay();a,b,_=viewport._renderer.GetDisplayPoint()
    rw,rh=viewport._widget.GetRenderWindow().GetSize()
    return QPoint(round(a*viewport._widget.width()/rw),round((1-b/rh)*viewport._widget.height()))


@pytest.mark.parametrize('change',['disable','shape','kind','criterion','mode','hide'])
def test_actual_qt_interrupted_gesture_cancels_without_selection(native_region,change):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    s,w,d=native_region;widget=w.viewport._widget;before=s.selection()
    a,b=_screen(w.viewport,1,1),_screen(w.viewport,50,50)
    QTest.mousePress(widget,Qt.LeftButton,Qt.NoModifier,a);QTest.mouseMove(widget,b)
    assert d.dragging and d.overlay.isVisible()
    if change=='disable':d.enabled.setChecked(False)
    elif change=='hide':d.hide()
    else:getattr(d,change).setCurrentIndex(1)
    assert not d.dragging and not d.overlay.isVisible()
    QTest.mouseRelease(widget,Qt.LeftButton,Qt.NoModifier,b)
    assert s.selection()==before


def test_actual_qt_click_face_part_single_node_and_modifiers(native_region):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    s,w,d=native_region;widget=w.viewport._widget;before=s.document.tokens()
    def click(x,y,modifier=Qt.NoModifier):QTest.mouseClick(widget,Qt.LeftButton,modifier,_screen(w.viewport,x,y))
    click(5,5);assert s.selection()['ids']==[1]
    d.shape.setCurrentText('Pick by Face');click(5,5)
    assert len(s.selection()['ids'])==300 and 1001 not in s.selection()['ids'],d.status.text()
    click(5,5,Qt.ControlModifier);assert s.selection()['ids']==[]
    d.shape.setCurrentText('By Part');click(5,5)
    assert len(s.selection()['ids'])==301 and 1001 in s.selection()['ids'],d.status.text()
    click(195,5,Qt.ShiftModifier);assert len(s.selection()['ids'])==401,d.status.text()
    click(5,5,Qt.AltModifier);assert len(s.selection()['ids'])==100
    d.shape.setCurrentText('Rectangle');d.kind.setCurrentText('Nodes');click(0,0)
    assert s.selection()['kind']=='node' and s.selection()['ids']==[1],d.status.text()
    assert s.document.tokens()==before


def test_actual_qt_stale_gesture_does_not_publish(native_region):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    s,w,d=native_region;widget=w.viewport._widget;before=s.selection()
    a,b=_screen(w.viewport,1,1),_screen(w.viewport,50,50)
    QTest.mousePress(widget,Qt.LeftButton,Qt.NoModifier,a);QTest.mouseMove(widget,b)
    material=next(card for resource in s._deck_resources() for card in resource.cards if card.keyword=='/MAT/LAW1/41')
    s.set_field(material.id,'young_modulus',220000)
    before=s.selection()
    QTest.mouseRelease(widget,Qt.LeftButton,Qt.NoModifier,b)
    assert not d.dragging and s.selection()==before
    assert 'changed' in d.status.text().lower() or 'stale' in d.status.text().lower()


@pytest.mark.parametrize('tool',['morph','equivalence','scope'])
@pytest.mark.parametrize('region_last',[False,True])
def test_actual_qt_gesture_conflict_is_independent_of_filter_order(native_region,tool,region_last):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.reconstruction_morph import MorphDialog
    from caelab_prep.ui.reconstruction_equivalence import EquivalenceDialog
    s,w,region=native_region;w.region_selection_dialog=region;widget=w.viewport._widget
    if tool=='morph':
        other=MorphDialog(w);w.interactive_morph_dialog=other
    else:
        other=EquivalenceDialog(w,enable_preview=False);w.reconstruction_equivalence_dialog=other
        (other.scope_pick if tool=='scope' else other.drag).setChecked(True)
    other.show();QApplication.processEvents()
    if region_last:widget.removeEventFilter(region);widget.installEventFilter(region)
    position=_screen(w.viewport,10,10);before=s.document.tokens();selection=s.selection()
    QTest.mousePress(widget,Qt.LeftButton,Qt.NoModifier,position)
    assert not region.dragging and not other._dragging
    assert getattr(other,'gesture',None) is None and getattr(other,'_scope_press',None) is None
    QTest.mouseRelease(widget,Qt.LeftButton,Qt.NoModifier,position)
    assert s.document.tokens()==before and s.selection()==selection
    assert 'disable' in (region.status.text()+' '+other.status.text()).lower()
    region.enabled.setChecked(False)
    QTest.mousePress(widget,Qt.LeftButton,Qt.NoModifier,position)
    assert other._scope_press is not None if tool=='scope' else other._dragging
    QTest.keyClick(widget,Qt.Key_Escape)
    assert not other._dragging and getattr(other,'_scope_press',None) is None
    QTest.mouseRelease(widget,Qt.LeftButton,Qt.NoModifier,position)
    assert s.document.tokens()==before
    # Hidden tools release their event filter claim even with a checked mode.
    other.hide();region.enabled.setChecked(True)
    QTest.mousePress(widget,Qt.LeftButton,Qt.NoModifier,position)
    assert region.dragging
    QTest.keyClick(widget,Qt.Key_Escape);QTest.mouseRelease(widget,Qt.LeftButton,Qt.NoModifier,position)
    other.close()
    if tool=='morph':w.interactive_morph_dialog=None
    else:w.reconstruction_equivalence_dialog=None
    w.region_selection_dialog=None


def test_native_solid_touching_uses_displayed_faces(tmp_path,qt_widgets):
    from PySide6.QtWidgets import QApplication
    from caelab_prep.application import PrepSession
    from caelab_prep.reconstruction.adoption import adopt_generated_mesh
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_selection import RegionSelectionDialog
    s=PrepSession();s.new_document('Tetra intersection',{'mass':'Mg','length':'mm','time':'s'})
    material=s.create_material('Elastic',7.85e-9,210000,.3)['card_id'];prop=s.create_solid_property('Tetra')['card_id']
    adopt_generated_mesh(s,[[0,0,0],[1,0,0],[0,1,0],[.3,.3,1]],{'tetra':[[0,1,2,3]]},length_unit='mm',material_id=material,property_id=prop)
    w=MainWindow(s);w._allow_close=True;w.resize(1200,850);w.show();w.refresh_document(rebuild_viewport=True);v=w.viewport;v.standard_view('top');QApplication.processEvents()
    d=RegionSelectionDialog(w);d.show();d.criterion.setCurrentIndex(2);QApplication.processEvents()
    a,b=_screen(v,.03,.4),_screen(v,.06,.43)
    polygon=[[a.x(),a.y()],[b.x(),a.y()],[b.x(),b.y()],[a.x(),b.y()]]
    assert d.apply_region(polygon)['ids']==[1]
    d.criterion.setCurrentIndex(1)
    assert d.apply_region(polygon)['ids']==[]
    assert d.apply_region([[0,0],[v._widget.width(),0],[v._widget.width(),v._widget.height()],[0,v._widget.height()]])['ids']==[1]
    d.criterion.setCurrentIndex(2)
    key=next(iter(v._part_data));v.hide_parts([key]);v.render()
    assert d.apply_region(polygon)['ids']==[]
    d.close();w.close();QApplication.processEvents()
