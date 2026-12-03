import numpy as np
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI', reason='pythonocc-core CAD runtime required')


def creased_roof():
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace
    from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
    from OCC.Core.gp import gp_Pnt, gp_Vec
    from caelab_prep.reconstruction.cad.midsurface import _faces
    polygon = BRepBuilderAPI_MakePolygon()
    for point in ((0, 0, 0), (10, 0, 0), (10, 0, 2), (5, 0, 3), (0, 0, 2)):
        polygon.Add(gp_Pnt(*point))
    polygon.Close()
    solid = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(polygon.Wire()).Face(), gp_Vec(0, 10, 0)).Shape()
    faces = _faces(solid)
    horizontal = [face for face in faces if abs(BRepAdaptor_Surface(face).Plane().Axis().Direction().Z()) > .99]
    roofs = tuple(face for face in faces if .1 < abs(BRepAdaptor_Surface(face).Plane().Axis().Direction().Z()) < .99)
    assert len(horizontal) == 1 and len(roofs) == 2
    return solid, horizontal[0], roofs


def sampler(solid, anchor, roofs, **kwargs):
    from caelab_prep.reconstruction.cad.transition_patches import MedialTransitionSampler
    return MedialTransitionSampler(solid, anchor, roofs[0], ((anchor,), roofs), **kwargs)


def selected_right(sample):
    from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
    point = sample.point(1., .5)
    selected = min(sample.groups[1], key=lambda face: np.linalg.norm(point-FaceGroupProjector((face,))(point)))
    return next(i for i, face in enumerate(sample.faces) if face.IsSame(selected))


def test_actual_creased_medial_surface_uses_two_matching_boundaries(tmp_path):
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Sewing
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from caelab_prep.reconstruction.cad.audit import topology_summary
    from caelab_prep.reconstruction.cad.io import write_brep
    solid, anchor, roofs = creased_roof()
    write_brep(solid, tmp_path/'before.brep')
    sample = sampler(solid, anchor, roofs, checkpoint_directory=tmp_path/'points')
    # The finite roof has rounded medial end regions near x=0/10. This local
    # domain isolates its genuine two-plane crease, whose sides are planar.
    rows = sample.trace(selected_right(sample), (.2, .8, 0., 1.), np.linspace(0, 1, 5))
    pairs = sample.surfaces(rows, np.linspace(0, 1, 5))
    left, right = [pair[0] for pair in pairs]
    for v in np.linspace(0, 1, 31):
        assert left.Value(1., float(v)).Distance(right.Value(0., float(v))) < 1e-12
    for surface, _ in pairs:
        for u in np.linspace(0, 1, 11):
            for v in np.linspace(0, 1, 11):
                xyz = np.asarray(surface.Value(float(u), float(v)).Coord())
                distances = [np.linalg.norm(xyz-project(xyz)) for project in sample.projectors]
                assert abs(distances[0]-distances[1]) < 1e-6
    sewing = BRepBuilderAPI_Sewing(1e-6)
    for surface, _ in pairs:
        sewing.Add(BRepBuilderAPI_MakeFace(surface, 1e-7).Face())
    sewing.Perform()
    shape = sewing.SewedShape()
    assert BRepCheck_Analyzer(shape).IsValid()
    assert topology_summary(shape)['edge_counts']['two_face_interface'] == 1
    write_brep(solid, tmp_path/'after.brep')
    assert (tmp_path/'before.brep').read_bytes() == (tmp_path/'after.brep').read_bytes()


def test_scattered_transition_restart_does_not_resolve_completed_points(tmp_path):
    solid, anchor, roofs = creased_roof()
    first = sampler(solid, anchor, roofs, checkpoint_directory=tmp_path/'first')
    locations = ((.17, .28), (.5, .5), (.81, .67))
    expected = [first.point(*uv).copy() for uv in locations]
    first.save()
    second = sampler(solid, anchor, roofs, checkpoint_directory=tmp_path/'second', seed_directories=(tmp_path/'first',))
    def unexpected(*args):
        raise AssertionError('A completed point was solved again')
    second.solver = unexpected
    for uv, point in zip(locations, expected):
        assert np.array_equal(second.point(*uv), point)
    assert second.solved_points == 0 and len(second.reused) == 3
    second.save()


def test_transition_rejects_unbracketed_or_foreign_face(tmp_path):
    solid, anchor, roofs = creased_roof()
    sample = sampler(solid, anchor, roofs)
    selected = selected_right(sample)
    with pytest.raises(ValueError, match='does not bracket'):
        sample.trace(selected, (.6, 1., 0., 1.), np.linspace(0, 1, 5))
    wrong = next(i for i, face in enumerate(sample.faces) if face.IsSame(anchor))
    with pytest.raises(ValueError, match='opposing group'):
        sample.trace(wrong, (0., 1., 0., 1.), np.linspace(0, 1, 5))


def test_transition_seed_rejects_changed_point_semantics(tmp_path):
    solid, anchor, roofs = creased_roof()
    first = sampler(solid, anchor, roofs, checkpoint_directory=tmp_path/'first')
    first.point(.25, .25)
    first.save()
    with pytest.raises(ValueError, match='geometry or point algorithm'):
        sampler(solid, anchor, roofs, seed_directories=(tmp_path/'first',), point_tolerance=1e-8)


def test_public_transition_rows_recheck_domain_order_and_actual_distance_boundary():
    from dataclasses import replace
    solid, anchor, roofs = creased_roof()
    sample = sampler(solid, anchor, roofs)
    rows = sample.trace(selected_right(sample), (.2, .8, 0., 1.), np.linspace(0, 1, 5))
    values = np.linspace(0, 1, 5)
    with pytest.raises(ValueError, match='geometry and point algorithm'):
        sample.surfaces(replace(rows, point_fingerprint={}), values)
    coordinates = rows.coordinates.copy()
    coordinates[1, 1] = coordinates[2, 1]
    with pytest.raises(ValueError, match='ordered'):
        sample.surfaces(replace(rows, coordinates=coordinates), values)
    with pytest.raises(ValueError, match='source domain'):
        sample.surfaces(replace(rows, source_domain=(.6, .8, 0., 1.)), values)
    coordinates = rows.coordinates.copy()
    coordinates[:, 0] += .05
    points = np.array([sample.point(*uv) for uv in coordinates])
    with pytest.raises(ValueError, match='distance boundary'):
        sample.surfaces(replace(rows, coordinates=coordinates, points=points), values)
    other = next(i for i, face in enumerate(sample.faces)
                 if any(face.IsSame(roof) for roof in roofs) and i != rows.selected_face_index)
    with pytest.raises(ValueError, match='bracket direction'):
        sample.surfaces(replace(rows, selected_face_index=other), values)
    rows.point_fingerprint['pair_indices'][0] = -1
    assert sample.signature['pair_indices'][0] >= 0
    with pytest.raises(ValueError, match='geometry and point algorithm'):
        sample.surfaces(rows, values)


def test_matching_other_sampler_rows_can_be_reused_without_point_solves(tmp_path):
    solid, anchor, roofs = creased_roof()
    first = sampler(solid, anchor, roofs, checkpoint_directory=tmp_path/'points')
    rows = first.trace(selected_right(first), (.2, .8, 0., 1.), np.linspace(0, 1, 5))
    first.surfaces(rows, np.linspace(0, 1, 5))
    second = sampler(solid, anchor, roofs, seed_directories=(tmp_path/'points',))
    def unexpected(*args):
        raise AssertionError('Matching saved transition data were solved again')
    second.solver = unexpected
    second.surfaces(rows, np.linspace(0, 1, 5))
    assert second.solved_points == 0


def test_cancel_during_transition_row_validation_saves_completed_points(tmp_path):
    from caelab_prep.reconstruction.cad.fit_checkpoint import MedialPointCheckpoint
    solid, anchor, roofs = creased_roof()
    first = sampler(solid, anchor, roofs)
    rows = first.trace(selected_right(first), (.2, .8, 0., 1.), np.linspace(0, 1, 5))
    second = sampler(solid, anchor, roofs, checkpoint_directory=tmp_path/'interrupted')
    class Cancelled(Exception):
        pass
    def cancel_after_two():
        if second.solved_points == 2:
            raise Cancelled()
    second.check = cancel_after_two
    with pytest.raises(Cancelled):
        second.surfaces(rows, np.linspace(0, 1, 5))
    checkpoint = MedialPointCheckpoint(tmp_path/'interrupted', dict(second.signature, point_usage='transition_points-v1'))
    saved = checkpoint.load()
    assert saved is not None and len(saved[2]) == 2
    third = sampler(solid, anchor, roofs, seed_directories=(tmp_path/'interrupted',))
    def unexpected(*args):
        raise AssertionError('An interrupted completed point was solved again')
    third.solver = unexpected
    for uv, value in saved[2].items():
        assert np.array_equal(third.point(*uv), value[0])
    assert third.solved_points == 0 and len(third.reused) == 2


@pytest.mark.parametrize('module_name,entry', [('inspect_group_partition', 'inspect_group_partition'),
                                              ('inspect_group_split', 'inspect_group_split'),
                                              ('inspect_group_fit', 'inspect_group_fit')])
def test_diagnostic_request_cannot_silently_use_another_seed_pair_or_group(tmp_path, module_name, entry):
    import importlib.util
    from pathlib import Path
    solid, anchor, roofs = creased_roof()
    first = sampler(solid, anchor, roofs, checkpoint_directory=tmp_path/'seed')
    first.point(.5, .5)
    first.save()
    script = Path(__file__).resolve().parents[3]/'scripts'/'reconstruction'/f'{module_name}.py'
    spec = importlib.util.spec_from_file_location(module_name, script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    function = getattr(module, entry)
    a, b = first.signature['pair_indices']
    request = dict(audit_checkpoint=str(tmp_path/'seed'), face_a=b, face_b=a, timeout=10.)
    with pytest.raises(ValueError, match='anchor pair'):
        function(request, solid, tmp_path)
    request.update(face_a=a, face_b=b)
    with pytest.raises(ValueError, match='support groups'):
        function(request, solid, tmp_path, ((anchor,), roofs[::-1]))


def test_clamped_tensor_retains_boundary_tangents_between_sampling_nodes():
    from OCC.Core.gp import gp_Pnt, gp_Vec
    from caelab_prep.reconstruction.cad.freeform import _tensor_surface
    u = np.array([0., .12, .48, .83, 1.])
    v = np.array([0., .22, .68, 1.])
    values = np.array([[[a, b, a*a+.1*b**3] for b in v] for a in u])
    lower = np.tile([0., 1., 0.], (len(u), 1))
    upper = np.tile([0., 1., .3], (len(u), 1))
    surface = _tensor_surface(u, v, values, v_derivatives=(lower, upper))
    for a in np.linspace(0., 1., 23):
        for b, expected in ((0., lower[0]), (1., upper[0])):
            point, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
            surface.D1(float(a), b, point, du, dv)
            assert dv.Coord() == pytest.approx(expected, abs=1e-12)
            assert point.Coord() == pytest.approx([a, b, a*a+.1*b**3], abs=1e-12)
    with pytest.raises(ValueError, match='tangents'):
        _tensor_surface(u, v, values, v_derivatives=(lower[:-1], upper[:-1]))


@pytest.mark.parametrize(('distance', 'classifier', 'old_digest'), [
    ('native', 'native', '9846342ae389a9c335bc04dd35b185213452debd5ca5f3472e478314462a0c47'),
    ('native_plus_parametric_boundaries', 'native', 'f417d0370492a91eaaa100473ea89aaf905a661596c1a661a6d4855df7631133'),
    ('native_plus_parametric_boundaries', 'native_out_with_oriented_support_rays',
     '3cfb93b03eccf0095894202d8289884a13395b2654b5e045eaae453d0e69c5c8'),
])
def test_pre_bracketing_points_resume_only_with_the_same_geometry_and_settings(tmp_path, distance, classifier, old_digest):
    import json
    from caelab_prep.reconstruction.cad.fit_checkpoint import point_fingerprints_match

    geometry = creased_roof()
    options = dict(distance_method=distance, solid_classification_method=classifier)
    original = sampler(*geometry, checkpoint_directory=tmp_path, **options)
    expected = original.point(.5, .5).copy()
    original.save()
    manifest = tmp_path / 'checkpoint.json'
    record = json.loads(manifest.read_text())
    current = record['fingerprint']
    legacy = dict(current, point_algorithm_sha256=old_digest)
    assert not point_fingerprints_match(current, legacy)
    assert not point_fingerprints_match(dict(legacy, point_algorithm_sha256='unknown'), current)
    for key in ('pythonocc', 'input_file_sha256', 'point_tolerance'):
        assert not point_fingerprints_match(dict(legacy, **{key: 'changed'}), current)
    manifest.write_text(json.dumps(dict(record, fingerprint=legacy)))
    resumed = sampler(*geometry, checkpoint_directory=tmp_path, **options)
    seeded = sampler(*geometry, seed_directories=(tmp_path,), **options)
    for sample in (resumed, seeded):
        assert np.array_equal(expected, sample.point(.5, .5))
        assert sample.solved_points == 0 and len(sample.reused) == 1
