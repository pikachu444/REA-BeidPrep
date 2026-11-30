import sys
from pathlib import Path
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.adoption import adopt_generated_mesh, write_generated_rad
sys.path.insert(0,str(Path(__file__).parents[1]))
from test_node_morph import opened_grid

XYZ=[(0,0,5),(1,0,5),(1,1,5),(0,1,5),(2,0,5)]
BLOCKS={"quad":[[0,1,2,3]],"triangle":[[1,4,2]]}

def identities(session):
    return {card['keyword']:card['id'] for card in session.list_cards()}

def test_mixed_native_mesh_collision_undo_export(tmp_path):
    s=opened_grid(tmp_path)
    refs=identities(s);before=s.document.tokens();view=s.mesh_view()
    events=[];s.subscribe(events.append)
    result=adopt_generated_mesh(s,XYZ,BLOCKS,length_unit="mm",material_id=refs['/MAT/LAW1/41'],property_id=refs['/PROP/SHELL/21'])
    assert not set(result['node_ids'])&set(view['node_ids'])
    assert result['part_id']==3 and len(events)==1
    assert len(s.mesh_view()['cells'])==len(view['cells'])+2
    after=s.document.tokens();s.undo();assert s.document.tokens()==before
    s.redo();assert s.document.tokens()==after
    output=tmp_path/'export'/'mixed_0000.rad';s.export_rad(output)
    reread=PrepSession();reread.open_rad(output)
    cells=reread.mesh_view()['cells']
    assert {c['type'] for c in cells if c['part_id']==3}=={'quad','triangle'}
    assert len(reread.mesh_view()['node_ids'])==len(view['node_ids'])+5

def test_invalid_candidate_does_not_mutate_or_publish(tmp_path):
    s=opened_grid(tmp_path);refs=identities(s);before=s.document.tokens()
    for bad in ({'quad':[[0,1,2,99]]},{'quad':[[0,1,2,2]]},{'triangle':[[.1,1.,2.]]}):
        with pytest.raises(PrepError):
            adopt_generated_mesh(s,XYZ,bad,length_unit="mm",material_id=refs['/MAT/LAW1/41'],property_id=refs['/PROP/SHELL/21'])
        assert s.document.tokens()==before
    with pytest.raises(PrepError,match="changed"):
        adopt_generated_mesh(s,XYZ,BLOCKS,length_unit="mm",material_id=refs['/MAT/LAW1/41'],property_id=refs['/PROP/SHELL/21'],expected_revision=999)
    assert s.document.tokens()==before

def test_include_export_preserves_every_mixed_element(tmp_path):
    path=write_generated_rad(tmp_path/'mesh.inc',XYZ,BLOCKS,material_id=41,property_id=21)
    text=path.read_text()
    assert '/SHELL/1' in text and '/SH3N/1' in text
    assert text.count('/NODE')==1

@pytest.mark.parametrize('used,expected',[(set(),[1,2,3]),({1,3,1005},[1006,1007,1008]),({442,1005},[1006,1007,1008])])
def test_native_creation_appends_above_highest_id(used,expected):
    from caelab_prep.reconstruction.adoption import _allocate
    before=set(used)
    assert _allocate(3,used)==expected
    assert used==before|set(expected)

def test_native_id_overflow_does_not_partially_reserve():
    from caelab_prep.reconstruction.adoption import _allocate
    used={9999999998}
    with pytest.raises(PrepError,match='ten columns'):_allocate(2,used)
    assert used=={9999999998}
