import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.fibre import (
    Orthotropy,
    HillYield,
    HardeningCurve,
    StressStrain,
    BiquadraticFailure,
    secant_stiffness,
)
from caelab_prep.reconstruction.fibre.mechanics import (
    rotate_stiffness,
    rotate_stress,
    z_rotation,
)

CASES = json.loads(
    (Path(__file__).parent / "fixtures/constitutive-reference.json").read_text()
)["cases"]


def material(constants):
    return Orthotropy(tuple(constants[:3]), tuple(constants[3:6]), tuple(constants[6:]))


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["name"])
def test_original_numerical_bytecode_reference(case):
    name = case["name"]
    if name == "orthotropy":
        m = material(case["constants"])
        np.testing.assert_allclose(m.compliance(), case["compliance"], rtol=1e-13)
        np.testing.assert_allclose(m.stiffness(), case["stiffness"], rtol=1e-13)
    elif name.startswith("hill-"):
        h = HillYield(tuple(case["ratios"]))
        np.testing.assert_allclose(h.flow_matrix(), case["flow"], atol=1e-13)
        np.testing.assert_allclose(
            h.equivalent(case["stress"]), case["equivalent"], atol=1e-12
        )
        np.testing.assert_allclose(
            [h.yield_at(a, 60) for a in range(0, 91, 15)],
            case["yield_angles"],
            rtol=1e-13,
        )
    elif name.startswith("secant-"):
        c = secant_stiffness(
            material(case["constants"]),
            case["sigma"],
            case["plastic"],
            HillYield(tuple(case["ratios"])),
        )
        np.testing.assert_allclose(c, case["stiffness"], atol=1e-10, rtol=1e-13)
    elif name.startswith("yield-ratios-"):
        if "error" in case:
            with pytest.raises(ValueError):
                HillYield.from_directional_yields(*case["yields"])
        else:
            np.testing.assert_allclose(
                HillYield.from_directional_yields(*case["yields"]).ratios,
                case["ratios"],
                rtol=1e-13,
            )
    elif name == "curve":
        c = HardeningCurve(StressStrain(case["strain"], case["stress"]), case["E0"])
        np.testing.assert_allclose(
            c.stress_at(case["query"]), case["value"], atol=1e-12
        )
        np.testing.assert_allclose(
            c.secant_modulus(case["query"]), case["secant"], atol=1e-12
        )
        np.testing.assert_allclose(
            c.tangent_modulus(case["query"]), case["tangent"], atol=1e-12
        )
        np.testing.assert_allclose(c.plastic_table(), case["plastic"], atol=1e-12)
        assert c.curve.modulus() == pytest.approx(case["chord"])
        assert c.curve.offset_yield(c.modulus) == pytest.approx(case["offset"])
    elif name.startswith("rotate-"):
        q = z_rotation(case["angle"])
        np.testing.assert_allclose(
            rotate_stiffness(material(case["constants"]).stiffness(), q),
            case["stiffness"],
            atol=1e-11,
        )
        np.testing.assert_allclose(
            rotate_stress(case["stress"], q), case["local_stress"], atol=1e-12
        )
    else:
        f = BiquadraticFailure(case["breaks"])
        np.testing.assert_allclose(
            f.triaxiality(case["stress"]), case["triaxiality"], atol=1e-13
        )
        np.testing.assert_allclose(
            f.loading_cos2(case["stress"]), case["cos2"], atol=1e-13
        )
        np.testing.assert_allclose(f.strain(case["stress"]), case["strain"], atol=1e-12)
        np.testing.assert_allclose(f.low[0], case["Q1"], atol=1e-12)
        np.testing.assert_allclose(f.high[0], case["Q2"], atol=1e-12)


def test_elastic_energy_rotation_and_isotropic_invariance():
    iso = Orthotropy.isotropic(210000, 0.29, 7800)
    q = z_rotation(27)
    np.testing.assert_allclose(
        rotate_stiffness(iso.stiffness(), q), iso.stiffness(), atol=1e-9
    )
    m = Orthotropy((12000, 5000, 4500), (0.3, 0.25, 0.4), (1900, 1700, 1600))
    stress = np.array([50, 20, -10, 8, -5, 13])
    local = rotate_stress(stress, q)
    global_c = rotate_stiffness(m.stiffness(), q)
    assert stress @ np.linalg.solve(global_c, stress) == pytest.approx(
        local @ m.compliance() @ local
    )
    assert iso.directional_modulus([1, 1, 1]) == pytest.approx(210000)


@pytest.mark.parametrize(
    "kind", ["negative_E", "bad_poisson", "bad_density", "bad_hill", "negative_hill"]
)
def test_unphysical_material_refused(kind):
    with pytest.raises(ValueError):
        if kind == "negative_E":
            Orthotropy.isotropic(-1, 0.3)
        elif kind == "bad_poisson":
            Orthotropy.isotropic(1000, 0.5)
        elif kind == "bad_density":
            Orthotropy.isotropic(1000, 0.3, -1)
        elif kind == "bad_hill":
            HillYield((1, 0.1, 1, 1, 1, 1))
        else:
            HillYield((1, 1, 1, -1, 1, 1))


def test_curve_units_true_conversion_csv_and_validation(tmp_path):
    curve = StressStrain.import_values(
        [0, 0.1, 1, 2], [0, 0.005, 0.05, 0.07], strain_unit="%", stress_unit="GPa"
    )
    np.testing.assert_allclose(curve.strain, [0, 0.001, 0.01, 0.02])
    true = StressStrain.import_values(
        np.log1p(curve.strain),
        curve.stress * (1 + curve.strain),
        strain_unit="fraction",
        measure="true",
    )
    np.testing.assert_allclose(true.strain, curve.strain)
    np.testing.assert_allclose(true.stress, curve.stress)
    path = tmp_path / "curve.csv"
    path.write_text("strain;stress\n0;0\n0.1;5\n1;50\n2;70\n")
    loaded = StressStrain.read_csv(path, strain_unit="%")
    np.testing.assert_allclose(loaded.strain, curve.strain)
    with pytest.raises(ValueError, match="strictly"):
        StressStrain([0, 0.1, 0.1], [0, 20, 30])
    with pytest.raises(ValueError, match="origin|begin"):
        StressStrain([0, 0.1], [1, 20])
    with pytest.raises(ValueError, match="explicitly"):
        StressStrain.import_values([0, 1], [0, 1], strain_unit="auto")
    with pytest.raises(ValueError, match="cover"):
        StressStrain([0, 0.001], [0, 5]).modulus()


def test_associated_plastic_flow_preserves_hydrostatic_stiffness():
    m = Orthotropy.isotropic(3000, 0.35)
    c = secant_stiffness(m, 50, 0.04)
    hydro = np.array([1, 1, 1, 0, 0, 0])
    np.testing.assert_allclose(
        np.linalg.solve(c, hydro), m.compliance() @ hydro, atol=1e-16
    )
    assert np.linalg.eigvalsh(c)[0] > 0
    assert np.trace(np.linalg.inv(c)) > np.trace(m.compliance())
