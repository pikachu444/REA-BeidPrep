from dataclasses import replace
import numpy as np
import pytest

from caelab_prep.reconstruction.results import (
    HistoryCurve, ResultError, align, combine, convert_units, derivative, integral,
    impulse_to_force, resample, scale_offset, statistics, validate_log_axis, value_at, xy, export_csv,
)


def curve(values=(0, .01, .16, 1), **kwargs):
    return HistoryCurve("response", [0, .1, .4, 1], values, unit="N", time_unit="s", dimensions={"F": 1}, **kwargs)


def test_original_bytecode_nonuniform_derivative_integral_contract():
    # Independent original helper oracle th-solver-oracle-fixtures.json,
    # function co_code unchanged. This checks these numerical inputs only.
    c = curve()
    np.testing.assert_allclose(derivative(c).values, [.1, .2, .8, 1.4], atol=1e-15)
    np.testing.assert_allclose(integral(c).values, [0, .0005, .026, .374], atol=1e-15)
    assert dict(derivative(c).dimensions) == {"F": 1, "T": -1}
    assert dict(integral(c).dimensions) == {"F": 1, "T": 1}


@pytest.mark.parametrize("time,values", [([0,0],[1,2]), ([1,0],[1,2]), ([0,float('nan')],[1,2]), ([0,1],[1,float('inf')])])
def test_invalid_samples_are_not_silently_sorted_or_dropped(time, values):
    with pytest.raises(ResultError): HistoryCurve("x", time, values)


def test_impulse_conversion_is_explicit_and_updates_dimensions():
    c = replace(curve(), dimensions={"F":1,"T":1}, unit="N*s", measure="impulse")
    f = impulse_to_force(c, output_unit="N")
    np.testing.assert_allclose(f.values, [.1,.2,.8,1.4])
    assert f.quantity == "force" and dict(f.dimensions) == {"F":1} and f.unit == "N"
    with pytest.raises(ResultError): impulse_to_force(curve())


def test_time_alignment_interpolates_intersection_and_never_extrapolates():
    a = HistoryCurve("a", [0,1,2], [0,2,4], unit="N", time_unit="s")
    b = HistoryCurve("b", [.5,1.5], [1,3], unit="N", time_unit="s")
    c = combine([a,b], "difference")
    np.testing.assert_equal(c.time, [.5,1,1.5])
    np.testing.assert_equal(c.values, [0,0,0])
    with pytest.raises(ResultError, match="COVERAGE"): resample(a, [-1,0])
    with pytest.raises(ResultError, match="UNITS"): combine([a,replace(b,time_unit="ms")])


@pytest.mark.parametrize("operation,expected", [("sum",[4,6]),("difference",[-2,-2]),("mean",[2,3]),("product",[3,8]),("ratio",[1/3,.5]),("minimum",[1,2]),("maximum",[3,4]),("magnitude",[np.sqrt(10),np.sqrt(20)])])
def test_arithmetic(operation, expected):
    a = HistoryCurve("a", [0,1], [1,2], unit="m", dimensions={"L":1})
    b = replace(a, name="b", values=[3,4])
    np.testing.assert_allclose(combine([a,b],operation).values, expected)
    if operation == "ratio": assert dict(combine([a,b],operation).dimensions) == {}


def test_zero_division_units_and_unknown_operation_are_errors():
    c = curve()
    with pytest.raises(ResultError, match="DIVISION"): combine([c,c], "ratio")
    with pytest.raises(ResultError, match="UNITS"): combine([c,replace(c,unit="kN")])
    with pytest.raises(ResultError, match="OPERATION"): combine([c],"anything")


def test_stats_distinguish_sample_and_time_weighted_means():
    c = HistoryCurve("ramp", [0,.1,1], [0,.1,1])
    s = statistics(c)
    assert s["sample_mean"] == pytest.approx(1.1/3)
    assert s["time_mean"] == pytest.approx(.5)
    assert s["time_rms_piecewise_linear"] == pytest.approx(np.sqrt(1/3))
    assert statistics(c,(.2,.8))["integral"] == pytest.approx(.3)
    assert value_at(c,.37) == pytest.approx(.37)


def test_units_xy_csv_log_axis_and_immutability(tmp_path):
    c = curve()
    converted = convert_units(c,value_factor=.001,time_factor=1000,unit="kN",time_unit="ms")
    np.testing.assert_allclose(converted.time,c.time*1000)
    shifted = scale_offset(c,2,1)
    np.testing.assert_equal(xy(c,shifted)["y"],c.values*2+1)
    target = tmp_path/"curves.csv"
    export_csv([c,shifted],target)
    assert len(target.read_text().splitlines()) == 5
    with pytest.raises(ValueError): c.values.setflags(write=True)
    with pytest.raises(ResultError): validate_log_axis([0,1])
    validate_log_axis([.1,1])
