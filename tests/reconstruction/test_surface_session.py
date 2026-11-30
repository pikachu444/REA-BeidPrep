from hashlib import sha256

import numpy as np
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.application.feature_archives import load_feature
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.adoption import adopt_generated_parts, append_generated_cards
from caelab_prep.reconstruction.surface_session import SurfaceRemesh


def fixture(tmp_path, *, shared=False, other_body=False, unknown=False):
    source = tmp_path / 'synthetic.step'
    source.write_bytes(b'Independent synthetic source hash fixture; no CAD worker invoked.\n')
    session = PrepSession()
    session.new_document('Remesh', {'mass': 'Mg', 'length': 'mm', 'time': 's'})
    material = session.create_material('Steel', 7.8e-9, 210000, .3)['card_id']
    prop = session.create_shell_property('Shell', 1)['card_id']
    points = np.array([[0., 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [2, 0, 0], [2, 1, 0]])
    binding = {'shape_path': str(source), 'shape_sha256': sha256(source.read_bytes()).hexdigest(),
               'body_id': 'surface' if unknown else 'shell:0', 'length_unit': 'mm',
               'ownership': 'occt-topology', 'body_ids': ['shell:0'], 'face_ids': [0], 'face_body_ids': {'0': ['shell:0']}}
    if unknown:
        for key in ('ownership', 'body_ids', 'face_body_ids'):
            binding.pop(key)
    parts = [{'name': 'First', 'blocks': {'quad': [[0, 1, 2, 3]]}, 'material_id': material, 'property_id': prop, 'cad_binding': binding}]
    if shared:
        other = dict(binding, body_id='shell:1', body_ids=['shell:1'], face_ids=[1], face_body_ids={'1': ['shell:1']}) if other_body else dict(binding, face_ids=[1], face_body_ids={'1': ['shell:0']})
        parts.append({'name': 'Second', 'blocks': {'quad': [[1, 4, 5, 2]]}, 'material_id': material, 'property_id': prop, 'cad_binding': other})
    result = adopt_generated_parts(session, points, parts, length_unit='mm', recipe={'options': {'size': 1}})
    return session, result['parts'], points


def prepare(session, parts, points, **kwargs):
    op = SurfaceRemesh(session)
    row = parts[0]
    candidate = op.prepare(points, [{'part_id': row['part_id'], 'blocks': {'triangle': [[0, 1, 2], [0, 2, 3]]}}],
                           length_unit='mm', recipe={'options': {'size': .5}}, **kwargs)
    return op, candidate


def test_whole_selected_mesh_keeps_parts_bytes_and_one_undo(tmp_path):
    session, parts, points = fixture(tmp_path)
    part_card = session._native_matches('PART', parts[0]['part_id'])[0]
    part_text = session.card_text(part_card['id'])
    before = {r.id: r.render() for r in session._deck_resources()}
    archive = load_feature(session, 'cad-mesh-sources')
    revision = session.document.revision
    op, candidate = prepare(session, parts, points)
    assert candidate.admissible, candidate.blocked
    assert candidate.retired_node_ids == (1, 2, 3, 4)
    assert candidate.node_ids[4:] == (None, None)  # Unused input coordinates are not published.
    assert {r.id: r.render() for r in session._deck_resources()} == before
    events = []
    session.subscribe(events.append)
    result = op.commit(candidate)
    assert len(events) == 1 and session.document.revision == revision + 1
    assert [c['type'] for c in session.mesh_view()['cells']] == ['triangle', 'triangle']
    assert session.card_text(part_card['id']) == part_text
    assert result['parts'][0]['part_id'] == parts[0]['part_id']
    assert len(load_feature(session, 'cad-mesh-sources')['data']['recipes']) == 1
    session.undo()
    assert {r.id: r.render() for r in session._deck_resources()} == before
    assert load_feature(session, 'cad-mesh-sources') == archive
    session.redo()
    project = tmp_path / 'remeshed.caeprep'
    session.save_project(project)
    reopened = PrepSession()
    reopened.open_project(project)
    assert reopened.mesh_view()['cells'] == session.mesh_view()['cells']
    assert reopened.card_text(part_card['id']) == part_text


def test_same_body_seam_reuses_locked_ids_and_coordinates(tmp_path):
    session, parts, points = fixture(tmp_path, shared=True)
    changed = points.copy()
    changed[1, 0] += 1e-12
    op, candidate = prepare(session, parts, changed)
    assert candidate.admissible, candidate.blocked
    assert candidate.retained_seam_node_ids == (2, 3)
    assert candidate.node_ids[1:3] == (2, 3)
    np.testing.assert_array_equal(candidate.points[1:3], points[1:3])
    op.commit(candidate)
    cells = session.mesh_view()['cells']
    assert next(c for c in cells if c['part_id'] == parts[1]['part_id'])['nodes'] == (2, 5, 6, 3)
    for node in (2, 3):
        assert len(session.mesh_view()['node_resources'][node]) == 1


@pytest.mark.parametrize('reason', ['foreign', 'missing_seam', 'duplicate_seam', 'unknown'])
def test_ownership_and_seam_gate_is_atomic(tmp_path, reason):
    session, parts, points = fixture(tmp_path, shared=reason != 'unknown', other_body=reason == 'foreign', unknown=reason == 'unknown')
    if reason == 'missing_seam':
        points[1, 0] += .1
    if reason == 'duplicate_seam':
        points[0] = points[1]
    before = session.document.tokens()
    op, candidate = prepare(session, parts, points)
    assert not candidate.admissible
    with pytest.raises(PrepError, match='diagnostics'):
        op.commit(candidate)
    assert session.document.tokens() == before


@pytest.mark.parametrize('kind', ['element', 'node', 'segment', 'bad_node'])
def test_explicit_native_dependencies_are_reported_without_mutation(tmp_path, kind):
    session, parts, points = fixture(tmp_path)
    if kind == 'element':
        card = '/GRSHEL/SHEL/7\nSelected\n' + f'{parts[0]["element_ids"][0]:10d}\n'
    elif kind == 'segment':
        card = '/SURF/SEG/7\nFace\n' + ''.join(f'{n:10d}' for n in (1, 1, 2, 3, 4)) + '\n'
    elif kind == 'bad_node':
        card = '/GRNOD/NODE/7\nNodes\n' + 'not-a-node'.rjust(10) + '\n'
    else:
        card = '/GRNOD/NODE/7\nNodes\n' + f'{1:10d}\n'
    append_generated_cards(session, [card])
    before = session.document.tokens()
    op, candidate = prepare(session, parts, points)
    assert not candidate.admissible and any(b.get('keyword') == card.splitlines()[0] for b in candidate.blocked)
    with pytest.raises(PrepError):
        op.commit(candidate)
    assert session.document.tokens() == before


def test_retained_seam_reference_is_valid(tmp_path):
    session, parts, points = fixture(tmp_path, shared=True)
    append_generated_cards(session, ['/GRNOD/NODE/7\nSeam\n' + f'{2:10d}{3:10d}\n'])
    op, candidate = prepare(session, parts, points)
    assert candidate.admissible, candidate.blocked
    op.commit(candidate)


def test_cancel_stale_and_external_source_change(tmp_path):
    session, parts, points = fixture(tmp_path)
    op, candidate = prepare(session, parts, points)
    candidate.cancel()
    with pytest.raises(PrepError, match='fresh'):
        op.commit(candidate)
    op, candidate = prepare(session, parts, points)
    session.create_shell_property('Other', 2)
    with pytest.raises(PrepError):
        op.commit(candidate)
    op, candidate = prepare(session, parts, points)
    (tmp_path / 'synthetic.step').write_bytes(b'changed')
    with pytest.raises(PrepError, match='source changed'):
        op.commit(candidate)


def test_include_comments_crlf_and_initial_state_gate(tmp_path):
    session, parts, points = fixture(tmp_path)
    texts = [(card['keyword'], session.card_text(card['id'])) for card in session.list_cards()]
    mesh = '# native mesh comments\r\n' + ''.join(text.replace('\n', '\r\n') for keyword, text in texts if keyword.split('/')[1] in {'NODE', 'SHELL'})
    main = ''.join(text for keyword, text in texts if keyword.split('/')[1] not in {'NODE', 'SHELL'})
    (tmp_path / 'mesh.inc').write_bytes(mesh.encode('latin1'))
    (tmp_path / 'model.rad').write_text(main.replace('/END', '#include mesh.inc\n/END'))
    opened = PrepSession()
    opened.open_rad(tmp_path / 'model.rad')
    before = {r.id: r.render() for r in opened._deck_resources()}
    op, candidate = prepare(opened, parts, points)
    assert candidate.admissible, candidate.blocked
    op.commit(candidate)
    include = next(r for r in opened._deck_resources() if r.is_include)
    assert b'# native mesh comments\r\n' in include.render()
    assert b'\r\n/SH3N/' in include.render()
    opened.undo()
    assert {r.id: r.render() for r in opened._deck_resources()} == before
    (tmp_path / 'mesh.sta').write_bytes(mesh.encode('latin1'))
    (tmp_path / 'model.rad').write_text(main.replace('/END', '#include mesh.sta\n/END'))
    opened.open_rad(tmp_path / 'model.rad')
    op, candidate = prepare(opened, parts, points)
    assert not candidate.admissible and any('initial-state' in b['reason'] for b in candidate.blocked)


def test_duplicate_node_row_inside_one_resource_is_rejected(tmp_path):
    session, parts, points = fixture(tmp_path)
    append_generated_cards(session, ['/NODE\n' + f'{1:10d}{99:20g}{99:20g}{99:20g}\n'])
    with pytest.raises(PrepError, match='multiply defined'):
        prepare(session, parts, points)


def test_seam_lock_cannot_reverse_a_generated_triangle(tmp_path):
    session, parts, points = fixture(tmp_path, shared=True)
    generated = np.array([[0., 0, 0], [1.4, 0, 0], [1.4, 1, 0], [0, 1, 0], [1.2, .5, 0]])
    op = SurfaceRemesh(session)
    candidate = op.prepare(generated, [{'part_id': parts[0]['part_id'], 'blocks': {'triangle': [[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4]]}}], length_unit='mm', seam_tolerance=.41)
    assert not candidate.admissible
    assert any('reversed orientation' in b['reason'] for b in candidate.blocked)


def test_tetra_volume_replacement_and_negative_volume_gate(tmp_path):
    session, parts, _ = fixture(tmp_path)
    solid_prop = session.create_solid_property('Solid')['card_id']
    material = session._native_matches('MAT', 1)[0]['id']
    xyz = np.array([[5., 0, 0], [6, 0, 0], [5, 1, 0], [5, 0, 1], [5.25, .25, .25]])
    binding = dict(parts[0]['cad_binding'], body_id='solid:0', body_ids=['solid:0'], face_body_ids={'0': ['solid:0']})
    new = adopt_generated_parts(session, xyz, [{'name': 'Solid', 'blocks': {'tetra': [[0, 1, 2, 3]]}, 'material_id': material, 'property_id': solid_prop, 'cad_binding': binding}], length_unit='mm')
    part = new['parts'][0]['part_id']
    cells = [[0, 1, 2, 4], [0, 3, 1, 4], [0, 2, 3, 4], [1, 3, 2, 4]]
    op = SurfaceRemesh(session)
    good = op.prepare(xyz, [{'part_id': part, 'blocks': {'tetra': cells}}], length_unit='mm')
    assert good.admissible, good.blocked
    bad = op.prepare(xyz, [{'part_id': part, 'blocks': {'tetra': [[0, 2, 1, 3]]}}], length_unit='mm')
    assert not bad.admissible
    op.commit(good)
    actual = [c for c in session.mesh_view()['cells'] if c['part_id'] == part]
    assert len(actual) == 4
    lookup = dict(zip(session.mesh_view()['node_ids'], session.mesh_view()['points']))
    volume = 0
    for cell in actual:
        p = np.array([lookup[n] for n in cell['nodes']])
        volume += np.linalg.det(p[1:] - p[0]) / 6
    assert volume == pytest.approx(1 / 6)


def test_initial_thickness_remains_a_reference_blocker(tmp_path):
    from caelab_prep.reconstruction.thickness import thickness_cards

    session, parts, points = fixture(tmp_path, shared=True)
    ids = [p['element_ids'][0] for p in parts]
    initial = thickness_cards({'quad': np.array([[0, 1, 2, 3], [1, 4, 5, 2]])}, ids, [1.1, 2.2], property_keyword='SHELL')[0]
    initial = initial.replace('\n', '\r\n') + '# initial thickness comment\r\n'
    append_generated_cards(session, [initial])
    before = {r.id: r.render() for r in session._deck_resources()}
    op, candidate = prepare(session, parts, points)
    assert not candidate.admissible
    assert any(b.get('keyword') == '/INISHE/THICK' for b in candidate.blocked)
    with pytest.raises(PrepError):
        op.commit(candidate)
    assert {r.id: r.render() for r in session._deck_resources()} == before


def test_points_and_source_bytes_are_not_copied_per_region(tmp_path, monkeypatch):
    from pathlib import Path
    from caelab_prep.reconstruction import surface_session

    session, parts, points = fixture(tmp_path, shared=True)
    calls = {'points': 0, 'source': 0}
    validate = surface_session._validated_points
    read = Path.read_bytes
    def observed_points(value):
        calls['points'] += 1
        return validate(value)
    def observed_read(path):
        if path.name == 'synthetic.step':
            calls['source'] += 1
        return read(path)
    monkeypatch.setattr(surface_session, '_validated_points', observed_points)
    monkeypatch.setattr(Path, 'read_bytes', observed_read)
    op = SurfaceRemesh(session)
    candidate = op.prepare(points, [
        {'part_id': parts[0]['part_id'], 'blocks': {'quad': [[0, 1, 2, 3]]}},
        {'part_id': parts[1]['part_id'], 'blocks': {'quad': [[1, 4, 5, 2]]}},
    ], length_unit='mm')
    assert candidate.admissible, candidate.blocked
    assert calls == {'points': 1, 'source': 1}


def test_physical_thickness_is_written_on_replacement_shell_rows(tmp_path):
    session, parts, points = fixture(tmp_path)
    before = {r.id: r.render() for r in session._deck_resources()}
    op = SurfaceRemesh(session)
    candidate = op.prepare(points, [{'part_id': parts[0]['part_id'], 'blocks': {'triangle': [[0, 1, 2], [0, 2, 3]]}, 'thickness': {'triangle': [1.2, 1.3]}}], length_unit='mm')
    assert candidate.admissible, candidate.blocked
    op.commit(candidate)
    rows = []
    for resource in session._deck_resources():
        for card in resource.cards:
            assert not card.keyword.startswith(('/INISHE/', '/INISH3/'))
            if card.keyword.startswith('/SH3N/'):
                rows.extend(resource.lines[i] for i in card.data)
    assert [float(row[80:100]) for row in rows] == [1.2, 1.3]
    assert [int(row[:10]) for row in rows] == list(candidate.parts[0]['element_ids'])
    assert all(not row[40:80].strip() for row in rows)
    session.undo()
    assert {r.id: r.render() for r in session._deck_resources()} == before


@pytest.mark.parametrize('name,offset', [('physical thickness', 80), ('orientation angle', 60)])
def test_existing_shell_fields_cannot_be_silently_reset(tmp_path, name, offset):
    session, parts, points = fixture(tmp_path)
    card = next(c for c in session.list_cards() if c['keyword'].startswith('/SHELL/'))
    resource = session._find_card(card['id'])
    lines = session.card_text(card['id']).splitlines(keepends=True)
    lines[1] = lines[1].rstrip('\r\n').ljust(offset) + f'{2.5:20g}\n'
    session.dispatcher.execute(resource.id, resource.replaced_state(card['id'], ''.join(lines)), 'Set native shell field', kind='structure')
    before = session.document.tokens()
    op, candidate = prepare(session, parts, points)
    assert not candidate.admissible
    assert any(name in b['reason'] and 'mapping' in b['reason'] for b in candidate.blocked)
    with pytest.raises(PrepError):
        op.commit(candidate)
    assert session.document.tokens() == before
    if name == 'physical thickness':
        replacement = op.prepare(points, [{'part_id': parts[0]['part_id'], 'blocks': {'triangle': [[0, 1, 2], [0, 2, 3]]}, 'thickness': [1.1, 1.2]}], length_unit='mm')
        assert replacement.admissible, replacement.blocked


def test_selected_other_body_does_not_authorize_a_foreign_seam(tmp_path):
    session, parts, points = fixture(tmp_path, shared=True, other_body=True)
    material = session._native_matches('MAT', 1)[0]['id']
    prop = session._native_matches('PROP', 1)[0]['id']
    isolated = points[:4] + [10., 0, 0]
    third = adopt_generated_parts(session, isolated, [{'blocks': {'quad': [[0, 1, 2, 3]]}, 'material_id': material,
        'property_id': prop, 'cad_binding': parts[1]['cad_binding']}], length_unit='mm')['parts'][0]
    op = SurfaceRemesh(session)
    candidate = op.prepare(np.vstack([points, isolated]), [
        {'part_id': parts[0]['part_id'], 'blocks': {'quad': [[0, 1, 2, 3]]}},
        {'part_id': third['part_id'], 'blocks': {'quad': [[6, 7, 8, 9]]}},
    ], length_unit='mm')
    assert not candidate.admissible
    assert any(b.get('part_id') == parts[1]['part_id'] and 'joined' in b['reason'] for b in candidate.blocked)
