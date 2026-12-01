import numpy as np
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI', reason='pythonocc-core CAD runtime required')

from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCC.Core.gp import gp_Pln, gp_Pnt, gp_Dir
from caelab_prep.reconstruction.cad.boundary_distance import FaceBoundaryProjector
from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector


def rectangle(x0=0., x1=1., y0=0., y1=1.):
    return BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(), gp_Dir(0, 0, 1)), x0, x1, y0, y1).Face()


def test_parametric_boundary_completes_imported_edge_gap_without_replacing_native_edge(tmp_path):
    from OCC.Core.BRep import BRep_Builder, BRep_Tool
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.BRepLib import breplib
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    from OCC.Core.gp import gp_Vec
    from OCC.Core.Geom import Geom_Curve
    from caelab_prep.reconstruction.cad.io import write_brep
    face = rectangle()
    assert breplib.BuildCurves3d(face)
    iterator = TopExp_Explorer(face, TopAbs_EDGE)
    while iterator.More():
        edge = topods.Edge(iterator.Current()); iterator.Next()
        adaptor = BRepAdaptor_Curve(edge)
        if abs(adaptor.Value((adaptor.FirstParameter()+adaptor.LastParameter())/2).X()) < 1e-12:
            # A deliberately inconsistent import fixture. The face pcurve
            # stays at x=0 while its 3D edge is offset within its stored tolerance.
            curve, _, _ = BRep_Tool.Curve(edge)
            translated = Geom_Curve.DownCast(curve.Translated(gp_Vec(-.005, 0, 0)))
            edge.Free(True)
            BRep_Builder().UpdateEdge(edge, translated, .01)
            edge.Free(False)
            break
    else:
        raise AssertionError('Missing fixture boundary')
    original = FaceGroupProjector((face,))
    write_brep(face, tmp_path/'before.brep')
    completed = FaceBoundaryProjector((face,))
    point = np.array([-.002, .5, .001])
    assert np.allclose(original(point), [-.005, .5, 0], rtol=0, atol=1e-10)
    assert np.allclose(completed(point), [0, .5, 0], rtol=0, atol=1e-10)
    assert completed.last_candidate['kind'] == 'parametric_boundary'
    # Keeping the existing 3D representation is a separate part of this metric.
    assert np.allclose(completed(np.array([-.007, .5, .001])), [-.005, .5, 0], rtol=0, atol=1e-10)
    assert completed.last_candidate['kind'] == 'native'
    write_brep(face, tmp_path/'after.brep')
    assert (tmp_path/'before.brep').read_bytes() == (tmp_path/'after.brep').read_bytes()


def test_parametric_boundary_keeps_hole_and_outer_trim(tmp_path):
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.io import write_brep
    face = _faces(BRepAlgoAPI_Cut(rectangle(0, 3, 0, 3), rectangle(1, 2, 1, 2)).Shape())[0]
    face.Free(True)
    write_brep(face, tmp_path/'before.brep')
    projector = FaceBoundaryProjector((face,))
    for point, expected in (((1.4, 1.5, 1), (1, 1.5, 0)),
                            ((-1, .5, 1), (0, .5, 0)),
                            ((.4, .5, 1), (.4, .5, 0))):
        assert np.allclose(projector(np.array(point)), expected, rtol=0, atol=1e-9)
    write_brep(face, tmp_path/'after.brep')
    assert (tmp_path/'before.brep').read_bytes() == (tmp_path/'after.brep').read_bytes()


def test_located_curved_face_boundaries_use_world_coordinates(tmp_path):
    from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
    from OCC.Core.GeomAbs import GeomAbs_Cylinder
    from OCC.Core.TopLoc import TopLoc_Location
    from OCC.Core.TopoDS import topods
    from OCC.Core.gp import gp_Trsf, gp_Vec
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.io import write_brep
    face = next(face for face in _faces(BRepPrimAPI_MakeCylinder(2, 3).Shape())
                if BRepAdaptor_Surface(face).GetType() == GeomAbs_Cylinder)
    transform = gp_Trsf(); transform.SetTranslation(gp_Vec(7, -4, 5))
    face = topods.Face(face.Moved(TopLoc_Location(transform)))
    write_brep(face, tmp_path/'before.brep')
    projector = FaceBoundaryProjector((face,))
    for point, expected in (((10, -4, 6), (9, -4, 6)),
                            ((10, -4, 9), (9, -4, 8)),
                            ((7, -7, 4), (7, -6, 5))):
        assert np.allclose(projector(np.array(point)), expected, rtol=0, atol=1e-8)
    write_brep(face, tmp_path/'after.brep')
    assert (tmp_path/'before.brep').read_bytes() == (tmp_path/'after.brep').read_bytes()


def test_boundary_metric_points_restart_only_under_their_own_fingerprint(tmp_path):
    from fixture_geometry import box
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.transition_patches import MedialTransitionSampler
    from caelab_prep.reconstruction.cad.boundary_distance import DISTANCE_METHOD
    solid = box(10, 8, 2)
    faces = _faces(solid)
    levels = []
    for face in faces:
        u0, u1, v0, v1 = breptools.UVBounds(face)
        levels.append(BRep_Tool.Surface(face).Value((u0+u1)/2, (v0+v1)/2).Z())
    lower, upper = faces[int(np.argmin(levels))], faces[int(np.argmax(levels))]
    groups = ((upper,), (lower,))
    native = MedialTransitionSampler(solid, upper, lower, groups, checkpoint_directory=tmp_path/'native')
    native.point(.3, .4); native.save()
    before = (tmp_path/'native/checkpoint.json').read_bytes()
    assert native.signature['schema'] == 3 and 'group_distance_method' not in native.signature
    with pytest.raises(ValueError, match='point algorithm did not match'):
        MedialTransitionSampler(solid, upper, lower, groups, distance_method=DISTANCE_METHOD,
                                seed_directories=(tmp_path/'native',))
    current = MedialTransitionSampler(solid, upper, lower, groups, distance_method=DISTANCE_METHOD,
                                     checkpoint_directory=tmp_path/'completed-boundary')
    expected = current.point(.3, .4).copy(); current.save()
    assert current.solved_points == 1 and current.signature['schema'] == 4
    assert current.signature['group_distance_method'] == DISTANCE_METHOD
    assert expected[2] == pytest.approx(1., abs=1e-7)
    resumed = MedialTransitionSampler(solid, upper, lower, groups, distance_method=DISTANCE_METHOD,
                                     seed_directories=(tmp_path/'completed-boundary',))
    def unexpected(*args):
        raise AssertionError('A completed point under this metric was solved again')
    resumed.solver = unexpected
    assert np.array_equal(resumed.point(.3, .4), expected)
    assert resumed.solved_points == 0
    with pytest.raises(ValueError, match='point algorithm did not match'):
        MedialTransitionSampler(solid, upper, lower, groups, seed_directories=(tmp_path/'completed-boundary',))
    assert (tmp_path/'native/checkpoint.json').read_bytes() == before
