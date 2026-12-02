"""Recover omitted stationary points on the original curve on a CAD face."""
import numpy as np

from .parametric_face_distance import ParametricFaceDistance


class SpanBoundaryProjector:
    """Recover an omitted minimum when a sampled curve point disproves the native result."""

    def __init__(self, native):
        self.native = native
        self.curve = native.curve
        self.samples = None
        self.recovered = None

    def _sample_spans(self):
        from OCC.Core.GeomAbs import GeomAbs_CN
        from OCC.Core.TColStd import TColStd_Array1OfReal
        from OCC.Core.gp import gp_Pnt, gp_Vec

        count = self.curve.NbIntervals(GeomAbs_CN)
        knots = TColStd_Array1OfReal(1, count+1)
        self.curve.Intervals(knots, GeomAbs_CN)
        breaks = [knots.Value(i) for i in range(1, count+2)]
        self.knot_points = [self.curve.Value(t) for t in breaks]
        self.samples = []
        point, tangent = gp_Pnt(), gp_Vec()
        for left, right in zip(breaks, breaks[1:]):
            if left >= right:
                continue
            # Take derivatives on the correct side of a knot. The knots
            # themselves remain candidates even if the tangent is discontinuous.
            ts = np.linspace(np.nextafter(left, right), np.nextafter(right, left), 33)
            positions, derivatives = [], []
            for t in ts:
                self.curve.D1(float(t), point, tangent)
                positions.append(point.Coord())
                derivatives.append(tangent.Coord())
            self.samples.append((ts, np.asarray(positions), np.asarray(derivatives)))
        self.sample_positions = np.vstack([np.asarray([p.Coord() for p in self.knot_points]),
                                           *(positions for _, positions, _ in self.samples)])

    def Perform(self, point):
        from OCC.Core.gp import gp_Pnt, gp_Vec
        from scipy.optimize import brentq

        self.recovered = None
        self.native.Perform(point)
        if self.samples is None:
            self._sample_spans()
        target = np.asarray(point.Coord())
        found = list(self.knot_points)
        if self.native.NbPoints():
            native_point = self.native.NearestPoint()
            delta = self.sample_positions - target
            distances = np.einsum('ij,ij->i', delta, delta)
            best_sample = int(np.argmin(distances))
            if distances[best_sample] >= point.SquareDistance(native_point):
                return
            found.extend((native_point, gp_Pnt(*self.sample_positions[best_sample])))
        position, tangent = gp_Pnt(), gp_Vec()

        def stationary(t):
            self.curve.D1(float(t), position, tangent)
            return float((np.asarray(position.Coord())-target) @ tangent.Coord())

        for ts, positions, derivatives in self.samples:
            slope = np.einsum('ij,ij->i', positions-target, derivatives)
            # The derivative of squared distance changes from negative to
            # positive at a strict minimum. Retain stationary sample nodes too.
            for t in ts[slope == 0.]:
                found.append(self.curve.Value(float(t)))
            for i in np.flatnonzero((slope[:-1] < 0.) & (slope[1:] > 0.)):
                t = brentq(stationary, ts[i], ts[i+1], xtol=1e-13)
                found.append(self.curve.Value(t))
        self.recovered = min(found, key=point.SquareDistance)

    def NbPoints(self):
        return 1 if self.recovered is not None else self.native.NbPoints()

    def NearestPoint(self):
        return self.recovered if self.recovered is not None else self.native.NearestPoint()


class SpanBoundaryFaceDistance(ParametricFaceDistance):
    """Use the same trimmed surfaces, pcurves and native surface projections."""

    def __init__(self, faces):
        super().__init__(faces)
        for _, _, edges, _ in self.records:
            for i, (projector, start, end, bounds) in enumerate(edges):
                if not (projector.constant or projector.linear or projector.circle is not None):
                    edges[i] = (SpanBoundaryProjector(projector), start, end, bounds)
