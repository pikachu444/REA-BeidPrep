"""Recorded saved-boundary origins are mandatory at the native publication gate."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil

import pytest

import caelab_prep.application.generated_mesh_adoption as adoption
from caelab_prep.application.generated_mesh_adoption import (_saved_boundary_input_paths,
                                                            _saved_boundary_snapshot_paths)
from caelab_prep.application.mesh_candidates import AssetDigest
from caelab_prep.cae_core.errors import PrepError


def metadata(*, windows=False, manifest=True):
    original = r'C:\original\part.step' if windows else '/former/original/part.step'
    folder = r'D:\selected\boundary' if windows else '/former/selected/boundary'
    selected = lambda name: str(PureWindowsPath(folder)/name) if windows else folder+'/'+name
    files = [{'role': role, 'path': selected(name), 'sha256': sha256(role.encode()).hexdigest()}
             for role, name in [('cad', 'source.step'), ('report', 'report.json'), ('mesh', 'mesh.npz')]]
    if manifest:
        files.append({'role': 'manifest', 'path': selected('archive.json'), 'sha256': sha256(b'manifest').hexdigest()})
    hashes = {PureWindowsPath(row['path']).name: row['sha256'] for row in files}
    request = {'boundary_backend': 'saved_netgen_cad_boundary', 'original_input_paths': [original, *[row['path'] for row in files]],
               'boundary_input_files': files, 'boundary_input_sha256': hashes}
    report = {**deepcopy(request), 'source_original_path': original,
              'boundary_reuse': {'boundary_input_sha256': deepcopy(hashes)}}
    assets = {'source': AssetDigest('source', '/current/captured/source.step', files[0]['sha256'])}
    return request, report, assets


@pytest.mark.parametrize('windows', [False, True])
@pytest.mark.parametrize('manifest', [False, True])
@pytest.mark.parametrize('host_path', [PurePosixPath, PureWindowsPath], ids=['posix_host', 'windows_host'])
def test_original_and_selected_paths_survive_missing_historical_files(windows, manifest, host_path, monkeypatch):
    # Exercise both host path parsers even when CI runs on only one OS. The
    # historical package paths retain the spelling of the originating system.
    monkeypatch.setattr(adoption, 'Path', host_path)
    request, report, assets = metadata(windows=windows, manifest=manifest)
    paths = _saved_boundary_input_paths(request, report, assets, required=True)
    assert paths == tuple(request['original_input_paths'])
    assert report['source_original_path'] in paths
    assert {row['path'] for row in request['boundary_input_files']} <= set(paths)
    # Captured files are separate NativeMesh assets, already protected by the
    # common session path. Historical paths are added, never substituted.
    assert assets['source'].path not in paths


@pytest.mark.parametrize('host_path', [PurePosixPath, PureWindowsPath], ids=['posix_host', 'windows_host'])
@pytest.mark.parametrize('original', ['relative/part.step', '../part.step', r'C:relative\part.step',
                                     r'\rooted\part.step', '', 17])
def test_origin_paths_still_require_an_absolute_path(original, host_path, monkeypatch):
    monkeypatch.setattr(adoption, 'Path', host_path)
    request, report, assets = metadata()
    for document in (request, report):
        document['original_input_paths'][0] = original
    report['source_original_path'] = original
    with pytest.raises(PrepError) as caught:
        _saved_boundary_input_paths(request, report, assets, required=True)
    assert caught.value.code == 'invalid_native_mesh'


def test_legacy_missing_paths_allow_neutral_preview_but_block_native_adoption():
    request, report, assets = metadata()
    for value in (request, report):
        value.pop('original_input_paths')
        value.pop('boundary_input_files')
    assert _saved_boundary_input_paths(request, report, assets, required=False) == ()
    with pytest.raises(PrepError, match='original Netgen boundary package') as caught:
        _saved_boundary_input_paths(request, report, assets, required=True)
    assert caught.value.code == 'original_source_required'


@pytest.mark.parametrize('change', ['missing_original', 'missing_selected', 'partial', 'bad_source',
                                   'mismatched_report', 'duplicate_role', 'wrong_filename', 'changed_hash', 'different_folder'])
def test_partial_or_inconsistent_origin_metadata_is_rejected(change):
    request, report, assets = metadata()
    if change == 'missing_original':
        for value in (request, report):
            value['original_input_paths'].pop(0)
    elif change == 'missing_selected':
        for value in (request, report):
            value['original_input_paths'].pop(1)
    elif change == 'partial':
        report.pop('boundary_input_files')
    elif change == 'bad_source':
        assets['source'] = AssetDigest('source', assets['source'].path, '0'*64)
    elif change == 'mismatched_report':
        report['boundary_input_files'][1]['sha256'] = '0'*64
    elif change == 'duplicate_role':
        request['boundary_input_files'][1]['role'] = 'cad'
        report['boundary_input_files'][1]['role'] = 'cad'
    elif change == 'wrong_filename':
        request['boundary_input_files'][1]['path'] = '/former/selected/boundary/mesh.npz'
        report['boundary_input_files'][1]['path'] = '/former/selected/boundary/mesh.npz'
    elif change == 'changed_hash':
        report['boundary_reuse']['boundary_input_sha256']['mesh.npz'] = '0'*64
    else:
        request['boundary_input_files'][1]['path'] = '/different/folder/report.json'
        report['boundary_input_files'][1]['path'] = '/different/folder/report.json'
    with pytest.raises(PrepError):
        _saved_boundary_input_paths(request, report, assets, required=False)


def test_existing_direct_hybrid_route_does_not_require_netgen_package_metadata():
    assert _saved_boundary_input_paths({'assembly': True}, {}, {}, required=True) == ()


def snapshot_metadata(tmp_path):
    request, report, assets = metadata()
    package = tmp_path / 'candidate'
    captured = package / 'boundary-input'
    captured.mkdir(parents=True)
    contents = {'source.step': b'cad', 'report.json': b'captured report',
                'mesh.npz': b'captured arrays', 'archive.json': b'captured manifest'}
    for name, raw in contents.items():
        (captured / name).write_bytes(raw)
    hashes = {name: sha256(raw).hexdigest() for name, raw in contents.items()}
    request['boundary_snapshot_sha256'] = hashes
    report['boundary_snapshot_sha256'] = deepcopy(hashes)
    assets['report'] = AssetDigest('report', str(package / 'report.json'), 'f'*64)
    return request, report, assets


def test_captured_snapshot_paths_follow_current_folder_without_loading_arrays(tmp_path):
    request, report, assets = snapshot_metadata(tmp_path)
    before = _saved_boundary_snapshot_paths(request, report, assets, required=True)
    moved = tmp_path / 'moved'
    Path(assets['report'].path).parent.rename(moved)
    assets['report'] = AssetDigest('report', str(moved / 'report.json'), 'f'*64)
    paths = _saved_boundary_snapshot_paths(request, report, assets, required=True)
    assert len(paths) == 4 and all(Path(path).is_file() for path in paths)
    assert not set(paths) & set(before)
    assert {Path(path).parent for path in paths} == {moved / 'boundary-input'}
    assert request['boundary_input_sha256'] != request['boundary_snapshot_sha256']


@pytest.mark.parametrize('change', ['missing_snapshot', 'changed_file', 'missing_file', 'bad_source',
                                   'parent_traversal', 'absolute_path', 'report_mismatch', 'missing_arrays'])
def test_invalid_captured_snapshot_cannot_be_adopted(tmp_path, change):
    request, report, assets = snapshot_metadata(tmp_path)
    folder = Path(assets['report'].path).parent / 'boundary-input'
    if change == 'missing_snapshot':
        for value in (request, report):
            value.pop('boundary_snapshot_sha256')
        assert _saved_boundary_snapshot_paths(request, report, assets, required=False) == ()
    elif change == 'changed_file':
        (folder / 'mesh.npz').write_bytes(b'changed arrays')
    elif change == 'missing_file':
        shutil.rmtree(folder)
    elif change == 'bad_source':
        assets['source'] = AssetDigest('source', assets['source'].path, '0'*64)
    elif change == 'report_mismatch':
        report['boundary_snapshot_sha256']['mesh.npz'] = '0'*64
    elif change == 'missing_arrays':
        for value in (request, report):
            value['boundary_snapshot_sha256'].pop('mesh.npz')
    else:
        name = '../mesh.npz' if change == 'parent_traversal' else r'C:\outside\mesh.npz'
        for value in (request, report):
            value['boundary_snapshot_sha256'][name] = value['boundary_snapshot_sha256'].pop('mesh.npz')
    with pytest.raises(PrepError):
        _saved_boundary_snapshot_paths(request, report, assets, required=True)
