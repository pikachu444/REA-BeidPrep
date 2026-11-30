from copy import deepcopy

import numpy as np
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.application.feature_archives import load_feature
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.reconstruction.cad_mesh_ancestry import exact_part_face_map
from caelab_prep.reconstruction.surface_session import SurfaceRemesh
from test_cad_mesh_ancestry import fixture, status


def replacement(part, pid, face=0):
    row = deepcopy(part)
    row['part_id'] = pid
    row['cad_binding']['face_ids'] = [face]
    row['cad_binding']['face_body_ids'] = {str(face): ['shell:0']}
    row['blocks'] = {'triangle': [[0, 1, 6], [1, 2, 6], [2, 3, 6], [3, 0, 6]]}
    row['cad_face_ids'] = {'triangle': [face] * 4}
    return row


def test_partial_face_replacement_keeps_other_face_native_rows_refs_and_persistence(tmp_path):
    s, digest, points, part, result = fixture(tmp_path)
    pid = result['parts'][0]['part_id']
    retained = next(c for c in s.mesh_view()['cells'] if c['type'] == 'quad')
    retained_text = s.card_text(retained['card_id'])
    append_generated_cards(s, [f'/GRSHEL/SHEL/19\nRetained face\n{retained["id"]:10d}\n',
                              '/GRNOD/NODE/20\nBoundary\n         2         3\n'])
    before = s.document.tokens()
    points = np.vstack([points, [.5, .5, 0.]])
    op = SurfaceRemesh(s)
    check = op.preflight([pid], face_ids_by_part={pid: [0]})
    assert not check['blocked'] and check['element_count'] == 2
    candidate = op.prepare(points, [replacement(part, pid)], length_unit='mm')
    assert candidate.admissible, candidate.blocked
    assert candidate.retained_seam_node_ids == (2, 3)
    assert len(candidate.retired_element_keys) == 2
    assert s.document.tokens() == before
    op.commit(candidate)
    assert s.card_text(retained['card_id']) == retained_text
    assert retained == next(c for c in s.mesh_view()['cells'] if c['card_id'] == retained['card_id'])
    assert status(s, digest)['complete'] == (0, 1)
    assert status(s, digest)['faces'][0]['current_cells'] == 4
    entry = next(iter(load_feature(s, 'cad-mesh-sources')['data']['face_ancestry'].values()))
    assert entry['schema'] == 2
    after = s.document.tokens()
    path = tmp_path / 'partial.caeprep'; s.save_project(path)
    opened = PrepSession(); opened.open_project(path)
    assert opened.document.tokens() == after and status(opened, digest) == status(s, digest)
    s.undo(); assert s.document.tokens() == before
    s.redo(); assert s.document.tokens() == after
    # A second replacement reads schema 2; no old/new row is silently lost.
    op = SurfaceRemesh(s)
    candidate = op.prepare(points, [replacement(part, pid)], length_unit='mm')
    assert candidate.admissible, candidate.blocked
    op.commit(candidate)
    assert status(s, digest)['complete'] == (0, 1)
    assert len(s.mesh_view()['cells']) == 5


def test_partial_same_family_keeps_original_block_identity(tmp_path):
    s, digest, points, part, result = fixture(tmp_path, adopt=False)
    part['blocks'] = {'triangle': [[0, 1, 2], [0, 2, 3], [1, 4, 5], [1, 5, 2]]}
    part['cad_face_ids'] = {'triangle': [0, 0, 1, 1]}
    from caelab_prep.reconstruction.adoption import adopt_generated_parts
    result = adopt_generated_parts(s, points, [part], length_unit='mm')
    pid = result['parts'][0]['part_id']
    original = s.mesh_view()['cells']; keep = original[-2:]
    points = np.vstack([points, [.5, .5, 0.]])
    op = SurfaceRemesh(s); candidate = op.prepare(points, [replacement(part, pid)], length_unit='mm')
    assert candidate.admissible, candidate.blocked
    op.commit(candidate)
    cells = s.mesh_view()['cells']
    assert all(cell in cells for cell in keep)
    assert len(cells) == 6 and status(s, digest)['complete'] == (0, 1)
    binding = result['parts'][0]['cad_binding']
    assert len(exact_part_face_map(s, binding)) == 6


def test_partial_refuses_hanging_interface_vertex_even_when_old_nodes_match(tmp_path):
    s, digest, points, part, result = fixture(tmp_path)
    pid = result['parts'][0]['part_id']
    points = np.vstack([points, [.5, .5, 0.], [1., .5, 0.]])
    row = replacement(part, pid)
    row['blocks']['triangle'] = [[0, 1, 6], [1, 7, 6], [7, 2, 6], [2, 3, 6], [3, 0, 6]]
    row['cad_face_ids']['triangle'] = [0] * 5
    before = s.document.tokens(); op = SurfaceRemesh(s)
    candidate = op.prepare(points, [row], length_unit='mm')
    assert not candidate.admissible
    assert any('interface edge' in item['reason'] for item in candidate.blocked)
    with pytest.raises(PrepError): op.commit(candidate)
    assert s.document.tokens() == before


@pytest.mark.parametrize('bad', ['legacy', 'new_row', 'selected_reference', 'missing_boundary'])
def test_partial_refuses_missing_proof_or_boundary_without_mutation(tmp_path, bad):
    s, digest, points, part, result = fixture(tmp_path, tags=bad != 'legacy')
    pid = result['parts'][0]['part_id']
    if bad == 'new_row': append_generated_cards(s, [f'/SH3N/{pid}\n       900         1         2         3\n'])
    if bad == 'selected_reference': append_generated_cards(s, ['/GRSH3N/SH3N/19\nSelected\n         1\n'])
    points = np.vstack([points, [.5, .5, 0.]])
    if bad == 'missing_boundary': points[1, 0] += .1
    before = s.document.tokens(); op = SurfaceRemesh(s)
    if bad in {'legacy', 'new_row'}:
        with pytest.raises(PrepError, match='ancestry|element-to-face'):
            op.prepare(points, [replacement(part, pid)], length_unit='mm')
    else:
        candidate = op.prepare(points, [replacement(part, pid)], length_unit='mm')
        assert not candidate.admissible
        with pytest.raises(PrepError): op.commit(candidate)
    assert s.document.tokens() == before
