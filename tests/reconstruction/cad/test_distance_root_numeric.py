"""Root acceptance uses distance residual, including native tolerance crossings."""
import numpy as np
import pytest

from caelab_prep.reconstruction.cad.normal_medial import first_distance_root


def solve(opposing):
    return first_distance_root(np.zeros(3), np.array((1., 0., 0.)), 1.2,
                               (lambda p: np.zeros(3), opposing), 1e-7)


def test_native_tolerance_overshoot_is_recovered_inside_last_step():
    def other(p):
        # Imported boundary tolerance affects the initial distance only.
        return np.array((1.20006 if p[0] == 0 else 1.2, 0., 0.))
    point, thickness = solve(other)
    assert point[0] == pytest.approx(.6, abs=5e-8)
    assert thickness == pytest.approx(1.2, abs=1e-12)


def test_discontinuous_distance_cannot_pass_on_bracket_size_alone():
    def other(p):
        return np.array((1.2002 if p[0] < .6 else 1.1998, 0., 0.))
    with pytest.raises(ValueError, match='does not satisfy its tolerance'):
        solve(other)


def test_nonfinite_native_distance_is_rejected():
    with pytest.raises(ValueError, match='non-finite distance'):
        solve(lambda p: np.full(3, np.nan))
