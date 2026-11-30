"""Transactional morph gestures shared by Qt dragging and numeric editing."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import numpy as np

from ..cae_core import PrepError
from .morph import NodeIncidence, prepare_morph


def drag_seeds(pressed, selected, points):
    selected = set(selected)
    return tuple(sorted(node for node in selected if node in points)) if pressed in selected and len(selected) > 1 else (pressed,)


@dataclass
class MorphGesture:
    """A preview owns original coordinates; it never mutates the document."""
    points: dict
    field: object
    seeds: tuple
    stamp: tuple
    owners: dict
    cancelled: bool = False

    @classmethod
    def create(cls, points, elements, seeds, *, stamp=(), owners=None,
               protected_owners=(), **options):
        field = prepare_morph(points, NodeIncidence(elements), seeds, **options)
        selected = field.seed_ids
        if not selected:
            raise PrepError("invalid_morph_seeds", "Choose at least one existing node.")
        owners = dict(owners or {})
        blocked = set(protected_owners)
        held = {owners[node] for node in (*selected, *field.ids) if owners.get(node) in blocked}
        if held:
            raise PrepError("protected_initial_state", "The gesture includes nodes in a solver-written initial state file.", {"resources": sorted(held)})
        baseline = {node: tuple(points[node]) for node in (*selected, *field.ids)}
        return cls(baseline, field, selected, stamp, owners)

    def positions(self, displacement):
        if self.cancelled:
            raise PrepError("cancelled_morph", "This gesture has ended.")
        delta = np.asarray(displacement, dtype=np.float64)
        followers = self.field.positions(delta)
        result = dict(zip(self.field.ids, map(tuple, followers)))
        result.update({node: tuple(np.asarray(self.points[node]) + delta) for node in self.seeds})
        return result

    def cancel(self):
        self.cancelled = True


class SessionMorph:
    """Native source ownership and one Undo entry for an entire gesture.

    Coordinate-only edits retain existing node/set/contact identities. Quality
    diagnostics belong in the view; they do not silently pin topology or reject
    an intended edit. Native field validity and concurrent edits are checked.
    """
    def __init__(self, session, *, protected_resources=()):
        self.session = session
        self.protected_resources = frozenset(protected_resources)

    def _stamp(self):
        s = self.session
        return s.document.id, s.document.revision, s._document_epoch, s.document.tokens()

    def begin(self, seeds=None, *, pressed=None, selected=(), **options):
        s = self.session
        with s._lock:
            s._require()
            view = s.mesh_view()
            points = dict(zip(view["node_ids"], view["points"]))
            if seeds is None:
                seeds = drag_seeds(pressed, selected, points)
            owners = {}
            for node, resources in view["node_resources"].items():
                if len(resources) == 1:
                    owners[node] = resources[0]
            protected = set(self.protected_resources)
            for resource in s._deck_resources():
                first = resource.raw.decode("latin1").splitlines()[0] if resource.raw else ""
                if resource.is_include and (resource.name.lower().endswith(".sta") or first.startswith("#RADIOSS STATE FILE")):
                    protected.add(resource.id)
            gesture = MorphGesture.create(points, [cell["nodes"] for cell in view["cells"]], seeds,
                stamp=self._stamp(), owners=owners, protected_owners=protected, **options)
            if any(node not in owners for node in gesture.points):
                raise PrepError("ambiguous_node_owner", "A moved node has more than one source definition.")
            return gesture

    def commit(self, gesture, displacement):
        return self.commit_positions(gesture,gesture.positions(displacement),label="Morph nodes")

    def commit_positions(self,gesture,positions,*,label="Move nodes"):
        s = self.session
        with s._lock:
            if gesture.cancelled:
                raise PrepError("cancelled_morph", "This gesture has ended.")
            if self._stamp() != gesture.stamp:
                gesture.cancel()
                raise PrepError("stale_morph", "The model changed during the gesture.")
            if set(positions)!=set(gesture.points):
                raise PrepError("invalid_node_move","The coordinate set differs from the prepared gesture.")
            grouped = defaultdict(dict)
            for node, xyz in positions.items():
                if xyz != gesture.points[node]:
                    grouped[gesture.owners[node]][str(node)] = tuple(float(format(float(x), ".12g")) for x in xyz)
            if not grouped or s.dispatcher is None:
                gesture.cancel()
                return None
            states = {rid: s.document.resources[rid].node_positions_state(values) for rid, values in grouped.items()}
            # Validation happens before the single atomic dispatcher operation.
            change = s.dispatcher.execute_many(states, label, expected_revision=s.document.revision, kind="structure")
            gesture.cancel()
            return change
