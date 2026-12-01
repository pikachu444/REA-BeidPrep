"""Automatic mapped edges retain curvature without changing explicit seeds."""
import math

import numpy as np
import pytest

from caelab_prep.reconstruction.structured_surface import (
    Candidate, Side, assign_intervals, curvature_intervals,
)


class CircleArc:
    def __init__(self, radius=4.76, angle=math.pi, reverse=False):
        self.radius, self.angle, self.reverse = radius, angle, reverse
        self.mass = radius * angle
        self.parameter_interval = (0., angle)
        self.start, self.end = self.Value(0.), self.Value(angle)

    def Value(self, parameter):
        return np.array([self.radius * math.cos(parameter),
                         (-1 if self.reverse else 1) * self.radius * math.sin(parameter), 0.])

    def Tangent(self, parameter):
        return np.array([-self.radius * math.sin(parameter),
                         (-1 if self.reverse else 1) * self.radius * math.cos(parameter), 0.])

    def UniformParameters(self, count):
        return np.arange(1, count - 1) / (count - 1)


def candidate():
    return Candidate(0, tuple(Side(((edge, True),)) for edge in range(4)))


@pytest.mark.parametrize("radius", [4.76, 1e-4, 1000.])
def test_semicircle_obeys_curvature_scale_and_retains_opposite_arcs(radius):
    arcs = [CircleArc(radius, reverse=reverse) for reverse in (False, True)]
    counts = [curvature_intervals(arc, 2.) for arc in arcs]
    assert counts == [7, 7]  # ceil(pi * 2), independent of curve radius.
    for arc, count in zip(arcs, counts):
        assert arc.mass / count <= radius / 2.
    first, second = [np.array([arc.Value(t) for t in np.linspace(0., math.pi, count + 1)])
                     for arc, count in zip(arcs, counts)]
    assert np.all(first[1:-1, 1] > 0) and np.all(second[1:-1, 1] < 0)


def test_disabled_curvature_sizing_still_keeps_arc_distinct_from_its_chord():
    assert curvature_intervals(CircleArc(), 0.) >= 2


def test_straight_edge_does_not_need_a_curve_parameter_binding():
    class Line:
        mass = 76.
        start, end = (0., 0., 0.), (76., 0., 0.)
    assert curvature_intervals(Line(), 2.) == 1


def test_curved_opposite_edges_receive_the_same_sufficient_count():
    lengths = {0: 76., 1: math.pi * 4.76, 2: 76., 3: math.pi * 4.76}
    old, _, _ = assign_intervals([candidate()], lengths, 12.5)
    assert old == {0: 6, 1: 1, 2: 6, 3: 1}  # Original complex-CAD failure.
    counts, kept, rejected = assign_intervals([candidate()], lengths, 12.5,
                                             minimum_counts={1: 7, 3: 7})
    assert counts == {0: 6, 1: 7, 2: 6, 3: 7}
    assert kept == [candidate()] and not rejected


def test_explicit_low_seed_is_not_changed_to_satisfy_automatic_curvature():
    lengths = {edge: 14.9539810310874 for edge in range(4)}
    fixed = {1: 1}
    counts, kept, rejected = assign_intervals([candidate()], lengths, 12.5, fixed,
                                             minimum_counts={3: 7})
    assert fixed == {1: 1} and not counts and not kept
    assert "Fixed edge counts are retained" in rejected[0]


def test_shared_opposite_chain_propagates_the_curvature_minimum():
    faces = [candidate(), Candidate(1, tuple(Side(((edge, True),)) for edge in (4, 3, 5, 6)))]
    counts, kept, rejected = assign_intervals(faces, {i: 10. for i in range(7)}, 12.5,
                                             minimum_counts={1: 7})
    assert counts[1] == counts[3] == counts[6] == 7
    assert len(kept) == 2 and not rejected
