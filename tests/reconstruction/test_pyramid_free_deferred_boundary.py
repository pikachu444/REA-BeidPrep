"""A positive tolerance can defer a necessary quality gate, never skin validity."""
import numpy as np
import pytest
from caelab_prep.adapters.pyramid_free_netgen import _boundary_quality_gate, write_seed
from caelab_prep.reconstruction.tet_seed_repair import fixed_facet_sicn_bounds


def deficient_closed_skin():
    points = np.array([[0., 0., 0.], [1., 0., 0.], [.001, .001, 0.], [0., 0., 1.]])
    triangles = np.array([[1, 2, 3], [0, 3, 2], [0, 1, 3], [0, 2, 1]])
    bounds = fixed_facet_sicn_bounds(points, triangles)
    return dict(points=points, triangles=triangles), dict(
        deficient_facets_after=int(np.sum(bounds < .08)), minimum_fixed_facet_bound=float(bounds.min()))


def test_default_policy_refuses_before_volume_fill_and_never_modifies_the_surface():
    surface, diagnosis = deficient_closed_skin()
    before = {key: value.copy() for key, value in surface.items()}
    with pytest.raises(ValueError, match='unchanged Tet SICN floor'):
        _boundary_quality_gate(surface, diagnosis)
    assert all(np.array_equal(surface[key], value) for key, value in before.items())


def test_explicit_deferral_retains_the_defect_and_requires_the_full_later_audit():
    surface, diagnosis = deficient_closed_skin()
    before = {key: value.copy() for key, value in surface.items()}
    record = _boundary_quality_gate(surface, diagnosis, defer=True)
    assert record['deficient_facets'] == diagnosis['deficient_facets_after'] > 0
    assert record['final_parent_quality_and_geometry_audit_required']
    assert record['closed_oriented_skin'] and not record['source_CAD_geometry_modified']
    assert all(np.array_equal(surface[key], value) for key, value in before.items())


@pytest.mark.parametrize('defect', ('open', 'reverse', 'duplicate'))
def test_explicit_deferral_cannot_bypass_closed_directed_skin_validation(defect):
    surface, diagnosis = deficient_closed_skin()
    if defect == 'open':
        surface['triangles'] = surface['triangles'][:-1]
    elif defect == 'reverse':
        surface['triangles'][0] = surface['triangles'][0, [0, 2, 1]]
    else:
        surface['triangles'] = np.vstack([surface['triangles'], surface['triangles'][0]])
    with pytest.raises(ValueError, match='open or inconsistently directed'):
        _boundary_quality_gate(surface, diagnosis, defer=True)


@pytest.mark.parametrize('diagnosis', (
    dict(deficient_facets_after=129, minimum_fixed_facet_bound=.01),
    dict(deficient_facets_after=1, minimum_fixed_facet_bound=0.),
    dict(deficient_facets_after=1, minimum_fixed_facet_bound=float('nan')),
))
def test_deferral_has_a_finite_positive_bound_and_fixed_facet_budget(diagnosis):
    surface, _ = deficient_closed_skin()
    with pytest.raises(ValueError, match='bounded deferred-quality'):
        _boundary_quality_gate(surface, diagnosis, defer=True)


@pytest.mark.parametrize('kind,seed', (('tangent', None), ('tangent', 'saved.npz'), ('cavity', 'saved.npz')))
def test_worker_cannot_enable_deferral_outside_an_explicit_boundary_retry(tmp_path, kind, seed):
    pytest.importorskip('netgen')
    with pytest.raises(ValueError, match='explicit boundary retry'):
        write_seed(tmp_path/'unread.step', tmp_path/'new.npz', 1.,
                   repair_seed=(tmp_path/seed if seed else None), repair_kind=kind, defer_boundary_quality=True)
    assert not (tmp_path/'new.npz').exists()
