import json
import shutil
from pathlib import Path
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.cad.archive import store_worker_result,load_document,materialize,update_properties,promote_body


def session():
    value=PrepSession();value.new_document('CAD archive',{'mass':'kg','length':'mm','time':'s'});return value


def report(folder,operation='import'):
    folder.mkdir();(folder/'body.brep').write_bytes(b'exact BREP bytes');(folder/'display.npz').write_bytes(b'display cache');(folder/'combined.brep').write_bytes(b'combined shared topology')
    return {'status':'completed','adoptable':True,'operation':operation,'bodies':[{'uid':'a','name':'Body','color':[1.,0.,0.],'visible':True,'style':'shaded_edges','opacity':1.,'part_id':None,'source_file':'/unavailable/source.step','provenance':'imported','recipe':{'operation':'import'},'metadata':{'units':'mm'},'brep':'body.brep','preview':{'file':'display.npz','display_only':True}}],'combined_brep':'combined.brep'}


def test_exact_assets_relocate_reopen_and_atomic_undo(tmp_path):
    s=session();folder=tmp_path/'job';r=report(folder);before=s.describe()['revision'];store_worker_result(s,r,folder,expected_revision=before)
    snapshot=load_document(s);assert len(snapshot['files'])==3 and len(snapshot['data']['bodies'])==1
    project=tmp_path/'saved.caeprep';s.save_project(project);shutil.rmtree(folder)
    moved=tmp_path/'moved';moved.mkdir();shutil.move(str(project),moved/'renamed.caeprep')
    other=PrepSession();other.open_project(moved/'renamed.caeprep');rows=materialize(other,tmp_path/'restored')
    assert rows[0][1].read_bytes()==b'exact BREP bytes'
    assert load_document(other)==snapshot
    s.undo();assert not load_document(s)['data']['bodies'];s.redo();assert load_document(s)==snapshot


def test_properties_promote_reuse_and_invalid_update_no_history(tmp_path):
    s=session();store_worker_result(s,report(tmp_path/'job'),tmp_path/'job');before=s.describe()['revision']
    with pytest.raises(ValueError):update_properties(s,'a',color=[2,0,0])
    assert s.describe()['revision']==before
    update_properties(s,'a',name='Changed',opacity=.2);assert load_document(s)['data']['bodies'][0]['name']=='Changed';s.undo()
    first=promote_body(s,'a');revision=s.describe()['revision'];second=promote_body(s,'a')
    assert first['part']==second['part'] and second['reused'] and s.describe()['revision']==revision


def test_midsurface_grouped_metadata_one_undo(tmp_path):
    s=session();store_worker_result(s,report(tmp_path/'source'),tmp_path/'source')
    result=report(tmp_path/'mid','midsurface');result['bodies'][0]['metadata'].update(source_uid='a',face_properties=[{'index':0,'thickness':1.04},{'index':1,'thickness':1.06},{'index':2,'thickness':None}])
    store_worker_result(s,result,tmp_path/'mid',replace_uids=['a'],mode='append',thickness_step=.1)
    data=load_document(s)['data'];assert len(data['bodies'])==2 and len(data['parts'])==3 and len(data['subsets'])==1
    assert sorted(prop['thickness'] for prop in data['properties'].values())==[0,1,1.1]
    assert all(prop['material_id'] is None for prop in data['properties'].values())
    assert data['bodies'][0]['opacity']==.15
    s.undo();data=load_document(s)['data'];assert len(data['bodies'])==1 and not data['parts'] and data['bodies'][0]['opacity']==1


def test_cancelled_or_stale_report_cannot_overwrite_document(tmp_path):
    s=session();r=report(tmp_path/'job');r['status']='cancelled'
    with pytest.raises(ValueError):store_worker_result(s,r,tmp_path/'job')
    assert not load_document(s)['data']['bodies']
    r['status']='completed'
    with pytest.raises(Exception):store_worker_result(s,r,tmp_path/'job',expected_revision=999)
    assert not load_document(s)['data']['bodies']


def test_native_shell_cards_and_cad_state_are_one_undo_with_unit_conversion(tmp_path):
    s=PrepSession();s.new_document('Metre model',{'mass':'kg','length':'m','time':'s'})
    store_worker_result(s,report(tmp_path/'source'),tmp_path/'source');before=[card['keyword'] for card in s.list_cards()]
    result=report(tmp_path/'mid','midsurface');result['bodies'][0]['metadata'].update(source_uid='a',units='mm',face_properties=[{'index':0,'thickness':2.},{'index':1,'thickness':None}])
    store_worker_result(s,result,tmp_path/'mid',replace_uids=['a'],mode='append')
    data=load_document(s)['data'];props=list(data['properties'].values());parts=list(data['parts'].values())
    assert len(props)==len(parts)==2
    for prop in props:
        text=s.card_text(prop['native_card_id']);assert text.startswith('/PROP/SHELL/')
        numeric=text.splitlines()[4];assert float(numeric[20:40])==pytest.approx(prop['thickness']/1000)
    for part in parts:
        text=s.card_text(part['native_card_id']);assert text.startswith('/PART/')
        assert text.splitlines()[2][10:20]==' '*10
    s.undo();assert [card['keyword'] for card in s.list_cards()]==before and len(load_document(s)['data']['bodies'])==1
    s.redo();assert len(load_document(s)['data']['properties'])==2


def test_promote_creates_native_part_once_and_undo_removes_both(tmp_path):
    s=session();store_worker_result(s,report(tmp_path/'source'),tmp_path/'source');before=len(s.list_cards());first=promote_body(s,'a');second=promote_body(s,'a')
    assert len(s.list_cards())==before+1 and second['reused']
    assert s.card_text(first['part']['native_card_id']).startswith('/PART/')
    s.undo();assert len(s.list_cards())==before and load_document(s)['data']['bodies'][0]['part_id'] is None


@pytest.mark.parametrize('name',['C:foo','C:/outside.brep','../outside.brep','/absolute.brep','a\\b.brep','a//b.brep','a/./b.brep','a\x00b.brep'])
def test_asset_names_are_canonical_and_platform_portable(name):
    from caelab_prep.reconstruction.cad.archive import _asset_path
    with pytest.raises(ValueError):_asset_path(name)


def test_materialization_rejects_symlink_escape_before_writing(tmp_path):
    s=session();store_worker_result(s,report(tmp_path/'job'),tmp_path/'job');snapshot=load_document(s);name=snapshot['data']['bodies'][0]['brep'];destination=tmp_path/'restore';destination.mkdir();outside=tmp_path/'outside';outside.mkdir();(destination/'jobs').symlink_to(outside,target_is_directory=True)
    with pytest.raises(ValueError,match='escaped'):materialize(s,destination)
    assert not list(outside.iterdir())


def test_mixed_field_marks_only_variable_face_properties_as_nominal(tmp_path):
    s=session();result=report(tmp_path/'mixed','midsurface')
    result['bodies'][0]['metadata'].update(
        face_properties=[{'index':0,'thickness':3.},{'index':1,'thickness':6.}],
        thickness_field={'schema':1,'state':'current','faces':[
            {'face_id':0,'value_kind':'samples','sample_count':5},
            {'face_id':1,'value_kind':'constant','sample_count':0,'thickness':6.},
        ]},
    )
    store_worker_result(s,result,tmp_path/'mixed')
    data=load_document(s)['data'];parts=list(data['parts'].values())
    variable=next(part for part in parts if part['face_indices']==[0])
    constant=next(part for part in parts if part['face_indices']==[1])
    assert variable['requires_spatial_thickness_field']
    assert data['properties'][str(variable['property_id'])]['nominal_only']
    assert not constant.get('requires_spatial_thickness_field')
    assert not data['properties'][str(constant['property_id'])].get('nominal_only')
    assert data['bodies'][0]['metadata']['analysis_requires_spatial_thickness_field']
