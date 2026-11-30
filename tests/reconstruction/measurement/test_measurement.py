import math
import numpy as np
import pytest

from caelab_prep.reconstruction.measurement import distance_mm, point3


@pytest.mark.parametrize("unit, factor", [("mm", 1), ("cm", 10), ("m", 1000), ("um", .001), ("nm", 1e-6), ("in", 25.4), ("ft", 304.8)])
def test_three_four_five_explicit_units(unit, factor):
    assert distance_mm((0, 0, 0), (3, 4, 0), coordinate_unit=unit) == pytest.approx(5 * factor)


@pytest.mark.parametrize("scale", [1e-200, 1e200])
def test_stable_hypot_without_squared_overflow_or_underflow(scale):
    assert distance_mm((0, 0, 0), (3 * scale, 4 * scale, 0), coordinate_unit="mm") == pytest.approx(5 * scale, rel=1e-14, abs=0)


def test_copy_readonly_and_precision_boundaries():
    point = np.array([1., 2, 3])
    copied = point3(point)
    point[:] = 99
    assert copied == (1, 2, 3)
    assert distance_mm(copied, copied, coordinate_unit="mm") == 0
    assert distance_mm((-1e308, 0, 0), (1e308, 0, 0), coordinate_unit="nm") == pytest.approx(2e302)
    with pytest.raises(ValueError, match="range"):
        distance_mm((-1e308, 0, 0), (1e308, 0, 0), coordinate_unit="mm")
    with pytest.raises(ValueError, match="precision"):
        distance_mm((0, 0, 0), (math.ulp(0.), 0, 0), coordinate_unit="nm")


@pytest.mark.parametrize("point", [(0, 0), (0, 0, 0, 0), (True, 0, 0), ("1", 0, 0), (float("nan"), 0, 0), (float("inf"), 0, 0), None])
def test_invalid_points_are_explicit_errors(point):
    with pytest.raises(ValueError, match="finite coordinates"):
        distance_mm(point, (0, 0, 0), coordinate_unit="mm")


@pytest.mark.parametrize("unit", [None, "", "unknown"])
def test_unknown_units_are_not_assumed(unit):
    with pytest.raises(ValueError, match="length unit"):
        distance_mm((0, 0, 0), (3, 4, 0), coordinate_unit=unit)
