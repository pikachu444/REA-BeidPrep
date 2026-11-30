"""Independent native identity and transaction checks for deleted CAD faces."""
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.adoption import adopt_generated_parts, append_generated_cards
from caelab_prep.reconstruction.cad_mesh_ancestry import exact_part_face_map
from caelab_prep.reconstruction.shell_session import ShellEdit
from caelab_prep.reconstruction.surface_session import SurfaceRemesh
from test_cad_mesh_ancestry import fixture, status
from test_missing_surface_faces import remove_face
from test_partial_surface_remesh import replacement


@pytest.mark.parametrize('scope', ['subset', 'whole'])
def test_deleted_reference_is_checked_for_every_replacement_scope(tmp_path, scope):
    session, _, points, part, result = fixture(tmp_path)
    pid = result['parts'][0]['part_id']
    remove_face(session, result, delete_orphans=True)
    append_generated_cards(session, ['/GRSH3N/SH3N/19\nDeleted face\n         1\n'])
    before = session.document.tokens()
    service = SurfaceRemesh(session)
    faces = [0] if scope == 'subset' else [0, 1]
    check = service.preflight([pid], face_ids_by_part={pid: faces})
    row = replacement(part, pid) if scope == 'subset' else dict(deepcopy(part), part_id=pid)
    candidate = service.prepare(np.vstack([points, [.5, .5, 0.]]), [row], length_unit='mm')
    assert check['deleted_element_count'] == 2
    assert check['blocked'] and not candidate.admissible
    with pytest.raises(PrepError):
        service.commit(candidate)
    assert session.document.tokens() == before


def test_other_family_same_numeric_id_does_not_block_deleted_face_refill(tmp_path):
    session, digest, points, part, result = fixture(tmp_path)
    pid = result['parts'][0]['part_id']
    remove_face(session, result, delete_orphans=True)
    append_generated_cards(session, [
        '/NODE\n' + ''.join(f'{100+i:10d}{x:20.12E}{y:20.12E}{2.:20.12E}\n'
                            for i, (x, y) in enumerate([(10., 0.), (11., 0.), (11., 1.), (10., 1.)])),
        '/SHELL/900\n' + f'{1:10d}{100:10d}{101:10d}{102:10d}{103:10d}\n',
        '/GRSHEL/SHEL/19\nUnrelated physical shell\n         1\n'])
    reference = next(card for resource in session._deck_resources() for card in resource.cards
                     if card.keyword == '/GRSHEL/SHEL/19')
    reference_text = session.card_text(reference.id)
    service = SurfaceRemesh(session)
    assert not service.preflight([pid], face_ids_by_part={pid: [0]})['blocked']
    candidate = service.prepare(np.vstack([points, [.5, .5, 0.]]), [replacement(part, pid)], length_unit='mm')
    assert candidate.admissible, candidate.blocked
    service.commit(candidate)
    assert session.card_text(reference.id) == reference_text
    assert status(session, digest)['complete'] == (0, 1)


def test_two_missing_faces_refill_separately_preserving_same_card_middle_rows(tmp_path):
    session, digest, points, part, _ = fixture(tmp_path, adopt=False)
    points = np.vstack([points, [3., 0., 0.], [3., 1., 0.]])
    faces = {0: [[0, 1, 2], [0, 2, 3]], 1: [[1, 4, 5], [1, 5, 2]], 2: [[4, 6, 7], [4, 7, 5]]}
    part['blocks'] = {'triangle': sum(faces.values(), [])}
    part['cad_face_ids'] = {'triangle': [0, 0, 1, 1, 2, 2]}
    part['cad_binding'].update(face_ids=[0, 1, 2], face_body_ids={str(i): ['shell:0'] for i in faces})
    result = adopt_generated_parts(session, points, [part], length_unit='mm')
    pid = result['parts'][0]['part_id']
    original = session.mesh_view(mutable=True)['cells']
    retained = original[2:4]
    delete = ShellEdit(session)
    candidate = delete.prepare_delete([cell['id'] for cell in original[:2] + original[4:]], delete_orphans=True)
    assert candidate.admissible, candidate.blocked
    delete.commit(candidate)
    before = session.document.tokens()
    historical_ids = {cell['id'] for cell in original[:2] + original[4:]}
    historical_nodes = {node for cell in original[:2] + original[4:] for node in cell['nodes']}
    for face, expected in [(0, (0, 1)), (2, (0, 1, 2))]:
        row = deepcopy(part)
        row.update(part_id=pid, blocks={'triangle': faces[face]}, cad_face_ids={'triangle': [face, face]})
        row['cad_binding'].update(face_ids=[face], face_body_ids={str(face): ['shell:0']})
        service = SurfaceRemesh(session)
        candidate = service.prepare(points, [row], length_unit='mm')
        assert candidate.admissible, candidate.blocked
        assert historical_ids.isdisjoint(candidate.parts[0]['element_ids'])
        # Every reused node must be a proven current interface, never an old
        # missing vertex whose native ID happened to become available.
        allocated = {n for n in candidate.node_ids if n is not None} - set(candidate.retained_seam_node_ids)
        assert allocated.isdisjoint(historical_nodes)
        service.commit(candidate)
        assert status(session, digest)['complete'] == expected
        assert all(cell in session.mesh_view(mutable=True)['cells'] for cell in retained)
        target = tmp_path / f'after-{face}.caeprep'
        session.save_project(target)
        opened = PrepSession(); opened.open_project(target)
        assert opened.document.tokens() == session.document.tokens()
        assert status(opened, digest) == status(session, digest)
    after = session.document.tokens()
    session.undo(); session.undo()
    assert session.document.tokens() == before
    session.redo(); session.redo()
    assert session.document.tokens() == after


@pytest.mark.parametrize('mutation', ['source_bytes', 'revision', 'cad_uid'])
def test_missing_face_source_and_stale_candidate_are_atomic(tmp_path, mutation):
    session, _, points, part, result = fixture(tmp_path)
    pid = result['parts'][0]['part_id']
    remove_face(session, result, delete_orphans=True)
    row = replacement(part, pid)
    service = SurfaceRemesh(session)
    if mutation == 'cad_uid':
        row['cad_binding']['cad_uid'] = 'another-document-body'
    candidate = service.prepare(np.vstack([points, [.5, .5, 0.]]), [row], length_unit='mm')
    if mutation == 'source_bytes':
        Path(part['cad_binding']['shape_path']).write_bytes(b'Changed CAD topology')
    elif mutation == 'revision':
        append_generated_cards(session, ['/GRNOD/NODE/99\nIndependent edit\n         2\n'])
    before = session.document.tokens()
    with pytest.raises(PrepError):
        service.commit(candidate)
    assert session.document.tokens() == before


def test_reusing_deleted_native_row_in_another_card_is_not_a_missing_face(tmp_path):
    session, _, _, _, result = fixture(tmp_path)
    pid = result['parts'][0]['part_id']
    remove_face(session, result, delete_orphans=False)
    append_generated_cards(session, [f'/SH3N/{pid}\n{1:10d}{1:10d}{2:10d}{3:10d}\n'])
    before = session.document.tokens()
    with pytest.raises(PrepError, match='ancestry'):
        exact_part_face_map(session, result['parts'][0]['cad_binding'], include_deleted=True)
    assert session.document.tokens() == before
