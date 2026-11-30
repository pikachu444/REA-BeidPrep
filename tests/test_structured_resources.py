"""Capacity follows actual resources, not fixed product size ceilings."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from caelab_prep.application import PrepSession, storage
from caelab_prep.application import recipe_io, structured_mesh
from caelab_prep.application.recipe_archives import StructuredRecipeArchive
from caelab_prep.application.structured_geometry import validate_recipe
from caelab_prep.cae_core import PrepError


def recipe():
    return dict(mode='quad', unit='mm', corners=[[0, 0, 0], [2, 0, 0],
                [2, 1, 0], [0, 1, 0]], divisions=[2, 1])


def test_large_counts_are_metadata_not_a_generation_allocation(monkeypatch):
    monkeypatch.setattr(storage, 'available_memory', lambda: 0)
    spec = recipe()
    spec['divisions'] = [10001, 10001]
    report = validate_recipe(spec)
    assert report['expected_elements'] == 100020001
    assert report['expected_active_nodes'] == 100040004
    assert report['expected_measure'] == 2


def test_more_than_32_connected_patches_keep_topological_checks():
    vertices = {f'{x}:{y}': [x, y, 0] for x in range(41) for y in (0, 1)}
    patches = [dict(id=str(x), corners=[f'{x}:0', f'{x+1}:0', f'{x+1}:1', f'{x}:1'],
                    divisions=[1, 1]) for x in range(40)]
    spec = dict(mode='quad', unit='mm', vertices=vertices, patches=patches)
    report = validate_recipe(spec)
    assert report['expected_elements'] == 40
    assert report['expected_active_nodes'] == 82
    spec['patches'][-1]['divisions'][1] = 2
    with pytest.raises(PrepError, match='shared-edge'):
        validate_recipe(spec)


@pytest.mark.parametrize('resource', ['memory', 'disk'])
def test_generation_resource_failure_precedes_worker_and_directory(resource, monkeypatch, tmp_path):
    monkeypatch.setattr(structured_mesh, '_child', lambda *a, **k: pytest.fail('worker launched'))
    if resource == 'memory':
        monkeypatch.setattr(storage, 'available_memory', lambda: 1)
    else:
        monkeypatch.setattr(storage.shutil, 'disk_usage', lambda path: SimpleNamespace(free=1))
    with pytest.raises(PrepError) as error:
        structured_mesh.generate_structured_mesh(recipe(), tmp_path / 'output')
    assert error.value.code == 'insufficient_' + resource
    assert error.value.details['required_bytes'] == 272
    assert error.value.details['available_bytes'] == 1
    assert not (tmp_path / 'output').exists()


def test_streamed_json_uses_bounded_reads_and_hashes_all_bytes():
    raw = b' ' * (2 * 1024 * 1024) + json.dumps(dict(recipe(), name='단위')).encode()
    class Bounded(io.BytesIO):
        def read(self, size=-1):
            assert 0 <= size <= 1024 * 1024
            return super().read(size)
    value, digest = recipe_io.load_json_stream(Bounded(raw))
    assert value == dict(recipe(), name='단위')
    assert digest == sha256(raw).hexdigest()


def test_sdk_accepts_recipe_file_larger_than_previous_limit(tmp_path):
    pytest.importorskip('gmsh')
    spec = recipe()
    path = tmp_path / 'large.json'
    raw = b' ' * (2 * 1024 * 1024) + json.dumps(spec).encode()
    path.write_bytes(raw)
    candidate = structured_mesh.generate_structured_mesh(spec, tmp_path / 'assets', recipe_path=path)
    assert candidate.quality.passed
    assert sum(cell.dimension == 2 for cell in candidate.cells) == 2
    assert next(a for a in candidate.assets if a.kind == 'recipe').sha256 == sha256(raw).hexdigest()
    assert path.read_bytes() == raw


def test_ui_division_and_layer_fields_have_no_arbitrary_count_ceiling(qt_widgets):
    from caelab_prep.ui.mesh_workflow import MeshCandidateDialog
    session = PrepSession()
    session.new_document('Input', {'length':'mm', 'mass':'Mg', 'time':'s'})
    dialog = MeshCandidateDialog(session, enable_viewport=False)
    try:
        dialog.layers.setText('10001')
        assert dialog.layers.numeric_value() == 10001
        assert dialog.layers.maximum is None
    finally:
        dialog.reject()


@pytest.mark.parametrize('raw', [b'{"x":1,"x":2}', b'{"x":{ "a":1,"a":2}}',
                               b'{"x":NaN}', b'{"x":1e400}', b'{} {}', b'{'])
def test_streaming_parser_preserves_strict_json_contract(raw):
    with pytest.raises(ValueError):
        recipe_io.load_json_bytes(raw)


def test_large_recipe_archive_roundtrip_and_extraction(tmp_path):
    spec = dict(recipe(), name='x' * (2 * 1024 * 1024))
    raw = json.dumps(spec).encode()
    rid, mesh_id = str(uuid4()), str(uuid4())
    metadata = dict(id=rid, mesh_uuid=mesh_id, files=[dict(role='recipe',
                    original_path='C:/source/large.json', sha256=sha256(raw).hexdigest())])
    resource = StructuredRecipeArchive(metadata, {'recipe': raw})
    session = PrepSession()
    session.new_document('Archive', {'length':'mm', 'mass':'Mg', 'time':'s'})
    session.dispatcher.execute_many({}, 'Attach recipe', additions=(resource,))
    path = tmp_path / 'large.caeprep'
    session.save_project(path)
    reopened = PrepSession()
    reopened.open_project(path)
    restored = reopened.document.resources[rid]
    assert restored.files['recipe'] == raw
    result = reopened.export_structured_recipe(rid, tmp_path / 'extracted')
    assert Path(result['recipe_path']).read_bytes() == raw


def test_streamed_exclusive_write_preserves_existing_and_failed_target(tmp_path, monkeypatch):
    target = tmp_path / 'recipe.json'
    recipe_io.write_json_exclusive(target, recipe())
    before = target.read_bytes()
    with pytest.raises(FileExistsError):
        recipe_io.write_json_exclusive(target, recipe())
    assert target.read_bytes() == before
    monkeypatch.setattr(storage.shutil, 'disk_usage', lambda path: SimpleNamespace(free=1))
    destination = tmp_path / 'failed.json'
    with pytest.raises(PrepError, match='free disk space'):
        recipe_io.write_json_exclusive(destination, recipe())
    assert not destination.exists() and target.read_bytes() == before


def test_default_worker_has_no_implicit_deadline(monkeypatch):
    class Process:
        pid = 12
        returncode = 0
        def communicate(self, timeout=None): return '{"ok":true}', ''
        def poll(self): return 0
    monkeypatch.setattr(structured_mesh.subprocess, 'Popen', lambda *a, **k: Process())
    clock = iter([0, 100000])
    monkeypatch.setattr(structured_mesh.time, 'monotonic', lambda: next(clock))
    assert structured_mesh._child('unused', []) == {'ok': True}
    with pytest.raises(PrepError, match='positive and finite'):
        structured_mesh._child('unused', [], timeout=0)


@pytest.mark.parametrize('replace_target', [False, True])
def test_failed_write_cleans_only_its_own_partial_file(tmp_path, monkeypatch, replace_target):
    target = tmp_path / 'recipe.json'
    external = tmp_path / 'external.json'
    external.write_bytes(b'{"external":true}')
    encode = recipe_io.json.JSONEncoder.iterencode
    passes = 0
    def interrupted(self, *args, **kwargs):
        nonlocal passes
        passes += 1
        if passes == 2:
            yield '{"partial":'
            if replace_target:
                os.replace(external, target)
            raise OSError('Device write failure')
        yield from encode(self, *args, **kwargs)
    monkeypatch.setattr(recipe_io.json.JSONEncoder, 'iterencode', interrupted)
    with pytest.raises(OSError, match='Device write failure'):
        recipe_io.write_json_exclusive(target, recipe())
    if replace_target:
        assert target.read_bytes() == b'{"external":true}'
    else:
        assert not target.exists()


def test_read_rejects_same_size_external_file_replacement(tmp_path, monkeypatch):
    source, replacement = tmp_path / 'input.json', tmp_path / 'other.json'
    source.write_bytes(b'{"v":1}')
    replacement.write_bytes(b'{"v":2}')
    read = recipe_io.load_json_stream
    def replace_after_read(stream):
        result = read(stream)
        os.replace(replacement, source)
        return result
    monkeypatch.setattr(recipe_io, 'load_json_stream', replace_after_read)
    with pytest.raises(PrepError) as error:
        recipe_io.read_json(source)
    assert error.value.code == 'candidate_changed'
    assert source.read_bytes() == b'{"v":2}'
