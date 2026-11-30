from pathlib import Path
import hashlib

import pytest

from caelab_prep.reconstruction.runner._snapshot import snapshot_radioss_input
from caelab_prep.reconstruction.runner import paths


def inputs(tmp_path, name='case', body=''):
    source = tmp_path / '한 source'; source.mkdir()
    root = source / f'{name}_0000.rad'
    root.write_text('/BEGIN\n' + body + '/END\n', encoding='utf-8')
    (source / f'{name}_0001.rad').write_text(f'/RUN/{name}/1\n.1\n/END/ENGINE\n', encoding='utf-8')
    destination = tmp_path / 'snapshot'; destination.mkdir()
    return source, root, destination


def test_long_include_chain_preserves_every_file_call_and_source_hash(tmp_path):
    source, root, destination = inputs(tmp_path, body='#include p0000.inc\n')
    count = 1200
    for i in range(count):
        value = f'#include p{i+1:04d}.inc\n' if i + 1 < count else '/NODE\n1 0 0 0\n'
        (source / f'p{i:04d}.inc').write_text(value + '#ENDDATA\n')
    result = snapshot_radioss_input(root, destination)
    assert len(result['files']) == count + 2 and len(result['includes']) == count
    assert max(item['depth'] for item in result['includes']) == count
    assert [item['depth'] for item in result['includes']] == list(range(count, 0, -1))
    for item in result['files']:
        original = Path(item['source_path']).read_bytes()
        assert (destination / item['execution_path']).read_bytes() == original
        assert (destination / item['source_copy']).read_bytes() == original
        assert hashlib.sha256(original).hexdigest() == item['original_sha256'] == item['execution_sha256']


def test_shared_include_is_copied_once_but_each_call_is_retained(tmp_path):
    source, root, destination = inputs(tmp_path, body='#include a.inc\n#include b.inc\n')
    for name in ('a', 'b'): (source / f'{name}.inc').write_text('#include shared.inc\n#ENDDATA\n')
    (source / 'shared.inc').write_text('/NODE\n1 0 0 0\n#ENDDATA\n')
    result = snapshot_radioss_input(root, destination)
    assert len(result['files']) == 5
    assert [item['execution_target'] for item in result['includes']] == ['shared.inc', 'a.inc', 'shared.inc', 'b.inc']


def test_deep_cycle_refuses_before_any_snapshot_write(tmp_path):
    source, root, destination = inputs(tmp_path, body='#include a.inc\n')
    (source / 'a.inc').write_text('#include b.inc\n#ENDDATA\n')
    (source / 'b.inc').write_text('#include a.inc\n#ENDDATA\n')
    with pytest.raises(ValueError, match='순환'):
        snapshot_radioss_input(root, destination)
    assert list(destination.iterdir()) == []


def test_unsafe_include_encoding_refuses_before_copy_without_rewriting_name(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, 'solver_path_encoding', lambda: 'cp1252')
    source, root, destination = inputs(tmp_path, body='#include 한.inc\n')
    (source / '한.inc').write_text('/NODE\n1 0 0 0\n#ENDDATA\n')
    original = {p.name: p.read_bytes() for p in source.iterdir()}
    with pytest.raises(paths.SolverPathError) as caught: snapshot_radioss_input(root, destination)
    assert not caught.value.fixable and list(destination.iterdir()) == []
    assert original == {p.name: p.read_bytes() for p in source.iterdir()}


def test_encodable_spaces_accents_and_metacharacters_are_not_ascii_filtered(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, 'solver_path_encoding', lambda: 'cp1252')
    source, root, destination = inputs(tmp_path, name='café & # %', body='#include café.inc\n')
    (source / 'café.inc').write_text('/NODE\n1 0 0 0\n#ENDDATA\n')
    result = snapshot_radioss_input(root, destination)
    assert result['run_name'] == 'café & # %'
    assert result['engine_input'] == 'café & # %_0001.rad'
    assert len(result['files']) == 3


def test_end_markers_do_not_admit_unused_include_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, 'solver_path_encoding', lambda: 'cp1252')
    source, root, destination = inputs(tmp_path, body='#include own.inc\n')
    root.write_text(root.read_text() + '#include 한.inc\n')
    (source / 'own.inc').write_text('/NODE\n1 0 0 0\n#ENDDATA\n#include 없는.inc\n')
    result = snapshot_radioss_input(root, destination)
    assert len(result['files']) == 3 and len(result['includes']) == 1


def test_same_file_root_and_include_contexts_do_not_hide_active_dependencies(tmp_path):
    source, root, destination = inputs(tmp_path)
    root.write_text(root.read_text() + '#include tail.inc\n#ENDDATA\n')
    (source / 'tail.inc').write_text('/NODE\n1 0 0 0\n#ENDDATA\n')
    engine = source / 'case_0001.rad'
    engine.write_text(engine.read_text().replace('/END/ENGINE', '#include case_0000.rad\n/END/ENGINE'))
    result = snapshot_radioss_input(root, destination)
    assert len(result['files']) == 3
    assert [item['execution_target'] for item in result['includes']] == ['tail.inc', 'case_0000.rad']
