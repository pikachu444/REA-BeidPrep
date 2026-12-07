from itertools import combinations
import struct
import numpy as np
import pytest

from caelab_prep.adapters.pyramid_free_stream import (
    Msh41Index, audit_native_family, read_compact_cells,
    write_msh41, write_pyramid_free_msh, audit_boundary_ownership,
    audit_compact_topology,
    prepare_stream_seed, expected_pyramid_free_manifest, read_compact_mesh,
    _complete_discrete_incidence,
)
from caelab_prep.adapters.pyramid_free_mesh import face_incidence


def tetra_fixture():
    points = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 0., 1.]])
    faces = np.array([[1, 2, 3], [0, 3, 2], [0, 1, 3], [0, 2, 1]])
    edges = list(combinations(range(4), 2))
    entities, cells = [], {}
    def entity(dim, tag, nodes, boundary):
        p = points[nodes]
        entities.append(dict(dim=dim, tag=tag, bbox=np.r_[p.min(0), p.max(0)].tolist(),
                             physical_tags=[], bounding_entities=boundary))
        cells[dim, tag] = np.asarray(nodes, dtype=np.int32).reshape(1, -1)
    for i in range(4):
        entity(0, i+1, [i], [])
    for i, (a, b) in enumerate(edges):
        entity(1, i+1, [a, b], [-(a+1), b+1])
    for i, face in enumerate(faces):
        boundary = []
        for a, b in zip(face, np.roll(face, -1)):
            number = edges.index(tuple(sorted((a, b))))+1
            boundary.append(number if a < b else -number)
        entity(2, i+1, face, boundary)
    entity(3, 1, [0, 1, 2, 3], [1, 2, 3, 4])
    return points, cells, entities


def test_streamed_subdivision_reopens_with_native_gmsh_and_same_incidence(tmp_path):
    gmsh = pytest.importorskip('gmsh')
    points, entities, metadata = tetra_fixture()
    path = tmp_path/'mesh.msh'
    result = write_pyramid_free_msh(path, points, entities[3, 1], entities, metadata)
    index = Msh41Index(path)
    actual, owners = index.read_points()
    cells = read_compact_cells(index)
    assert result['families']['4'] == 3
    assert result['families']['5'] == 1
    assert result['families']['6'] == 6
    assert len(actual) == index.nodes == 20
    assert np.all(owners >= 0)
    assert [(e['dim'], e['tag'], e['bounding_entities']) for e in index.entities] == [
        (e['dim'], e['tag'], e['bounding_entities']) for e in metadata]
    stats = face_incidence({t: cells[t] for t in (4, 5, 6)}, {t: cells[t] for t in (2, 3)})
    assert stats['exterior_3'] == stats['exterior_4'] == 12
    assert audit_compact_topology(index) == stats
    ownership = audit_boundary_ownership(index, result)
    assert (ownership['cad_vertices'], ownership['meshed_cad_curves'], ownership['cad_faces']) == (4, 6, 4)
    gmsh.initialize(readConfigFiles=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        gmsh.open(str(path))
        ids, coords, _ = gmsh.model.mesh.getNodes()
        assert np.array_equal(np.asarray(coords).reshape(-1, 3)[np.argsort(ids)], actual)
        for typ, expected in cells.items():
            _, nodes = gmsh.model.mesh.getElementsByType(typ)
            assert np.array_equal(nodes.reshape(-1, expected.shape[1])-1, expected)
    finally:
        gmsh.finalize()


@pytest.mark.parametrize('family', (4, 5, 6))
def test_each_saved_family_passes_native_and_corner_quality(tmp_path, family):
    pytest.importorskip('gmsh')
    points, entities, metadata = tetra_fixture()
    path = tmp_path/'mesh.msh'
    write_pyramid_free_msh(path, points, entities[3, 1], entities, metadata)
    quality = audit_native_family(Msh41Index(path), family)
    assert quality['accepted']
    assert quality['minDetJac'] > 0
    assert quality['volume'] > 0


def test_native_audit_rejects_inverted_serialized_tetrahedron(tmp_path):
    pytest.importorskip('gmsh')
    points, entities, metadata = tetra_fixture()
    blocks = {(dict(zip(range(4), (15, 1, 2, 4)))[d], t): c.copy() for (d, t), c in entities.items()}
    blocks[4, 1] = blocks[4, 1][:, [1, 0, 2, 3]]
    path = tmp_path/'bad.msh'
    write_msh41(path, points, blocks, metadata)
    quality = audit_native_family(Msh41Index(path), 4)
    assert not quality['accepted']
    assert quality['minDetJac'] < 0


def test_truncation_and_corrupted_serialized_tag_are_rejected(tmp_path):
    points, entities, metadata = tetra_fixture()
    path = tmp_path/'mesh.msh'
    write_pyramid_free_msh(path, points, entities[3, 1], entities, metadata)
    original = path.read_bytes()
    path.write_bytes(original[:-12])
    with pytest.raises(ValueError, match='Truncated|terminator'):
        Msh41Index(path)
    path.write_bytes(original)
    index = Msh41Index(path)
    with path.open('r+b') as stream:
        stream.seek(index.element_blocks[0].offset)
        stream.write(struct.pack('<Q', 99))
    with pytest.raises(ValueError, match='dense sequence'):
        read_compact_cells(Msh41Index(path))


def test_missing_cad_entity_incidence_is_not_silently_dropped(tmp_path):
    points, entities, metadata = tetra_fixture()
    metadata[-1]['bounding_entities'].append(999)
    with pytest.raises(ValueError, match='absent entity'):
        write_pyramid_free_msh(tmp_path/'bad.msh', points, entities[3, 1], entities, metadata)
    assert not (tmp_path/'bad.msh').exists()


def test_reopened_surface_reversal_is_detected_by_digest_and_volume_owner(tmp_path):
    points, entities, metadata = tetra_fixture()
    path = tmp_path/'mesh.msh'
    manifest = write_pyramid_free_msh(path, points, entities[3, 1], entities, metadata)
    index = Msh41Index(path)
    block = next(b for b in index.element_blocks if b.kind == 2)
    with path.open('r+b') as stream:
        stream.seek(block.offset + 8)
        face = list(struct.unpack('<3Q', stream.read(24)))
        stream.seek(block.offset + 8)
        stream.write(struct.pack('<3Q', face[0], face[2], face[1]))
    with pytest.raises(ValueError, match='Oriented CAD surface'):
        audit_boundary_ownership(Msh41Index(path), manifest)
    with pytest.raises(ValueError, match='not outward'):
        audit_compact_topology(Msh41Index(path))


def test_serialized_node_cannot_move_to_an_unrelated_cad_curve(tmp_path):
    points, entities, metadata = tetra_fixture()
    path = tmp_path/'mesh.msh'
    manifest = write_pyramid_free_msh(path, points, entities[3, 1], entities, metadata)
    index = Msh41Index(path)
    block = next(b for b in index.node_blocks if b.dimension == 1)
    with path.open('r+b') as stream:
        stream.seek(block.offset - 16)
        stream.write(struct.pack('<i', 6 if block.entity != 6 else 1))
    with pytest.raises(ValueError, match='classified outside'):
        audit_boundary_ownership(Msh41Index(path), manifest)


def test_serialized_nonvertex_boundary_coordinate_must_match_writer_input(tmp_path):
    points, entities, metadata = tetra_fixture()
    path = tmp_path/'mesh.msh'
    manifest = write_pyramid_free_msh(path, points, entities[3, 1], entities, metadata)
    index = Msh41Index(path)
    block = next(b for b in index.node_blocks if b.dimension == 1)
    coordinate_offset = block.offset + block.count * 8
    with path.open('r+b') as stream:
        stream.seek(coordinate_offset)
        x, = struct.unpack('<d', stream.read(8))
        stream.seek(coordinate_offset)
        stream.write(struct.pack('<d', x + 1e-6))
    with pytest.raises(ValueError, match='node coordinates changed'):
        audit_boundary_ownership(Msh41Index(path), manifest)


def test_supplied_solver_coordinates_are_measured_on_saved_connectivity(tmp_path):
    pytest.importorskip('gmsh')
    points, entities, metadata = tetra_fixture()
    path = tmp_path/'mesh.msh'
    write_pyramid_free_msh(path, points, entities[3, 1], entities, metadata)
    index = Msh41Index(path)
    saved, _ = index.read_points()
    original = audit_native_family(index, 4)
    doubled = audit_native_family(index, 4, coordinates=2*saved)
    assert doubled['accepted']
    assert doubled['volume'] == pytest.approx(8*original['volume'])
    mirrored = saved.copy()
    mirrored[:, 2] *= -1
    assert not audit_native_family(index, 4, coordinates=mirrored)['accepted']
    with pytest.raises(ValueError, match='tag-order coordinates'):
        audit_native_family(index, 4, coordinates=saved[:-1])


def test_native_seed_capture_and_independent_expected_manifest(tmp_path):
    gmsh = pytest.importorskip('gmsh')
    points, entities, metadata = tetra_fixture()
    blocks = {(dict(zip(range(4), (15, 1, 2, 4)))[d], t): c for (d, t), c in entities.items()}
    seed_path, output_path = tmp_path/'seed.msh', tmp_path/'mesh.msh'
    write_msh41(seed_path, points, blocks, metadata)
    gmsh.initialize(readConfigFiles=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        gmsh.open(str(seed_path))
        seed = prepare_stream_seed(gmsh.model)
    finally:
        gmsh.finalize()
    expected = expected_pyramid_free_manifest(seed.points, seed.tetrahedra, seed.entity_cells, seed.entities)
    actual = write_pyramid_free_msh(output_path, seed.points, seed.tetrahedra, seed.entity_cells, seed.entities)
    for key in ('nodes', 'expected_node_coordinates_sha256', 'expected_skin', 'expected_curves', 'cad_vertex_positions'):
        assert actual[key] == expected[key]
    index = Msh41Index(output_path)
    assert audit_boundary_ownership(index, expected)['original_cad_vertices_unchanged']
    compact = read_compact_mesh(index)
    all_tags = np.concatenate(list(compact['element_tags'].values()))
    assert np.array_equal(np.sort(all_tags), np.arange(1, index.elements+1))
    assert np.array_equal(compact['entity_tags'][4], np.ones(3))
    assert set(compact['entity_tags'][2]) == {1, 2, 3, 4}
    assert set(compact['entity_tags'][3]) == {1, 2, 3, 4}


def test_discrete_seed_recovers_curve_incidence_without_inventing_cad_vertices(tmp_path):
    points, entities, metadata = tetra_fixture()
    discrete_cells = {key: rows for key, rows in entities.items() if key[0] > 0}
    discrete_metadata = [dict(e, bounding_entities=[]) for e in metadata if e['dim'] > 0]
    _complete_discrete_incidence(discrete_metadata, discrete_cells)
    assert all(len(e['bounding_entities']) == 3 for e in discrete_metadata if e['dim'] == 2)
    assert all(not e['bounding_entities'] for e in discrete_metadata if e['dim'] == 1)
    path = tmp_path/'discrete.msh'
    manifest = write_pyramid_free_msh(path, points, entities[3, 1], discrete_cells, discrete_metadata)
    ownership = audit_boundary_ownership(Msh41Index(path), manifest)
    assert ownership['cad_vertices'] == 0
    assert ownership['discrete_shared_curve_junctions'] == 4
    assert ownership['meshed_cad_curves'] == 6
    assert audit_compact_topology(Msh41Index(path))['exterior_3'] == 12
