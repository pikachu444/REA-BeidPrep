import json
from pathlib import Path
import sys
import zipfile
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.application.feature_archives import store_feature, load_feature, FeatureArchive
from caelab_prep.cae_core import PrepError
sys.path.insert(0,str(Path(__file__).parents[1]))
from test_node_morph import opened_grid


def test_workflow_state_and_binary_assets_undo_save_reopen(tmp_path):
    session=opened_grid(tmp_path);before=session.document.tokens();raw=b'\x00\xff own tensor array\0'
    changes=[];session.subscribe(changes.append)
    store_feature(session,'fibre',{'version':1,'layers':[0,45,90]},{'mapping.npz':raw})
    assert len(changes)==1 and load_feature(session,'fibre')['files']['mapping.npz']==raw
    session.undo();assert session.document.tokens()==before and load_feature(session,'fibre') is None
    session.redo();saved=session.document.tokens()
    state=load_feature(session,'fibre');state['data']['layers'].append(180)
    assert load_feature(session,'fibre')['data']['layers']==[0,45,90]
    project=tmp_path/'workflow.caeprep';session.save_project(project)
    other=PrepSession();other.open_project(project)
    assert other.document.tokens()==saved
    assert load_feature(other,'fibre')=={'data':{'version':1,'layers':[0,45,90]},'files':{'mapping.npz':raw}}
    store_feature(other,'fibre',{'version':2},{'profile.json':b'{}'})
    assert load_feature(other,'fibre')['files']=={'profile.json':b'{}'}
    other.undo();assert load_feature(other,'fibre')['files']=={'mapping.npz':raw}
    target=tmp_path/'solver'/'case_0000.rad';other.export_rad(target)
    assert '/BEGIN' in target.read_text() and 'mapping.npz' not in target.read_text()


def test_corrupt_asset_rejected_without_replacing_active_document(tmp_path):
    session=opened_grid(tmp_path);store_feature(session,'cad',{'source':'own'},{'geometry.brep':b'own CAD data'})
    project=tmp_path/'source.caeprep';session.save_project(project)
    with zipfile.ZipFile(project) as z:files={name:z.read(name) for name in z.namelist()}
    member=next(name for name in files if name.endswith('geometry.brep'));files[member]=b'bad CAD data'
    broken=tmp_path/'broken.caeprep'
    with zipfile.ZipFile(broken,'w') as z:
        for name,data in files.items():z.writestr(name,data)
    before=session.document.tokens()
    with pytest.raises(PrepError):session.open_project(broken)
    assert session.document.tokens()==before


@pytest.mark.parametrize('name',['../outside','/absolute','a/../../b','a\\b','a//b','a/./b'])
def test_asset_names_cannot_escape_container(tmp_path,name):
    session=opened_grid(tmp_path);before=session.document.tokens()
    with pytest.raises(ValueError):store_feature(session,'cad',{}, {name:b'a'})
    assert session.document.tokens()==before
