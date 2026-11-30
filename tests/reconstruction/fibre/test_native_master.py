from pathlib import Path
import json
import numpy as np
import pytest
from caelab_prep.reconstruction.fibre.curves import StressStrain, NativeHardeningCurve

CASES = json.loads(
    (Path(__file__).parent / "fixtures/native-master-original.json").read_text()
)["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_native_master_original_observations(case):
    curve = StressStrain(case["strain"], case["stress"])
    if "error" in case:
        with pytest.raises(ValueError):
            NativeHardeningCurve.from_measured(curve, case["modulus"])
        return
    result = NativeHardeningCurve.from_measured(curve, case["modulus"])
    np.testing.assert_allclose(
        result.curve.strain, case["prepared_strain"], atol=1e-15, rtol=1e-14
    )
    np.testing.assert_allclose(
        result.curve.stress, case["prepared_stress"], atol=1e-15, rtol=1e-14
    )
    assert np.all(np.diff(result.plastic_table()[:, 0]) > 0)
