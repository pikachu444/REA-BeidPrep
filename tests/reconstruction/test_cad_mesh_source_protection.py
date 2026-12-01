"""Existing CAD bindings upgrade source protection without partial registration."""
import json
from pathlib import Path
import zipfile

import pytest

from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.cad_bindings import PREFIX, model_bindings
from test_surface_session import fixture


@pytest.mark.parametrize('action_name', ['save_project', 'export_rad'])
@pytest.mark.parametrize('source_exists', [True, False])
def test_old_project_direct_write_guards_missing_source_protection(tmp_path, action_name, source_exists):
    session, parts, _ = fixture(tmp_path)
    source = Path(parts[0]['cad_binding']['shape_path'])
    original = source.read_bytes()
    # Older native projects archived CAD bytes/bindings but omitted these paths.
    project = tmp_path / 'legacy.caeprep'
    session.save_project(project)
    with zipfile.ZipFile(project) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(members['manifest.json'])
    manifest['source_paths'] = []
    members['manifest.json'] = json.dumps(manifest).encode()
    with zipfile.ZipFile(project, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, raw in members.items():
            archive.writestr(name, raw)
    if not source_exists:
        source.unlink()
    restored = PrepSession(); restored.open_project(project)
    assert str(source) not in restored._source_paths
    before = restored.document.tokens()
    # No GUI, model_bindings(), preview, or CAD extraction precedes this call.
    with pytest.raises(PrepError) as error:
        getattr(restored, action_name)(source)
    assert error.value.code == 'source_overwrite'
    assert restored.document.tokens() == before
    assert source.exists() is source_exists
    if source_exists:
        assert source.read_bytes() == original
    # A normal new destination remains usable and persists the upgraded guard.
    updated = tmp_path / 'upgraded.caeprep'
    restored.save_project(updated)
    checked = PrepSession(); checked.open_project(updated)
    assert str(source) in checked._source_paths


def test_later_invalid_binding_does_not_partly_register_read_sources(tmp_path):
    session, parts, _ = fixture(tmp_path, shared=True)
    exported = tmp_path / 'bad_0000.rad'
    session.export_rad(exported)
    lines = exported.read_text().splitlines()
    seen = 0
    for index, line in enumerate(lines):
        if line.startswith(PREFIX):
            seen += 1
            if seen == 2:
                binding = json.loads(line[len(PREFIX):])
                binding['native_part_id'] = 999
                lines[index] = PREFIX + json.dumps(binding)
    assert seen == 2
    exported.write_text('\n'.join(lines) + '\n')
    reopened = PrepSession(); reopened.open_rad(exported)
    protected = reopened._source_paths.copy()
    source = Path(parts[0]['cad_binding']['shape_path'])
    assert str(source) not in reopened._source_paths
    with pytest.raises(ValueError, match='containing PART'):
        model_bindings(reopened, check_files=True)
    assert reopened._source_paths == protected
    target = tmp_path / 'must-not-be-written.caeprep'
    with pytest.raises(PrepError) as error:
        reopened.save_project(target)
    assert error.value.code == 'invalid_cad_binding'
    assert not target.exists() and reopened._source_paths == protected
