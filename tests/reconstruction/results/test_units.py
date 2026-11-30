import numpy as np
import pytest
from caelab_prep.reconstruction.results import HistoryCurve,impulse_to_force,ResultError
from caelab_prep.reconstruction.results.units import coherent_units,conversion_factor,parse_unit


def test_coherent_kg_mm_ms_and_g_mm_ms_have_different_force_stress_units():
    kg=coherent_units({"mass":"kg","length":"mm","time":"ms"})
    gram=coherent_units({"mass":"g","length":"mm","time":"ms"})
    assert (kg["force"],kg["stress"],kg["energy"],kg["impulse"])==("kN","GPa","J","N*s")
    assert (gram["force"],gram["stress"])==("N","MPa")
    megagram=coherent_units({"mass":"Mg","length":"mm","time":"s"})
    assert (megagram["force"],megagram["stress"])==("N","MPa")
    assert conversion_factor("N*mm","N*m")==pytest.approx(.001)
    assert conversion_factor("in","mm")==pytest.approx(25.4)
    assert coherent_units({"length":"mm"})=={"length":"mm"}


def test_impulse_ms_derivative_converts_values_and_labels_together():
    c=HistoryCurve("reaction",[0,1,2],[0,1,2],unit="N*s",time_unit="ms",dimensions={"F":1,"T":1},measure="impulse")
    force=impulse_to_force(c)
    assert force.unit=="N" and force.quantity=="force"
    np.testing.assert_equal(force.values,[1000,1000,1000])
    from dataclasses import replace
    force=impulse_to_force(replace(c,unit_context=coherent_units({"mass":"kg","length":"mm","time":"ms"})))
    assert force.unit=="kN"
    np.testing.assert_equal(force.values,[1,1,1])
    moment=impulse_to_force(replace(c,unit="N*mm*s",measure="angular_impulse",dimensions={"F":1,"L":1,"T":1}))
    assert moment.unit=="N*m"
    np.testing.assert_allclose(moment.values,[1,1,1])
    with pytest.raises(ResultError):impulse_to_force(replace(c,unit="unknown"),output_unit="N")


def test_dimension_mismatch_and_nonunit_syntax_are_rejected():
    with pytest.raises(ResultError):conversion_factor("N","J")
    for text in ("unknown","1/0","__import__('os')","s^0.5","s^100000"):
        with pytest.raises(ResultError):parse_unit(text)
