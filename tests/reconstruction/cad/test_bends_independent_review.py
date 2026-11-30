"""Independent topology and trim counterexamples for analytic bend bands."""
from copy import copy
import math

import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI', reason='pythonocc-core CAD runtime required')
from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Common
from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeVertex, BRepBuilderAPI_Transform
from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
from OCC.Core.BRepCheck import BRepCheck_Analyzer
from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
from OCC.Core.TopAbs import TopAbs_OUT
from OCC.Core.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec

from caelab_prep.reconstruction.cad import bends, extract_midsurface
from caelab_prep.reconstruction.cad.audit import surface_area, topology_summary
from caelab_prep.reconstruction.cad.midsurface import _faces
from fixture_geometry import box, cut
from test_bends import ORACLE, make_bend


@pytest.fixture
def real_bend_inputs(monkeypatch):
    original = bends.bend_bridges
    captured = {}

    def capture(built, walls, skins, edge_owners, solid, tolerance, cancel=None):
        captured.update(built=list(built), walls=list(walls), skins=skins,
                        edge_owners=edge_owners, solid=solid, tolerance=tolerance)
        return original(built, walls, skins, edge_owners, solid, tolerance, cancel=cancel)

    with monkeypatch.context() as patch:
        patch.setattr(bends, 'bend_bridges', capture)
        result = extract_midsurface(make_bend(ORACLE['cases'][0]))
    assert result.status == 'candidate' and not result.regions
    return captured


@pytest.mark.parametrize('reason', ['disconnected', 'different_thickness', 'outside_solid'])
def test_actual_edge_geometry_does_not_authorize_unproved_bands(real_bend_inputs, reason):
    inputs = real_bend_inputs
    original, _, _ = bends.bend_bridges(**inputs)
    assert len(original) == 2
    if reason == 'disconnected':
        inputs['edge_owners'] = []
    elif reason == 'different_thickness':
        unique = {}
        for wall in inputs['walls']:
            if wall.index not in unique:
                unique[wall.index] = copy(wall)
                unique[wall.index].thickness = 2. + wall.index * .2
        inputs['walls'] = [unique[wall.index] for wall in inputs['walls']]
    else:
        inputs['solid'] = box(2, 2, 2, (100, 100, 100))
    made, owners, unresolved = bends.bend_bridges(**inputs)
    assert not made and not owners
    if reason == 'outside_solid':
        assert len(unresolved) == 2
        assert all('source solid' in reason for _, _, reason in unresolved)


def test_splitting_axial_edges_does_not_omit_half_of_the_bend(real_bend_inputs):
    inputs = real_bend_inputs
    baseline, _, unresolved = bends.bend_bridges(**inputs)
    assert not unresolved and len(baseline) == 2
    expected = sum(surface_area(face) for face in baseline)
    built, walls = [], []
    slabs = [box(100, 100, 15, (-30, -30, 0)), box(100, 100, 15, (-30, -30, 15))]
    for face, wall in zip(inputs['built'], inputs['walls']):
        for slab in slabs:
            common = BRepAlgoAPI_Common(face, slab); common.Build()
            assert common.IsDone()
            pieces = _faces(common.Shape())
            built.extend(pieces); walls.extend([wall] * len(pieces))
    assert len(built) == 6
    assert sum(surface_area(face) for face in built) == pytest.approx(
        sum(surface_area(face) for face in inputs['built']), abs=1e-7)
    made, owners, unresolved = bends.bend_bridges(**dict(inputs, built=built, walls=walls))
    assert not unresolved
    assert sum(surface_area(face) for face in made) == pytest.approx(expected, abs=1e-7)
    assert {wall.index for wall in owners} <= {wall.index for wall in walls}


@pytest.mark.parametrize('angle,moved', [(0., False), (.53, False), (.53, True)])
def test_mixed_cylindrical_wall_retains_a_through_window(angle, moved):
    window = box(5, 2, 2, (7, -1, 10))
    if angle:
        transform = gp_Trsf(); transform.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(0, 0, 1)), angle)
        window = BRepBuilderAPI_Transform(window, transform, True).Shape()
    source = cut(make_bend(ORACLE['cases'][0]), window)
    point = gp_Pnt(9 * math.cos(angle), 9 * math.sin(angle), 11)
    if moved:
        transform = gp_Trsf(); transform.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(2, -1, 3)), .73)
        transform.SetTranslationPart(gp_Vec(71, -36, 19))
        source = BRepBuilderAPI_Transform(source, transform, True).Shape()
        point.Transform(transform)
    assert BRepClass3d_SolidClassifier(source, point, 1e-7).State() == TopAbs_OUT
    result = extract_midsurface(source)
    assert result.shape is not None
    vertex = BRepBuilderAPI_MakeVertex(point).Vertex()
    # A retained analytic skin must preserve its trimmed-away opening. A
    # support-cylinder bounding rectangle passes straight through this hole.
    distance = BRepExtrema_DistShapeShape(vertex, result.shape).Value()
    assert distance > .1, (distance, result.status, result.regions)
    assert BRepCheck_Analyzer(result.shape).IsValid()
    # This small opening is remote from the wall/bend attachments. It must
    # not erase both bend bands or disconnect the attached planar wall.
    assert topology_summary(result.shape)['components_by_shared_edges'] == 1
    assert not result.coverage_verified


def test_measured_opposite_skin_is_reported_as_paired_in_source_audit():
    result = extract_midsurface(make_bend(ORACLE['cases'][0]))
    owned_sources = {source for face in result.faces for source in face.source_faces}
    audit = {entry['index']: entry for entry in result.source_face_audit}
    assert owned_sources
    assert all(audit[source]['classification'] == 'paired_wall_skin' for source in owned_sources)
    assert not result.coverage_verified
