import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.fibre.directional_hardening import DirectionalHardening,direction_measure
from caelab_prep.reconstruction.fibre.curves import StressStrain
from caelab_prep.reconstruction.fibre.mechanics import Orthotropy,HillYield,rotate_stress,z_rotation
from caelab_prep.reconstruction.fibre.solver import MaterialField,constitutive,solve
from caelab_prep.reconstruction.fibre.solver_external import iterate_secant
from test_solver import problem
OBS=json.loads(Path(__file__).with_name('directional_observations.json').read_text())


def law():
    return DirectionalHardening.from_measured({int(k):StressStrain(*v) for k,v in OBS['curves'].items()},{int(k):v for k,v in OBS['moduli'].items()},{int(k):v for k,v in OBS['ratios'].items()})


def test_common_onset_grid_master_and_direction_observations():
    d=law()
    for key in ('grid','h','ends'):np.testing.assert_allclose(getattr(d,key),OBS[key],atol=1e-14)
    np.testing.assert_allclose(direction_measure(OBS['stress']),OBS['direction'],atol=1e-14)
    np.testing.assert_allclose(d.master_curve().curve.strain,OBS['master_strain'],atol=1e-14)
    np.testing.assert_allclose(d.master_curve().curve.stress,OBS['master_stress'],atol=1e-14)


@pytest.mark.parametrize('case',OBS['cases'])
def test_direction_blending_inverse_slopes_observed(case):
    d=law();c=d.coefficients(OBS['direction'],case['weight'])
    np.testing.assert_allclose(c,case['coefficients'],atol=1e-14)
    for name,query in [('stress_at','plastic_query'),('plastic_at','stress_query'),('slope_at','plastic_query')]:
        np.testing.assert_allclose(getattr(d,name)(c,case[query]),case[name],atol=1e-12)
    np.testing.assert_allclose(d.top(c),case['top'],atol=1e-14)
    np.testing.assert_allclose(d.end_at(c),case['end'],atol=1e-14)


@pytest.mark.parametrize('case',OBS['uniaxial'])
def test_uniaxial_original_observations(case):
    e,s=law().uniaxial_curve(case['angle'],case['ratio'],case['modulus'],weight=case['weight'])
    np.testing.assert_allclose(e,case['strain'],atol=1e-14)
    np.testing.assert_allclose(s,case['stress'],atol=1e-14)


def test_field_requires_known_weights_and_all_three_curves():
    d=law();mat=Orthotropy.isotropic(1000,.3)
    with pytest.raises(ValueError,match='weights'):MaterialField(mat,d.master_curve(),directional_hardening=d).resolved(1)
    with pytest.raises(ValueError,match='0, 45 and 90'):DirectionalHardening.from_measured({0:StressStrain([0,.1],[0,50])},{0:1000},{})
    resolved=MaterialField(mat,d.master_curve(),directional_hardening=d,anisotropy_weights=[.5]).resolved(1)
    np.testing.assert_allclose(resolved[4][0].break_strains,d.failure_strains([.5]))


def test_directional_constitutive_matches_uniaxial_at_all_angles():
    d=law();mat=Orthotropy.isotropic(1000,.3);hill=HillYield.from_directional_yields(1,.6,.8)
    for angle in (0,27,45,90):
        frame=z_rotation(angle)
        target=rotate_stress([30,0,0,0,0,0],frame,to_local=False)
        q=float(hill.equivalent(target));c=d.coefficients(direction_measure(target),1.)
        plastic=float(d.plastic_at(c,q));strain=(mat.compliance()+plastic/q*hill.flow_matrix())@target
        state=constitutive(strain,mat,d.master_curve(),hill,directional_hardening=d)
        np.testing.assert_allclose(state['stress'],target,atol=1e-7)
        assert state['plastic_strain']==pytest.approx(plastic,abs=1e-9)


def test_directional_external_and_internal_force_solve():
    d=law();mat=Orthotropy.isotropic(1000,.3);hill=HillYield.from_directional_yields(1,.6,.8)
    field=MaterialField(mat,d.master_curve(),hill,directional_hardening=d,anisotropy_weights=[1.])
    result=iterate_secant([5],field,lambda c,p,l:[[30,0,0,0,0,0]])
    assert result['status']=='ok' and result['solves']==2
    mesh,bc,f=problem('tet',30)
    internal=solve(mesh,field,bc,f,steps=2,tolerance=1e-9)
    assert internal.status=='converged'
    np.testing.assert_allclose(internal.last.stress,[[30,0,0,0,0,0]],atol=1e-7)
    assert internal.last.plastic_strain[0]==pytest.approx(result['plastic_strain'][0],abs=1e-8)


@pytest.mark.parametrize('row',json.loads(Path(__file__).with_name('directional_loop_observations.json').read_text())['rows'])
def test_original_directional_secant_iterations_including_stall(row):
    d=law();matrices=[]
    def linear(c,p,l):matrices.append(c.copy());return [row['stress']]
    field=MaterialField(Orthotropy.isotropic(1000,.3),d.master_curve(),HillYield.from_directional_yields(1,.6,.8),directional_hardening=d,anisotropy_weights=[row['weight']])
    result=iterate_secant([1701],field,linear)
    expected=('fails' if row['failed'][0] else 'ok') if row['converged'] else 'not_verified'
    assert result['status']==expected and result['solves']==row['iterations']
    np.testing.assert_allclose(matrices[-1],row['stiffness'],rtol=1e-12,atol=1e-10)
    np.testing.assert_allclose(result['plastic_strain'],row['plastic'],atol=1e-13)


def test_calibration_yield_ratios_use_trimmed_master():
    from test_calibration import request
    from caelab_prep.reconstruction.fibre.calibration import calibrate
    result=calibrate(request())
    for angle in (45,90):
        measured=result.measured[angle].offset_yield(result.moduli[angle])
        prediction=result.master.directional_curve(result.candidate.predicted[angle],result.yield_ratios[angle]).offset_yield(result.candidate.predicted[angle])
        assert prediction==pytest.approx(measured,rel=1e-7)
    d=result.directional_hardening()
    points=np.linspace(0,result.master.curve.strain[-1],101)
    np.testing.assert_allclose(d.master_curve().curve.at(points),result.master.curve.at(points),atol=1e-11)
