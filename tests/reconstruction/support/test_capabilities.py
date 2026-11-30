"""Own-product capabilities use observed runtime facts, never edition grants."""
import json
import os
from pathlib import Path
import subprocess

import pytest
from caelab_prep.reconstruction.support.capabilities import FEATURES, RUNTIMES, Feature, evaluate, probe_command, reference_matrix, run_probe


@pytest.mark.parametrize('key', ['numerics', 'vtk', 'hdf5', 'nastran', 'animation', 'spreadsheet', 'native', 'gmsh'])
def test_actual_isolated_native_smoke_checks(key):
    command, environment = probe_command(key)
    completed = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=20)
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    assert result['key'] == key and result['state'] == 'passed', result
    assert result['seconds'] >= 0 and not result['verified_equivalence']


def test_reference_is_separate_and_all_implemented_workflows_remain_eligible():
    reference = reference_matrix()
    assert not reference['applies_to_replica'] and len(reference['rows']) == 24
    assert all(not row['original_runtime_verified'] for row in reference['rows'])
    failed = {key: {'state': 'missing', 'detail': 'Own missing backend'} for key in RUNTIMES}
    rows = evaluate({'document_loaded': True, 'node_count': 12}, failed)
    assert all(row['eligible'] for row in rows)
    assert next(row for row in rows if row['id'] == 'model.open')['availability'] == 'available'
    assert next(row for row in rows if row['id'] == 'model.export')['availability'] == 'available'
    unavailable = evaluate({}, {}, features=(Feature('own_future', 'Own unimplemented feature', implemented=False),))[0]
    assert unavailable['availability'] == 'not_implemented' and not unavailable['implemented']
    assert all(not row['verified_equivalence'] for row in rows)


def test_no_unsupported_config_or_arbitrary_probe():
    with pytest.raises(ValueError): probe_command('os.system')
    with pytest.raises(ValueError): run_probe('numerics', {'module': 'os'})
    with pytest.raises(ValueError): run_probe('solver', {'engine': 12})
    with pytest.raises(ValueError): probe_command('cad', {'cad_python': '/not/a/real/runtime'})


def test_cli_and_frozen_static_probe_dispatch(monkeypatch, capsys):
    from caelab_prep import cli
    import beidprep_replica_bootstrap
    monkeypatch.setattr(beidprep_replica_bootstrap, 'assert_isolated_runtime', lambda: None)
    assert cli.main(['capability-probe', 'numerics']) == 0
    assert json.loads(capsys.readouterr().out)['state'] == 'passed'
    import sys
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    command, _ = probe_command('numerics')
    assert command[:3] == [sys.executable, 'capability-probe', 'numerics']
