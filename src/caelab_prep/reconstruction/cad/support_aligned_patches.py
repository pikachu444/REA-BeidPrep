"""Split failed cubic edges near a change of closest wall support."""
from __future__ import annotations

import numpy as np

from .adaptive_medial_patches import CubicMedialPatches, monomials


class SupportAlignedPatches(CubicMedialPatches):
    """Locate a competing pair of faces on the *parent* cubic edge.

    A candidate split is a parameter estimate only. Its vertex and thickness
    are always recomputed by the original point oracle. All child patches
    still undergo the ordinary edge, boundary and interior audits.

    Each projector must return a nearest XYZ point, store its winning face
    index in `last` and accept a tuple of faces as constructor input.
    """

    # Probe a second ring between the edge and the 1/7 interior stencil.
    # These positions are distinct from the independent BREP samples.
    weights = np.vstack((CubicMedialPatches.weights, [
        np.roll((.9*t, .9*(1-t), .1), side)
        for side in range(3) for t in (.25, .375, .5, .625, .75)
    ]))

    def __init__(self, *args, projectors, **kwargs):
        super().__init__(*args, **kwargs)
        self.projectors = tuple(projectors)
        self.singles = {}

    def _candidate(self, group, curve):
        from scipy.optimize import brentq

        projector = self.projectors[group]
        labels = []
        for t in (0., 1.):
            self.check()
            projector(curve(t))
            labels.append(projector.last)
        if labels[0] == labels[1]:
            return None
        pair = []
        for label in labels:
            key = group, label
            if key not in self.singles:
                self.singles[key] = type(projector)((projector.faces[label],))
            pair.append(self.singles[key])

        def gap(t):
            self.check()
            p = curve(t)
            return float(np.linalg.norm(p-pair[0](p))-np.linalg.norm(p-pair[1](p)))

        # Ties along an entire shared trim or at an endpoint need no new
        # seam. Avoid tiny children if the estimate lies close to a corner.
        lo, hi = 1/64, 1-1/64
        if not gap(lo) < 0 < gap(hi):
            return None
        t = brentq(gap, lo, hi, xtol=1e-11)
        p = curve(t)
        closest = np.linalg.norm(p-projector(p))
        # A third face can hide the crossing. Also reject a discontinuity
        # in the projection even if the parameter interval has converged.
        if max(abs(np.linalg.norm(p-project(p))-closest) for project in pair) > self.tolerance*.01:
            return None
        return t

    def split_parameter(self, edge, owner):
        if self.edge_errors[edge] > self.tolerance:
            coeff = self.patch(owner)
            ends = np.eye(3)[[owner.index(i) for i in edge]]

            def curve(t):
                return monomials((1-t)*ends[0]+t*ends[1]) @ coeff

            candidates = [self._candidate(i, curve) for i in range(len(self.projectors))]
            interior = [t for t in candidates if t is not None]
            if interior:
                t = min(interior, key=lambda value: abs(value-.5))
                a, b = (self.uv[i] for i in edge)
                return (1-t)*a+t*b
        return super().split_parameter(edge, owner)
