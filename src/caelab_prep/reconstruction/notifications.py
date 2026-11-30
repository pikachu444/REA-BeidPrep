"""Session notes and explicit, reversible message suppression preferences."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Note:
    sequence: int
    time: str
    source: str
    text: str
    answer: str | None = None
    suppressed: bool = False


class Notes:
    """Keep the newest 300 session notes; preferences contain no note content.

    A question is suppressible only when the caller explicitly supplies its
    stable key and valid answer set. No document edit, file approval, or external
    action is authorized by this store itself.
    """
    capacity = 300

    def __init__(self, preferences=None, *, clock=None):
        self._notes = deque(maxlen=self.capacity)
        self._sequence = self._seen = 0
        self._clock = clock or (lambda: datetime.now().astimezone().isoformat(timespec='seconds'))
        self._hidden = {}
        if preferences is not None:
            if (not isinstance(preferences, dict) or type(preferences.get('schema')) is not int
                    or preferences['schema'] != 1 or not isinstance(preferences.get('hidden'), dict)):
                raise ValueError('Invalid message suppression preferences.')
            for key, row in preferences['hidden'].items():
                if (not isinstance(row, dict) or set(row) != {'answer', 'answers'}
                        or not isinstance(row['answers'], list)):
                    raise ValueError('Invalid stored message answer.')
                self.remember(key, row['answer'], row['answers'])

    @property
    def records(self):
        return tuple(self._notes)

    @property
    def unread(self):
        return min(len(self._notes), self._sequence - self._seen)

    @property
    def hidden_count(self):
        return len(self._hidden)

    def add(self, source, text, *, answer=None, suppressed=False):
        if not isinstance(source, str) or not isinstance(text, str) or not text.strip():
            raise ValueError('A note requires source and nonempty text.')
        if answer is not None and not isinstance(answer, str):
            raise ValueError('A recorded answer must be text.')
        self._sequence += 1
        note = Note(self._sequence, str(self._clock()), source, text, answer, bool(suppressed))
        self._notes.append(note)
        return note

    def mark_read(self):
        self._seen = self._sequence

    @staticmethod
    def _choice(key, answer, answers):
        if not isinstance(key, str) or not key.strip():
            raise ValueError('A message needs a stable nonempty key.')
        choices = tuple(answers)
        if (not choices or any(not isinstance(choice, str) or not choice for choice in choices)
                or len(choices) != len(set(choices)) or answer not in choices):
            raise ValueError('The remembered answer must belong to the exact valid choice set.')
        return choices

    def remember(self, key, answer, answers):
        choices = self._choice(key, answer, answers)
        self._hidden[key] = {'answer': answer, 'answers': list(choices)}

    def answer(self, key, answers):
        row = self._hidden.get(key)
        if row is None:
            return None
        choices = tuple(answers)
        # Button order is presentation; adding/removing an outcome invalidates
        # a remembered decision until the user sees the question again.
        if set(choices) != set(row['answers']) or len(choices) != len(row['answers']):
            return None
        return row['answer']

    def show_all(self):
        count = len(self._hidden)
        self._hidden.clear()
        return count

    def preferences(self):
        return {'schema': 1, 'hidden': {key: {'answer': row['answer'], 'answers': list(row['answers'])}
                                      for key, row in self._hidden.items()}}
