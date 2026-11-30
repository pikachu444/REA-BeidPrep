from copy import deepcopy

import numpy as np
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.reconstruction.cad_boundary_constraints import native_boundary_constraints
from caelab_prep.reconstruction.cad_mesh_ancestry import exact_part_face_map
from caelab_prep.reconstruction.shell_session import ShellEdit
from caelab_prep.reconstruction.surface_session import SurfaceRemesh
from test_cad_mesh_ancestry import fixture, status
from test_partial_surface_remesh import replacement


def remove_face(session, result, *, delete_orphans):
    service = ShellEdit(session)
    candidate = service.prepare_delete(result['parts'][0]['element_ids'][:2], delete_orphans=delete_orphans)
    assert candidate.admissible, candidate.blocked
    service.commit(candidate)


@pytest.mark.parametrize('delete_orphans', [False, True])
def test_missing_face_refills_same_part_with_surviving_seam_and_single_undo(tmp_path, delete_orphans):
    s, digest, points, part, result = fixture(tmp_path)
    pid = result['parts'][0]['part_id']
    remove_face(s, result, delete_orphans=delete_orphans)
    assert status(s, digest)['absent'] == (0, 2)
    retained = s.mesh_view()['cells'][0]
    card = s._native_matches('PART', pid)[0]['id']; part_text = s.card_text(card)
    path = tmp_path / 'hole.caeprep'; s.save_project(path)
    s = PrepSession(); s.open_project(path)
    before = s.document.tokens(); revision = s.document.revision
    service = SurfaceRemesh(s)
    check = service.preflight([pid], face_ids_by_part={pid: [0]})
    assert check['element_count'] == 0 and check['deleted_element_count'] == 2
    assert check['retained_node_count'] == 2 and not check['blocked']
    boundary = native_boundary_constraints(s, {pid: [0]})
    assert boundary['segments'] == [{'nodes': [2, 3], 'faces': [0, 1]}]
    candidate = service.prepare(np.vstack([points, [.5, .5, 0.]]), [replacement(part, pid)], length_unit='mm')
    assert candidate.admissible, candidate.blocked
    assert candidate.retired_element_keys == () and candidate.retained_seam_node_ids == (2, 3)
    restored = service.commit(candidate)
    assert s.document.revision == revision + 1 and s.card_text(card) == part_text
    assert retained in s.mesh_view()['cells']
    assert status(s, digest)['complete'] == (0, 1)
    assert set(restored['parts'][0]['element_ids']).isdisjoint(result['parts'][0]['element_ids'][:2])
    s.undo(); assert s.document.tokens() == before


def test_deleted_face_history_and_surviving_boundary_outlive_neighbor_remesh(tmp_path):
    s, digest, points, part, result = fixture(tmp_path)
    pid = result['parts'][0]['part_id']; remove_face(s, result, delete_orphans=True)
    row = deepcopy(part); row['part_id'] = pid
    row['cad_binding']['face_ids'] = [1]; row['cad_binding']['face_body_ids'] = {'1': ['shell:0']}
    row['blocks'] = {'quad': [[1, 4, 5, 2]]}; row['cad_face_ids'] = {'quad': [1]}
    boundary = native_boundary_constraints(s, {pid: [1]})
    assert boundary['segments'] == [{'nodes': [2, 3], 'faces': [1, 0]}]
    service = SurfaceRemesh(s); candidate = service.prepare(points, [row], length_unit='mm')
    assert candidate.admissible, candidate.blocked
    assert candidate.retained_seam_node_ids == (2, 3)
    service.commit(candidate)
    assert status(s, digest)['absent'] == (0, 2)
    history = exact_part_face_map(s, result['parts'][0]['cad_binding'], include_deleted=True)
    assert sum(value.get('deleted', False) for value in history.values()) == 2
    service = SurfaceRemesh(s)
    candidate = service.prepare(np.vstack([points, [.5, .5, 0.]]), [replacement(part, pid)], length_unit='mm')
    assert candidate.admissible, candidate.blocked
    service.commit(candidate)
    assert status(s, digest)['complete'] == (0, 1)


def test_missing_face_dangling_element_reference_does_not_attach_to_new_mesh(tmp_path):
    s, digest, points, part, result = fixture(tmp_path)
    pid = result['parts'][0]['part_id']; remove_face(s, result, delete_orphans=True)
    append_generated_cards(s, ['/GRSH3N/SH3N/19\nDeleted element reference\n         1\n'])
    before = s.document.tokens(); service = SurfaceRemesh(s)
    assert service.preflight([pid], face_ids_by_part={pid: [0]})['blocked']
    candidate = service.prepare(np.vstack([points, [.5, .5, 0.]]), [replacement(part, pid)], length_unit='mm')
    assert not candidate.admissible
    with pytest.raises(PrepError): service.commit(candidate)
    assert s.document.tokens() == before
