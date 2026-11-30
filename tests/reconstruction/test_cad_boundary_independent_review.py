"""Independent public-Netgen tests of exact periodic boundary partitions."""
import os
from pathlib import Path
import subprocess

import pytest


@pytest.mark.parametrize('case', ['valid_circle', 'off_curve', 'broken_chain', 'duplicate_parameter', 'duplicate_segment', 'two_node_loop'])
def test_actual_periodic_curve_partition_proof(case):
    if not os.environ.get('CAELAB_NETGEN_ROOT'):
        pytest.skip('Configure public Netgen runtime for exact curve integration.')
    from caelab_prep.reconstruction.netgen_fill import _runtime
    python, environment, _ = _runtime()
    code = r'''
import sys
sys.path.insert(0, sys.argv[1])
import numpy as np
from netgen.occ import Cylinder, Pnt, Dir, OCCGeometry
from caelab_prep.reconstruction.cad_boundary_constraints import recover_partitions
case = sys.argv[2]
geometry = OCCGeometry(Cylinder(Pnt(13, -7, 19), Dir(1, 2, 3), 5, 10), dim=3)
edge_id = next(index for index, edge in enumerate(geometry.edges)
    if np.linalg.norm(np.array(tuple(edge.start)) - np.array(tuple(edge.end))) < 1e-10)
edge = geometry.edges[edge_id]
faces = [index for index, face in enumerate(geometry.faces) if edge in list(face.edges)]
assert len(faces) == 2
count = 2 if case == 'two_node_loop' else 8
first, last = edge.parameter_interval
nodes = {str(index + 1): list(edge.Value(first + (last - first) * index / count)) for index in range(count)}
segments = [{'nodes': [index + 1, (index + 1) % count + 1], 'faces': faces} for index in range(count)]
if case == 'off_curve':
    nodes['3'] = (np.array(nodes['3']) + np.array([1, 2, 3]) * .01).tolist()
elif case == 'broken_chain':
    segments[2]['nodes'] = [3, 5]
elif case == 'duplicate_parameter':
    nodes['2'] = nodes['1'][:]
elif case == 'duplicate_segment':
    segments.append({'nodes': list(reversed(segments[0]['nodes'])), 'faces': faces})
boundary = {'length_unit': 'mm', 'nodes': nodes, 'segments': segments}
try:
    partitions = recover_partitions(geometry, boundary, source_unit='mm')
except ValueError:
    assert case != 'valid_circle'
else:
    assert case == 'valid_circle', f'{case}: invalid native boundary accepted: {partitions}'
    assert set(partitions) == {edge_id}
    np.testing.assert_allclose(partitions[edge_id], np.arange(1, 8) / 8, atol=1e-12)
'''
    source = str(Path(__file__).resolve().parents[2] / 'src')
    result = subprocess.run([str(python), '-c', code, source, case], env=environment,
        capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr


def test_worker_rejects_boundary_from_different_source_before_meshing(tmp_path):
    from caelab_prep.reconstruction.cad_meshing import mesh_cad
    source = tmp_path / 'source.brep'
    source.write_bytes(b'Identity check must precede the geometry worker.')
    with pytest.raises(ValueError, match='exact CAD source'):
        mesh_cad(source, size=1., locked_boundary={'source_sha256': '0' * 64, 'nodes': {}, 'segments': []})


def test_same_source_bytes_do_not_authorize_interface_between_distinct_cad_bodies(tmp_path):
    from copy import deepcopy
    from caelab_prep.application.feature_archives import load_feature, store_feature
    from caelab_prep.cae_core import PrepError
    from caelab_prep.reconstruction.adoption import adopt_generated_parts
    from caelab_prep.reconstruction.cad_boundary_constraints import native_boundary_constraints
    from test_cad_mesh_ancestry import fixture
    session, _, points, template, _ = fixture(tmp_path, adopt=False)
    cad = load_feature(session, 'cad-document')
    second = deepcopy(cad['data']['bodies'][0])
    second['uid'] = 'different-body'
    cad['data']['bodies'].append(second)
    store_feature(session, 'cad-document', cad['data'], cad['files'])
    rows = []
    for face, family, indices, identity in [(0, 'triangle', [[0, 1, 2], [0, 2, 3]], 'cad-body'),
                                           (1, 'quad', [[1, 4, 5, 2]], 'different-body')]:
        row = deepcopy(template)
        row['blocks'] = {family: indices}
        row['cad_face_ids'] = {family: [face] * len(indices)}
        row['cad_binding'].update(cad_uid=identity, face_ids=[face], face_body_ids={str(face): ['shell:0']})
        rows.append(row)
    adopted = adopt_generated_parts(session, points, rows, length_unit='mm')
    before = session.document.tokens()
    with pytest.raises(PrepError, match='same CAD source and body identity'):
        native_boundary_constraints(session, {adopted['parts'][0]['part_id']: [0]})
    assert session.document.tokens() == before


def test_actual_oblique_cylinder_refinement_retains_both_native_cap_interfaces(tmp_path):
    if not os.environ.get('CAELAB_NETGEN_ROOT'):
        pytest.skip('Configure public Netgen runtime for exact curve integration.')
    from collections import Counter
    import numpy as np
    from caelab_prep.application import PrepSession
    from caelab_prep.reconstruction.netgen_fill import _runtime
    from caelab_prep.reconstruction.adoption import adopt_generated_parts
    from caelab_prep.reconstruction.cad_bindings import model_bindings
    from caelab_prep.reconstruction.cad_boundary_constraints import native_boundary_constraints
    from caelab_prep.reconstruction.cad_mesh_ancestry import exact_part_face_map
    from caelab_prep.reconstruction.cad_meshing import mesh_cad
    from caelab_prep.reconstruction.surface_session import SurfaceRemesh

    python, environment, _ = _runtime()
    source = tmp_path / 'oblique.step'
    script = 'from netgen.occ import Cylinder,Pnt,Dir;import sys;Cylinder(Pnt(13,-7,19),Dir(1,2,3),5,10).WriteStep(sys.argv[1])'
    subprocess.run([str(python), '-c', script, str(source)], env=environment, check=True, capture_output=True, timeout=15)
    old = mesh_cad(source, size=2.2, surface_mode='tri-only')
    selected = int(np.argmax(old.report['cad_face_areas']))
    session = PrepSession()
    session.new_document('Oblique interfaces', {'mass': 'Mg', 'length': 'mm', 'time': 's'})
    material = session.create_material('Native material', 1e-9, 1000, .3)['card_id']
    prop = session.create_shell_property('Native shell', 1.)['card_id']
    faces = old.report['selected_face_ids']
    binding = {'shape_path': str(source), 'shape_sha256': old.report['source_sha256'], 'length_unit': 'mm',
        'body_id': 'solid:0', 'body_ids': ['solid:0'], 'face_ids': faces,
        'face_body_ids': {str(face): old.report['cad_face_bodies'][face] for face in faces}, 'ownership': 'occt-topology'}
    part = {'name': 'Closed oblique skin', 'blocks': {'triangle': old.triangles}, 'cad_face_ids': {'triangle': old.face_ids},
        'material_id': material, 'property_id': prop, 'cad_binding': binding}
    adopted = adopt_generated_parts(session, old.points, [part], length_unit='mm')
    pid = adopted['parts'][0]['part_id']
    native = model_bindings(session)[0]
    origins = exact_part_face_map(session, native)
    caps = [row['cell'] for row in origins.values() if row['face_id'] != selected]
    old_count = sum(row['face_id'] == selected for row in origins.values())
    boundary = native_boundary_constraints(session, {pid: [selected]})
    assert boundary is not None
    positions = dict(zip(session.mesh_view()['node_ids'], session.mesh_view()['points']))
    refined = mesh_cad(source, size=1.1, face_ids=[selected], locked_boundary=boundary, surface_mode='tri-only')
    assert len(refined.report['preserved_edge_partitions']) == 2
    row = dict(part, part_id=pid, blocks={'triangle': refined.triangles}, cad_face_ids={'triangle': refined.face_ids},
        cad_binding=dict(binding, face_ids=[selected], face_body_ids={str(selected): ['solid:0']}))
    before = session.document.tokens()
    operation = SurfaceRemesh(session)
    candidate = operation.prepare(refined.points, [row], length_unit='mm')
    assert candidate.admissible, candidate.blocked
    operation.commit(candidate)
    cells = session.mesh_view(mutable=True)['cells']
    assert all(cell in cells for cell in caps)
    current = exact_part_face_map(session, model_bindings(session)[0])
    assert sum(item['face_id'] == selected for item in current.values()) > old_count
    new_positions = dict(zip(session.mesh_view()['node_ids'], session.mesh_view()['points']))
    for node in boundary['nodes']:
        assert new_positions[int(node)] == positions[int(node)]
    edges = Counter(tuple(sorted((cell['nodes'][i], cell['nodes'][(i + 1) % len(cell['nodes'])])))
        for cell in cells for i in range(len(cell['nodes'])))
    assert set(edges.values()) == {2}
    session.undo()
    assert session.document.tokens() == before
