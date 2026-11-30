import pytest

from caelab_prep.reconstruction.notifications import Notes


def test_301st_note_evicts_only_oldest_and_preserves_time_origin_answer():
    notes = Notes(clock=lambda: '2026-11-30T12:34:56+09:00')
    for index in range(301):
        notes.add('Preview', f'Own event {index}', answer='Wait' if index == 300 else None, suppressed=index == 300)
    assert len(notes.records) == 300 and notes.unread == 300
    assert notes.records[0].sequence == 2 and notes.records[0].text == 'Own event 1'
    assert notes.records[-1].sequence == 301 and notes.records[-1].answer == 'Wait'
    assert notes.records[-1].suppressed and notes.records[-1].source == 'Preview'
    assert all(note.time == '2026-11-30T12:34:56+09:00' for note in notes.records)
    notes.mark_read()
    assert notes.unread == 0
    notes.add('Export', 'Export succeeded')
    assert notes.unread == 1 and notes.records[-1].sequence == 302


def test_suppression_reopen_choice_change_and_reset_do_not_persist_session_text():
    notes = Notes()
    notes.add('Private model', 'Private model path')
    notes.remember('preview.wait', 'Wait', ('Wait', 'Stop'))
    saved = notes.preferences()
    assert 'Private' not in repr(saved)
    saved['hidden']['preview.wait']['answers'].append('Injected')
    assert notes.answer('preview.wait', ('Wait', 'Stop')) == 'Wait'
    reopened = Notes(notes.preferences())
    assert not reopened.records
    assert reopened.answer('preview.wait', ('Stop', 'Wait')) == 'Wait'
    assert reopened.answer('preview.wait', ('Wait',)) is None
    assert reopened.answer('preview.wait', ('Wait', 'Stop', 'Kill')) is None
    assert reopened.answer('another.question', ('Wait', 'Stop')) is None
    assert reopened.show_all() == 1 and reopened.hidden_count == 0
    assert reopened.answer('preview.wait', ('Wait', 'Stop')) is None


@pytest.mark.parametrize('key,answer,choices', [('', 'Yes', ['Yes']), ('q', 'Yes', ['No']), ('q', 'Yes', ['Yes', 'Yes']), ('q', None, ['Yes'])])
def test_invalid_remembered_choice_is_rejected(key, answer, choices):
    notes = Notes()
    with pytest.raises(ValueError):
        notes.remember(key, answer, choices)
    assert notes.hidden_count == 0


@pytest.mark.parametrize('value', [{'schema': 2, 'hidden': {}}, {'schema': True, 'hidden': {}},
    {'schema': 1.0, 'hidden': {}}, {'schema': 1, 'hidden': []},
    {'schema': 1, 'hidden': {'q': {'answer': 'Yes', 'answers': ['No']}}}])
def test_invalid_preferences_fail_explicitly(value):
    with pytest.raises(ValueError):
        Notes(value)
