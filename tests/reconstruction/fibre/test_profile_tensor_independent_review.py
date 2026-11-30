"""Global specimen orientation is a tensor mean, not a mean of layer spectra."""
from dataclasses import replace

import numpy as np
import pytest

from caelab_prep.reconstruction.fibre import HardeningCurve, Orthotropy, StressStrain
from caelab_prep.reconstruction.fibre.calibration import CalibrationRequest, calibrate
from caelab_prep.reconstruction.fibre.micromechanics import (
    laminate_modulus, mori_tanaka, oriented_stiffness, volume_fraction,
)
from test_profile_export_independent_review import calibrated_profile


def rotation(axis, angle):
    axis = np.asarray(axis, float); axis /= np.linalg.norm(axis)
    x, y, z = axis
    skew = np.array([[0., -z, y], [z, 0., -x], [-y, x, 0.]])
    return np.eye(3) + np.sin(angle) * skew + (1 - np.cos(angle)) * (skew @ skew)


@pytest.fixture
def fixed_material():
    return calibrated_profile(((1., np.diag([.7, .2, .1])),))


def reference_for(material, profile):
    # Hold the fitted constituent and transfer metadata fixed to isolate the
    # reference aggregation contract from separate cap/yield conventions.
    configured = replace(material, request=replace(material.request, profile=tuple(profile),
                                                    profile_source='Independent global layer input'))
    return configured.element_properties(np.array([np.diag([.65, .25, .1])]))


def test_equal_orthogonal_layers_have_balanced_global_orientation(fixed_material):
    profile = ((.5, np.diag([1., 0., 0.])), (.5, np.diag([0., 1., 0.])))
    result = reference_for(fixed_material, profile)
    assert result['failure_reference_spectrum'] == pytest.approx([.5, .5, 0.], abs=1e-12)
    assert result['failure_reference_alignment'] == pytest.approx(.5)


def test_global_tensor_reference_respects_layer_permutation_splitting_and_rotation(fixed_material):
    q = rotation([0, 0, 1], np.pi / 4)
    first = np.diag([.8, .15, .05])
    second = q @ np.diag([.7, .2, .1]) @ q.T
    profile = ((.3, first), (.7, second))
    mean = .3 * first + .7 * second
    gap = np.sqrt((mean[0, 0] - mean[1, 1])**2 + 4 * mean[0, 1]**2)
    trace2 = mean[0, 0] + mean[1, 1]
    expected = [(trace2 + gap)/2, (trace2 - gap)/2, mean[2, 2]]
    global_rotation = rotation([2, -1, 3], .73)
    variants = [profile, profile[::-1], ((.1, first), (.2, first), (.35, second), (.35, second)),
                tuple((w, global_rotation @ a @ global_rotation.T) for w, a in profile)]
    results = [reference_for(fixed_material, layers) for layers in variants]
    for result in results:
        assert result['failure_reference_spectrum'] == pytest.approx(expected, abs=1e-12)
        np.testing.assert_allclose(result['break_strains'], results[0]['break_strains'], rtol=1e-11, atol=1e-12)


@pytest.mark.parametrize('core', [0., .2, .6])
def test_fitted_and_explicit_descriptions_of_identical_layers_have_identical_reference(fixed_material, core):
    a33, alignment = .03, .72
    fitted = replace(fixed_material,
        request=replace(fixed_material.request, profile=(), profile_source='', thickness_alignment=a33),
        candidate=replace(fixed_material.candidate, alignment=alignment, core_fraction=core, model='skin/core'))
    profile = [(1 - core, np.diag([alignment, 1 - alignment - a33, a33]))]
    if core:
        profile.append((core, np.diag([.15, 1 - .15 - a33, a33])))
    explicit = reference_for(fitted, profile)
    implicit = fitted.element_properties(np.array([np.diag([.65, .25, .1])]))
    assert explicit['failure_reference_spectrum'] == pytest.approx(implicit['failure_reference_spectrum'], abs=1e-12)
    np.testing.assert_allclose(explicit['break_strains'], implicit['break_strains'], rtol=1e-11, atol=1e-12)


def measured_request(angles, *, fit_matrix=False):
    known_e, known_ar = (3200., 15.) if fit_matrix else (2800., 20.)
    matrix = Orthotropy.isotropic(known_e, .35, 1200)
    fibre = Orthotropy.isotropic(73000., .22, 2500)
    q = rotation([0, 0, 1], .61)
    profile = ((.65, np.diag([.76, .19, .05])),
               (.35, q @ np.diag([.65, .25, .1]) @ q.T))
    ud = mori_tanaka(matrix, fibre, volume_fraction(.3, 2500, 1200), known_ar)
    layers = [(w, oriented_stiffness(ud, a)) for w, a in profile]
    moduli = {angle: laminate_modulus(layers, angle) for angle in (0, 45, 90)}
    master = HardeningCurve.bilinear(moduli[0], 80., moduli[0] * .06, .08, 5)
    curves = {angle: master.directional_curve(moduli[angle], {0: 1., 45: .72, 90: .78}[angle])
              for angle in angles}
    request = CalibrationRequest('Independent angled-layer specimen', 'PA6', 'glass', .3,
        'dry', 23., 'plate', 'extensometer', curves,
        Orthotropy.isotropic(2100., .35, 1200) if fit_matrix else matrix, fibre,
        'Authored constituent input', profile, 'Authored layer geometry', fit_matrix_modulus=fit_matrix)
    return request, known_e, known_ar, moduli


@pytest.mark.parametrize('angles,fit_matrix', [((0, 90), False), ((0, 45, 90), False), ((0, 45, 90), True)])
def test_supplied_profile_controls_every_measured_curve_set(angles, fit_matrix):
    request, known_e, known_ar, moduli = measured_request(angles, fit_matrix=fit_matrix)
    result = calibrate(request)
    assert result.candidate.model == 'explicit specimen profile'
    assert result.candidate.alignment is None and result.candidate.core_fraction == 0
    assert result.candidate.aspect_ratio == pytest.approx(known_ar, rel=1e-5)
    assert result.candidate.matrix_modulus == pytest.approx(known_e, rel=1e-5)
    assert result.candidate.worst_relative_error < 1e-6
    for angle in (0, 45, 90):
        assert result.candidate.predicted[angle] == pytest.approx(moduli[angle], rel=1e-6)


def test_offaxis_measurement_constrains_supplied_profile_fit():
    request, _, _, _ = measured_request((0, 45, 90))
    baseline = calibrate(request)
    measured = request.curves[45]
    curves = dict(request.curves)
    curves[45] = StressStrain(measured.strain, measured.stress * 1.1, 'Independent changed 45-degree measurement')
    changed = calibrate(replace(request, curves=curves))
    assert changed.candidate.model == 'explicit specimen profile' and changed.candidate.alignment is None
    assert changed.candidate.aspect_ratio > baseline.candidate.aspect_ratio + .1
    assert changed.candidate.worst_relative_error > .01
    assert not changed.candidate.plausible
