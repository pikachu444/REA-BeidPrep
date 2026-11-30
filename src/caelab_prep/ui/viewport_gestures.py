"""Exclusive interactive gestures on the same native viewport."""

from __future__ import annotations

import weakref
from shiboken6 import isValid

_registrations = []


def unregister(dialog):
    _registrations[:] = [row for row in _registrations if row[0]() is not None and row[0]() is not dialog]


def register(dialog, viewport, label, active_callable):
    """Register a live tool; callbacks should not capture unrelated owners."""
    unregister(dialog)
    # Store even a self-capturing lambda on its owner, never in this registry.
    dialog._viewport_gesture_active = active_callable
    _registrations.append((weakref.ref(dialog), weakref.ref(viewport), str(label)))


def conflict(dialog, viewport):
    dead = []
    for row in _registrations:
        owner, target, label = row
        owner, target = owner(), target()
        if owner is None or target is None or not isValid(owner) or not isValid(target):
            dead.append(row)
            continue
        if owner is dialog or target is not viewport or not owner.isVisible():
            continue
        active = getattr(owner, "_viewport_gesture_active", None)
        if active is not None and active():
            return label
    for row in dead:
        _registrations.remove(row)
    return None
