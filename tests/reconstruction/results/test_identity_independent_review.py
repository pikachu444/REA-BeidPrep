"""Independent mixed-family and anonymous-display numeric regressions."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from caelab_prep.reconstruction.results import ResultError, ResultField
from caelab_prep.reconstruction.results.postprocess import nodal_average, envelope
from caelab_prep.reconstruction.results.probes import entity_row, read_entity
from caelab_prep.reconstruction.results.strengths import (
    Allowables, isotropic_safety_factor, orientation_from_mapping, strength_scope, orthotropic_fields,
)
from test_animation_identity import animation


def mixed_field(frame, values=(99., 88., 0., 20., 40., 60.)):
    return ResultField('Physical stress', 'element', values, 'MPa', 'stress', 'invariant', ('von_mises',))


def test_anonymous_display_lines_do_not_dilute_physical_nodal_average(tmp_path):
    frame = animation(tmp_path / 'ownA001')
    field = mixed_field(frame)
    average = nodal_average(frame, field)
    # Nodes 0/1 share shell + solid and an anonymous display link each.
    np.testing.assert_allclose(average.values[:2, 0], [30., 30.])
    # Nodes 2/3 additionally share a real, zero-stress native beam (ID 7).
    np.testing.assert_allclose(average.values[2:4, 0], [20., 20.])
    assert not average.coverage[8] and np.isnan(average.values[8, 0])
    np.testing.assert_array_equal(field.values[:, 0], [99., 88., 0., 20., 40., 60.])
    assert len(frame.cells) == 6 and frame.element_ids[:2].tolist() == [0, 0]


def test_missing_physical_contribution_stays_missing_and_generic_idless_mesh_is_retained(tmp_path):
    frame = animation(tmp_path / 'ownA001')
    field = mixed_field(frame)
    missing = replace(field, coverage=np.array([True, True, False, True, True, True]))
    average = nodal_average(frame, missing)
    assert not average.coverage[2:4].any()
    assert np.isnan(average.values[2:4]).all()
    generic = replace(frame, element_ids=None, element_id_coverage=None,
        element_namespaces=None, element_namespace_names=())
    average = nodal_average(generic, field)
    assert average.values[0, 0] == pytest.approx(53.)
    assert average.values[8, 0] == pytest.approx(93.5)


def test_native_family_material_and_solid_orientation_are_not_joined_by_bare_id(tmp_path):
    frame = animation(tmp_path / 'ownA001')
    assert strength_scope(frame, None).tolist() == [False, False, True, True, True, True]
    assert strength_scope(frame, 1).tolist() == [False, False, True, False, False, False]
    assert strength_scope(frame, 'material:21').tolist() == [False, False, True, False, False, False]
    assert strength_scope(frame, 'material:23').tolist() == [False, False, False, False, True, False]
    for namespace, row in [('radioss:1D', 2), ('radioss:2D', 3), ('radioss:3D', 4), ('radioss:SPH', 5)]:
        assert entity_row(frame, 'element', native_id=7, namespace=namespace) == row
        assert read_entity(frame, 'element', native_id=7, namespace=namespace)['material_ids'] == (19 + row,)
    mesh = SimpleNamespace(points=frame.points[:8], node_ids=frame.node_ids[:8], element_ids=np.array([7]),
        connectivity=(tuple(range(8)),), families=('hexahedron',), unit='mm')
    mapping = SimpleNamespace(element_ids=np.array([7]), tensors=np.array([np.diag([.8, .15, .05])]),
        status=np.array(['accepted']))
    axes, eigenvalues = orientation_from_mapping(replace(frame, geometry_state='reference'), mesh, mapping)
    assert np.isfinite(axes).all(axis=1).tolist() == [False, False, False, False, True, False]
    assert eigenvalues[4] == pytest.approx(.8)


def test_anonymous_display_links_have_no_material_safety_factor(tmp_path):
    frame = animation(tmp_path / 'ownA001')
    field = mixed_field(frame, values=(0., 0., 0., 20., 40., 60.))
    result = isotropic_safety_factor(frame, field, Allowables(form='isotropic', unit='MPa', yield_t=120.))
    assert result.coverage.tolist() == [False, False, True, True, True, True]
    assert np.isnan(result.values[:2]).all()
    np.testing.assert_allclose(result.values[2:, 0], [1000., 6., 3., 2.])
    nodal = ResultField('Nodal stress', 'node', np.full(len(frame.points), 30.),
        'MPa', 'stress', 'invariant', ('von_mises',))
    nodal_result = isotropic_safety_factor(frame, nodal, Allowables(form='isotropic', unit='MPa', yield_t=120.))
    assert nodal_result.coverage.all()
    np.testing.assert_array_equal(nodal_result.values[:, 0], np.full(len(frame.points), 4.))


def test_uniform_orthotropic_strength_keeps_display_links_uncovered(tmp_path):
    frame = animation(tmp_path / 'ownA001')
    values = np.zeros((6, 6))
    values[3:, 0] = [20., 40., 60.]
    stress = ResultField('S', 'element', values, 'MPa', 'stress', 'global', ('xx', 'yy', 'zz', 'xy', 'yz', 'zx'))
    fields = orthotropic_fields(frame, stress, Allowables(unit='MPa', x_t=120., y_t=60., s_12=30.),
        np.tile([1., 0, 0], (6, 1)), np.full(6, .8))
    for field in fields:
        assert field.coverage.tolist() == [False, False, True, True, True, True]
        assert np.isnan(field.values[:2]).all()


def test_envelope_refuses_same_raw_id_and_geometry_with_changed_native_family(tmp_path):
    frame = animation(tmp_path / 'ownA001')
    codes = frame.element_namespaces.copy()
    codes[3], codes[4] = codes[4], codes[3]
    switched = replace(frame, element_namespaces=codes)
    field = mixed_field(frame)
    with pytest.raises(ResultError, match='MESH'):
        envelope([frame, switched], [field, field])
