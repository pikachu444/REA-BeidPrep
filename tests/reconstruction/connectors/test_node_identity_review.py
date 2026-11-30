"""Native definitions, not collapsed display IDs, govern connector references."""
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.reconstruction.connectors.cards import block,i,r
from caelab_prep.reconstruction.connectors.geometry import Hole,build_group
from caelab_prep.reconstruction.connectors.service import rbe2_plan,rbe3_plan,line_plan,adopt_plan
from caelab_prep.reconstruction.connectors.bolts import bolt_plan


def row(identifier,point):return i(identifier)+''.join(r(value) for value in point)


def deck(tmp_path,kind,x):
    rows=[row(1,(0,0,0)),row(2,(1,0,0)),row(3,(0,1,0)),row(4,(0,0,10)),row(5,(1,0,10)),row(6,(0,1,10))]
    extra=row(1,(x,0,0));text='/BEGIN\nOwn duplicate-node fixture\n      2026         0\n'+f"{'kg':>20}{'mm':>20}{'ms':>20}\n"*2
    if kind=='same_block':text+=block('/NODE',*rows,extra)
    else:
        text+=block('/NODE',*rows)
        if kind=='separate_card':text+=block('/NODE',extra)
        elif kind=='include':
            (tmp_path/'duplicate.inc').write_text(block('/NODE',extra));text+='#include duplicate.inc\n'
    path=tmp_path/'duplicate_0000.rad';path.write_text(text+'/END\n');session=PrepSession();session.open_rad(path);return session


def group():
    return build_group([Hole('a',0,(0,0,0),(0,0,1),1,1,'OTHER',True,(1,2,3)),
                        Hole('b',0,(0,0,10),(0,0,1),1,1,'OTHER',True,(4,5,6))])


@pytest.mark.parametrize('kind',['same_block','separate_card','include'])
@pytest.mark.parametrize('x',[0,99])
def test_duplicate_native_nodes_rejected_by_all_connector_plans(tmp_path,kind,x):
    session=deck(tmp_path,kind,x);assert session._raw_node_counts()[1]==2
    before=session.document.tokens();revision=session.document.revision
    calls=[lambda:rbe2_plan(session,[1,2,3]),lambda:rbe3_plan(session,1,[{'nodes':[2,3],'weight':1}]),
        lambda:line_plan(session,1,2,new_property={'type':3,'area':1,'iyy':1,'izz':1,'ixx':1}),
        lambda:bolt_plan(session,[group()])]
    for call in calls:
        with pytest.raises(ValueError,match='Ambiguous native node ID'):call()
        assert session.document.tokens()==before and session.document.revision==revision


def test_duplicate_added_after_preparation_refuses_commit_atomically(tmp_path):
    session=deck(tmp_path,'none',0);plan=bolt_plan(session,[group()])
    append_generated_cards(session,[block('/NODE',row(1,(99,0,0)))],label='Own duplicate fixture')
    before=session.document.tokens();revision=session.document.revision
    with pytest.raises(PrepError):adopt_plan(session,plan)
    assert session.document.tokens()==before and session.document.revision==revision


def test_rivet_rims_share_one_native_coordinate_index(tmp_path,monkeypatch):
    session=deck(tmp_path,'none',0);calls=[];original=session.mesh_view
    def measured(*args,**kwargs):calls.append(1);return original(*args,**kwargs)
    monkeypatch.setattr(session,'mesh_view',measured)
    plan=bolt_plan(session,[group()]);assert len(plan.metadata['groups'])==1
    assert len(calls)==1
