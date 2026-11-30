import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.fibre.mechanics import (
    Orthotropy,
    z_rotation,
    rotate_stiffness,
)
from caelab_prep.reconstruction.fibre.micromechanics import (
    eshelby_prolate,
    mori_tanaka,
    orientation_fourth,
    oriented_stiffness,
    directional_modulus,
    volume_fraction,
    constants_from_stiffness,
)
from caelab_prep.reconstruction.fibre.tensors import profile_average

CASES = json.loads(
    (Path(__file__).parent / "fixtures/micromechanics-reference.json").read_text()
)["cases"]
ORDER = [0, 1, 2, 5, 3, 4]
SCALE = np.diag([1, 1, 1, 1 / np.sqrt(2), 1 / np.sqrt(2), 1 / np.sqrt(2)])


def engineering(matrix):
    return SCALE @ np.array(matrix)[np.ix_(ORDER, ORDER)] @ SCALE


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_original_numerical_micromechanics(case):
    if case["name"].startswith("inclusion"):
        np.testing.assert_allclose(
            eshelby_prolate(case["aspect"], case["matrix_nu"]),
            np.array(case["eshelby"])[np.ix_(ORDER, ORDER)],
            atol=1e-13,
        )
        actual = mori_tanaka(
            Orthotropy.isotropic(case["matrix_E"], case["matrix_nu"]),
            Orthotropy.isotropic(case["fibre_E"], case["fibre_nu"]),
            case["fraction"],
            case["aspect"],
        )
        np.testing.assert_allclose(
            actual, engineering(case["stiffness"]), atol=1e-9, rtol=1e-12
        )
    elif case["name"].startswith("closure"):
        a4 = orientation_fourth(case["tensor"])
        np.testing.assert_allclose(a4, case["fourth"], atol=2e-9, rtol=1e-8)
        c = oriented_stiffness(
            engineering(case["UD_stiffness"]), case["tensor"], fourth=a4
        )
        np.testing.assert_allclose(
            c, engineering(case["stiffness"]), atol=2e-5, rtol=1e-8
        )
        np.testing.assert_allclose(
            [directional_modulus(c, t) for t in [0, 30, 45, 90]],
            case["directional"],
            atol=1e-5,
            rtol=1e-8,
        )
        np.testing.assert_allclose(np.einsum("ijkk->ij", a4), case["tensor"], atol=1e-9)
    else:
        np.testing.assert_allclose(
            profile_average(case["z"], case["tensors"], case["lower"], case["upper"]),
            case["mean"],
            atol=1e-12,
        )


def test_random_rotation_covariance_and_volume_fraction():
    assert volume_fraction(0.3, 2500, 1200) == pytest.approx(
        0.3 / 2500 / (0.3 / 2500 + 0.7 / 1200)
    )
    m = Orthotropy.isotropic(3000, 0.35)
    f = Orthotropy.isotropic(70000, 0.2)
    ud = mori_tanaka(m, f, 0.2, 20)
    a = np.diag([0.72, 0.23, 0.05])
    q = z_rotation(31)
    c = oriented_stiffness(ud, a)
    np.testing.assert_allclose(
        oriented_stiffness(ud, q @ a @ q.T), rotate_stiffness(c, q), atol=1e-7
    )
    assert constants_from_stiffness(c).young[0] > constants_from_stiffness(c).young[1]
    with pytest.raises(ValueError, match="0.99"):
        orientation_fourth(np.diag([0.995, 0.004, 0.001]))
