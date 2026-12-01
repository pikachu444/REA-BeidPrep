"""Portable explicit conversion and final native admission, without CAD remeshing."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Event

import numpy as np
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.application.generated_mesh_adoption import GeneratedSolidAdmission, read_generated_solid_candidate
from caelab_prep.application.tet_hex_conversion import convert_tet4_archive, load_tet_hex_candidate
from caelab_prep.cae_core.errors import PrepError
from caelab_prep.reconstruction.cad_mesh_archive import CadMeshArchive
from caelab_prep.reconstruction.cad_meshing import CadMesh
from caelab_prep.radioss.modeling import real
from test_tet_hex import adjacent_tets


def two_tet_archive(tmp_path, *, thin=False):
    p, t = adjacent_tets()
    if thin:
        p[:, 2] *= .0001
    source = tmp_path/'original.brep'
    source.write_bytes(b'Opaque preserved CAD asset: this fixture checks FE/archive/native contracts, not CAD import.\n')
    tri = np.array([[1, 2, 3], [0, 3, 2], [0, 1, 3], [2, 1, 4], [0, 4, 1], [0, 2, 4]])
    area = np.linalg.norm(np.cross(p[tri[:, 1]]-p[tri[:, 0]], p[tri[:, 2]]-p[tri[:, 0]]), axis=1)/2
    volume = np.linalg.det(np.swapaxes(p[t[:, 1:]]-p[t[:, :1]], 1, 2)).sum()/6
    report = {'dimension': 3, 'display_only': False, 'coordinate_unit': 'mm',
              'source_path': str(source), 'source_sha256': sha256(source.read_bytes()).hexdigest(),
              'face_count': 6, 'solid_count': 1, 'selected_face_ids': list(range(6)),
              'cad_bodies': {'solid:0': {'face_ids': list(range(6))}},
              'cad_face_bodies': [['solid:0'] for _ in range(6)],
              'cad_face_areas': area.tolist(), 'cad_body_volumes': [float(volume)], 'edge_count': 0}
    mesh = CadMesh(p, tri, np.arange(6), t, np.zeros(2, np.int64), np.empty((0, 2), np.int64), report)
    return CadMeshArchive(mesh)  # Actual legacy options are unknown, not GUI defaults.


def session_for_hex():
    session = PrepSession()
    session.new_document('Explicit Tet-to-Hex', {'mass': 'Mg', 'length': 'mm', 'time': 's'})
    material = session.create_material('Steel', 7.8e-9, 210000., .3)['card_id']
    prop = session.create_solid_property('Hex8 solid', element_family='hexa8')['card_id']
    return session, material, prop


def shared_interface_archive(tmp_path):
    archive = two_tet_archive(tmp_path)
    mesh = replace(archive.mesh, triangles=np.vstack(([0, 1, 2], archive.mesh.triangles)),
                   face_ids=np.arange(7), body_ids=np.array([0, 1]))
    mesh.report.update(face_count=7, solid_count=2, selected_face_ids=list(range(7)),
        cad_bodies={'solid:0': {'face_ids': [0, 1, 2, 3]}, 'solid:1': {'face_ids': [0, 4, 5, 6]}},
        cad_face_bodies=[['solid:0', 'solid:1']]+[['solid:0'] for _ in range(3)]+[['solid:1'] for _ in range(3)])
    p, tri, tet = mesh.points, mesh.triangles, mesh.tetrahedra
    mesh.report['cad_face_areas'] = (np.linalg.norm(np.cross(p[tri[:, 1]]-p[tri[:, 0]], p[tri[:, 2]]-p[tri[:, 0]]), axis=1)/2).tolist()
    mesh.report['cad_body_volumes'] = (np.linalg.det(np.swapaxes(p[tet[:, 1:]]-p[tet[:, :1]], 1, 2))/6).tolist()
    return replace(archive, mesh=mesh)


def test_shared_cad_interface_retains_all_faces_owners_and_connected_native_parts(tmp_path):
    from test_tet_hex import HEX_FACES
    archive = shared_interface_archive(tmp_path)
    candidate = convert_tet4_archive(archive, tmp_path)
    arrays = candidate.arrays
    assert candidate.report['metrics']['internal_cad_quads'] == 3
    assert candidate.report['metrics']['cad_faces'] == 7
    assert len(arrays['cad_quads']) == 21 and len(arrays['boundary_quads']) == 18
    assert len(arrays['points']) == 23
    assert arrays['boundary_parent_triangles'].tolist() == np.repeat(np.arange(1, 7), 3).tolist()
    assert arrays['cad_quad_parent_triangles'].tolist() == np.repeat(np.arange(7), 3).tolist()
    assert arrays['cad_quad_face_ids'].tolist() == np.repeat(np.arange(7), 3).tolist()
    interface = {tuple(sorted(row)) for row in arrays['cad_quads'][:3]}
    assert len(interface) == 3
    for part in (0, 1):
        faces = arrays['hexahedra'][arrays['part_ids'] == part][:, HEX_FACES].reshape(-1, 4)
        assert interface <= {tuple(sorted(row)) for row in faces}
    moved = tmp_path/'moved-shared'
    candidate.folder.rename(moved)
    reopened = load_tet_hex_candidate(moved)
    assert reopened.source.mesh.report['cad_face_bodies'][0] == ['solid:0', 'solid:1']
    np.testing.assert_array_equal(reopened.arrays['cad_quads'], arrays['cad_quads'])
    session, material, prop = session_for_hex()
    result = session.adopt_mesh_candidate(reopened.native, material_id=material, property_id=prop)
    assert len(result['part_ids']) == 2 and result['omitted_boundary_cells'] == 21
    assert session.describe()['element_count'] == 8 and len(session.mesh_view()['points']) == 23
    saved = tmp_path/'shared.caeprep'
    session.save_project(saved)
    fresh = PrepSession()
    fresh.open_project(saved)
    assert fresh.describe()['element_count'] == 8
    assert {c['type'] for c in fresh.mesh_view()['cells']} == {'hexahedron'}


def test_shared_cad_interface_missing_owner_or_tag_is_rejected(tmp_path):
    archive = shared_interface_archive(tmp_path)
    archive.mesh.report['cad_bodies']['solid:1']['face_ids'].remove(0)
    archive.mesh.report['cad_face_bodies'][0] = ['solid:0']
    with pytest.raises(PrepError, match='ownership differs'):
        convert_tet4_archive(archive, tmp_path)


def test_legacy_exterior_only_v1_package_remains_readable(tmp_path):
    candidate = convert_tet4_archive(two_tet_archive(tmp_path), tmp_path)
    path = candidate.folder/'hex.npz'
    with np.load(path) as saved:
        arrays = {name: saved[name] for name in saved.files if not name.startswith('cad_quad')}
    np.savez_compressed(path, **arrays)
    report_path = candidate.folder/'report.json'
    report = json.loads(report_path.read_text())
    for key in ('cad_quads', 'cad_faces', 'internal_cad_quads'):
        report['metrics'].pop(key)
    report['metrics']['array_bytes'] = sum(a.nbytes for a in arrays.values())
    report_path.write_text(json.dumps(report))
    manifest_path = candidate.folder/'archive.json'
    manifest = json.loads(manifest_path.read_text())
    manifest['version'] = 1
    for name in ('hex.npz', 'report.json'):
        manifest['sha256'][name] = sha256((candidate.folder/name).read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    reopened = load_tet_hex_candidate(candidate.folder)
    assert reopened.admissible and len(reopened.arrays['boundary_quads']) == 18


def test_complete_package_move_reopen_native_undo_redo_project_rad_and_source_protection(tmp_path):
    archive = two_tet_archive(tmp_path)
    source_bytes = Path(archive.mesh.report['source_path']).read_bytes()
    candidate = convert_tet4_archive(archive, tmp_path)
    original = candidate.folder
    saved = candidate.save(tmp_path)
    shutil.rmtree(original)
    moved = tmp_path/'relocated'
    saved.rename(moved)
    candidate = read_generated_solid_candidate(moved/'report.json')
    assert candidate.source.options is None
    assert candidate.source.mesh.report['source_original_path'] == archive.mesh.report['source_path']
    assert candidate.admissible and len(candidate.arrays['hexahedra']) == 8
    np.testing.assert_array_equal(candidate.source.mesh.tetrahedra, archive.mesh.tetrahedra)
    np.testing.assert_array_equal(candidate.source.mesh.points, archive.mesh.points)
    session, material, prop = session_for_hex()
    before = session.document.tokens()
    native = candidate.native
    admission = GeneratedSolidAdmission.read(native)
    admission.validate_coordinates({n.id: tuple(float(real(v)) for v in n.xyz) for n in native.nodes})
    result = session.adopt_mesh_candidate(native, material_id=material, property_id=prop)
    assert result['source_kind'] == 'tet4_to_hex8'
    assert session.describe()['element_count'] == 8
    after = session.document.tokens()
    session.undo()
    assert session.document.tokens() == before
    session.redo()
    assert session.document.tokens() == after
    for asset in candidate.assets:
        assert session._protected(Path(asset.path))
    assert session._protected(Path(archive.mesh.report['source_path']))
    with pytest.raises(PrepError):
        session.save_project(archive.mesh.report['source_path'])
    assert Path(archive.mesh.report['source_path']).read_bytes() == source_bytes
    project = tmp_path/'converted.caeprep'
    session.save_project(project)
    shutil.rmtree(moved)
    script = '''from pathlib import Path
import sys,json
from caelab_prep.application import PrepSession
s=PrepSession();s.open_project(sys.argv[1]);assert s._protected(Path(sys.argv[3]));s.export_rad(sys.argv[2])
r=PrepSession();r.open_rad(sys.argv[2]);view=r.mesh_view()
assert len(view['cells'])==8 and {c['type'] for c in view['cells']}=={'hexahedron'}
print(json.dumps({'elements':len(view['cells']),'nodes':len(view['points'])}))
'''
    run = subprocess.run([sys.executable, '-c', script, str(project), str(tmp_path/'converted.rad'),
                          archive.mesh.report['source_path']], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stdout+run.stderr
    assert json.loads(run.stdout) == {'elements': 8, 'nodes': 23}


def test_poor_quality_preserved_for_preview_and_reopening_but_cannot_allocate_native(tmp_path, monkeypatch):
    import caelab_prep.application.tet_hex_conversion as module
    candidate = convert_tet4_archive(two_tet_archive(tmp_path, thin=True), tmp_path)
    assert not candidate.admissible and candidate.report['metrics']['below_limit'] == 8
    reopened = load_tet_hex_candidate(candidate.folder)
    monkeypatch.setattr(module, '_native', lambda *args: pytest.fail('Poor quality must block before native allocation.'))
    with pytest.raises(PrepError, match='adoption is blocked'):
        reopened.to_native_mesh()
    with pytest.raises(PrepError, match='at least 0.1'):
        convert_tet4_archive(two_tet_archive(tmp_path), tmp_path, minimum_scaled_jacobian=.01)


def test_native_forgery_and_rounded_collapse_are_rejected_before_model_changes(tmp_path):
    candidate = convert_tet4_archive(two_tet_archive(tmp_path), tmp_path)
    native = candidate.native
    session, material, prop = session_for_hex()
    before = session.document.tokens()
    forged = replace(native, nodes=(replace(native.nodes[0], xyz=(42., 43., 44.)), *native.nodes[1:]))
    with pytest.raises(PrepError, match='coordinates changed'):
        session.adopt_mesh_candidate(forged, material_id=material, property_id=prop)
    assert session.document.tokens() == before
    admission = GeneratedSolidAdmission.read(native)
    with pytest.raises(PrepError) as caught:
        admission.validate_coordinates({n.id: (0., 0., 0.) for n in native.nodes})
    assert caught.value.code == 'native_precision'
    assert session.document.tokens() == before


def test_rehashed_wrong_connectivity_is_not_accepted_as_a_complete_package(tmp_path):
    candidate = convert_tet4_archive(two_tet_archive(tmp_path), tmp_path)
    path = candidate.folder/'hex.npz'
    with np.load(path) as data:
        arrays = {name: data[name] for name in data.files}
    arrays['hexahedra'][0, 0] = arrays['hexahedra'][1, 0]
    np.savez_compressed(path, **arrays)
    manifest_path = candidate.folder/'archive.json'
    manifest = json.loads(manifest_path.read_text())
    manifest['sha256']['hex.npz'] = sha256(path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(PrepError, match='physical child Hex8'):
        load_tet_hex_candidate(candidate.folder)


def test_cancelled_operation_has_no_published_partial_package(tmp_path):
    archive = two_tet_archive(tmp_path)
    cancelled = Event()
    cancelled.set()
    with pytest.raises(InterruptedError):
        convert_tet4_archive(archive, tmp_path, cancel=cancelled)
    assert sorted(p.name for p in tmp_path.iterdir()) == ['original.brep']


def test_cancellation_after_publication_before_handoff_removes_only_new_package(tmp_path, monkeypatch):
    import caelab_prep.application.tet_hex_conversion as module
    archive = two_tet_archive(tmp_path)
    cancelled = Event()
    original_publish = module._publish
    def cancel_after_publish(*args):
        result = original_publish(*args)
        cancelled.set()
        return result
    monkeypatch.setattr(module, '_publish', cancel_after_publish)
    with pytest.raises(InterruptedError):
        convert_tet4_archive(archive, tmp_path, cancel=cancelled)
    assert sorted(p.name for p in tmp_path.iterdir()) == ['original.brep']


def test_publication_collision_does_not_remove_another_reservation(tmp_path, monkeypatch):
    import caelab_prep.application.tet_hex_conversion as module
    from types import SimpleNamespace
    stage = tmp_path/'stage'
    stage.mkdir()
    reservation = tmp_path/'.tet-hex-collision.lock'
    reservation.write_text('another owner')
    monkeypatch.setattr(module, 'uuid4', lambda: SimpleNamespace(hex='collision'))
    with pytest.raises(FileExistsError):
        module._publish(stage, tmp_path, None)
    assert reservation.read_text() == 'another owner'
    assert stage.is_dir()


def test_existing_output_recovery_does_not_invoke_subdivision(tmp_path, monkeypatch):
    import caelab_prep.application.tet_hex_conversion as module
    archive = two_tet_archive(tmp_path)
    original = convert_tet4_archive(archive, tmp_path)
    # Exercise the recover worker directly with generation made impossible.
    stage = tmp_path/'stage'
    stage.mkdir()
    source = archive.save(stage)
    source.rename(stage/'source-tet')
    shutil.copyfile(original.folder/'request.json', stage/'request.json')
    shutil.copyfile(original.folder/'hex.npz', stage/'hex.npz')
    monkeypatch.setattr(module.kernel, 'subdivide_tet4', lambda *a, **k: pytest.fail('Recovery must use the saved output.'))
    module._worker_build(stage, recover=True)
    recovered = load_tet_hex_candidate(stage)
    np.testing.assert_array_equal(recovered.arrays['hexahedra'], original.arrays['hexahedra'])
