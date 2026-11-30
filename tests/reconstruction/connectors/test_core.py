import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.reconstruction.connectors import cards,geometry
from caelab_prep.reconstruction.connectors.service import line_plan,rbe2_plan,rbe3_plan,adopt_plan,export_plan
ROWS=json.loads(Path(__file__).with_name('oracle.json').read_text())['rows']

@pytest.mark.parametrize('row',ROWS,ids=lambda r:r.get('name',r['function']))
def test_original_contract(row):
    name=row['function'];a=row['args']
    if name=='trarot_field':assert cards.dof_field(a)==row['output'];return
    if name=='rbe2_lines':out=cards.rbe2_rows(a[0],a[1],[c=='1' for c in a[2] if c in '01'],a[3])
    elif name=='rbe3_lines':out=cards.rbe3_rows(a[0],[(a[1],a[2],[c=='1' for c in a[4] if c in '01'])],[c=='1' for c in a[3] if c in '01'],a[5],0)
    elif name=='prop_lines':out=cards.property_rows(*a)
    elif name=='elem_line':out=cards.element_row(a[0].strip('/'),a[1],a[2])
    elif name=='group_concentric':
        out=geometry.group_concentric([geometry.Hole(**h) for h in a[0]])
        assert len(out)==len(row['output'])
        for group,ref in zip(out,row['output']):
            assert [h.body_uid for h in group.holes]==[h['body_uid'] for h in ref['holes']]
            assert group.bin==ref['bin'];assert group.span_mm==pytest.approx(ref['span_mm'])
            np.testing.assert_allclose(group.axis_unit,ref['axis_unit'])
        return
    else:raise AssertionError(name)
    if isinstance(out,str):assert out.rstrip()==row['output'].rstrip()
    else:
        # Float notation may differ; field contents and DOF positions agree.
        assert len(out)==len(row['output'])
        for actual,expected in zip(out,row['output']):
            assert actual.split()==expected.split() or [float(v) for v in actual.split()]==[float(v) for v in expected.split()]


def session():
    s=PrepSession();s.new_document('Connectors',{'mass':'kg','length':'mm','time':'ms'})
    text=cards.block('/NODE',*(cards.i(n)+''.join(cards.r(v) for v in p) for n,p in [(1,(0,0,0)),(2,(10,0,0)),(3,(0,1,0)),(4,(10,1,0))]))
    append_generated_cards(s,[text]);return s


def test_line_and_rigid_batches_undo_export(tmp_path):
    s=session();before=s.document.tokens();events=[];s.subscribe(events.append)
    line=line_plan(s,1,2,orientation=3,new_property={'type':3,'area':2,'iyy':3,'izz':4,'ixx':5},new_material={'rho':7.8e-6,'e':210,'nu':.3})
    assert s.document.tokens()==before
    adopt_plan(s,line);assert len(events)==1;after=s.document.tokens();s.undo();assert s.document.tokens()==before;s.redo();assert s.document.tokens()==after
    rigid=rbe2_plan(s,[1,2,3,4]);np.testing.assert_allclose(rigid.points[rigid.metadata['master']],[5,.5,0]);adopt_plan(s,rigid)
    weighted=rbe3_plan(s,1,[{'nodes':[2,3],'weight':.25},{'nodes':[4],'weight':2.,'flags':[1,1,1,0,0,0]}]);adopt_plan(s,weighted)
    path=tmp_path/'connectors.caeprep';s.save_project(path);reopened=PrepSession();reopened.open_project(path)
    assert any(c['keyword'].startswith('/RBE3/') for c in reopened.list_cards())
    exported=export_plan(tmp_path/'connector.inc',weighted);assert '/RBE3/' in exported.read_text();assert '/NODE\n' not in exported.read_text()


def test_invalid_property_and_stale_plan_are_atomic():
    s=session();before=s.document.tokens()
    with pytest.raises(ValueError):line_plan(s,1,1,new_property={'type':2,'area':1})
    with pytest.raises(ValueError):line_plan(s,1,2,new_property={'type':3,'area':-1,'iyy':1,'izz':1,'ixx':1})
    with pytest.raises(ValueError):rbe3_plan(s,1,[{'nodes':[1,2],'weight':1}])
    with pytest.raises(ValueError):rbe3_plan(s,1,[{'nodes':[2],'weight':.0001}])
    assert s.document.tokens()==before
    plan=rbe2_plan(s,[2,3],master=1);s.create_material('Other',1,1,.3)
    with pytest.raises(Exception):adopt_plan(s,plan)


@pytest.mark.parametrize('identifier',[1.5,True,0,-1])
def test_noninteger_or_nonpositive_node_ids_rejected(identifier):
    s=session()
    with pytest.raises(ValueError,match='positive integers'):rbe2_plan(s,[identifier,2])
