"""Own-input path contracts; cp1252 observations do not claim Windows execution."""
from dataclasses import replace
import json
import os
from pathlib import Path

import pytest

from caelab_prep.reconstruction.runner import RunRequest
from caelab_prep.reconstruction.runner import paths


OBSERVED=json.loads((Path(__file__).parent/'fixtures'/'original_path_observations.json').read_text())


@pytest.mark.parametrize('case',OBSERVED['character_cases'],ids=lambda row:row['case'])
def test_encoding_classification_matches_original_cp1252_own_inputs(case):
    issues=paths.path_issues({'run name':case['input']},encoding='cp1252')
    assert bool(issues)==case['breaks']
    if issues:
        assert issues==(paths.PathIssue('run name',case['input'],'cp1252'),)


@pytest.mark.parametrize('case',OBSERVED['path_cases'],ids=lambda row:row['case'])
def test_multiple_path_issues_preserve_original_order_and_effective_copy_contract(case):
    issues=paths.path_issues(case['paths'],encoding='cp1252')
    assert bool(issues)==case['has_problem']
    assert [item.field for item in issues]==case['bad_labels']
    # The original copy predicate is True even with no issues. A run-there
    # proposal also requires an actual problem; the product object combines it.
    error=paths.SolverPathError(issues,safe_root=r'C:\BeidPrepReplica_runs')
    assert error.fixable==case['effective_fixable']


def test_native_host_uses_its_actual_codec_without_forcing_cp1252(monkeypatch):
    expected='mbcs' if os.name=='nt' else None
    assert paths.solver_path_encoding()==expected
    if os.name!='nt':
        assert paths.path_issues({'run folder':'/own/한/U0001f600'})==()
    monkeypatch.setattr(paths,'solver_path_encoding',lambda:'cp1252')
    assert paths.path_issues({'run folder':'/own/한'})
    assert not paths.path_issues({'run folder':'/own/café'})


@pytest.mark.parametrize('drive,expected',[('D:',r'D:\BeidPrepReplica_runs'),
    ('c:',r'c:\BeidPrepReplica_runs'),('C:\\escape',r'C:\BeidPrepReplica_runs'),
    ('한:',r'C:\BeidPrepReplica_runs'),('',r'C:\BeidPrepReplica_runs')])
def test_safe_root_has_own_identity_and_validated_drive(monkeypatch,drive,expected):
    monkeypatch.setenv('SystemDrive',drive)
    assert paths.safe_run_root()==expected


def request(tmp_path,**kwargs):
    return RunRequest(str(tmp_path/'한 source'/'case_0000.rad'),'/solver/starter',
        '/solver/engine',solver_root='/solver',**kwargs)


def test_only_execution_names_are_gated_not_unicode_source_parent(tmp_path,monkeypatch):
    monkeypatch.setattr(paths,'solver_path_encoding',lambda:'cp1252')
    source=request(tmp_path,engine_inputs=(str(tmp_path/'한 source'/'case_0001.rad'),))
    values=paths.request_paths(source,tmp_path/'runs')
    assert values['run name']=='case'
    assert values['Engine input 1']=='case_0001.rad'
    assert not any('한' in str(value) for value in values.values())
    assert paths.ensure_request_paths(source,tmp_path/'runs') is None
    with pytest.raises(paths.SolverPathError) as caught:
        paths.ensure_request_paths(source,tmp_path/'한 runs')
    assert caught.value.fixable and [x.field for x in caught.value.issues]==['run folder']


def test_continuation_ignores_unused_starter_but_checks_engine_and_active_mpi(tmp_path,monkeypatch):
    monkeypatch.setattr(paths,'solver_path_encoding',lambda:'cp1252')
    base=request(tmp_path)
    fresh=replace(base,starter_executable='/한/starter')
    with pytest.raises(paths.SolverPathError) as caught:paths.ensure_request_paths(fresh,tmp_path/'runs')
    assert [x.field for x in caught.value.issues]==['Starter executable'] and not caught.value.fixable
    continuation=replace(fresh,starter=str(tmp_path/'한 source'/'case_0002.rad'))
    assert paths.ensure_request_paths(continuation,tmp_path/'runs') is None
    dormant=replace(continuation,mpi_executable='/한/mpiexec')
    assert paths.ensure_request_paths(dormant,tmp_path/'runs') is None
    active=replace(dormant,processes=2,engine_executable='/한/engine')
    with pytest.raises(paths.SolverPathError) as caught:paths.ensure_request_paths(active,tmp_path/'runs')
    assert [x.field for x in caught.value.issues]==['Engine executable','MPI executable']
    assert not caught.value.fixable


def test_snapshot_relative_include_name_requires_explicit_change_not_cwd_only_fix(monkeypatch):
    monkeypatch.setattr(paths,'solver_path_encoding',lambda:'cp1252')
    with pytest.raises(paths.SolverPathError) as caught:
        paths.ensure_snapshot_paths(['case_0000.rad','parts/한.inc','parts/café.inc'])
    assert caught.value.issues==(paths.PathIssue('input path 2','parts/한.inc','cp1252'),)
    assert not caught.value.fixable
    assert paths.ensure_snapshot_paths(['case_0000.rad','parts/café.inc']) is None


def test_solver_folder_gate_covers_resolved_path_exported_to_native_environment(tmp_path,monkeypatch):
    from caelab_prep.reconstruction.runner.service import runtime_environment
    monkeypatch.setattr(paths,'solver_path_encoding',lambda:'cp1252')
    target=tmp_path/'한 solver';target.mkdir()
    alias=tmp_path/'solver';alias.symlink_to(target,target_is_directory=True)
    selected=replace(request(tmp_path),solver_root=str(alias))
    environment=runtime_environment(selected)
    assert '한' in environment['OPENRADIOSS_PATH']
    with pytest.raises(paths.SolverPathError) as caught:
        paths.ensure_request_paths(selected,tmp_path/'runs')
    assert not caught.value.fixable
    assert any(item.field=='solver folder' for item in caught.value.issues)
