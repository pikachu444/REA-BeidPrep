"""Independent permission and boundary regressions; no GUI coverage claim."""
from pathlib import Path
import sys

import pytest
from PySide6.QtWidgets import QApplication

from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.automation.policy import AutomationPolicy
from caelab_prep.ui.main_window import MainWindow

sys.path.insert(0, str(Path(__file__).parents[2]))
from test_node_morph import opened_grid


@pytest.fixture
def review_owner(tmp_path, qt_widgets):
    window = MainWindow(opened_grid(tmp_path), enable_viewport=False)
    window._allow_close = True
    window.start_live_ipc(tmp_path / 'review-connection.json')
    yield window._live_control
    window._busy = False
    window.stop_live_ipc()
    window.close()
    QApplication.processEvents()


def queue(policy, action='export', params=None):
    with pytest.raises(PrepError) as caught:
        policy.require_write(action, params or {'file': 'report.pptx'})
    assert caught.value.code == 'approval_required'
    return next(iter(policy.pending.values()))


@pytest.mark.parametrize('field', ['working', 'templates', 'read_level', 'write_mode'])
@pytest.mark.parametrize('approved', [False, True])
def test_scope_changes_expire_pending_and_approved_tokens(tmp_path, field, approved):
    first = tmp_path / 'first'; first.mkdir()
    second = tmp_path / 'second'; second.mkdir()
    p = AutomationPolicy(working=first, templates=first)
    p.configure(read_level='full', write_mode='ask')
    request = queue(p)
    if approved:
        p.decide(request.id, True)
    p.configure(**{field: {'working': second, 'templates': second,
                          'read_level': 'structure', 'write_mode': 'readonly'}[field]})
    assert not p.pending and not p._approved
    if not approved:
        with pytest.raises(PrepError) as caught:
            p.decide(request.id, True)
        assert caught.value.code == 'approval_expired'


def test_invalid_configuration_is_atomic(tmp_path):
    p = AutomationPolicy(working=tmp_path)
    p.configure(write_mode='ask')
    request = queue(p)
    with pytest.raises((ValueError, OSError)):
        p.configure(read_level='full', write_mode='free', working=tmp_path / 'missing')
    assert (p.read_level, p.write_mode, p.working) == ('local', 'ask', tmp_path)
    assert list(p.pending) == [request.id]


@pytest.mark.parametrize('message,secret', [
    ('Cannot read /var/private/analysis/secret.rad: permission denied', '/var/private/analysis/secret.rad'),
    ("Cannot read '/home/alice/private models/model.step'", '/home/alice/private models/model.step'),
    (r'Cannot read C:\Users\Alice\private\model.rad', r'C:\Users\Alice\private\model.rad'),
    (r'Cannot read \\private-server\engineering\secret.rad', r'\\private-server\engineering\secret.rad'),
])
def test_machine_paths_are_redacted_outside_selected_roots(message, secret):
    result = AutomationPolicy().redact({'message': message, 'nested': [{'reason': message}]})
    assert secret not in result['message']
    assert secret not in result['nested'][0]['reason']
    assert 'Cannot read' in result['message']


def test_redaction_preserves_numeric_contracts_urls_and_card_keywords():
    p = AutomationPolicy()
    value = {'keyword': '/MAT/LAW1/1', 'message': 'Quality = 1/3; density kg/m3',
             'source': 'https://example.org/engineering/materials',
             'name': 'samples/model.rad'}
    assert p.redact(value) == value


def test_structured_backend_error_does_not_leak_machine_path(review_owner, tmp_path, monkeypatch):
    owner = review_owner
    owner.policy.configure(read_level='full', write_mode='free', working=tmp_path)

    def fail(_target):
        raise PrepError('export_write_error', 'Cannot read /var/private/models/secret.rad',
                        {'reason': r'Access denied: C:\Users\Alice\private\secret.rad'})

    monkeypatch.setattr(owner.session, 'export_rad', fail)
    with pytest.raises(PrepError) as caught:
        owner._request('automation.call', {'action': 'model.export',
            'arguments': {'file': 'failed_0000.rad'}, 'handle': owner._handle()})
    assert caught.value.code == 'export_write_error'
    assert '/var/private/models/secret.rad' not in caught.value.message
    assert r'C:\Users\Alice\private\secret.rad' not in caught.value.details['reason']
    assert not (tmp_path / 'failed_0000.rad').exists()


def test_failed_gui_approval_cannot_be_replayed_when_owner_unblocks(review_owner, tmp_path):
    owner = review_owner
    owner.policy.configure(read_level='structure', write_mode='ask', working=tmp_path)
    request = {'action': 'model.export', 'arguments': {'file': 'review/export_0000.rad'},
               'handle': owner._handle()}
    with pytest.raises(PrepError) as caught:
        owner._request('automation.call', request)
    assert caught.value.code == 'approval_required'
    owner.host._busy = True
    owner.automation_dock.decide(True)
    assert not (tmp_path / 'review/export_0000.rad').exists()
    assert not owner.policy._approved
    owner.host._busy = False
    with pytest.raises(PrepError) as caught:
        owner._request('automation.call', request)
    assert caught.value.code == 'approval_required'


@pytest.mark.parametrize('action', [[], {}, None, 123, True])
def test_invalid_action_name_has_structured_error(review_owner, action):
    with pytest.raises(PrepError) as caught:
        review_owner._request('automation.call', {'action': action, 'arguments': {}})
    assert caught.value.code in {'invalid_request', 'method_not_found'}


@pytest.mark.parametrize('bounds', [[['bad', 1], [0, 1], [0, 1]], [[0, 1], [0, 1, 2], [0, 1]], [[], [], []]])
def test_malformed_node_bounds_are_structured_and_selection_unchanged(review_owner, bounds):
    owner = review_owner
    owner.policy.configure(read_level='structure')
    before = owner.session.selection()
    with pytest.raises(PrepError) as caught:
        owner._request('automation.call', {'action': 'model.select_nodes',
            'arguments': {'bounds': bounds}, 'handle': owner._handle()})
    assert caught.value.code == 'invalid_request'
    assert owner.session.selection() == before


def test_export_rejects_pending_native_meshing_work(review_owner, tmp_path):
    from types import SimpleNamespace
    owner = review_owner
    owner.policy.configure(read_level='structure', write_mode='free', working=tmp_path)
    owner.host.native_meshing_dialog = SimpleNamespace(_task=object())
    try:
        with pytest.raises(PrepError) as caught:
            owner._request('automation.call', {'action': 'model.export',
                'arguments': {'file': 'busy_0000.rad'}, 'handle': owner._handle()})
        assert caught.value.code == 'owner_busy'
        assert not (tmp_path / 'busy_0000.rad').exists()
    finally:
        del owner.host.native_meshing_dialog
