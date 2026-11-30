from dataclasses import replace
import numpy as np
import pytest
from caelab_prep.reconstruction.fibre.calibration import CalibrationRequest, calibrate
from caelab_prep.reconstruction.fibre import Orthotropy, HardeningCurve, StressStrain
from caelab_prep.reconstruction.fibre.micromechanics import (
    volume_fraction,
    mori_tanaka,
    oriented_stiffness,
    directional_modulus,
)


def request(angles=(0, 45, 90)):
    matrix = Orthotropy.isotropic(2800, 0.35, 1200)
    fibre = Orthotropy.isotropic(73000, 0.22, 2500)
    vf = volume_fraction(0.3, 2500, 1200)
    ud = mori_tanaka(matrix, fibre, vf, 20)
    tensor = np.diag([0.73, 0.24, 0.03])
    c = oriented_stiffness(ud, tensor)
    moduli = {angle: directional_modulus(c, angle) for angle in (0, 45, 90)}
    master = HardeningCurve.bilinear(moduli[0], 80, moduli[0] * 0.06, 0.08, 5)
    curves = {
        angle: master.directional_curve(
            moduli[angle], {0: 1.0, 45: 0.7, 90: 0.8}[angle]
        )
        for angle in angles
    }
    return CalibrationRequest(
        "Synthetic GF30",
        "PA6",
        "glass",
        0.3,
        "dry",
        23.0,
        "plate",
        "extensometer",
        curves,
        matrix,
        fibre,
        "Synthetic validation inputs; not a material recommendation",
        ((1.0, tensor),),
        "Synthetic known homogeneous profile",
    )


@pytest.mark.parametrize('explicit_profile', [True, False])
def test_three_direction_microstructure_fit_and_element_materials(explicit_profile):
    inputs = request()
    if not explicit_profile:
        inputs = replace(inputs, profile=(), profile_source='')
    result = calibrate(inputs)
    assert result.candidate.worst_relative_error < 1e-5
    assert result.candidate.aspect_ratio == pytest.approx(20, rel=0.01)
    if explicit_profile:
        assert result.candidate.model == 'explicit specimen profile'
        assert result.candidate.alignment is None
    else:
        assert result.candidate.alignment == pytest.approx(0.73, abs=0.001)
    assert result.candidate.shear_factor == pytest.approx(1, rel=0.01)
    assert result.confidence == "high"
    assert result.yield_ratios[45] == pytest.approx(0.7, rel=0.02)
    assert result.yield_ratios[90] == pytest.approx(0.8, rel=0.02)
    props = result.element_properties(
        np.array(
            [np.diag([0.73, 0.24, 0.03]), np.diag([0.9, 0.07, 0.03]), np.eye(3) / 3]
        )
    )
    assert props["capped_indices"] == (1,)
    assert len(props["materials"]) == 3
    assert props["materials"][2].young[0] == pytest.approx(
        props["materials"][2].young[1], rel=1e-8
    )
    assert props["hill"][2].ratios == pytest.approx([1] * 6)


def test_one_curve_profile_predicts_holdouts_and_records_low_confidence():
    result = calibrate(request((0,)))
    assert result.candidate.aspect_ratio == pytest.approx(20, rel=0.002)
    assert result.confidence == "medium"
    assert any("predictions" in s for s in result.reasons)
    assert set(result.candidate.predicted) == {0, 45, 90}
    with pytest.raises(ValueError, match="profile"):
        calibrate(replace(request((0,)), profile=()))


def test_two_curve_calibration_and_machine_compliance():
    base = request((0, 90))
    result = calibrate(base)
    assert result.candidate.worst_relative_error < 1e-5
    assert result.confidence == "medium"
    k = 1e-5
    contaminated = {
        a: StressStrain(c.strain + k * c.stress, c.stress, c.name)
        for a, c in base.curves.items()
    }
    corrected = calibrate(
        replace(
            base,
            curves=contaminated,
            strain_method="crosshead",
            reference_modulus=base.curves[0].modulus(),
            reference_source="independent modulus fixture",
        )
    )
    assert corrected.machine_compliance == pytest.approx(k, abs=1e-10)
    assert corrected.moduli[0] == pytest.approx(result.moduli[0], rel=1e-5)


@pytest.mark.parametrize(
    "changes,match",
    [
        ({"moisture": ""}, "moisture"),
        ({"temperature_c": None}, "temperature"),
        ({"curves": {}}, "0-degree"),
        ({"fibre_kind": "glass-long"}, "long fibre"),
        ({"constituent_source": ""}, "provenance"),
        ({"weight_fraction": 0.9}, "10 and 50"),
    ],
)
def test_required_material_metadata(changes, match):
    with pytest.raises(ValueError, match=match):
        calibrate(replace(request(), **changes))
