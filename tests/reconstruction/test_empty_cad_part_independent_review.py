"""Controlled Qt checks of empty-PART discovery and authoritative CAD identity."""
from pathlib import Path

import pytest

from caelab_prep.application.feature_archives import load_feature, store_feature
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.reconstruction.cad_bindings import model_bindings
from caelab_prep.reconstruction.shell_session import ShellEdit
from test_cad_mesh_ancestry import status
from test_surface_independent_review import dialog_fixture, wait_for_mesh


def empty(session, result):
    service = ShellEdit(session)
    candidate = service.prepare_delete(result['parts'][0]['element_ids'], delete_orphans=True)
    assert candidate.admissible, candidate.blocked
    service.commit(candidate)
    assert not session.mesh_view()['cells']


@pytest.mark.parametrize('subset', [False, True])
def test_all_empty_part_review_cancel_restore_and_undo_keep_identity(tmp_path, qt_widgets, monkeypatch, subset):
    session, digest, result, dialog, calls = dialog_fixture(tmp_path, qt_widgets, monkeypatch, subset=subset)
    pid = result['parts'][0]['part_id']
    card = session._native_matches('PART', pid)[0]['id']
    part_text = session.card_text(card)
    empty(session, result)
    archive = tmp_path / 'empty.caeprep'; session.save_project(archive); session.open_project(archive)
    before = session.document.tokens()
    dialog.start()
    assert not calls and dialog.task is None
    assert dialog._pending_replacement['parts'] == {pid: [0] if subset else [0, 1]}
    assert dialog._pending_replacement['check']['element_count'] == 0
    dialog.replace_cancel.click()
    assert dialog._pending_replacement is None and session.document.tokens() == before
    dialog.start(); dialog.replace_confirm.click(); wait_for_mesh(dialog, qt_widgets)
    restored = dialog.adopt()
    assert restored is not None, dialog.status.text()
    assert [row['part_id'] for row in restored['parts']] == [pid]
    assert session._native_matches('PART', pid)[0]['id'] == card
    assert session.card_text(card) == part_text
    assert len(model_bindings(session)) == 1
    assert model_bindings(session)[0]['cad_uid'] == 'cad-body'
    assert status(session, digest)['complete'] == ((0,) if subset else (0, 1))
    session.undo(); assert session.document.tokens() == before
    dialog.close(); qt_widgets.processEvents()


@pytest.mark.parametrize('mutation', ['part_card', 'source_file', 'archived_body'])
def test_empty_part_stale_identity_cannot_fall_through_to_append(tmp_path, qt_widgets, monkeypatch, mutation):
    session, _, result, dialog, calls = dialog_fixture(tmp_path, qt_widgets, monkeypatch, subset=False)
    pid = result['parts'][0]['part_id']
    empty(session, result)
    dialog.cad_uid = 'cad-body'
    if mutation == 'part_card':
        card = session._native_matches('PART', pid)[0]['id']
        text = session.card_text(card); resource = session._find_card(card)
        session.dispatcher.execute(resource.id, resource.deleted_state(card), 'Delete old PART', kind='structure')
        append_generated_cards(session, [text])
    elif mutation == 'source_file':
        Path(dialog.source.text()).write_bytes(b'Changed file topology.')
    else:
        cad = load_feature(session, 'cad-document')
        body = next(body for body in cad['data']['bodies'] if body['uid'] == 'cad-body')
        cad['files'][body['brep']] = b'Changed authoritative CAD body; old recipe file still exists.'
        store_feature(session, 'cad-document', cad['data'], cad['files'])
    before = session.document.tokens()
    dialog.start()
    assert not calls and dialog.task is None
    assert dialog._pending_replacement is None, dialog.status.text()
    assert session.document.tokens() == before
    dialog.close(); qt_widgets.processEvents()
