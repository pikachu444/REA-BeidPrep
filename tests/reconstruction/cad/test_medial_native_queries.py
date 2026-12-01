"""Native tests also runnable via the CAD runtime's standard-library unittest."""
import unittest

import numpy as np

try:
    import OCC.Core.BRepPrimAPI
    NATIVE = True
except ImportError:
    NATIVE = False


@unittest.skipUnless(NATIVE, 'PythonOCC runtime required')
class NativeMedialQueryTests(unittest.TestCase):
    def test_cached_distance_keeps_holes_and_trim_boundaries(self):
        from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
        from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCC.Core.gp import gp_Pln, gp_Pnt, gp_Dir
        from caelab_prep.reconstruction.cad.midsurface import _faces
        from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
        from caelab_prep.reconstruction.cad.cached_face_distance import CachedFaceDistance
        from caelab_prep.reconstruction.cad.parametric_face_distance import ParametricFaceDistance
        plane = gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1))
        face = _faces(BRepAlgoAPI_Cut(BRepBuilderAPI_MakeFace(plane, 0., 10., 0., 10.).Face(),
                                      BRepBuilderAPI_MakeFace(plane, 4., 6., 4., 6.).Face()).Shape())[0]
        exact, cached = FaceGroupProjector((face,)), CachedFaceDistance((face,))
        rng = np.random.default_rng(882)
        points = np.column_stack((rng.uniform(-1, 11, 150), rng.uniform(-1, 11, 150), rng.uniform(-2, 2, 150)))
        for point in points:
            self.assertAlmostEqual(np.linalg.norm(point-exact(point)), np.linalg.norm(point-cached(point)), delta=1e-9)
        self.assertAlmostEqual(np.linalg.norm(np.array((5., 5., 0.))-cached(np.array((5., 5., 0.)))), 1.)
        parametric = ParametricFaceDistance((face,))
        for point in points:
            self.assertAlmostEqual(np.linalg.norm(point-exact(point)), np.linalg.norm(point-parametric(point)), delta=1e-8)

    def test_parametric_sphere_keeps_seam_and_degenerate_pole_edges(self):
        from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeSphere
        from caelab_prep.reconstruction.cad.midsurface import _faces
        from caelab_prep.reconstruction.cad.parametric_face_distance import ParametricFaceDistance
        query = ParametricFaceDistance(_faces(BRepPrimAPI_MakeSphere(5.).Shape()))
        points = np.row_stack((np.zeros(3), np.random.default_rng(821).uniform(-8, 8, (50, 3))))
        for point in points:
            self.assertAlmostEqual(np.linalg.norm(point-query(point)), abs(np.linalg.norm(point)-5.), delta=1e-7)

    def test_negative_classifications_are_confirmed_against_a_through_hole(self):
        from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
        from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCC.Core.gp import gp_Ax2, gp_Pnt, gp_Dir
        from OCC.Core.TopAbs import TopAbs_OUT, TopAbs_IN
        from caelab_prep.reconstruction.cad.solid_classification import ConfirmedSolidClassifier
        solid = BRepAlgoAPI_Cut(BRepPrimAPI_MakeBox(6., 6., 6.).Shape(),
                    BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(3, 3, -1), gp_Dir(0, 0, 1)), 1., 8.).Shape()).Shape()
        class NegativeNative:
            def Perform(self, point, tolerance):
                pass
            def State(self):
                return TopAbs_OUT
        query = ConfirmedSolidClassifier(solid)
        query.native = NegativeNative()
        for point in np.random.default_rng(617).uniform(-1, 7, (400, 3)):
            expected = bool(np.all(point > 0) and np.all(point < 6) and np.sum((point[:2]-3)**2) > 1)
            query.Perform(gp_Pnt(*point), 1e-7)
            self.assertEqual(query.State() == TopAbs_IN, expected)

    def test_curved_cubic_patches_sew_as_one_native_shell(self):
        from OCC.Core.BRepCheck import BRepCheck_Analyzer
        from caelab_prep.reconstruction.cad.adaptive_medial_patches import CubicMedialPatches
        from caelab_prep.reconstruction.cad.audit import topology_summary
        mesher = CubicMedialPatches(lambda u, v: (np.array((u, v, u*u+v*v)), 3.),
                                    lambda p: abs(p[2]-p[0]**2-p[1]**2), tolerance=1e-8)
        result = mesher.generate(divisions=2)
        shape = mesher.brep(result)
        self.assertTrue(result.converged)
        self.assertTrue(BRepCheck_Analyzer(shape).IsValid())
        topology = topology_summary(shape)
        self.assertEqual(topology['face_count'], 8)
        self.assertEqual(topology['components_by_shared_edges'], 1)

    def test_interior_balls_do_not_cross_thin_walls_or_a_hole(self):
        from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
        from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCC.Core.gp import gp_Ax2, gp_Pnt, gp_Dir
        from OCC.Core.TopAbs import TopAbs_IN
        from caelab_prep.reconstruction.cad.solid_classification import ConfirmedSolidClassifier
        from caelab_prep.reconstruction.cad.interior_ball_classifier import InteriorBallClassifier
        solid = BRepAlgoAPI_Cut(BRepPrimAPI_MakeBox(3., 3., .2).Shape(),
            BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(1.5, 1.5, -1), gp_Dir(0, 0, 1)), .6, 2.).Shape()).Shape()
        query = InteriorBallClassifier(solid, ConfirmedSolidClassifier(solid))
        rng = np.random.default_rng(5721)
        points = np.column_stack((rng.uniform(-.1, 3.1, (800, 2)), rng.uniform(-.03, .23, 800)))
        for point in points:
            expected = bool(np.all(point[:2] > 0) and np.all(point[:2] < 3) and 0 < point[2] < .2
                            and np.sum((point[:2]-1.5)**2) > .6**2)
            query.Perform(gp_Pnt(*point), 1e-7)
            self.assertEqual(query.State() == TopAbs_IN, expected)
            # An immediate repeated query must reuse a safe interior ball.
            query.Perform(gp_Pnt(*point), 1e-7)
            self.assertEqual(query.State() == TopAbs_IN, expected)
        self.assertGreater(query.hits, 400)


if __name__ == '__main__':
    unittest.main()
