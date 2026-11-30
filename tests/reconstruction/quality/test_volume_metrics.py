from pathlib import Path
import json
import numpy as np
import pytest

from caelab_prep.reconstruction.quality_volumes import tet10_metrics, pyramid_metrics

FIXTURES = json.loads((Path(__file__).with_name('fixtures') / 'volume_oracle.json').read_text())


@pytest.mark.parametrize('case', FIXTURES['tet10'], ids=lambda case: case['name'])
def test_tet10_numeric_reference(case):
    actual = tet10_metrics(case['coords'])
    np.testing.assert_allclose(actual['jacobian_ratio'], case['jacobian_ratio'], atol=2e-13)
    if 'error' in case['expected']:
        assert actual['undefined_char_length'].all()
        assert np.isnan(actual['char_length']).all() and np.isnan(actual['dt']).all()
    else:
        assert not actual['undefined_char_length'].any()
        for key, expected in case['expected'].items():
            np.testing.assert_allclose(actual[key], expected, rtol=3e-13, atol=2e-13, err_msg=key)


@pytest.mark.parametrize('case', FIXTURES['pyramid'], ids=lambda case: case['name'])
def test_pyramid_numeric_reference(case):
    actual = pyramid_metrics(case['coords'])
    for key, expected in case['expected'].items():
        np.testing.assert_allclose(actual[key], expected, rtol=3e-13, atol=2e-13, err_msg=key)
    for isolid, expected in case['lengths'].items():
        np.testing.assert_allclose(pyramid_metrics(case['coords'], isolid=int(isolid))['char_length'], expected,
                                   rtol=3e-13, atol=2e-13, err_msg='Isolid ' + isolid)


@pytest.mark.parametrize('family,function', [('tet10', tet10_metrics), ('pyramid', pyramid_metrics)])
def test_per_element_material_and_geometric_units(family, function):
    coords = np.array(FIXTURES[family][0]['coords'])
    coords = np.repeat(coords, 2, axis=0)
    material = {'E': np.array([100., 230.]), 'nu': [.2, .35], 'rho': [1., 4.], 'qb': [0., .1]}
    actual = function(coords, material)
    for index in range(2):
        single = function(coords[index:index+1], {key: value[index] for key, value in material.items()})
        assert actual['dt'][index] == pytest.approx(single['dt'][0], rel=2e-15)
    # A length-unit conversion preserves physical time when E and rho are
    # converted consistently with a fixed mass and time unit.
    factor = .001
    converted = {key: np.asarray(value) for key, value in material.items()}
    converted.update(E=converted['E'] / factor, rho=converted['rho'] / factor**3)
    scaled = function(coords * factor, converted)
    np.testing.assert_allclose(scaled['dt'], actual['dt'], rtol=2e-14)
    np.testing.assert_allclose(scaled['volume'], actual['volume'] * factor**3, rtol=2e-14)
    np.testing.assert_allclose(scaled['char_length'], actual['char_length'] * factor, rtol=2e-14)


def test_singular_member_does_not_discard_other_elements():
    good = next(case for case in FIXTURES['tet10'] if case['name'] == 'unit_reversed_straight')['coords'][0]
    singular = next(case for case in FIXTURES['tet10'] if case['name'] == 'flat_straight')['coords'][0]
    values = tet10_metrics([good, singular])
    assert values['undefined_char_length'].tolist() == [False, True]
    assert values['char_length'][0] == pytest.approx(.18633899812498245)
    assert np.isnan(values['char_length'][1])
    assert values['volume'][0] > 0 and values['volume'][1] == 0


def test_mixed_pyramid_formulations_retain_signed_full_rule():
    coords = FIXTURES['pyramid'][1]['coords'] * 2
    result = pyramid_metrics(coords, {'isolid': [1, 17]})
    assert result['char_length'][0] == pytest.approx(.25)
    assert result['char_length'][1] == pytest.approx(-1.2440169358562925)


@pytest.mark.parametrize('function,family',[(tet10_metrics,'tet10'),(pyramid_metrics,'pyramid')])
def test_material_requires_a_named_mapping(function,family):
    with pytest.raises(ValueError,match='mapping'):
        function(FIXTURES[family][0]['coords'],[210000.,.3,7.85e-9])


@pytest.mark.parametrize('function,width', [(tet10_metrics, 10), (pyramid_metrics, 5)])
def test_empty_batch_and_input_immutability(function, width):
    assert all(value.shape == (0,) for value in function(np.empty((0, width, 3))).values())
    fixture = FIXTURES['tet10' if width == 10 else 'pyramid'][0]
    coords = np.array(fixture['coords']); original = coords.copy(); coords.flags.writeable = False
    function(coords)
    np.testing.assert_array_equal(coords, original)


@pytest.mark.parametrize('material', [{'E': 0}, {'rho': -1}, {'nu': .5}, {'nu': -1}, {'qb': -1},
                                     {'E': True}, {'rho': '2'}, {'nu': [0., .2]}, {'qb': np.nan}])
def test_invalid_material_is_not_silently_defaulted(material):
    with pytest.raises(ValueError):
        tet10_metrics(FIXTURES['tet10'][0]['coords'], material)


def test_bad_coordinate_types_and_actual_memory_preflight(monkeypatch):
    from caelab_prep.application import storage
    with pytest.raises(ValueError, match='real numeric'):
        tet10_metrics(np.ones((1, 10, 3), complex))
    with pytest.raises(ValueError, match='finite'):
        pyramid_metrics(np.full((1, 5, 3), np.nan))
    monkeypatch.setattr(storage, 'available_memory', lambda: 1)
    with pytest.raises(storage.ResourceCapacityError, match='additional memory'):
        tet10_metrics(FIXTURES['tet10'][0]['coords'])
