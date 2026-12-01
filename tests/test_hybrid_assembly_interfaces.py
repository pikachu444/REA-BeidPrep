"""Explicit assembly policies retain material, identity, and interface semantics."""
from collections import Counter
import json
from pathlib import Path

import pytest

from caelab_prep.adapters.hybrid_hex_core_geometry import audit_assembly_faces
from caelab_prep.adapters.msh_worker import read_msh
from caelab_prep.application.hybrid_assembly import generate_hybrid_assembly
from caelab_prep.cae_core.errors import PrepError


def assembly_source(path, *, overlap=False, shared=False):
    gmsh = pytest.importorskip('gmsh')
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        gmsh.option.setNumber('General.NumThreads', 1)
        gmsh.model.add('two original solids')
        occ = gmsh.model.occ
        first = occ.addBox(0, 0, 0, 2, 2, 1)
        second = occ.addBox(1 if overlap else 2, 0, 0, 2, 2, 1)
        if shared:
            occ.fragment([(3, first)], [(3, second)])
        occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    return path


@pytest.mark.parametrize('overlap', [False, True])
def test_independent_assembly_preserves_touching_or_overlapping_original_parts(tmp_path, overlap):
    source = assembly_source(tmp_path / 'original.brep', overlap=overlap)
    original = source.read_bytes()
    candidate = generate_hybrid_assembly(source, tmp_path / 'result', length_unit='mm',
        core_size=100., boundary_size=.7, allow_tet_fallback=True, interface_policy='independent')
    report = candidate.report
    assert source.read_bytes() == original
    assert report['preparation']['interface_policy'] == 'independent'
    assert report['preparation']['operation'] == 'none'
    assert report['interface_checks']['shared_surface_count'] == 0
    assert not report['interface_checks']['overlap_resolution_performed']
    assert not report['interface_checks']['contact_conditions_created']
    mapping = report['preparation']['source_volume_map']
    assert len(mapping) == 2
    assert {entry['backend_tag'] for entry in mapping} == {entry['source_backend_tag'] for entry in mapping}
    assert [entry['source_volume'] for entry in mapping] == pytest.approx([4., 4.])
    assert all(len(entry['source_face_tags']) == 6 for entry in mapping)
    assert sum(part['mesh_volume'] for part in report['parts'].values()) == pytest.approx(8.)
    assert all(part['fallback_reason'] and set(part['quality']) == {'tet4'} for part in report['parts'].values())
    assert len(candidate.native.parts) == 2
    by_part = {part.uuid: {n for cell in candidate.native.elements if cell.part_uuid == part.uuid for n in cell.node_ids}
               for part in candidate.native.parts}
    first, second = by_part.values()
    assert first and second and not (first & second)
    points = {node.id: node.xyz for node in candidate.native.nodes}
    assert len(points) == len(set(points))
    if not overlap:
        assert {points[n] for n in first} & {points[n] for n in second}
        assert report['interface_checks']['separate_nodes_at_coincident_coordinates'] > 0
    for part, entry in zip(candidate.native.parts, mapping):
        assert part.backend_tag == entry['backend_tag']
        lo, hi = entry['source_bbox'][:3], entry['source_bbox'][3:]
        assert all(all(low - 1e-8 <= p <= high + 1e-8 for low, p, high in zip(lo, points[n], hi))
                   for n in by_part[part.uuid])
    published = read_msh(candidate.mesh_path)
    actual = Counter((block['entity_tag'], block['element_type'], tuple(cell))
                     for block in published['blocks'] if block['dimension'] == 3 for cell in block['connectivity'])
    expected = Counter((part.backend_tag, cell.element_type, cell.node_ids)
                       for part in candidate.native.parts for cell in candidate.native.elements if cell.part_uuid == part.uuid)
    assert actual == expected and report['sdk_reopen_verified']
    request = json.loads((candidate.report_path.parent / 'request.json').read_text())
    assert request['interface_policy'] == 'independent'


def test_default_conformal_still_rejects_overlap_even_with_tet_fallback(tmp_path):
    source = assembly_source(tmp_path / 'overlap.brep', overlap=True)
    with pytest.raises(PrepError, match='split or remove'):
        generate_hybrid_assembly(source, tmp_path / 'result', length_unit='mm',
                                core_size=100., boundary_size=.7, allow_tet_fallback=True)
    assert list((tmp_path / 'result').iterdir()) == []


def test_default_conformal_retains_one_shared_interface(tmp_path):
    source = assembly_source(tmp_path / 'touching.brep')
    candidate = generate_hybrid_assembly(source, tmp_path / 'result', length_unit='mm',
        core_size=100., boundary_size=.7, allow_tet_fallback=True)
    assert candidate.report['preparation']['interface_policy'] == 'conformal'
    assert candidate.report['preparation']['operation'] == 'occ.fragment'
    assert candidate.report['interface_checks']['shared_surface_count'] == 1
    assert len(candidate.native.nodes) == len({node.xyz for node in candidate.native.nodes})


def test_independent_refuses_already_shared_topology_instead_of_splitting_it(tmp_path):
    source = assembly_source(tmp_path / 'shared.brep', shared=True)
    with pytest.raises(PrepError, match='shares CAD boundaries'):
        generate_hybrid_assembly(source, tmp_path / 'result', length_unit='mm', core_size=100.,
            boundary_size=.7, allow_tet_fallback=True, interface_policy='independent')
    assert list((tmp_path / 'result').iterdir()) == []


@pytest.mark.parametrize('policy', ['preserve', 'automatic', None])
def test_assembly_policy_is_explicit_and_validated_before_launch(tmp_path, policy):
    source = tmp_path / 'source.brep'; source.write_text('source not imported for invalid requests')
    with pytest.raises(PrepError, match='conformal or independent'):
        generate_hybrid_assembly(source, tmp_path / 'result', length_unit='mm', core_size=1., interface_policy=policy)
    assert not (tmp_path / 'result').exists()


def test_independent_audit_does_not_allow_coincident_ids_within_a_part_or_shared_ids():
    points = {1: (0., 0., 0.), 2: (0., 0., 0.), 3: (0., 1., 0.), 4: (0., 0., 1.)}
    with pytest.raises(PrepError, match='within independent solid'):
        audit_assembly_faces(points, {1: {4: [(1, 2, 3, 4)]}}, [], interface_policy='independent')
    points[2] = (1., 0., 0.)
    with pytest.raises(PrepError, match='shares node IDs'):
        audit_assembly_faces(points, {1: {4: [(1, 2, 3, 4)]}, 2: {4: [(1, 2, 3, 4)]}}, [],
                             interface_policy='independent')


def test_completed_boundary_survives_failed_volume_job_and_reopens_in_next_worker(tmp_path):
    source = assembly_source(tmp_path / 'original.brep')
    output = tmp_path / 'result'
    arguments = dict(length_unit='mm', core_size=100., boundary_size=.7, interface_policy='independent')
    with pytest.raises(PrepError, match='core pitch'):
        generate_hybrid_assembly(source, output, **arguments)
    assert not list(output.glob('hybrid-*'))
    caches = [folder for folder in output.glob('.hybrid-recovery/boundaries/*/complete-*')
              if json.loads((folder / 'boundary.json').read_text())['signature']['dimension'] == 2]
    assert len(caches) == 1
    record = json.loads((caches[0] / 'boundary.json').read_text())
    assert record['status'] == 'boundary_mesh_only'
    assert len(record['mesh']['face_triangles']) == 12
    assert (caches[0] / 'source.brep').read_bytes() == source.read_bytes()
    candidate = generate_hybrid_assembly(source, output, allow_tet_fallback=True, **arguments)
    restored = candidate.report['boundary_checkpoint']
    assert restored['reused'] is True and restored['path'] == str(caches[0])
    assert restored['arrays_sha256'] == record['mesh']['arrays_sha256']
    assert len(candidate.native.parts) == 2
    assert {cell.element_type for cell in candidate.native.elements} == {4}
    assert sum(part['mesh_volume'] for part in candidate.report['parts'].values()) == pytest.approx(8.)
    assert len(list(output.glob('.hybrid-recovery/boundaries/*/complete-*'))) == 2


@pytest.mark.parametrize('change', ['source', 'size', 'damaged_mesh', 'incomplete'])
def test_boundary_checkpoint_never_reuses_changed_or_incomplete_inputs(tmp_path, change):
    source = assembly_source(tmp_path / 'original.brep')
    output = tmp_path / 'result'
    arguments = dict(length_unit='mm', core_size=100., boundary_size=.7,
                     interface_policy='independent', allow_tet_fallback=True)
    first = generate_hybrid_assembly(source, output, **arguments)
    folder = Path(first.report['boundary_checkpoint']['path'])
    if change == 'source':
        assembly_source(source, overlap=True)
    elif change == 'size':
        arguments['boundary_size'] = .8
    elif change == 'damaged_mesh':
        with (folder / 'skin.msh').open('a') as stream:
            stream.write('\nchanged after completion\n')
    else:
        folder.rename(folder.with_name('.incomplete-interrupted'))
    second = generate_hybrid_assembly(source, output, **arguments)
    assert second.report['boundary_checkpoint']['reused'] is False
    if change in ('damaged_mesh', 'incomplete'):
        assert second.report['curve_checkpoint']['reused'] is True
    assert len(second.native.parts) == 2


def test_completed_curves_survive_surface_failure_and_reopen_with_parameters(tmp_path, monkeypatch):
    from caelab_prep.adapters import hybrid_assembly as backend
    source = assembly_source(tmp_path / 'original.brep')
    output = tmp_path / 'result'
    actual = backend.generate_checked
    def interrupt_surface(gmsh, dimension):
        if dimension == 2:
            raise PrepError('interrupted', 'Interrupted before surface generation')
        actual(gmsh, dimension)
    monkeypatch.setattr(backend, 'generate_checked', interrupt_surface)
    request = dict(source=str(source), output_dir=str(output), length_unit='mm', core_size=100.,
        boundary_size=.7, interface_policy='independent', allow_tet_fallback=True,
        min_scaled_jacobian=.025, min_tet_sicn=.08, safety_margin=0., relative_volume_tolerance=.03,
        boundary_checkpoint_root=str(output / '.hybrid-recovery'))
    with pytest.raises(PrepError, match='Interrupted before surface'):
        backend.generate_assembly(request)
    records = list(output.glob('.hybrid-recovery/boundaries/*/complete-*/boundary.json'))
    assert len(records) == 1
    record = json.loads(records[0].read_text())
    assert record['status'] == 'curve_mesh_only'
    assert len(record['mesh']['curve_lines']) == 24
    # The public application launches a new, unpatched worker process.
    candidate = generate_hybrid_assembly(source, output, length_unit='mm', core_size=100.,
        boundary_size=.7, interface_policy='independent', allow_tet_fallback=True)
    assert candidate.report['curve_checkpoint']['reused'] is True
    assert candidate.report['boundary_checkpoint']['reused'] is False
    assert len(candidate.native.parts) == 2 and candidate.report['sdk_reopen_verified']


def test_pole_size_floor_is_limited_to_its_original_incident_entities():
    from caelab_prep.adapters.gmsh_worker import _entity_closure
    from caelab_prep.adapters.hybrid_boundary_sizing import pole_size_policy
    gmsh = pytest.importorskip('gmsh')
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        gmsh.model.add('box and cone')
        box = gmsh.model.occ.addBox(0, 0, 0, 1, 1, 1)
        gmsh.model.occ.addCone(4, 0, 0, 0, 0, 2, 1, 0)
        gmsh.model.occ.synchronize()
        before = [(tag, gmsh.model.occ.getMass(3, tag)) for _, tag in gmsh.model.getEntities(3)]
        policy = pole_size_policy(gmsh)
        assert len(policy['poles']) == 1
        changed = {(row['dimension'], row['tag']) for row in policy['entities']}
        assert changed and not (changed & _entity_closure(gmsh, (3, box)))
        pole = policy['poles'][0]
        ends = gmsh.model.getBoundary([(1, pole['curve'])], combined=False, oriented=False)
        assert ends == [(0, pole['vertex'])] * 2
        assert pole['support_radius_bound'] <= pole['minimum_size']
        assert before == [(tag, gmsh.model.occ.getMass(3, tag)) for _, tag in gmsh.model.getEntities(3)]
    finally:
        gmsh.finalize()


def test_pole_size_callback_does_not_spread_larger_part_tolerance():
    from types import SimpleNamespace
    from caelab_prep.adapters.hybrid_boundary_sizing import install_pole_size_policy
    callbacks = []
    gmsh = SimpleNamespace(model=SimpleNamespace(mesh=SimpleNamespace(setSizeCallback=callbacks.append)))
    install_pole_size_policy(gmsh, {'entities': [
        {'dimension': 1, 'tag': 10, 'minimum_size': 1e-4},
        {'dimension': 1, 'tag': 20, 'minimum_size': 1e-7},
    ]})
    size = callbacks[0]
    assert size(1, 10, 0, 0, 0, 1e-9) == 1e-4
    assert size(1, 20, 0, 0, 0, 1e-9) == 1e-7
    assert size(1, 30, 0, 0, 0, 1e-9) == 1e-9
    assert size(1, 10, 0, 0, 0, .1) == .1


@pytest.mark.parametrize('closed', [False, True])
def test_short_unknown_unmeshed_curve_is_not_accepted_without_collapsed_original_support(closed):
    import numpy as np
    from types import SimpleNamespace
    from caelab_prep.adapters.hybrid_boundary_checkpoint import _mesh
    mesh = SimpleNamespace(
        getNodes=lambda *args: (np.array([1], dtype=np.uint64), np.zeros(3), np.empty(0)),
        getElements=lambda *args: (np.empty(0, dtype=int), [], []))
    model = SimpleNamespace(mesh=mesh,
        getEntities=lambda dim: [(1, 10)], getType=lambda *args: 'Unknown',
        getBoundary=lambda *args, **kwargs: [(0, 1), (0, 1 if closed else 2)],
        getValue=lambda dim, tag, parameters: [0., 0., 0.] if dim == 0 else [1., 0., 0.],
        getParametrizationBounds=lambda *args: ([0.], [1.]),
        occ=SimpleNamespace(getMass=lambda *args: 1e-8,
                            getBoundingBox=lambda *args: [-1e-7] * 3 + [1e-7] * 3))
    with pytest.raises(PrepError, match='lacks a complete mesh'):
        _mesh(SimpleNamespace(model=model), 1)
