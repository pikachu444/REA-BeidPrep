from pathlib import Path
import sys
import numpy as np
import pytest
from caelab_prep.reconstruction.editing import *
sys.path.insert(0,str(Path(__file__).parents[1]))
from test_node_morph import opened_grid,points

def test_exact_constructions_and_transforms():
    np.testing.assert_allclose(circle_center((1,0,2),(0,1,2),(-1,0,2)),(0,0,2),atol=1e-14)
    with pytest.raises(ValueError):circle_center((0,0,0),(1,0,0),(2,0,0))
    np.testing.assert_allclose(intermediate_nodes((0,0,0),(4,0,0),3),[(1,0,0),(2,0,0),(3,0,0)])
    np.testing.assert_allclose(project_line([(1,2,3)],(0,0,0),(2,0,0)),[(1,0,0)])
    np.testing.assert_allclose(project_plane([(1,2,3)],(0,0,0),(0,0,2)),[(1,2,0)])
    np.testing.assert_allclose(rotate([(1,0,0)],(0,0,0),(0,0,1),90),[(0,1,0)],atol=1e-15)
    np.testing.assert_allclose(reflect([(1,2,3)],(0,0,0),(0,0,1)),[(1,2,-3)])
    centre,normal=best_fit_plane([(0,0,2),(1,0,2),(1,1,2),(0,1,2)])
    assert abs(normal[2])==1 and centre[2]==2

def test_edit_and_create_are_atomic_native_undo(tmp_path):
    s=opened_grid(tmp_path);before=points(s)
    edit=CoordinateEdit(s,[1,2]);preview=edit.preview('rotate',origin=(0,0,0),axis=(0,0,1),angle_degrees=90)
    assert points(s)==before
    edit.commit();assert points(s)[2]==(0,10,0) or np.allclose(points(s)[2],(0,10,0))
    s.undo();assert points(s)==before
    result=create_nodes(s,[(.5,.5,2),(1.5,.5,2)])
    assert not set(result['node_ids'])&before.keys()
    assert len(points(s))==len(before)+2
    s.undo();assert points(s)==before

@pytest.mark.usefixtures('qt_widgets')
def test_native_qt_geometry_editing(tmp_path,qt_widgets):
    from caelab_prep.ui.main_window import MainWindow
    s=opened_grid(tmp_path);w=MainWindow(s,enable_viewport=False)
    w.geometry_edit_action.trigger();d=w.geometry_edit_dialog
    d.identifiers.setText('1 2');d.vectors[0][2].setValue(3)
    before=points(s);d.preview_button.click();assert d.edit is not None,d.status.text()
    assert points(s)==before
    d.apply_button.click();assert points(s)[1][2]==3
    s.undo();assert points(s)==before
    d.mode.setCurrentIndex(d.mode.findData('circle'))
    for fields,p in zip(d.vectors,[(1,0,2),(0,1,2),(-1,0,2)]):
        for f,value in zip(fields,p):f.setValue(value)
    d.preview_button.click();assert d.created is not None,d.status.text()
    d.apply_button.click();assert len(points(s))==len(before)+1
    d.close()
