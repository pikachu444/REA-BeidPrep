import pytest

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.cards import CardError, CardRegistry
from caelab_prep.reconstruction.cards.material_attachment import (
    attachment_family, attachments, prepare_attachment, commit_attachment)
from caelab_prep.reconstruction.cards.session import capture, commit


def model():
    s = PrepSession(); s.new_document('Attached material', {'mass': 'kg', 'length': 'mm', 'time': 'ms'})
    mat = s.create_material('Steel', 1e-6, 210000, .3)['card_id']
    s.create_material('Other', 2e-6, 100000, .2)
    return s, mat


@pytest.mark.parametrize('keyword', [k for k in CardRegistry.builtin().keywords() if attachment_family(k)])
def test_every_registered_attachment_is_a_blank_material_owned_draft(keyword):
    s, mat = model(); before = s.document.tokens()
    d = prepare_attachment(s, mat, keyword)
    assert d.material_id == 1 and d.after_id == mat
    assert d.candidate.text.splitlines()[0] == keyword + '/1'
    assert all(not f.text.strip() for f in d.candidate.fields if not f.path.startswith('header.'))
    assert s.document.tokens() == before


def test_multiple_failures_single_eos_order_undo_redo_and_project_roundtrip(tmp_path):
    s, mat = model(); original = s.document.tokens()
    one = commit_attachment(s, prepare_attachment(s, mat, '/FAIL/JOHNSON'))['card_id']
    d = prepare_attachment(s, mat, '/FAIL/JOHNSON')
    assert len(d.existing) == 1 and d.after_id == one
    two = commit_attachment(s, d)['card_id']
    three = commit_attachment(s, prepare_attachment(s, mat, '/EOS/LINEAR'))['card_id']
    cards = s._find_card(mat).cards; index = next(i for i,c in enumerate(cards) if c.id == mat)
    assert [c.id for c in cards[index:index+4]] == [mat, one, two, three]
    assert len(attachments(s, 1, '/FAIL')) == 2
    before = s.document.tokens()
    with pytest.raises(CardError, match='already has /EOS'):
        prepare_attachment(s, mat, '/EOS/POLYNOMIAL')
    assert s.document.tokens() == before
    p = tmp_path/'attached.caeprep'; s.save_project(p)
    reopened = PrepSession(); reopened.open_project(p)
    assert reopened.document.tokens() == s.document.tokens()
    for _ in range(3): s.undo()
    assert s.document.tokens() == original
    for _ in range(3): s.redo()
    assert s.document.tokens() == before


def test_cannot_retarget_material_header_and_stale_draft_cannot_apply():
    s, mat = model(); d = prepare_attachment(s, mat, '/FAIL/JOHNSON'); before = s.document.tokens()
    first = d.candidate.schema.header_fields[0]
    with pytest.raises(CardError, match='retain its material ID'):
        commit_attachment(s, d, d.candidate.edit({'header.'+first: 2}))
    assert s.document.tokens() == before
    s.create_material('changed', 1e-6, 100, .2); before = s.document.tokens()
    with pytest.raises(Exception, match='changed'): commit_attachment(s, d)
    assert s.document.tokens() == before


def test_included_material_adds_to_owning_root_without_editing_include(tmp_path):
    src = tmp_path/'material.inc'
    raw = '/MAT/LAW1/19\nMaterial\n' + f'{1e-6:20g}\n{210000:20g}{.3:20g}\n'
    src.write_text(raw)
    root = tmp_path/'root.rad'; root.write_text('/BEGIN\nRoot\n      2026\n#include material.inc\n/END\n')
    s = PrepSession(); s.open_rad(root)
    mat = next(x['id'] for x in s.list_cards() if x['keyword'].startswith('/MAT/'))
    material_resource = s._find_card(mat); before = material_resource.render()
    d = prepare_attachment(s, mat, '/FAIL/JOHNSON')
    assert d.after_id is None and d.target.resource_id == s._root_id
    result = commit_attachment(s, d)
    assert material_resource.render() == before == raw.encode()
    assert result['resource_id'] != material_resource.id
    assert s.card_text(result['card_id']).startswith('/FAIL/JOHNSON/19\n')


def test_duplicate_material_ids_are_not_guessed():
    s, mat = model()
    other = next(x['id'] for x in s.list_cards() if x['keyword'] == '/MAT/LAW1/2')
    d = prepare_attachment(s, other, '/FAIL/JOHNSON')
    target = capture(s, other)
    from caelab_prep.reconstruction.cards import CardDocument
    card = CardDocument(target.source, CardRegistry.builtin().get('/MAT/LAW1'), target.version)
    field = next(f for f in card.fields if f.path.startswith('header.') and f.spec.role == 'identity')
    commit(s, target, card.edit({field.path: 1}))
    with pytest.raises(CardError, match='ambiguous'): prepare_attachment(s, mat, '/FAIL/JOHNSON')


def test_invalid_attached_id_does_not_reinterpret_unit_as_material(tmp_path):
    p = tmp_path/'bad.rad'; p.write_text('/BEGIN\nR\n      2026\n/EOS/LINEAR/-7/1\n\n/FAIL/JOHNSON/invalid/1\n\n/END\n')
    s=PrepSession(); s.open_rad(p)
    assert attachments(s, 1) == ()
