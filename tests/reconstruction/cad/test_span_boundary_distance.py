import numpy as np
import pytest

pytest.importorskip("OCC.Core.Geom")
from OCC.Core.Geom import Geom_BezierCurve
from OCC.Core.GeomAdaptor import GeomAdaptor_Curve
from OCC.Core.TColgp import TColgp_Array1OfPnt
from OCC.Core.gp import gp_Pnt

from caelab_prep.reconstruction.cad.span_boundary_distance import SpanBoundaryProjector


class EmptyExtrema:
    """The observed native return on a bounded nonlinear edge was zero candidates."""

    def __init__(self):
        poles = TColgp_Array1OfPnt(1, 3)
        for i, point in enumerate(((0, 0, 0), (.5, 0, 0), (1, 1, 0)), 1):
            poles.SetValue(i, gp_Pnt(*point))
        self.curve = GeomAdaptor_Curve(Geom_BezierCurve(poles))

    def Perform(self, point):
        pass

    def NbPoints(self):
        return 0


def test_empty_extrema_recovers_an_interior_foot_and_reuses_the_curve():
    projector = SpanBoundaryProjector(EmptyExtrema())
    # The quadratic Bezier is C(t) = (t, t^2, 0). Query a point on its normal.
    t = .9744454
    foot = np.array([t, t*t, 0.])
    target = foot + .1*np.array([-2*t, 1., 0.])
    projector.Perform(gp_Pnt(*target))
    assert projector.NbPoints() == 1
    np.testing.assert_allclose(projector.NearestPoint().Coord(), foot, rtol=0, atol=1e-12)
    samples = projector.samples
    projector.Perform(gp_Pnt(-1., -1., 0.))
    assert projector.samples is samples
    np.testing.assert_allclose(projector.NearestPoint().Coord(), (0., 0., 0.), rtol=0, atol=1e-14)


def test_nonempty_extrema_can_omit_the_closest_point():
    class IncompleteExtrema(EmptyExtrema):
        def NbPoints(self):
            return 1

        def NearestPoint(self):
            return self.curve.Value(0.)

    projector = SpanBoundaryProjector(IncompleteExtrema())
    projector.Perform(gp_Pnt(.5, .25, .1))
    np.testing.assert_allclose(projector.NearestPoint().Coord(), (.5, .25, 0.), atol=1e-12)
    projector.Perform(gp_Pnt(-1., -1., 0.))
    assert projector.recovered is None
    np.testing.assert_allclose(projector.NearestPoint().Coord(), (0., 0., 0.), atol=1e-14)
