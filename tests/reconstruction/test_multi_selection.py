from pathlib import Path
import sys
import pytest
from caelab_prep.cae_core import PrepError
sys.path.insert(0,str(Path(__file__).parents[1]))
from test_node_morph import opened_grid


def test_selection_modes_publish_once_and_validate_before_change(tmp_path):
    s=opened_grid(tmp_path);events=[];s.subscribe(events.append)
    assert s.select_entities('node',[221,222])['ids']==[221,222]
    assert len(events)==1
    assert s.select_entities('node',[222,223],mode='add')['ids']==[221,222,223]
    assert s.select_entities('node',[222,224],mode='toggle')['ids']==[221,223,224]
    assert s.select_entities('node',[221],mode='subtract')['ids']==[223,224]
    before=s.selection();count=len(events)
    with pytest.raises(PrepError):s.select_entities('node',[1,99999999])
    assert s.selection()==before and len(events)==count
    assert s.select_entities('element',[1,2])['ids']==[1,2]
    assert s.select_entities('element',[])['kind'] is None
