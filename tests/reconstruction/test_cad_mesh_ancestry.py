from hashlib import sha256

import numpy as np
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.application.feature_archives import load_feature, store_feature
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.adoption import adopt_generated_parts, append_generated_cards
from caelab_prep.reconstruction.cad.archive import store_worker_result, materialize
from caelab_prep.reconstruction.cad_mesh_ancestry import face_mesh_status
from caelab_prep.reconstruction.shell_session import ShellEdit
from caelab_prep.reconstruction.surface_session import SurfaceRemesh


def fixture(tmp_path, *, adopt=True, tags=True):
    s = PrepSession()
    s.new_document('Face origin', {'mass': 'kg', 'length': 'mm', 'time': 's'})
    mat = s.create_material('M', 1e-6, 1000, .3)['card_id']
    prop = s.create_shell_property('Shell', 1)['card_id']
    folder = tmp_path / 'worker'
    folder.mkdir()
    (folder / 'shape.brep').write_bytes(b'Independent synthetic BREP identity fixture.\n')
    store_worker_result(s, {'status': 'completed', 'adoptable': True, 'operation': 'import',
        'bodies': [{'uid': 'cad-body', 'name': 'Face origin', 'brep': 'shape.brep',
                    'topology': {'face_count': 3}, 'metadata': {'units': 'mm'}}]}, folder)
    body, source = materialize(s, tmp_path / 'source', 'cad-body')[0]
    digest = sha256(source.read_bytes()).hexdigest()
    p = np.array([[0., 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [2, 0, 0], [2, 1, 0]])
    binding = {'cad_uid': body['uid'], 'shape_path': str(source), 'shape_sha256': digest,
        'body_id': 'shell:0', 'body_ids': ['shell:0'], 'face_ids': [0, 1],
        'face_body_ids': {'0': ['shell:0'], '1': ['shell:0']}, 'ownership': 'occt-topology', 'length_unit': 'mm'}
    part = {'name': 'Both faces, one PART', 'blocks': {'triangle': [[0, 1, 2], [0, 2, 3]], 'quad': [[1, 4, 5, 2]]},
            'material_id': mat, 'property_id': prop, 'cad_binding': binding}
    if tags:
        part['cad_face_ids'] = {'triangle': [0, 0], 'quad': [1]}
    result = adopt_generated_parts(s, p, [part], length_unit='mm') if adopt else None
    return s, digest, p, part, result


def status(s, digest):
    return face_mesh_status(s, 'cad-body', digest, [0, 1, 2])


def delete(s, eids):
    op = ShellEdit(s)
    candidate = op.prepare_delete(eids, delete_orphans=False)
    assert candidate.admissible, candidate.blocked
    op.commit(candidate)


def test_same_part_per_face_deletion_undo_reopen_and_source_file_loss(tmp_path):
    s, digest, p, part, result = fixture(tmp_path)
    assert status(s, digest)['complete'] == (0, 1)
    assert status(s, digest)['absent'] == (2,)
    eids = result['parts'][0]['element_ids']
    delete(s, [eids[0]])
    current = status(s, digest)
    assert current['partial'] == (0,) and current['complete'] == (1,)
    assert current['faces'][0]['current_cells'] == 1 and current['faces'][0]['original_cells'] == 2
    delete(s, [eids[1]])
    assert status(s, digest)['absent'] == (0, 2)
    assert status(s, digest)['complete'] == (1,)  # Same native PART still exists.
    s.undo()
    assert status(s, digest)['partial'] == (0,)
    s.redo()
    target = tmp_path / 'faces.caeprep'
    s.save_project(target)
    from pathlib import Path
    Path(part['cad_binding']['shape_path']).unlink()
    reopened = PrepSession()
    reopened.open_project(target)
    assert status(reopened, digest) == status(s, digest)
    delete(reopened, [eids[2]])
    assert status(reopened, digest)['absent'] == (0, 1, 2)


def test_adoption_archive_is_in_same_undo(tmp_path):
    s, digest, p, part, _ = fixture(tmp_path, adopt=False)
    before = s.document.tokens()
    assert status(s, digest)['absent'] == (0, 1, 2)
    revision = s.document.revision
    adopt_generated_parts(s, p, [part], length_unit='mm')
    assert s.document.revision == revision + 1
    assert status(s, digest)['complete'] == (0, 1)
    s.undo()
    assert s.document.tokens() == before
    assert status(s, digest)['absent'] == (0, 1, 2)
    s.redo()
    assert status(s, digest)['complete'] == (0, 1)


@pytest.mark.parametrize('tags', [None, {'quad': [1]}, {'triangle': [0], 'quad': [1]},
    {'triangle': [0., 0.], 'quad': [1]}, {'triangle': [0, 8], 'quad': [1]}, {'triangle': [False, False], 'quad': [1]}])
def test_invalid_tags_fail_before_native_mutation(tmp_path, tags):
    s, digest, p, part, _ = fixture(tmp_path, adopt=False)
    if tags is None:
        tags = []
    part['cad_face_ids'] = tags
    before = s.document.tokens()
    with pytest.raises(PrepError, match='face'):
        adopt_generated_parts(s, p, [part], length_unit='mm')
    assert s.document.tokens() == before


def test_legacy_mapping_is_unknown_not_part_based_meshed(tmp_path):
    s, digest, p, part, result = fixture(tmp_path, tags=False)
    assert status(s, digest)['unknown'] == (0, 1)
    assert status(s, digest)['absent'] == (2,)
    delete(s, result['parts'][0]['element_ids'])
    assert status(s, digest)['unknown'] == (0, 1)


@pytest.mark.parametrize('change', ['connectivity', 'renumber', 'new', 'duplicate', 'card_identity', 'missing_node'])
def test_changed_or_untracked_rows_are_not_false_absent_or_complete(tmp_path, change):
    s, digest, p, part, result = fixture(tmp_path)
    cell = s.mesh_view()['cells'][0]
    resource = s._find_card(cell['card_id'])
    text = s.card_text(cell['card_id'])
    if change == 'connectivity':
        lines = text.splitlines(True)
        lines[1] = f"{cell['id']:10d}{1:10d}{3:10d}{2:10d}\n"
        s.dispatcher.execute(resource.id, resource.replaced_state(cell['card_id'], ''.join(lines)), 'Change connectivity', kind='structure')
    elif change == 'renumber':
        lines = text.splitlines(True)
        lines[1] = f'{900:10d}' + lines[1][10:]
        s.dispatcher.execute(resource.id, resource.replaced_state(cell['card_id'], ''.join(lines)), 'Renumber element', kind='structure')
    elif change in {'new', 'duplicate'}:
        eid = 900 if change == 'new' else cell['id']
        append_generated_cards(s, [f"/SH3N/{cell['part_id']}\n{eid:10d}{1:10d}{2:10d}{3:10d}\n"])
    elif change == 'card_identity':
        s.dispatcher.execute(resource.id, resource.deleted_state(cell['card_id']), 'Delete block', kind='structure')
        append_generated_cards(s, [text])
    else:
        node = next(card for card in resource.cards if card.keyword == '/NODE')
        lines = s.card_text(node.id).splitlines(True)
        s.dispatcher.execute(resource.id, resource.replaced_state(node.id, ''.join([lines[0], *lines[2:]])), 'Delete referenced node', kind='structure')
    current = status(s, digest)
    assert 0 in current['unknown']
    assert not current['complete'] or current['complete'] == (1,)


def test_remesh_replaces_map_even_if_native_ids_are_reused(tmp_path):
    s, digest, p, part, result = fixture(tmp_path)
    pid = result['parts'][0]['part_id']
    row = dict(part, part_id=pid, blocks={'quad': [[0, 1, 2, 3], [1, 4, 5, 2]]}, cad_face_ids={'quad': [0, 1]})
    before = status(s, digest)
    op = SurfaceRemesh(s)
    candidate = op.prepare(p, [row], length_unit='mm')
    assert candidate.admissible, candidate.blocked
    op.commit(candidate)
    current = status(s, digest)
    assert current['complete'] == (0, 1)
    assert current['faces'][0]['original_cells'] == 1
    s.undo()
    assert status(s, digest) == before
    s.redo()
    assert status(s, digest) == current
    row.pop('cad_face_ids')
    op = SurfaceRemesh(s)
    candidate = op.prepare(p, [row], length_unit='mm')
    op.commit(candidate)
    assert status(s, digest)['unknown'] == (0, 1)


@pytest.mark.parametrize('change', ['uid', 'sha', 'asset', 'faces', 'part_id'])
def test_wrong_cad_or_corrupt_mapping_does_not_reuse_face_numbers(tmp_path, change):
    s, digest, p, part, result = fixture(tmp_path)
    if change == 'uid':
        assert face_mesh_status(s, 'other-body', digest, [0, 1])['unknown'] == (0, 1)
        return
    if change == 'sha':
        assert face_mesh_status(s, 'cad-body', '0' * 64, [0, 1])['unknown'] == (0, 1)
        return
    archive = load_feature(s, 'cad-mesh-sources')
    entry = next(iter(archive['data']['face_ancestry'].values()))
    if change == 'asset':
        archive['files'][entry['asset']] = b'bad'
    elif change == 'faces':
        entry['face_ids'] = [0]
    else:
        entry['part_id'] = 999
    store_feature(s, 'cad-mesh-sources', archive['data'], archive['files'])
    assert status(s, digest)['unknown'] == (0, 1)


def test_deleted_part_is_absent_but_reused_part_identity_is_unknown(tmp_path):
    s, digest, p, part, result = fixture(tmp_path)
    pid = result['parts'][0]['part_id']
    part_card = s._native_matches('PART', pid)[0]
    text = s.card_text(part_card['id'])
    delete(s, result['parts'][0]['element_ids'])
    owner = s._find_card(part_card['id'])
    s.dispatcher.execute(owner.id, owner.deleted_state(part_card['id']), 'Delete empty PART', kind='structure')
    assert status(s, digest)['absent'] == (0, 1, 2)
    append_generated_cards(s, [text])
    assert status(s, digest)['unknown'] == (0, 1)


def test_large_native_ids_are_not_truncated(tmp_path):
    s, digest, p, part, _ = fixture(tmp_path, adopt=False)
    # Reserve high IDs with a valid unrelated native element, then adopt above it.
    append_generated_cards(s, ['/NODE\n' + ''.join(f'{4_000_000_000+i:10d}{float(i):20.12E}{9.:20.12E}{9.:20.12E}\n' for i in range(3)),
        '/SH3N/99\n' + f'{4_000_000_000:10d}{4_000_000_000:10d}{4_000_000_001:10d}{4_000_000_002:10d}\n'])
    result = adopt_generated_parts(s, p, [part], length_unit='mm')
    assert min(result['parts'][0]['element_ids']) > 2**31
    assert status(s, digest)['complete'] == (0, 1)


def test_geometry_revision_invalidates_entire_face_inventory(tmp_path):
    s, digest, p, part, result = fixture(tmp_path)
    cad = load_feature(s, 'cad-document')
    body = cad['data']['bodies'][0]
    cad['files'][body['brep']] = b'Another exact BREP with different topology.'
    changed = sha256(cad['files'][body['brep']]).hexdigest()
    store_feature(s, 'cad-document', cad['data'], cad['files'])
    assert status(s, changed)['unknown'] == (0, 1, 2)
    assert status(s, digest)['unknown'] == (0, 1, 2)


def test_reassigning_elements_is_unknown_instead_of_deleted(tmp_path):
    s, digest, p, part, result = fixture(tmp_path)
    cell = s.mesh_view()['cells'][0]
    resource = s._find_card(cell['card_id'])
    text = s.card_text(cell['card_id'])
    s.dispatcher.execute(resource.id, resource.deleted_state(cell['card_id']), 'Retire block', kind='structure')
    text = text.replace(f"/SH3N/{cell['part_id']}", '/SH3N/900', 1)
    append_generated_cards(s, [text])
    assert status(s, digest)['unknown'] == (0,)
    assert status(s, digest)['complete'] == (1,)


def test_duplicate_node_inside_one_resource_cannot_certify_origin(tmp_path):
    s, digest, p, part, result = fixture(tmp_path)
    append_generated_cards(s, ['/NODE\n' + f'{1:10d}{0.:20.12E}{0.:20.12E}{0.:20.12E}\n'])
    assert status(s, digest)['unknown'] == (0,)
    assert status(s, digest)['complete'] == (1,)


def test_capacity_failure_is_preserved_and_adoption_is_atomic(tmp_path, monkeypatch):
    from caelab_prep.application.storage import ResourceCapacityError
    from caelab_prep.reconstruction import cad_mesh_ancestry as module
    s, digest, p, part, result = fixture(tmp_path)
    before = s.document.tokens()
    def fail(*args, **kwargs):
        raise ResourceCapacityError('insufficient_memory', 'Independent resource refusal')
    monkeypatch.setattr(module, 'require_memory', fail)
    with pytest.raises(ResourceCapacityError):
        status(s, digest)
    with pytest.raises(ResourceCapacityError):
        adopt_generated_parts(s, p, [part], length_unit='mm')
    assert s.document.tokens() == before
