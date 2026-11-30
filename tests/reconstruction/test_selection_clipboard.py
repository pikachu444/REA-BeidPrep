from pathlib import Path
import sys
import pytest
from caelab_prep.reconstruction.selection_clipboard import FaceSegment,selection_text,session_selection_text
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.application.contracts import ObjectRef
sys.path.insert(0,str(Path(__file__).parents[1]))
from test_node_morph import opened_grid


def test_numeric_precedence_order_duplicates_and_winding():
    faces=[FaceSegment(17,(9,8,7,7)),FaceSegment(3,(1,2,3,0)),FaceSegment(17,(9,8,7,7))]
    result=selection_text(faces=faces,elements=[30,10],nodes=[2],parts=[4])
    assert result['kind']=='face' and result['count']==2
    assert result['text'].splitlines()[2:]==[''.join(f'{n:10}' for n in row) for row in [(3,1,2,3,0),(17,9,8,7,7)]]
    assert not result['text'].endswith('\n')
    assert selection_text(elements=[8,3,8],nodes=[99])['text'].splitlines()[1:]==[f'{3:10}',f'{8:10}']
    assert selection_text(nodes=[8,3,8])['text'].splitlines()==['/GRNOD/NODE/1','Selected nodes',f'{3:10}',f'{8:10}']
    assert selection_text(parts=[8,3,8])['text'].splitlines()==['/GRPART/1','Selected parts',f'{3:10}',f'{8:10}']


@pytest.mark.parametrize('values',[{'nodes':[True]},{'parts':[-1]},{'elements':[10**10]},{'faces':[FaceSegment(1,(1,1,3,3))]},{'faces':[FaceSegment(1,(1,2,3,3)),FaceSegment(1,(1,2,4,4))]}])
def test_invalid_or_ambiguous_native_text_is_rejected(values):
    with pytest.raises(ValueError):selection_text(**values)


def test_session_surface_preserves_explicit_ids_and_native_fields(tmp_path):
    s=opened_grid(tmp_path)
    rows=[(25,1,2,23,22),(8,2,3,24,0)]
    append_generated_cards(s,['/SURF/SEG/12\nOwn faces\n'+''.join(''.join(f'{n:10}' for n in row)+'\n' for row in rows)])
    card=next(c for c in s.list_cards() if c['keyword']=='/SURF/SEG/12')
    s.select_condition_target(card['id'],'elements');tokens=s.document.tokens();result=session_selection_text(s)
    assert result['kind']=='face' and result['notes']==[]
    assert result['text'].splitlines()[2:]==[''.join(f'{n:10}' for n in row) for row in sorted(rows)]
    assert s.document.tokens()==tokens


def test_session_parts_and_actual_qt_clipboard(tmp_path,qt_widgets):
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.main_window import MainWindow
    s=opened_grid(tmp_path);w=MainWindow(s,enable_viewport=False);w._allow_close=True
    s.select_entities('node',[9,1,9]);before=s.document.tokens();w.selection_clipboard_action.trigger()
    assert QApplication.clipboard().text()==selection_text(nodes=[1,9])['text']
    s.clear_selection();w.selection_clipboard_action.trigger()
    assert QApplication.clipboard().text()==selection_text(nodes=[1,9])['text']
    cards=[c for c in s.list_cards() if c['keyword'] in ('/PART/1','/PART/2')]
    refs=[ObjectRef(s.document.id,c['resource_id'],c['id'],'rad-card',c['keyword']) for c in reversed(cards)]
    s.select_objects(refs);w.selection_clipboard_action.trigger()
    assert QApplication.clipboard().text()==selection_text(parts=[1,2])['text']
    assert s.document.tokens()==before
    w.close();QApplication.processEvents()
