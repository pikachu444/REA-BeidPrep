"""Independent supplied-profile and preconfigured native history regressions."""
from dataclasses import replace

import numpy as np
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import adopt_generated_mesh
from caelab_prep.reconstruction.cards import CardRegistry, create_card
from caelab_prep.reconstruction.fibre import HardeningCurve, Orthotropy
from caelab_prep.reconstruction.fibre.calibration import CalibrationRequest, calibrate
from caelab_prep.reconstruction.fibre.export import export_fibre_model
from caelab_prep.reconstruction.fibre.mapping import OrientationMapping
from caelab_prep.reconstruction.fibre.micromechanics import (
    laminate_modulus, mori_tanaka, oriented_stiffness, volume_fraction,
)
from caelab_prep.reconstruction.fibre.workflow import solid_part


def calibrated_profile(profile):
    matrix = Orthotropy.isotropic(2800, .35, 1200)
    fibre = Orthotropy.isotropic(73000, .22, 2500)
    ud = mori_tanaka(matrix, fibre, volume_fraction(.3, 2500, 1200), 20)
    e = laminate_modulus([(weight, oriented_stiffness(ud, tensor)) for weight, tensor in profile], 0)
    curve = HardeningCurve.bilinear(e, 80, e * .06, .08, 4).curve
    request = CalibrationRequest('Own supplied profile', 'PA6', 'glass', .3,
        'dry', 23, 'plate', 'extensometer', {0: curve}, matrix, fibre,
        'Authored constituent fixture', profile, 'Explicit measured-profile fixture')
    return calibrate(request)


def mesh_session():
    session = PrepSession()
    session.new_document('Own fibre identity', {'mass': 'Mg', 'length': 'mm', 'time': 's'})
    material = session.create_material('Original', 1.2e-9, 2800, .35)['card_id']
    prop = session.create_solid_property('Original')['card_id']
    part = adopt_generated_mesh(session, [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        {'tetra': [[0, 1, 2, 3]]}, length_unit='mm', material_id=material,
        property_id=prop)['part_id']
    return session, part


def mapping_for(session, part, spectrum):
    mesh = solid_part(session, part)
    return OrientationMapping(mesh.element_ids, np.array([np.diag(spectrum)]),
        np.array(['accepted']), np.array([71]), np.array(['accepted']), 1., 30.)


@pytest.mark.parametrize('spectrum', [(1/3, 1/3, 1/3), (.44, .40, .16), (.7, .2, .1)])
def test_valid_explicit_profiles_retain_all_eigenvalues_and_export(tmp_path, spectrum):
    material = calibrated_profile(((1., np.diag(spectrum)),))
    properties = material.element_properties(np.array([np.diag(spectrum)]))
    assert properties['failure_reference_spectrum'] == pytest.approx(spectrum)
    assert properties['failure_reference_source'] == material.request.profile_source
    assert np.isfinite(properties['break_strains']).all()
    assert properties['break_strains'].min() > 0
    if spectrum[0] == spectrum[1] == spectrum[2]:
        np.testing.assert_allclose(properties['break_strains'], properties['break_strains'][0, 0])
    session, part = mesh_session()
    tokens = session.document.tokens()
    result = export_fibre_model(session, tmp_path / 'profile.rad',
        {part: (material, mapping_for(session, part, spectrum))})
    assert result['elements'] == 1 and session.document.tokens() == tokens
    assert result['parts'][0]['failure_reference_spectrum'] == pytest.approx(spectrum)
    reopened = PrepSession(); reopened.open_rad(tmp_path / 'profile.rad')
    assert len(reopened.mesh_view()['cells']) == 1


def test_layer_profile_weights_and_thickness_are_not_replaced_by_fit_parameter():
    # Layers share a global frame: average their tensors before extracting the
    # spectrum. The fitted-profile a33 parameter must not replace these values.
    first = np.diag([.55, .30, .15])
    second = np.diag([.20, .70, .10])
    profile = ((.25, first), (.75, second))
    material = calibrated_profile(profile)
    expected = np.array([.6, .2875, .1125])
    original = material.element_properties(np.array([first, second]))
    assert original['failure_reference_spectrum'] == pytest.approx(expected)
    changed = replace(material, request=replace(material.request, thickness_alignment=.2))
    result = changed.element_properties(np.array([first, second]))
    np.testing.assert_array_equal(result['break_strains'], original['break_strains'])
    assert result['failure_reference_spectrum'] == pytest.approx(expected)


def history_bundle(node_ids):
    registry = CardRegistry.builtin()
    body = create_card(registry.get('/RBODY'), {
        'header.rbody_id': 17, 'r000[0].rbody_title': 'Own existing rigid grip',
        'r001[0].node_ID': int(node_ids[0]), 'r001[0].grnd_ID': 20,
    }, version=2026).text
    return ('# Authored history comments must remain byte-exact\n'
        + '/GRNOD/NODE/20\nOwn existing slave nodes\n'
        + ''.join(f'{int(v):10d}' for v in node_ids[1:]) + '\n' + body
        + '/TH/RBODY/31\nOwn grip history\n       DEF\n        17\n'
        + '/TH/NODE/32\nOwn displacement history\n        DX        DY        DZ\n'
        + f'{int(node_ids[0]):10d}{0:10d}lower\n{int(node_ids[-1]):10d}{0:10d}upper\n').replace('\n', '\r\n').encode('ascii')


@pytest.mark.parametrize('included', [False, True], ids=['root', 'include'])
def test_existing_node_and_rigid_history_survive_fibre_copy_byte_exact(tmp_path, fibre_material, included):
    session, part = mesh_session()
    source = tmp_path / 'source'; source.mkdir()
    root = source / 'source.rad'; session.export_rad(root)
    history = history_bundle(session.mesh_view()['node_ids'])
    raw = root.read_bytes()
    insert = b'#include histories.inc\n' if included else history
    root.write_bytes(raw.replace(b'/END\n', insert + b'/END\n'))
    if included: (source / 'histories.inc').write_bytes(history)
    originals = {p.name: p.read_bytes() for p in source.iterdir()}
    opened = PrepSession(); opened.open_rad(root)
    before = opened.document.tokens()
    output = tmp_path / 'export' / 'copy.rad'
    result = export_fibre_model(opened, output,
        {part: (fibre_material, mapping_for(opened, part, [.73, .24, .03]))})
    assert result['elements'] == 1 and opened.document.tokens() == before
    assert originals == {p.name: p.read_bytes() for p in source.iterdir()}
    if included:
        assert (output.parent / 'histories.inc').read_bytes() == history
    else:
        assert history in output.read_bytes()
    reread = PrepSession(); reread.open_rad(output)
    assert set(reread.mesh_view()['node_ids']) == set(session.mesh_view()['node_ids'])
    assert {'/RBODY/17', '/TH/RBODY/31', '/TH/NODE/32'} <= {c['keyword'] for c in reread.list_cards()}
