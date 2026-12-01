import numpy as np
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI', reason='pythonocc-core CAD runtime required')
from OCC.Core.gp import gp_Pnt
from OCC.Core.TopAbs import TopAbs_IN, TopAbs_OUT, TopAbs_ON, TopAbs_UNKNOWN
from fixture_geometry import box
from caelab_prep.reconstruction.cad.support_classification import SupportRayClassifier


def test_original_box_oriented_rays_preserve_inside_outside_and_cad(tmp_path):
    from caelab_prep.reconstruction.cad.io import write_brep
    solid = box(10, 8, 2)
    write_brep(solid, tmp_path/'before.brep')
    classifier = SupportRayClassifier(solid)
    for position, expected in (((5, 4, 1), 'inside'), ((-1, 4, 1), 'outside'), ((5, 4, 3), 'outside')):
        evidence = classifier.support_evidence(gp_Pnt(*position), 1e-7)
        assert evidence['state'] == expected
        assert len(evidence['rays']) == 3
    classifier.Perform(gp_Pnt(5, 4, 0), 1e-7)
    assert classifier.State() == TopAbs_ON
    assert classifier.rechecks == classifier.promotions == 0
    write_brep(solid, tmp_path/'after.brep')
    assert (tmp_path/'before.brep').read_bytes() == (tmp_path/'after.brep').read_bytes()


def test_three_rays_do_not_fill_through_hole_or_concavity():
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
    from fixture_geometry import cylinder
    from OCC.Core.TopAbs import TopAbs_SOLID
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    shaped = BRepAlgoAPI_Cut(box(10, 10, 3), cylinder(2, 5, (5, 5, -1))).Shape()
    solid = topods.Solid(TopExp_Explorer(shaped, TopAbs_SOLID).Current())
    classifier = SupportRayClassifier(solid)
    assert classifier.support_evidence(gp_Pnt(5, 5, 1.5), 1e-7)['state'] == 'outside'
    assert classifier.support_evidence(gp_Pnt(1, 1, 1.5), 1e-7)['state'] == 'inside'
    classifier.Perform(gp_Pnt(5, 5, 1.5), 1e-7)
    assert classifier.State() == TopAbs_OUT and classifier.promotions == 0
    notched = BRepAlgoAPI_Cut(box(10, 10, 3), box(6, 6, 5, (5, 5, -1))).Shape()
    solid = topods.Solid(TopExp_Explorer(notched, TopAbs_SOLID).Current())
    classifier = SupportRayClassifier(solid)
    assert classifier.support_evidence(gp_Pnt(8, 8, 1.5), 1e-7)['state'] == 'outside'


def test_closed_cavities_overlapping_shells_and_compounds_are_not_inferred():
    from OCC.Core.BRep import BRep_Builder
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCC.Core.TopoDS import TopoDS_Solid, TopoDS_Compound, topods
    from OCC.Core.TopAbs import TopAbs_SOLID, TopAbs_SHELL
    from OCC.Core.TopExp import TopExp_Explorer
    cavity = BRepAlgoAPI_Cut(box(10, 10, 10), box(2, 2, 2, (4, 4, 4))).Shape()
    cavity = topods.Solid(TopExp_Explorer(cavity, TopAbs_SOLID).Current())
    with pytest.raises(ValueError, match='one closed shell'):
        SupportRayClassifier(cavity)
    builder = BRep_Builder()
    overlap = TopoDS_Solid(); builder.MakeSolid(overlap)
    for solid in (box(3, 3, 3), box(3, 3, 3, (1, 1, 1))):
        builder.Add(overlap, TopExp_Explorer(solid, TopAbs_SHELL).Current())
    with pytest.raises(ValueError, match='valid original solid|one closed shell'):
        SupportRayClassifier(overlap)
    compound = TopoDS_Compound(); builder.MakeCompound(compound)
    builder.Add(compound, box(2, 2, 2)); builder.Add(compound, box(2, 2, 2, (1, 1, 1)))
    with pytest.raises(ValueError, match='one valid original solid'):
        SupportRayClassifier(compound)


def test_reversed_solid_and_one_reversed_face_are_rejected():
    from OCC.Core.BRep import BRep_Builder
    from OCC.Core.TopoDS import TopoDS_Shell, TopoDS_Solid
    from caelab_prep.reconstruction.cad.midsurface import _faces
    solid = box(4, 4, 4)
    with pytest.raises(ValueError, match='outward orientation|valid original solid'):
        SupportRayClassifier(solid.Reversed())
    builder = BRep_Builder(); shell = TopoDS_Shell(); builder.MakeShell(shell)
    for index, face in enumerate(_faces(solid)):
        builder.Add(shell, face.Reversed() if index == 0 else face)
    shell.Closed(True)
    wrong = TopoDS_Solid(); builder.MakeSolid(wrong); builder.Add(wrong, shell)
    with pytest.raises(ValueError, match='valid original solid|opposite oriented'):
        SupportRayClassifier(wrong)


def test_trim_edge_tangent_and_failed_intersection_stay_unresolved(monkeypatch):
    from fixture_geometry import cylinder
    classifier = SupportRayClassifier(box(2, 2, 2))
    assert classifier._ray_state(np.array([1., 1., 1.]), np.array([1., 1., 1.]), 1e-7)['state'] == 'unresolved'
    cylinder_classifier = SupportRayClassifier(cylinder(2, 3))
    tangent = cylinder_classifier._ray_state(np.array([2., -3., 1.]), np.array([0., 1., 0.]), 1e-7)
    assert tangent['state'] == 'unresolved'
    def incomplete(*args):
        raise RuntimeError('deliberate incomplete native query')
    monkeypatch.setattr(classifier, '_support_hits', incomplete)
    assert classifier.support_evidence(gp_Pnt(1, 1, 1), 1e-7)['state'] == 'unresolved'


def test_only_unanimous_complete_evidence_can_promote_native_out(monkeypatch):
    classifier = SupportRayClassifier(box(2, 2, 2))
    class Outside:
        def Perform(self, *args): pass
        def State(self): return TopAbs_OUT
        def Rejected(self): return False
    classifier.native = Outside()
    classifier.Perform(gp_Pnt(1, 1, 1), 1e-7)
    assert classifier.State() == TopAbs_IN and classifier.promotions == 1
    classifier.Perform(gp_Pnt(3, 1, 1), 1e-7)
    assert classifier.State() == TopAbs_OUT and classifier.promotions == 1
    monkeypatch.setattr(classifier, 'support_evidence', lambda *args: dict(state='unresolved', rays=[]))
    classifier.Perform(gp_Pnt(1, 1, 1), 1e-7)
    assert classifier.State() == TopAbs_UNKNOWN and classifier.promotions == 1
    with pytest.raises(ValueError, match='tolerance 1e-7'):
        classifier.Perform(gp_Pnt(1, 1, 1), .001)


def test_unknown_hole_trim_cannot_remove_an_entry_and_promote_out(monkeypatch):
    import OCC.Core.BRepClass as native_classification
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
    from OCC.Core.GeomAbs import GeomAbs_Cylinder
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCC.Core.TopAbs import TopAbs_SOLID
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    from fixture_geometry import cylinder
    shaped = BRepAlgoAPI_Cut(box(10, 10, 10), cylinder(2, 12, (5, 5, -1))).Shape()
    solid = topods.Solid(TopExp_Explorer(shaped, TopAbs_SOLID).Current())
    classifier = SupportRayClassifier(solid)
    query = gp_Pnt(5, 5, 5)
    assert classifier.support_evidence(query, 1e-7)['state'] == 'outside'
    original_classifier = native_classification.BRepClass_FaceClassifier
    class Unknown:
        def State(self): return TopAbs_UNKNOWN
    def unknown_only_on_hole(face, *args):
        if BRepAdaptor_Surface(face).GetType() == GeomAbs_Cylinder:
            return Unknown()
        return original_classifier(face, *args)
    monkeypatch.setattr(native_classification, 'BRepClass_FaceClassifier', unknown_only_on_hole)
    classifier.Perform(query, 1e-7)
    assert classifier.State() == TopAbs_UNKNOWN and classifier.promotions == 0
    assert classifier.last_evidence['support_recheck']['state'] == 'unresolved'
    assert all(row['reason'] == 'incomplete_support_intersection'
               for row in classifier.last_evidence['support_recheck']['rays'])

