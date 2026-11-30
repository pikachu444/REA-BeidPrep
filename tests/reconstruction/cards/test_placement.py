from copy import deepcopy
from uuid import uuid4

import pytest

from caelab_prep.radioss.deck import DeckResource
from caelab_prep.cae_core import PrepError


SOURCE = b'/BEGIN\r\nFixture\r\n      2026\r\n/MAT/LAW1/7\r\nsteel\r\n# preserved\r\n/PART/4\r\npart\r\n/END\r\n'


def material(resource):
    return next(c.id for c in resource.cards if c.keyword.startswith('/MAT/'))


def test_anchored_insertion_keeps_location_comments_and_bytes():
    r = DeckResource(SOURCE)
    before = r.snapshot()
    state, identity = r.inserted_state('/FAIL/BIQUAD/7\r\n\r\n', after_id=material(r))
    assert r.render() == SOURCE
    r.restore(state)
    assert r.render() == SOURCE.replace(b'/PART/4', b'/FAIL/BIQUAD/7\r\n\r\n/PART/4')
    assert r.card(identity).keyword == '/FAIL/BIQUAD/7'
    reopened = DeckResource(SOURCE, resource_id=r.id)
    reopened.restore(r.snapshot())
    assert reopened.render() == r.render()
    r.restore(before)
    assert r.render() == SOURCE


def test_deleted_source_anchor_keeps_following_cards_in_place():
    r = DeckResource(SOURCE)
    mat = material(r)
    state, identity = r.inserted_state('/FAIL/BIQUAD/7\r\n\r\n', after_id=mat)
    r.restore(state)
    r.restore(r.deleted_state(mat))
    assert r.card(identity).start < next(c.start for c in r.cards if c.keyword == '/PART/4')
    assert r.render().count(b'# preserved') == 1


@pytest.mark.parametrize('with_comment', [False, True])
def test_deleted_created_anchor_preserves_child_and_order(with_comment):
    r = DeckResource(SOURCE)
    text = '/FAIL/BIQUAD/7\r\n' + ('# attachment comment\r\n' if with_comment else '')
    state, one = r.inserted_state(text, after_id=material(r)); r.restore(state)
    state, two = r.inserted_state('/EOS/LINEAR/7\r\n\r\n', after_id=one); r.restore(state)
    r.restore(r.deleted_state(one))
    assert one not in {c.id for c in r.cards}
    assert r.card(two).start < next(c.start for c in r.cards if c.keyword == '/PART/4')
    assert r.render().count(b'# attachment comment') == int(with_comment)
    reopened = DeckResource(SOURCE, resource_id=r.id); reopened.restore(r.snapshot())
    assert reopened.render() == r.render()


@pytest.mark.parametrize('bad', ['missing', 'self', 'cycle', 'end', 'legacy'])
def test_invalid_anchors_rejected_atomically(bad):
    r = DeckResource(SOURCE)
    state, one = r.inserted_state('/FAIL/BIQUAD/7\n', after_id=material(r))
    if bad == 'missing': state['created'][0]['after'] = str(uuid4())
    elif bad == 'self': state['created'][0]['after'] = one
    elif bad == 'cycle':
        two = str(uuid4())
        state['created'].append({'id': two, 'text': '/EOS/LINEAR/7\n', 'after': one})
        state['created'][0]['after'] = two
    elif bad == 'end': state['created'][0]['after'] = next(c.id for c in r.cards if c.keyword == '/END')
    else: state['state_version'] = 5
    before = deepcopy(r.snapshot())
    with pytest.raises(PrepError): r.restore(state)
    assert r.snapshot() == before and r.render() == SOURCE


def test_long_chain_has_no_python_recursion_limit_and_retains_all_ids():
    r = DeckResource(SOURCE)
    state = r.snapshot(); state['state_version'] = 6
    after = material(r)
    for index in range(1500):
        identity = str(uuid4())
        state['created'].append({'id': identity, 'text': f'/FAIL/BIQUAD/7\n# {index}\n', 'after': after})
        after = identity
    r.restore(state)
    assert len([c for c in r.cards if c.keyword.startswith('/FAIL/')]) == 1500
    assert r.card(after).start < next(c.start for c in r.cards if c.keyword == '/PART/4')


def test_unanchored_existing_state_stays_version_five():
    r = DeckResource(SOURCE)
    state, _ = r.inserted_state('/FAIL/BIQUAD/7\n')
    assert state['state_version'] == 5
    r.restore(state)
    assert r.snapshot()['state_version'] == 5
