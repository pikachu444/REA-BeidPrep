"""Independent elastic-line review; own inputs, not vendor material tables."""
import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.fibre.curves import StressStrain,check_elastic_line

CASES=json.loads((Path(__file__).parent/'fixtures/elastic_line_review.json').read_text())['cases']


@pytest.mark.parametrize('case',CASES,ids=lambda c:c['name'])
def test_original_extra_curve_observations_and_input_immutability(case):
    x,y=np.asarray(case['strain']),np.asarray(case['stress'])
    original=StressStrain(x,y,'Own review curve')
    check=check_elastic_line(original,case['modulus'])
    expected=case['observed']
    assert check.corrected == expected['corrected']
    assert check.points_above == expected['n_above']
    assert check.first_slope == pytest.approx(expected['first_slope'])
    assert check.maximum_relative_excess == pytest.approx(expected['worst_excess'])
    np.testing.assert_allclose(check.curve.strain,expected['eps'],rtol=2e-14,atol=0)
    np.testing.assert_allclose(check.curve.stress,expected['sig'],rtol=2e-14,atol=0)
    np.testing.assert_array_equal(original.strain,x)
    np.testing.assert_array_equal(original.stress,y)
    assert check.curve.name == 'Own review curve'
    assert not original.strain.flags.writeable and not check.curve.strain.flags.writeable


def test_finite_large_values_must_not_return_a_wrong_elastic_intersection():
    # Exact rational interpolation: gap weights 0.7 and 1.7, in units 1e308.
    # The original overflows too; this is an independent precision requirement,
    # not a claim that its undefined floating-point result has been reproduced.
    curve=StressStrain([0,1,1.7],[0,1.7e308,0])
    try:
        check=check_elastic_line(curve,1e308)
    except ValueError as error:
        assert any(word in str(error).lower() for word in ('precision','range','finite','overflow'))
    else:
        expected=1+(.7/2.4)*.7
        assert check.elastic_limit[0] == pytest.approx(expected,rel=2e-15)
        assert check.elastic_limit[1] == pytest.approx(expected*1e308,rel=2e-15)
        assert np.isfinite(check.curve.stress).all()
    np.testing.assert_array_equal(curve.stress,[0,1.7e308,0])


def test_nonrepresentable_diagnostic_is_explicit_instead_of_infinite_json_value():
    curve=StressStrain([0,1e-200,2e-200],[0,1e-200,1e-200])
    try:
        check=check_elastic_line(curve,1e-200)
    except ValueError as error:
        assert any(word in str(error).lower() for word in ('precision','range','finite','underflow'))
    else:
        # E*x is not float64-representable, but the final ratio is.
        assert check.maximum_relative_excess == pytest.approx(1e200)
        assert check.first_slope == 1
        assert check.points_above == 2 and not check.corrected


@pytest.mark.parametrize('case_index',[0,1])
def test_element_yield_transfer_against_original_own_numeric_inputs(case_index):
    from caelab_prep.reconstruction.fibre.mechanics import Orthotropy
    from caelab_prep.reconstruction.fibre.element_rules import transfer_yield
    data=json.loads((Path(__file__).parent/'fixtures/element_transfer_review.json').read_text())
    case=data['cases'][case_index]
    for lam,constants,ratios,weight in zip(data['eigenvalues'],data['constants'],case['element_hill_card_ratios'],case['weights']):
        material=Orthotropy(tuple(constants[:3]),tuple(constants[3:6]),tuple(constants[6:]))
        result,actual_weight=transfer_yield(material,lam,
            predicted_moduli={int(k):v for k,v in case['predicted'].items()},
            yield_ratios={int(k):v for k,v in case['ratios'].items()},
            specimen_anisotropy=case['specimen_anisotropy'],offaxis_factor=case['factor'])
        # Native card order is 11,22,12,33,13,23; product constitutive order is
        # 11,22,33,12,13,23. Comparing raw arrays would hide/introduce a shear swap.
        np.testing.assert_allclose(np.asarray(result.ratios)[[0,1,3,2,4,5]],ratios,rtol=2e-14,atol=0)
        assert actual_weight==pytest.approx(weight,rel=2e-14)


def test_stiffness_hill_and_spread_average_matches_original_same_bin_observation():
    from caelab_prep.reconstruction.fibre.mechanics import Orthotropy,HillYield
    from caelab_prep.reconstruction.fibre.element_rules import average_group,alignment_groups
    data=json.loads((Path(__file__).parent/'fixtures/group_average_review.json').read_text())
    materials=[Orthotropy(tuple(v[:3]),tuple(v[3:6]),tuple(v[6:])) for v in data['constants']]
    hills=[HillYield(tuple(np.asarray(v)[[0,1,3,2,4,5]])) for v in data['element_card_ratios']]
    material,hill,spread,coupling=average_group(materials,hills)
    expected=data['groups'][0];constants=expected['constants']
    assert tuple(group.tolist() for group in alignment_groups(data['eigenvalues'],.05))==([0,1,2],)
    assert material.young==pytest.approx([constants['E1'],constants['E2'],constants['E3']])
    assert material.poisson==pytest.approx([constants['nu12'],constants['nu13'],constants['nu23']])
    assert material.shear==pytest.approx([constants['G12'],constants['G13'],constants['G23']])
    np.testing.assert_allclose(np.asarray(hill.ratios)[[0,1,3,2,4,5]],expected['R'],rtol=2e-14,atol=0)
    assert spread==pytest.approx(expected['spread']) and coupling==expected['coupling']
    # Native k averages element E1/master, not the recovered grouped E1/master.
    assert np.mean([m.young[0]/8000 for m in materials])==expected['k']==1.5
    assert abs(material.young[0]/8000-expected['k'])>1e-4


@pytest.mark.parametrize('quantum',[0.,1e-20,np.nextafter(0.,1.)])
def test_tiny_group_quantum_cannot_overflow_and_merge_distinct_alignments(quantum):
    from caelab_prep.reconstruction.fibre.element_rules import alignment_groups
    values=np.array([[.73,.24,.03],[.55,.4,.05],[.73,.24,.03]])
    before=values.copy()
    with np.errstate(all='raise'):
        groups=alignment_groups(values,quantum)
    assert {tuple(group) for group in groups}=={(0,2),(1,)}
    np.testing.assert_array_equal(values,before)


@pytest.mark.parametrize('suffix',['zero_padded','unit'])
def test_valid_native_part_identity_survives_selection_and_export(tmp_path,fibre_material,suffix):
    from caelab_prep.application import PrepSession
    from caelab_prep.reconstruction.adoption import adopt_generated_mesh
    from caelab_prep.reconstruction.fibre.workflow import solid_part
    from caelab_prep.reconstruction.fibre.mapping import OrientationMapping
    from caelab_prep.reconstruction.fibre.export import export_fibre_model
    session=PrepSession();session.new_document('Own PART identity',{'mass':'Mg','length':'mm','time':'s'})
    mid=session.create_material('Original',1.2e-9,2800,.35)['card_id']
    pid=session.create_solid_property('Original')['card_id']
    part=adopt_generated_mesh(session,[[0,0,0],[1,0,0],[0,1,0],[0,0,1]],{'tetra':[[0,1,2,3]]},length_unit='mm',material_id=mid,property_id=pid)['part_id']
    original=tmp_path/'source.rad';session.export_rad(str(original))
    header=f'/PART/{part:010d}' if suffix=='zero_padded' else f'/PART/{part}/9'
    original.write_text(original.read_text().replace(f'/PART/{part}\n',header+'\n'))
    before=original.read_bytes();opened=PrepSession();opened.open_rad(str(original))
    mesh=solid_part(opened,part)
    mapping=OrientationMapping(mesh.element_ids,np.array([np.diag([.73,.24,.03])]),np.array(['accepted']),np.array([71]),np.array(['accepted']),1.,30.)
    tokens=opened.document.tokens()
    output=tmp_path/'output.rad'
    report=export_fibre_model(opened,output,{part:(fibre_material,mapping)})
    assert report['elements']==1
    assert original.read_bytes()==before and opened.document.tokens()==tokens
    assert header in output.read_text()
    check=PrepSession();check.open_rad(str(output))
    assert len(check.mesh_view()['cells'])==1
