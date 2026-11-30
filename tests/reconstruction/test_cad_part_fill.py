from copy import deepcopy
from hashlib import sha256
import numpy as np
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.cad.archive import store_worker_result, load_document, materialize
from caelab_prep.reconstruction.cad_part_fill import CadPartFill


def fixture(tmp_path):
    s = PrepSession()
    s.new_document('CAD groups', {'mass': 'kg', 'length': 'mm', 'time': 's'})
    mat = s.create_material('M', 1e-6, 1000, .3)['card_id']
    folder = tmp_path / 'worker';folder.mkdir()
    (folder / 'mid.brep').write_bytes(b'Independent synthetic CAD asset fixture.\n')
    body = {'uid': 'mid', 'name': 'Mid', 'brep': 'mid.brep', 'provenance': 'midsurface',
            'topology': {'face_count': 2}, 'metadata': {'units': 'mm', 'face_properties': [{'index': 0, 'thickness': 1}, {'index': 1, 'thickness': 2}]}}
    store_worker_result(s, {'status': 'completed', 'adoptable': True, 'operation': 'midsurface', 'bodies': [body]}, folder)
    current, path = materialize(s, tmp_path / 'materialized', 'mid')[0]
    report = {'source_path': str(path), 'source_sha256': sha256(path.read_bytes()).hexdigest(), 'coordinate_unit': 'mm',
              'cad_face_bodies': [['shell:0'], ['shell:0']], 'cad_bodies': {'shell:0': {'kind': 'shell', 'index': 0, 'face_ids': [0, 1]}}}
    p = np.array([[0.,0,0],[1,0,0],[1,1,0],[0,1,0],[2,0,0],[2,1,0]])
    blocks = {'quad': np.array([[0,1,2,3],[1,4,5,2]])}
    parts = sorted(set(current['metadata']['face_part_ids'].values()))
    return s, mat, current, path, report, p, blocks, parts


def service(s, body, report):
    return CadPartFill(s, body['uid'], report['source_sha256'], body['metadata']['geometry_revision'])


def test_reuses_extracted_native_parts_and_properties_in_one_undo(tmp_path):
    s, mat, body, path, report, p, blocks, parts = fixture(tmp_path)
    before = {r.id:r.render() for r in s._deck_resources()}
    archive = load_document(s)
    props = {c['id']:s.card_text(c['id']) for c in s.list_cards() if c['keyword'].startswith('/PROP/')}
    revision = s.document.revision
    op = service(s, body, report)
    candidate = op.prepare(p, blocks, {'quad':[0,1]}, ownership=report, source_path=path, length_unit='mm', material_by_part={pid:mat for pid in parts})
    assert candidate.admissible, candidate.blocked
    assert {r.id:r.render() for r in s._deck_resources()} == before
    result = op.commit(candidate)
    from caelab_prep.reconstruction.cad_mesh_ancestry import face_mesh_status
    assert face_mesh_status(s, body['uid'], report['source_sha256'], [0, 1])['complete'] == (0, 1)
    assert s.document.revision == revision + 1
    assert [r['part_id'] for r in result['parts']] == parts
    assert len(s._native_matches('PART',parts[0])) == 1
    assert {c['id']:s.card_text(c['id']) for c in s.list_cards() if c['keyword'].startswith('/PROP/')} == props
    assert [c['part_id'] for c in s.mesh_view()['cells']] == parts
    cells = s.mesh_view()['cells']
    assert set(cells[0]['nodes']) & set(cells[1]['nodes']) == {2,3}
    for pid in parts:
        record = s._native_matches('PART',pid)[0]
        data = s._find_card(record['id']).card(record['id']).data
        assert int(s._find_card(record['id']).lines[data[1]][10:20]) == 1
    assert all(v['material_id'] == 1 for v in load_document(s)['data']['parts'].values())
    s.undo()
    assert {r.id:r.render() for r in s._deck_resources()} == before and load_document(s) == archive
    s.redo()
    out = tmp_path/'filled.caeprep';s.save_project(out)
    other = PrepSession();other.open_project(out)
    assert other.mesh_view()['cells'] == s.mesh_view()['cells']
    assert load_document(other) == load_document(s)
    assert face_mesh_status(other, body['uid'], report['source_sha256'], [0, 1])['complete'] == (0, 1)


def test_repeated_fill_replaces_existing_elements_and_keeps_assignments(tmp_path):
    s, mat, body, path, report, p, blocks, parts = fixture(tmp_path)
    op = service(s,body,report)
    op.commit(op.prepare(p,blocks,{'quad':[0,1]},ownership=report,source_path=path,length_unit='mm',material_by_part={pid:mat for pid in parts}))
    before = {r.id:r.render() for r in s._deck_resources()}
    triangles = {'triangle':np.array([[0,1,2],[0,2,3],[1,4,5],[1,5,2]])}
    op = service(s,body,report)
    candidate = op.prepare(p,triangles,{'triangle':[0,0,1,1]},ownership=report,source_path=path,length_unit='mm')
    assert candidate.admissible, candidate.blocked
    op.commit(candidate)
    assert len(s.mesh_view()['cells']) == 4 and all(c['type']=='triangle' for c in s.mesh_view()['cells'])
    assert sorted(c['part_id'] for c in s.mesh_view()['cells']) == [parts[0],parts[0],parts[1],parts[1]]
    s.undo();assert {r.id:r.render() for r in s._deck_resources()} == before


def test_missing_material_requires_explicit_selection(tmp_path):
    s, mat, body, path, report, p, blocks, parts = fixture(tmp_path)
    before = s.document.tokens()
    with pytest.raises(PrepError,match='Select a material explicitly'):
        service(s,body,report).prepare(p,blocks,{'quad':[0,1]},ownership=report,source_path=path,length_unit='mm')
    assert s.document.tokens() == before


def test_deleted_face_part_needs_explicit_fallback(tmp_path):
    s, mat, body, path, report, p, blocks, parts = fixture(tmp_path)
    deleted = s._native_matches('PART',parts[1])[0]
    owner = s._find_card(deleted['id'])
    s.dispatcher.execute(owner.id,owner.deleted_state(deleted['id']),'Delete empty group',kind='structure')
    op = service(s,body,report)
    with pytest.raises(PrepError,match='fallback PART'):
        op.prepare(p,blocks,{'quad':[0,1]},ownership=report,source_path=path,length_unit='mm',material_by_part={parts[0]:mat})
    candidate = op.prepare(p,blocks,{'quad':[0,1]},ownership=report,source_path=path,length_unit='mm',material_by_part={parts[0]:mat},own_part_id=parts[0])
    assert candidate.admissible, candidate.blocked
    op.commit(candidate)
    assert {c['part_id'] for c in s.mesh_view()['cells']} == {parts[0]}
    assert any('fallback' in item or 'explicit PART' in item for item in candidate.diagnostics)


@pytest.mark.parametrize('change',['hash','revision','faces','path','stale'])
def test_source_and_face_snapshot_are_required(tmp_path,change):
    s, mat, body, path, report, p, blocks, parts = fixture(tmp_path)
    before = s.document.tokens()
    altered = deepcopy(report)
    if change == 'hash':
        with pytest.raises(PrepError):CadPartFill(s,'mid','0'*64,1)
    elif change == 'revision':
        with pytest.raises(PrepError):CadPartFill(s,'mid',report['source_sha256'],2)
    else:
        op = service(s,body,report)
        if change == 'faces':altered['cad_face_bodies'].append(['face:2'])
        if change == 'path':path = tmp_path/'wrong.brep'
        if change == 'stale':s.create_shell_property('Edited',1);before=s.document.tokens()
        with pytest.raises(PrepError):op.prepare(p,blocks,{'quad':[0,1]},ownership=altered,source_path=path,length_unit='mm',material_by_part={pid:mat for pid in parts})
    assert s.document.tokens() == before


def test_mixed_empty_and_existing_parts_use_one_shared_replacement(tmp_path):
    s, mat, body, path, report, p, blocks, parts = fixture(tmp_path)
    op = service(s,body,report)
    op.commit(op.prepare(p,{'quad':blocks['quad'][:1]},{'quad':[0]},ownership=report,source_path=path,length_unit='mm',material_by_part={parts[0]:mat}))
    before = {r.id:r.render() for r in s._deck_resources()}
    op = service(s,body,report)
    candidate = op.prepare(p,blocks,{'quad':[0,1]},ownership=report,source_path=path,length_unit='mm',material_by_part={parts[1]:mat})
    assert candidate.admissible, candidate.blocked
    op.commit(candidate)
    cells=s.mesh_view()['cells']
    assert len(cells)==2 and len(set(cells[0]['nodes']) & set(cells[1]['nodes']))==2
    s.undo();assert {r.id:r.render() for r in s._deck_resources()}==before


def test_partial_empty_fill_cannot_publish_a_disconnected_coincident_seam(tmp_path):
    s, mat, body, path, report, p, blocks, parts = fixture(tmp_path)
    op=service(s,body,report)
    op.commit(op.prepare(p,{'quad':blocks['quad'][:1]},{'quad':[0]},ownership=report,source_path=path,length_unit='mm',material_by_part={parts[0]:mat}))
    before=s.document.tokens()
    op=service(s,body,report)
    candidate=op.prepare(p,{'quad':blocks['quad'][1:]},{'quad':[1]},ownership=report,source_path=path,length_unit='mm',material_by_part={parts[1]:mat})
    assert not candidate.admissible and any('locked CAD-edge mapping' in item['reason'] for item in candidate.blocked)
    with pytest.raises(PrepError):op.commit(candidate)
    assert s.document.tokens()==before


def test_multiple_loose_owner_part_fills_and_replaces_without_seam_inference(tmp_path):
    s,mat,body,path,report,p,blocks,parts=fixture(tmp_path)
    from caelab_prep.application.feature_archives import store_feature
    state=load_document(s)
    state['data']['bodies'][0]['metadata']['face_part_ids']={'0':parts[0],'1':parts[0]}
    store_feature(s,'cad-document',state['data'],state['files'])
    body=state['data']['bodies'][0]
    report['cad_face_bodies']=[['face:0'],['face:1']]
    op=service(s,body,report)
    candidate=op.prepare(p,blocks,{'quad':[0,1]},ownership=report,source_path=path,length_unit='mm',material_by_part={parts[0]:mat})
    assert candidate.admissible,candidate.blocked
    op.commit(candidate)
    op=service(s,body,report)
    candidate=op.prepare(p,blocks,{'quad':[0,1]},ownership=report,source_path=path,length_unit='mm')
    assert candidate.admissible,candidate.blocked
    op.commit(candidate)
    assert len(s.mesh_view()['cells'])==2


def test_identical_shape_hash_does_not_authorize_a_different_cad_uid(tmp_path):
    from caelab_prep.application.feature_archives import store_feature
    s,mat,body,path,report,p,blocks,parts=fixture(tmp_path)
    op=service(s,body,report)
    op.commit(op.prepare(p,blocks,{'quad':[0,1]},ownership=report,source_path=path,length_unit='mm',material_by_part={pid:mat for pid in parts}))
    state=load_document(s)
    other=deepcopy(state['data']['bodies'][0]);other['uid']='other'
    state['data']['bodies'].append(other)
    for part in state['data']['parts'].values():part['cad_uid']='other'
    store_feature(s,'cad-document',state['data'],state['files'])
    op=CadPartFill(s,'other',report['source_sha256'],other['metadata']['geometry_revision'])
    before=s.document.tokens()
    with pytest.raises(PrepError,match='exact archived CAD UID'):
        op.prepare(p,blocks,{'quad':[0,1]},ownership=report,source_path=path,length_unit='mm')
    assert s.document.tokens()==before
