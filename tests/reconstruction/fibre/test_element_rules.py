import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.fibre.mechanics import Orthotropy
from caelab_prep.reconstruction.fibre.element_rules import (
    transfer_yield,
    average_group,
    alignment_groups,
    equivalent_failure_curve,
)

DATA = json.loads(
    (Path(__file__).parent / "fixtures/element-original.json").read_text()
)


def material(v):
    return Orthotropy(tuple(v[:3]), tuple(v[3:6]), tuple(v[6:]), 1400)


@pytest.mark.parametrize("case", DATA["cases"])
def test_element_yield_transfer_and_stiffness_group_against_original(case):
    mats = [material(v) for v in DATA["constants"]]
    hills = []
    for i, (m, lam) in enumerate(zip(mats, DATA["eigenvalues"])):
        h, w = transfer_yield(
            m,
            lam,
            predicted_moduli={int(k): v for k, v in case["predicted"].items()},
            yield_ratios={int(k): v for k, v in case["ratios"].items()},
            specimen_anisotropy=case["specimen_anisotropy"],
            offaxis_factor=case["factor"],
        )
        np.testing.assert_allclose(
            np.array(h.ratios)[[0, 1, 3, 2, 4, 5]],
            case["element_hill_card_ratios"][i],
            rtol=2e-14,
        )
        assert w == pytest.approx(case["weights"][i])
        hills.append(h)
    for group in case["groups"]:
        indices = group["members"]
        actual, hill, spread, coupling = average_group(
            [mats[i] for i in indices], [hills[i] for i in indices]
        )
        expected = group["constants"]
        np.testing.assert_allclose(
            actual.young, [expected[k] for k in ("E1", "E2", "E3")], rtol=2e-14
        )
        np.testing.assert_allclose(
            actual.shear, [expected[k] for k in ("G12", "G13", "G23")], rtol=2e-14
        )
        np.testing.assert_allclose(
            actual.poisson, [expected[k] for k in ("nu12", "nu13", "nu23")], rtol=2e-14
        )
        np.testing.assert_allclose(
            np.array(hill.ratios)[[0, 1, 3, 2, 4, 5]], group["R"], rtol=2e-14
        )
        assert spread == pytest.approx(group["spread"], abs=1e-14)
        assert coupling == pytest.approx(group["coupling"], abs=1e-14)


def test_alignment_grouping_uses_eigenvalues_and_no_direction_or_material_cap():
    a = np.array([[0.71, 0.24, 0.05], [0.711, 0.239, 0.05], [0.8, 0.15, 0.05]])
    assert [v.tolist() for v in alignment_groups(a, 0.02)] == [[0, 1], [2]]
    # No 10,000-group product limit. Exact grouping keeps each distinct state.
    first = np.linspace(0.5, 0.9, 10001)
    states = np.column_stack((first, 0.97 - first, np.full(len(first), 0.03)))
    assert len(alignment_groups(states, 0)) == 10001


def test_equivalent_failure_conversion_is_not_axial_plastic_strain():
    m = Orthotropy.isotropic(1000, 0.3)
    from caelab_prep.reconstruction.fibre.mechanics import HillYield

    h = HillYield()
    values = equivalent_failure_curve(
        {0: 0.04, 45: 0.08, 90: 0.06}, m, h, master_peak_stress=10, master_modulus=1000
    )
    assert values.shape == (7,)
    assert values[0] == pytest.approx(0.03)
    assert values[3] == pytest.approx(0.08 * 0.696 - 0.01)
    assert values[-1] == pytest.approx(0.05)
