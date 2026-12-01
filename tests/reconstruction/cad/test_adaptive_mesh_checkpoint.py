import numpy as np
import pytest

from caelab_prep.reconstruction.cad.adaptive_medial_patches import CubicMedialPatches
from caelab_prep.reconstruction.cad.adaptive_mesh_checkpoint import AdaptiveMeshCheckpoint


def make_mesher(counter, interrupt_after=None):
    def height(x, y):
        return np.sin(3*x)*np.cos(2*y)
    def point(u, v):
        counter['points'] += 1
        return np.array((u, v, height(u, v))), 2.
    def error(p):
        counter['errors'] += 1
        return abs(p[2]-height(p[0], p[1]))
    def check():
        if interrupt_after is not None and counter['errors'] >= interrupt_after:
            raise TimeoutError('simulated interruption inside an audit')
    return CubicMedialPatches(point, error, tolerance=1e-4, check=check)


@pytest.mark.parametrize('interrupted', (False, True))
def test_saved_refinement_resumes_identically_without_repeating_old_work(tmp_path, interrupted):
    full_calls = dict(points=0, errors=0)
    full = make_mesher(full_calls).generate(divisions=1, max_rounds=12)
    first = make_mesher(dict(points=0, errors=0), 30 if interrupted else None)
    if interrupted:
        with pytest.raises(TimeoutError):
            first.generate(divisions=1, max_rounds=12)
    else:
        first.generate(divisions=1, max_rounds=1)
    path = tmp_path/'state.npz'
    fingerprint = dict(source='analytic curved sheet', tolerance=1e-4)
    auxiliary = dict(transition_rows=[[0., .4], [1., .6]])
    assert AdaptiveMeshCheckpoint.save(first, path, fingerprint, auxiliary=auxiliary)
    resumed_calls = dict(points=0, errors=0)
    resumed = make_mesher(resumed_calls)
    assert AdaptiveMeshCheckpoint.restore(resumed, path, fingerprint) == auxiliary
    result = resumed.generate(divisions=1, max_rounds=12)
    assert result.converged and full.converged
    for name in ('parameters', 'points', 'triangles', 'thickness', 'errors'):
        assert np.array_equal(getattr(result, name), getattr(full, name)), name
    assert resumed_calls['points'] < full_calls['points']
    assert resumed_calls['errors'] < full_calls['errors']
    # A resumed checkpoint remains serializable, including NumPy index keys.
    assert AdaptiveMeshCheckpoint.save(resumed, path, fingerprint)


def test_changed_source_or_options_are_rejected_before_mutating_the_mesher(tmp_path):
    original = make_mesher(dict(points=0, errors=0))
    original.generate(divisions=1, max_rounds=0)
    path = tmp_path/'state.npz'
    AdaptiveMeshCheckpoint.save(original, path, dict(source='original'))
    target = make_mesher(dict(points=0, errors=0))
    with pytest.raises(ValueError, match='does not match'):
        AdaptiveMeshCheckpoint.restore(target, path, dict(source='changed'))
    assert target.uv == [] and target.triangle_errors == {}


@pytest.mark.parametrize('field, replacement', (
    ('triangle_errors_values', np.array([np.nan, 0.])),
    ('edge_errors_values', np.array([-1., 0., 0., 0., 0.])),
    ('patches_values', np.full((2, 10, 3), np.nan)),
    ('triangle_errors_keys', np.array([[0., 1., 3.], [0., 3., 2.]])),
    ('triangle_errors_keys', np.array([[0, 1], [2, 3]])),
))
def test_corrupt_cached_results_cannot_be_accepted_as_converged(tmp_path, field, replacement):
    original = make_mesher(dict(points=0, errors=0))
    original.generate(divisions=1, max_rounds=0)
    path = tmp_path/'state.npz'
    AdaptiveMeshCheckpoint.save(original, path, {})
    with np.load(path, allow_pickle=False) as saved:
        data = {key: saved[key].copy() for key in saved.files}
    data[field] = replacement
    np.savez_compressed(path, **data)
    target = make_mesher(dict(points=0, errors=0))
    with pytest.raises(ValueError, match='cache'):
        AdaptiveMeshCheckpoint.restore(target, path, {})
    assert target.uv == [] and target.triangle_errors == {}
