"""Align a source chart with an explicitly selected nearest-face transition.

The transition must be a single graph s(t), with the selected opposing face on
the right. Both sides map to one chart with a fixed seam q=1/2. Cubic patches
therefore never force a smooth continuation through the distance-field crease.
"""
from __future__ import annotations

import numpy as np


class MedialTransitionChart:
    def __init__(self, oracle, selected_face):
        from .cached_face_distance import CachedFaceDistance
        opposing = oracle.solver.groups[1]
        if not any(selected_face.IsSame(face) for face in opposing):
            raise ValueError('The transition face must belong to the opposing original skin')
        others = tuple(face for face in opposing if not selected_face.IsSame(face))
        if not others:
            raise ValueError('A transition requires two competing original faces')
        self.oracle = oracle
        self.selected = CachedFaceDistance((selected_face,))
        self.others = CachedFaceDistance(others)
        self.rows = {}

    def seam(self, t):
        from scipy.optimize import brentq
        t = float(t)
        if t not in self.rows:
            def difference(s):
                point, _ = self.oracle.point(float(s), t)
                return float(np.linalg.norm(point-self.others(point))-np.linalg.norm(point-self.selected(point)))
            if difference(0.) >= 0 or difference(1.) <= 0:
                raise ValueError('The selected transition is not bracketed across the original source chart')
            # Nearby exact rows give a short trial bracket. Its endpoint signs
            # are checked; otherwise use the whole original row.
            low, high = 0., 1.
            if len(self.rows) >= 2:
                keys = sorted(self.rows)
                estimate = np.interp(t, keys, [self.rows[key] for key in keys])
                left, right = max(0., estimate-.025), min(1., estimate+.025)
                if difference(left) < 0 and difference(right) > 0:
                    low, high = left, right
            self.rows[t] = float(brentq(difference, low, high, xtol=1e-11))
        return self.rows[t]

    def source_coordinates(self, q, t):
        seam = self.seam(t)
        return (2*q*seam if q <= .5 else seam+2*(q-.5)*(1-seam)), t

    def chart_coordinates(self, s, t):
        seam = self.seam(t)
        return (.5*s/seam if s <= seam else .5+.5*(s-seam)/(1-seam)), t

    def point(self, q, t):
        return self.oracle.point(*self.source_coordinates(q, t))
