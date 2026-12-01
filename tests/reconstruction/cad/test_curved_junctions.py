from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI', reason='pythonocc-core CAD runtime required')

from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCC.Core.gp import gp_Pln, gp_Pnt, gp_Dir
from caelab_prep.reconstruction.cad.curved_junctions import (
    ParameterAnchor, parameter_footprint, filter_external_extensions,
    extend_offset_junctions,
)
from caelab_prep.reconstruction.cad.audit import surface_area


def rectangle(u0, u1, v0, v1):
    return BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), u0, u1, v0, v1).Face()


def test_complete_footprint_keeps_tiny_original_fragment_and_crossing_strip():
    source = rectangle(0, 1, 0, 1)
    tiny = rectangle(.2, .201, .2, .201)
    crossing = rectangle(.99, 3, .4, .41)
    outside = rectangle(2, 10, 2, 10)
    faces = [tiny, crossing, outside]
    kept, evidence = filter_external_extensions(faces, [(face, 0) for face in faces], {0: ParameterAnchor(source, 7)})
    assert len(kept) == 2 and kept[0].IsSame(tiny) and kept[1].IsSame(crossing)
    assert [record['excluded'] for record in evidence] == [False, False, True]
    assert evidence[2]['parameter_distance'] > 1


def test_normalized_parameter_map_keeps_source_overlap_and_preserves_source(tmp_path):
    from caelab_prep.reconstruction.cad.io import write_brep
    source = rectangle(10, 12, -3, -2)
    before = tmp_path/'before.brep'; after = tmp_path/'after.brep'
    write_brep(source, before)
    original = rectangle(.1, .9, .1, .9)
    extension = rectangle(1.1, 1.2, .2, .8)
    kept, evidence = filter_external_extensions([original, extension], [(original, 0), (extension, 0)],
        {0: ParameterAnchor(source, 8, (10., 12., -3., -2.))})
    write_brep(source, after)
    assert len(kept) == 1 and kept[0].IsSame(original)
    assert evidence[1]['parameter_distance'] == pytest.approx(.2, abs=1e-8)
    assert before.read_bytes() == after.read_bytes()


def test_parameter_footprint_preserves_circular_hole():
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    from OCC.Core.gp import gp_Circ, gp_Ax2
    from caelab_prep.reconstruction.cad.midsurface import _faces
    circle = gp_Circ(gp_Ax2(gp_Pnt(2, 2, 0), gp_Dir(0, 0, 1)), .5)
    wire = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(circle).Edge()).Wire()
    hole = BRepBuilderAPI_MakeFace(wire).Face()
    source = _faces(BRepAlgoAPI_Cut(rectangle(0, 4, 0, 4), hole).Shape())[0]
    footprint = parameter_footprint(source)
    assert surface_area(footprint) == pytest.approx(16-np.pi*.25, abs=1e-8)
    retained = rectangle(.1, .2, .1, .2)
    hole_fragment = rectangle(1.9, 2.1, 1.9, 2.1)
    kept, evidence = filter_external_extensions([retained, hole_fragment], [(retained, 0), (hole_fragment, 0)],
        {0: ParameterAnchor(source, 0)})
    assert len(kept) == 1 and kept[0].IsSame(retained)
    assert evidence[1]['excluded']


def test_inconclusive_footprint_or_entire_group_is_never_discarded(monkeypatch):
    from caelab_prep.reconstruction.cad import curved_junctions
    source = rectangle(0, 1, 0, 1)
    outside = rectangle(2, 3, 2, 3)
    kept, evidence = filter_external_extensions([outside], [(outside, 0)], {0: ParameterAnchor(source, 0)})
    assert len(kept) == 1 and not evidence[0]['excluded']
    def fail(*args):
        raise ValueError('Disconnected pcurve')
    monkeypatch.setattr(curved_junctions, 'parameter_footprint', fail)
    kept, evidence = filter_external_extensions([outside], [(outside, 0)], {0: ParameterAnchor(source, 0)})
    assert len(kept) == 1 and evidence[0]['inconclusive'] == 'Disconnected pcurve'


def test_extension_requires_original_adjacency_on_both_wall_sides(monkeypatch):
    from caelab_prep.reconstruction.cad import freeform
    uv = np.linspace(0, 1, 4)
    surface = freeform._tensor_surface(uv, uv, np.array([[[u, v, u*u] for v in uv] for u in uv]))
    face = BRepBuilderAPI_MakeFace(surface, 1e-7).Face()
    source = rectangle(0, 1, 0, 1)
    walls = [SimpleNamespace(kind='fitted', members=[0, 1], index=10),
             SimpleNamespace(kind='offset', members=[2, 3], index=11)]
    anchors = {0: ParameterAnchor(source, 0, (0., 1., 0., 1.)), 1: ParameterAnchor(source, 2)}
    skins = [SimpleNamespace(index=index) for index in range(4)]
    calls = []
    def trim(surface, solid):
        calls.append(solid)
        return face
    monkeypatch.setattr(freeform, '_trim_medial_surface', trim)
    output, owners, active, evidence = extend_offset_junctions([face, face], walls, anchors, skins, [{0, 2}], 'solid', lambda: None)
    assert not calls and not active and not evidence
    output, owners, active, evidence = extend_offset_junctions([face, face], walls, anchors, skins, [{0, 2}, {1, 3}], 'solid', lambda: None)
    assert calls == ['solid'] and owners == [0, 1] and set(active) == {0, 1}
    assert evidence[0]['extended'] and evidence[0]['adjacent_fitted_walls'] == [10]
    anchors[1] = ParameterAnchor(source, 3)
    output, owners, active, evidence = extend_offset_junctions([face, face], walls, anchors, skins, [{0, 2}, {1, 3}], 'solid', lambda: None)
    assert calls == ['solid', 'solid'] and set(active) == {0, 1}
    assert evidence[0]['extended']
