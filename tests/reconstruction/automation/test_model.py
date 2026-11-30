"""Actual live-owner grants, source checks and atomic model commands."""
from pathlib import Path
import sys

import pytest
from PySide6.QtWidgets import QApplication

from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.ui.main_window import MainWindow

sys.path.insert(0, str(Path(__file__).parents[2]))
from test_node_morph import opened_grid


@pytest.fixture
def model_owner(tmp_path, qt_widgets):
    session = opened_grid(tmp_path)
    material = session.create_material('Alternative', 7.8e-9, 12345., .27)['card_id']
    host = MainWindow(session, enable_viewport=False)
    host._allow_close = True
    host.start_live_ipc(tmp_path / 'connection.json')
    owner = host._live_control
    owner.test_material = material
    yield owner
    host._busy = False
    host.stop_live_ipc()
    host.close()
    QApplication.processEvents()


def arguments(owner, action):
    if action == 'model.assign_part': return {'part':1, 'material':owner.test_material}
    if action == 'model.create_node_group': return {'nodes':[1,2], 'title':'Selected nodes'}
    return {'nodes':[1,2], 'centre_node':3, 'dof':[1,1,1,0,0,0], 'title':'Rigid mount'}


def request(owner, action, values=None, handle=None):
    return owner._request('automation.call', {'action':action,
        'arguments':arguments(owner, action) if values is None else values,
        'handle':owner._handle() if handle is None else handle})


@pytest.mark.parametrize('action', ['model.assign_part','model.create_node_group','model.create_rbe2'])
@pytest.mark.parametrize('read', ['local','structure','full'])
@pytest.mark.parametrize('write', ['readonly','ask','free'])
@pytest.mark.parametrize('busy', [False,True])
def test_action_permission_and_busy_matrix(model_owner, action, read, write, busy):
    owner = model_owner
    owner.policy.configure(read_level=read, write_mode=write)
    owner.host._busy = busy
    before, revision = owner.session.document.tokens(), owner.session.document.revision
    expected = ('read_permission' if read != 'full' else 'owner_busy' if busy else
                'read_only' if write == 'readonly' else 'approval_required' if write == 'ask' else None)
    if expected:
        with pytest.raises(PrepError) as caught: request(owner, action)
        assert caught.value.code == expected
        assert owner.session.document.tokens() == before
        assert owner.session.document.revision == revision
    else:
        assert request(owner, action)['result']['change']
        assert owner.session.document.revision == revision + 1
    assert owner.policy.log[-1]['status'] == ('error' if expected else 'ok')


@pytest.mark.parametrize('action', ['model.assign_part','model.create_node_group','model.create_rbe2'])
def test_action_one_undo_save_reopen_and_native_export(model_owner, action, tmp_path):
    owner = model_owner
    owner.policy.configure(read_level='full', write_mode='free')
    session = owner.session
    original = {p:Path(p).read_bytes() for p in session._source_paths if Path(p).is_file()}
    before, revision = session.document.tokens(), session.document.revision
    response = request(owner, action)['result']
    after = session.document.tokens()
    assert after != before and response['revision'] == revision + 1
    session.undo(); assert session.document.tokens() == before
    session.redo(); assert session.document.tokens() == after
    project, native = tmp_path / 'actions.caeprep', tmp_path / 'actions_0000.rad'
    session.save_project(project)
    reopened = PrepSession(); reopened.open_project(project)
    reopened.export_rad(native)
    readback = PrepSession(); readback.open_rad(native)
    if action == 'model.assign_part':
        assert readback.part_assignments(next(c['id'] for c in readback.list_cards()
            if c['keyword'] == '/PART/1'))['native_material_id'] == response['native_material_id']
    elif action == 'model.create_node_group':
        card = next(c for c in readback.list_cards() if c['keyword'] == '/GRNOD/NODE/' + str(response['node_group']))
        assert readback.group_members(card['id'])['member_ids'] == [1,2]
    else:
        assert any(c['keyword'] == '/RBE2/' + str(response['rbe2']) for c in readback.list_cards())
        assert any(c['keyword'] == '/GRNOD/NODE/' + str(response['node_group']) for c in readback.list_cards())
    assert all(Path(p).read_bytes() == raw for p,raw in original.items())


@pytest.mark.parametrize('action', ['model.create_node_group','model.create_rbe2'])
def test_approval_freezes_selected_nodes_and_applies_exactly_once(model_owner, action):
    owner = model_owner
    owner.policy.configure(read_level='full', write_mode='ask')
    owner.session.select_entities('node', [1,2])
    before = owner.session.document.revision
    with pytest.raises(PrepError) as caught: request(owner, action, {'title':'Approved selection'})
    assert caught.value.code == 'approval_required'
    pending = next(iter(owner.policy.pending.values()))
    assert pending.params['arguments']['nodes'] == [1,2]
    owner.session.select_entities('node', [3,4])
    assert owner.session.document.revision == before
    owner.automation_dock.decide(True)
    assert owner.session.document.revision == before + 1
    group = next(c for c in owner.session.list_cards() if c['keyword'].startswith('/GRNOD/NODE/'))
    assert owner.session.group_members(group['id'])['member_ids'] == [1,2]
    owner.automation_dock.decide(True)
    assert owner.session.document.revision == before + 1
    assert not owner.policy.pending and not owner.policy._approved


def test_stale_handle_and_stale_approval_do_not_mutate(model_owner):
    owner = model_owner
    owner.policy.configure(read_level='full', write_mode='ask')
    stale = owner._handle()
    with pytest.raises(PrepError): request(owner, 'model.create_node_group')
    owner.session.create_node_group('GUI change', [3,4])
    tokens = owner.session.document.tokens()
    owner.automation_dock.decide(True)
    assert owner.session.document.tokens() == tokens and not owner.policy._approved
    with pytest.raises(PrepError) as caught:
        request(owner, 'model.create_rbe2', handle=stale)
    assert caught.value.code == 'revision_conflict'


@pytest.mark.parametrize('action,values', [
    ('model.assign_part', {'part':1}),
    ('model.assign_part', {'part':1,'material':21}),
    ('model.assign_part', {'part':True,'material':41}),
    ('model.create_node_group', {'nodes':[1,1]}),
    ('model.create_node_group', {'nodes':[999999]}),
    ('model.create_rbe2', {'nodes':[1,2],'centre_node':1}),
    ('model.create_rbe2', {'nodes':[1,2],'dof':[0]*6}),
    ('model.create_rbe2', {'nodes':[1,2],'dof':[1]*5}),
    ('model.create_rbe2', {'nodes':[1,2],'dof':[1,1,1,0,0,.5]}),
    ('model.create_rbe2', {'nodes':[1,True]}),
    ('model.create_node_group', {'nodes':[1,2], 'unexpected':1}),
])
def test_bad_references_and_dofs_are_atomic(model_owner, action, values):
    owner = model_owner
    owner.policy.configure(read_level='full', write_mode='free')
    tokens = owner.session.document.tokens()
    with pytest.raises(PrepError): request(owner, action, values)
    assert owner.session.document.tokens() == tokens


@pytest.mark.parametrize('action', ['model.create_node_group','model.create_rbe2'])
def test_duplicate_native_nodes_even_inside_one_block_are_rejected(model_owner, action):
    owner = model_owner
    owner.policy.configure(read_level='full', write_mode='free')
    append_generated_cards(owner.session, ['/NODE\n' + f'{1:10}{9:20g}{9:20g}{9:20g}\n'])
    tokens = owner.session.document.tokens()
    with pytest.raises(PrepError) as caught: request(owner, action)
    assert caught.value.code == 'ambiguous_reference'
    assert owner.session.document.tokens() == tokens


def test_advertised_action_schemas_and_auto_centre(model_owner):
    owner = model_owner
    schemas = owner._request('automation.describe', {})['schemas']
    for action in ('model.assign_part','model.create_node_group','model.create_rbe2'):
        assert schemas[action]['additionalProperties'] is False
    owner.policy.configure(read_level='full', write_mode='free')
    response = request(owner, 'model.create_rbe2', {'nodes':[1,2]})['result']
    view = owner.session.mesh_view()
    assert view['points'][list(view['node_ids']).index(response['centre_node'])] == (5.,0.,0.)


def test_material_and_property_assignment_is_one_transaction(model_owner):
    owner = model_owner
    owner.policy.configure(read_level='full', write_mode='free')
    prop = owner.session.create_shell_property('Alternative shell', 2.)['card_id']
    before = owner.session.document.tokens()
    response = request(owner, 'model.assign_part', {'part':1, 'material':owner.test_material,
                                                   'property':prop})['result']
    part = next(c['id'] for c in owner.session.list_cards() if c['keyword'] == '/PART/1')
    current = owner.session.part_assignments(part)
    assert current['material_id'] == owner.test_material and current['property_id'] == prop
    assert response['native_property_id'] == current['native_property_id']
    owner.session.undo()
    assert owner.session.document.tokens() == before
    solid = owner.session.create_solid_property('Wrong formulation')['card_id']
    before = owner.session.document.tokens()
    with pytest.raises(PrepError) as error:
        request(owner, 'model.assign_part', {'part':1, 'property':solid})
    assert error.value.code == 'incompatible_property'
    assert owner.session.document.tokens() == before


def test_same_native_material_id_from_multiple_sources_is_not_guessed(model_owner):
    owner = model_owner
    owner.policy.configure(read_level='full', write_mode='free')
    from caelab_prep.radioss.modeling import material_block
    include = next(r for r in owner.session._deck_resources() if r.id != owner.session._root_id)
    state, _ = include.inserted_states([material_block(41, 'Repeated', 7.8e-9, 210000., .3)])
    owner.session.dispatcher.execute_many({include.id:state}, 'Duplicate source fixture', kind='structure')
    before = owner.session.document.tokens()
    with pytest.raises(PrepError) as error:
        request(owner, 'model.assign_part', {'part':1, 'material':41})
    assert error.value.code == 'ambiguous_reference'
    assert owner.session.document.tokens() == before


@pytest.mark.parametrize('title', ['', 'bad\nname', 'x'*101])
def test_invalid_title_does_not_queue_an_approval(model_owner, title):
    owner = model_owner
    owner.policy.configure(read_level='full', write_mode='ask')
    before = owner.session.document.tokens()
    with pytest.raises(PrepError) as error:
        request(owner, 'model.create_node_group', {'nodes':[1,2], 'title':title})
    assert error.value.code == 'invalid_name'
    assert not owner.policy.pending
    assert owner.session.document.tokens() == before
