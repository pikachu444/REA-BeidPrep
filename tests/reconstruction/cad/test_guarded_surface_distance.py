"""A missed interior foot must be recovered without filling trim holes."""
import numpy as np
import pytest

from caelab_prep.reconstruction.cad.guarded_surface_distance import (
    GuardedSurfaceCandidates, GuardedSurfaceDistance,
)


def test_closer_sample_seeds_a_native_stationary_point():
    pytest.importorskip('OCC.Core.Geom')
    from OCC.Core.Geom import Geom_Plane
    from OCC.Core.gp import gp_Pnt, gp_Dir, gp_Pln
    surface = Geom_Plane(gp_Pln(gp_Pnt(0., 0., 0.), gp_Dir(0., 0., 1.)))

    class Incomplete:
        def Perform(self, point):
            pass

        def NbPoints(self):
            return 2

        def Parameters(self, i):
            return float(i-1), .5

        def Point(self, i):
            return surface.Value(*self.Parameters(i))

    query = GuardedSurfaceCandidates(surface, (0., 1., 0., 1.))
    query.queries = [Incomplete()]
    query.Perform(gp_Pnt(.29, .5, .2))
    assert query.NbPoints() == 3
    assert query.Parameters(3) == pytest.approx((.29, .5))
    assert query.Point(3).Coord() == pytest.approx((.29, .5, 0.))
    query.Perform(gp_Pnt(0., .5, .2))
    assert query.NbPoints() == 2


def test_trimmed_out_interior_foot_is_rejected():
    pytest.importorskip('OCC.Core.BRepAlgoAPI')
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCC.Core.gp import gp_Pln, gp_Pnt, gp_Dir
    from caelab_prep.reconstruction.cad.midsurface import _faces

    plane = gp_Pln(gp_Pnt(0., 0., 0.), gp_Dir(0., 0., 1.))
    outer = BRepBuilderAPI_MakeFace(plane, 0., 10., 0., 10.).Face()
    hole = BRepBuilderAPI_MakeFace(plane, 4., 6., 4., 6.).Face()
    query = GuardedSurfaceDistance(_faces(BRepAlgoAPI_Cut(outer, hole).Shape()))
    target = np.array((5., 5., .1))
    assert np.linalg.norm(query(target)-target) == pytest.approx(np.hypot(1., .1), abs=1e-9)
