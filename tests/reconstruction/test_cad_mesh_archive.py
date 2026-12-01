"""Portable saved meshes: no mesher is invoked by these archive tests."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

from caelab_prep.reconstruction.cad_mesh_archive import ARRAYS, CadMeshArchive
from caelab_prep.reconstruction.cad_meshing import CadMesh, _audit


def candidate(tmp_path, dimension=3):
    """Small analytic arrays and an opaque source; CAD import is not invoked."""
    source = tmp_path / 'original.brep'
    source.write_bytes(b'opaque CAD asset for archive integrity and native binding tests\n')
    if dimension == 3:
        points = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
        triangles = np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3], [2, 0, 3]], np.int64)
        quads = np.empty((0, 4), np.int64)
        tetrahedra = np.array([[0, 1, 2, 3]], np.int64)
        edges = np.array([[0, 1], [1, 2], [2, 0], [0, 3], [1, 3], [2, 3]], np.int64)
        owners = [['solid:0']] * 4
        bodies = {'solid:0': {'face_ids': list(range(4))}}
        areas = [.5, .5, np.sqrt(3) / 2, .5]
    else:
        points = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                           [2, 0, 0], [3, 0, 0], [3, 1, 0], [2, 1, 0]], float)
        triangles = np.array([[0, 1, 2]], np.int64)
        quads = np.array([[3, 4, 5, 6]], np.int64)
        tetrahedra = np.empty((0, 4), np.int64)
        edges = np.array([[0, 1], [1, 2], [2, 0], [3, 4], [4, 5], [5, 6], [6, 3]], np.int64)
        owners = [['face:0'], ['face:1']]
        bodies = {'face:0': {'face_ids': [0]}, 'face:1': {'face_ids': [1]}}
        areas = [.5, 1.]
    report = dict(schema_version=1, dimension=dimension, face_count=len(owners),
                  solid_count=int(dimension == 3), source_path=str(source),
                  source_sha256=sha256(source.read_bytes()).hexdigest(), coordinate_unit='mm',
                  display_only=False, selected_face_ids=list(range(len(owners))),
                  cad_face_areas=areas, cad_body_volumes=[1 / 6] if dimension == 3 else [],
                  cad_bodies=bodies, cad_face_bodies=owners, edge_count=len(edges))
    if dimension == 2:
        report['thickness_mapping'] = {'adoptable': True, 'faces': {'0': {'adoptable': True}, '1': {'adoptable': True}}}
    result = CadMesh(points, triangles, np.arange(len(triangles), dtype=np.int64),
        tetrahedra, np.zeros(len(tetrahedra), np.int64), edges, report,
        quads=quads, quad_face_ids=np.ones(len(quads), np.int64),
        boundary_edge_ids=np.arange(len(edges), dtype=np.int64),
        triangle_thickness=np.array([.75]) if dimension == 2 else np.empty(0),
        quad_thickness=np.array([1.25]) if dimension == 2 else np.empty(0))
    _audit(result)
    return result


def legacy_package(folder, mesh, *, omit=()):
    folder.mkdir()
    np.savez_compressed(folder / 'mesh.npz', **{name: getattr(mesh, name) for name in ARRAYS if name not in omit})
    shutil.copyfile(mesh.report['source_path'], folder / 'source.brep')
    (folder / 'report.json').write_text(json.dumps(mesh.report))
    return folder


@pytest.mark.parametrize('dimension', [2, 3])
def test_relocated_legacy_package_preserves_arrays_ownership_thickness(tmp_path, dimension):
    mesh = candidate(tmp_path, dimension)
    package = legacy_package(tmp_path / 'old', mesh)
    report_bytes = (package / 'report.json').read_bytes()
    Path(mesh.report['source_path']).unlink()
    package.rename(tmp_path / 'moved')
    archive = CadMeshArchive.load(tmp_path / 'moved/report.json')
    assert archive.options is None
    assert archive.mesh.report['source_original_path'] == mesh.report['source_path']
    assert archive.mesh.report['source_path'] == str(tmp_path / 'moved/source.brep')
    assert (tmp_path / 'moved/report.json').read_bytes() == report_bytes
    for name in ARRAYS:
        np.testing.assert_array_equal(getattr(archive.mesh, name), getattr(mesh, name))
    for name in ('cad_bodies', 'cad_face_bodies', 'thickness_mapping'):
        assert archive.mesh.report.get(name) == mesh.report.get(name)


def test_new_package_preserves_actual_options_and_does_not_overwrite(tmp_path):
    mesh = candidate(tmp_path)
    options = dict(size=.375, dimension=3, grading=.2, threads=2,
                   edge_seeds={1: {'n_nodes': 5, 'bias': 1.2}}, face_sizes={2: .125},
                   structured=False, surface_mode='tri-only', brep_unit='mm')
    archive = CadMeshArchive(mesh, options)
    first = archive.save(tmp_path)
    first_bytes = (first / 'archive.json').read_bytes()
    second = archive.save(tmp_path)
    assert first != second and (first / 'archive.json').read_bytes() == first_bytes
    Path(mesh.report['source_path']).unlink()
    moved = tmp_path / 'moved'
    first.rename(moved)
    reopened = CadMeshArchive.load(moved / 'archive.json')
    assert reopened.options == options
    assert reopened.mesh.report['source_path'] == str(moved / 'source.brep')
    assert reopened.mesh.report['source_original_path'] == mesh.report['source_path']


def test_worker_package_without_unused_thickness_arrays_is_readable(tmp_path):
    mesh = candidate(tmp_path)
    # CadMeshJob._publish historically writes thickness arrays only when used.
    mesh = replace(mesh, boundary_edge_ids=np.empty(0, np.int64))
    package = legacy_package(tmp_path / 'worker', mesh, omit=('triangle_thickness', 'quad_thickness'))
    restored = CadMeshArchive.load(package)
    assert not len(restored.mesh.triangle_thickness) and not len(restored.mesh.boundary_edge_ids)
    np.testing.assert_array_equal(restored.mesh.boundary_edges, mesh.boundary_edges)


@pytest.mark.parametrize('missing', ['points', 'triangles', 'face_ids', 'quads', 'quad_face_ids',
                                     'tetrahedra', 'body_ids', 'boundary_edges', 'boundary_edge_ids'])
def test_incomplete_physical_arrays_are_rejected(tmp_path, missing):
    package = legacy_package(tmp_path / 'legacy', candidate(tmp_path), omit=(missing,))
    with pytest.raises(ValueError, match='missing'):
        CadMeshArchive.load(package)


def test_missing_thickness_and_unknown_element_families_are_rejected(tmp_path):
    mesh = candidate(tmp_path, 2)
    package = legacy_package(tmp_path / 'legacy', mesh, omit=('quad_thickness',))
    with pytest.raises(ValueError, match='thickness'):
        CadMeshArchive.load(package)
    np.savez_compressed(package / 'mesh.npz', **{name: getattr(mesh, name) for name in ARRAYS}, hexahedra=np.zeros((1, 8), int))
    with pytest.raises(ValueError, match='hexahedra'):
        CadMeshArchive.load(package)


def test_packaged_source_hash_and_new_array_digest_are_checked(tmp_path):
    mesh = candidate(tmp_path)
    package = legacy_package(tmp_path / 'legacy', mesh)
    (package / 'source.brep').write_bytes(b'different CAD geometry')
    with pytest.raises(ValueError, match='source hash'):
        CadMeshArchive.load(package)
    package = CadMeshArchive(mesh).save(tmp_path)
    with (package / 'mesh.npz').open('ab') as stream:
        stream.write(b'changed')
    with pytest.raises(ValueError, match='recorded hash: mesh.npz'):
        CadMeshArchive.load(package)


def test_cancelled_save_publishes_no_partial_package_and_collision_preserves_user_data(tmp_path, monkeypatch):
    import caelab_prep.reconstruction.cad_mesh_archive as module
    mesh = candidate(tmp_path)
    cancel = Event()
    original = module.np.savez_compressed
    def compression(*args, **kwargs):
        original(*args, **kwargs)
        cancel.set()
    monkeypatch.setattr(module.np, 'savez_compressed', compression)
    with pytest.raises(InterruptedError):
        CadMeshArchive(mesh).save(tmp_path, cancel)
    assert list(tmp_path.iterdir()) == [Path(mesh.report['source_path'])]
    monkeypatch.setattr(module.np, 'savez_compressed', original)
    monkeypatch.setattr(module, 'uuid4', lambda: SimpleNamespace(hex='collision'))
    existing = tmp_path / 'cad-mesh-collision'
    existing.mkdir()
    (existing / 'important.txt').write_text('keep this')
    with pytest.raises(FileExistsError):
        CadMeshArchive(mesh).save(tmp_path)
    assert (existing / 'important.txt').read_text() == 'keep this'


def test_complete_package_publication_never_replaces_a_directory(tmp_path, monkeypatch):
    import caelab_prep.reconstruction.cad_mesh_archive as module
    mesh = candidate(tmp_path)
    real_rename = module.os.rename
    published = []
    def windows_directory_rename(source, destination):
        # Windows rejects moving a directory over an existing directory. The
        # source already contains a complete, independently readable package.
        if Path(destination).exists():
            raise PermissionError('Cannot replace an existing Windows directory')
        restored = CadMeshArchive.load(source)
        np.testing.assert_array_equal(restored.mesh.tetrahedra, mesh.tetrahedra)
        published.append(destination)
        return real_rename(source, destination)
    monkeypatch.setattr(module.os, 'rename', windows_directory_rename)
    monkeypatch.setattr(module.os, 'replace', lambda *a: pytest.fail('Directory replacement is not portable to Windows.'))
    result = CadMeshArchive(mesh).save(tmp_path)
    assert published == [result] and (result / 'archive.json').is_file()
    assert not list(tmp_path.glob('.*.lock'))
