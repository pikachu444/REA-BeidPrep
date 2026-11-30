import time
from collections import Counter

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.cad_bindings import model_bindings
from caelab_prep.reconstruction.cad_mesh_ancestry import exact_part_face_map
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
from test_cad_meshing import cad_sources, opened_grid

pytestmark = pytest.mark.usefixtures('qt_widgets')


def wait_mesh(dialog):
    until = time.monotonic() + 30
    while dialog.task is not None and time.monotonic() < until:
        QApplication.processEvents(); time.sleep(.005)
    assert dialog.task is None and dialog.mesh is not None, dialog.status.text()


def cleanup(host, dialog):
    dialog.close(); host._allow_close = True; host.close(); QApplication.processEvents()


def test_reopened_real_cad_prompts_before_worker_cancel_preserves_then_replaces(cad_sources):
    host = MainWindow(enable_viewport=False); opened_grid(cad_sources / 'model')
    host.session.open_rad(cad_sources / 'model/model/morph_0000.rad')
    dialog = CadMeshingDialog(host, source=cad_sources / 'rectangle.step', enable_preview=False)
    dialog.size.setValue(2); dialog.start(); wait_mesh(dialog)
    result = dialog.adopt(); assert result, dialog.status.text()
    pid = result['parts'][0]['part_id']
    saved = cad_sources / 'mesh.caeprep'; host.session.save_project(saved)
    dialog.close(); host.session.open_project(saved); host.refresh_document(rebuild_viewport=False)
    dialog = CadMeshingDialog(host, source=cad_sources / 'rectangle.step', enable_preview=True)
    before = host.session.document.tokens()
    dialog.size.setValue(1); dialog.start()
    assert dialog.task is None and dialog.mesh is None and dialog._pending_replacement
    assert dialog._pending_replacement['parts'] == {pid: [0]}
    dialog.replace_cancel.click()
    assert dialog.task is None and dialog._pending_replacement is None and host.session.document.tokens() == before
    dialog.start(); dialog.replace_confirm.click(); wait_mesh(dialog)
    assert dialog.operation.currentData() == 'replace'
    replaced = dialog.adopt(); assert replaced, dialog.status.text()
    assert replaced['parts'][0]['part_id'] == pid
    assert len(model_bindings(host.session)) == 1
    host.session.undo(); assert host.session.document.tokens() == before
    cleanup(host, dialog)


def test_real_one_face_subset_retains_other_source_faces_and_native_card_ids(cad_sources):
    host = MainWindow(enable_viewport=False); opened_grid(cad_sources / 'model')
    host.session.open_rad(cad_sources / 'model/model/morph_0000.rad')
    dialog = CadMeshingDialog(host, source=cad_sources / 'bodies.step', enable_preview=True)
    dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData('quad-dom'))
    dialog.size.setValue(.8); dialog.start(); wait_mesh(dialog)
    added = dialog.adopt(); assert added, dialog.status.text()
    bindings = model_bindings(host.session); chosen = bindings[0]
    pid = chosen['native_part_id']; face = chosen['face_ids'][0]
    old_map = exact_part_face_map(host.session, chosen)
    retained = [row['cell'] for row in old_map.values() if row['face_id'] != face]
    other = [cell for cell in host.session.mesh_view(mutable=True)['cells'] if cell['part_id'] != pid]
    before = host.session.document.tokens()
    dialog.faces.setText(str(face)); dialog.start()
    assert dialog._pending_replacement['parts'] == {pid: [face]} and dialog.task is None
    dialog.replace_confirm.click(); wait_mesh(dialog)
    assert len(dialog._parts) == 1 and dialog.regions.cellWidget(0, 4).currentData() == pid
    result = dialog.adopt(); assert result, dialog.status.text()
    after = host.session.mesh_view(mutable=True)['cells']
    lookup={(cell['resource_id'],cell['formulation'],cell['id']):cell for cell in after}
    for cell in retained + other:
        current=lookup[(cell['resource_id'],cell['formulation'],cell['id'])]
        assert current==cell, (cell,current)
    current = next(value for value in model_bindings(host.session) if value['native_part_id'] == pid)
    assert current['face_ids'] == chosen['face_ids']
    assert {value['face_id'] for value in exact_part_face_map(host.session, current).values()} == set(chosen['face_ids'])
    host.session.undo(); assert host.session.document.tokens() == before
    cleanup(host, dialog)


@pytest.mark.parametrize('mode', ['tri-only', 'quad-dom'])
@pytest.mark.parametrize('model_unit', ['mm', 'm'])
@pytest.mark.parametrize('missing', [False, True])
def test_real_curved_subset_refines_interior_and_preserves_old_circle_partitions(cad_sources, mode, model_unit, missing):
    host = MainWindow(enable_viewport=False); opened_grid(cad_sources / 'model')
    model = cad_sources / 'model/model/morph_0000.rad'
    if model_unit == 'm':model.write_bytes(model.read_bytes().replace(b'                  mm', b'                   m'))
    host.session.open_rad(model)
    dialog = CadMeshingDialog(host, source=cad_sources / 'cylinder.step', enable_preview=False)
    dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData(mode))
    dialog.size.setValue(2.2); dialog.start(); wait_mesh(dialog)
    curved = int(np.argmax(dialog.mesh.report['cad_face_areas']))
    added = dialog.adopt(); assert added, dialog.status.text()
    pid = added['parts'][0]['part_id']
    binding = next(value for value in model_bindings(host.session) if value['native_part_id'] == pid)
    old_map = exact_part_face_map(host.session, binding)
    edges = Counter()
    for row in old_map.values():
        nodes = row['cell']['nodes']
        edges.update(tuple(sorted((nodes[i], nodes[(i + 1) % len(nodes)]))) for i in range(len(nodes)))
    assert set(edges.values()) == {2}, 'The original closed CAD skin must share both circular interfaces.'
    retained = [row['cell'] for row in old_map.values() if row['face_id'] != curved]
    old_count = sum(row['face_id'] == curved for row in old_map.values())
    boundary_nodes = {node for cell in retained for node in cell['nodes']} & {
        node for row in old_map.values() if row['face_id'] == curved for node in row['cell']['nodes']}
    old_view = host.session.mesh_view(mutable=True)
    positions = dict(zip(old_view['node_ids'], old_view['points']))
    if missing:
        from caelab_prep.reconstruction.shell_session import ShellEdit
        service = ShellEdit(host.session)
        candidate = service.prepare_delete([row['cell']['id'] for row in old_map.values() if row['face_id'] == curved], delete_orphans=True)
        assert candidate.admissible, candidate.blocked
        service.commit(candidate)
        assert not any(row['face_id'] == curved for row in exact_part_face_map(host.session, binding).values())
    path = cad_sources / 'curved.caeprep'; host.session.save_project(path)
    dialog.close(); host.session.open_project(path); host.refresh_document(rebuild_viewport=False)
    before = host.session.document.tokens()
    dialog = CadMeshingDialog(host, source=cad_sources / 'cylinder.step', enable_preview=False)
    dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData(mode))
    dialog.faces.setText(str(curved)); dialog.size.setValue(1.1); dialog.start()
    assert dialog.task is None and dialog._pending_replacement['boundary']['segments']
    if missing:
        assert dialog._pending_replacement['check']['element_count'] == 0
        assert dialog.replace_confirm.text() == 'Mesh missing faces'
    dialog.replace_confirm.click(); wait_mesh(dialog)
    assert len(dialog.mesh.report['preserved_edge_partitions']) == 2
    replaced = dialog.adopt(); assert replaced, dialog.status.text()
    current = exact_part_face_map(host.session, binding)
    assert sum(row['face_id'] == curved for row in current.values()) > old_count
    assert all(cell in host.session.mesh_view(mutable=True)['cells'] for cell in retained)
    new_view = host.session.mesh_view(mutable=True)
    new_positions = dict(zip(new_view['node_ids'], new_view['points']))
    for node in boundary_nodes: assert new_positions[node] == positions[node]
    assert set(replaced['retained_seam_node_ids']) == boundary_nodes
    host.session.undo(); assert host.session.document.tokens() == before
    cleanup(host, dialog)


@pytest.mark.parametrize('mode', ['tri-only', 'quad-dom'])
def test_real_all_empty_cad_parts_restore_same_assignments_after_reopen(cad_sources, mode):
    from caelab_prep.reconstruction.shell_session import ShellEdit
    host = MainWindow(enable_viewport=False); opened_grid(cad_sources / 'model')
    host.session.open_rad(cad_sources / 'model/model/morph_0000.rad')
    dialog = CadMeshingDialog(host, source=cad_sources / 'bodies.step', enable_preview=False)
    dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData(mode))
    dialog.size.setValue(.9); dialog.start(); wait_mesh(dialog)
    added = dialog.adopt(); assert added, dialog.status.text()
    pids = {row['part_id'] for row in added['parts']}; assert len(pids) == 2
    cards = {pid:host.session._native_matches('PART', pid)[0]['id'] for pid in pids}
    assignments = {pid:host.session.card_text(card) for pid, card in cards.items()}
    bindings = model_bindings(host.session)
    old = host.session.mesh_view(mutable=True)['cells']
    keep = [cell for cell in old if cell['part_id'] not in pids]
    service = ShellEdit(host.session)
    candidate = service.prepare_delete([cell['id'] for cell in old if cell['part_id'] in pids], delete_orphans=True)
    assert candidate.admissible, candidate.blocked
    service.commit(candidate)
    assert not any(cell['part_id'] in pids for cell in host.session.mesh_view()['cells'])
    path = cad_sources / 'empty-parts.caeprep'; host.session.save_project(path)
    dialog.close(); host.session.open_project(path); host.refresh_document(rebuild_viewport=False)
    before = host.session.document.tokens()
    dialog = CadMeshingDialog(host, source=cad_sources / 'bodies.step', enable_preview=False)
    dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData(mode));dialog.size.setValue(.6)
    dialog.start(); assert dialog.task is None and set(dialog._pending_replacement['parts']) == pids
    assert dialog._pending_replacement['check']['element_count'] == 0
    dialog.replace_cancel.click(); assert host.session.document.tokens() == before and dialog.task is None
    dialog.start(); dialog.replace_confirm.click(); wait_mesh(dialog)
    restored = dialog.adopt(); assert restored, dialog.status.text()
    assert {row['part_id'] for row in restored['parts']} == pids
    assert {row['native_part_id'] for row in model_bindings(host.session)} == pids
    for pid, card in cards.items():assert host.session.card_text(card) == assignments[pid]
    assert all(cell in host.session.mesh_view(mutable=True)['cells'] for cell in keep)
    for binding in bindings:
        assert {row['face_id'] for row in exact_part_face_map(host.session, binding).values()} == set(binding['face_ids'])
    host.session.undo(); assert host.session.document.tokens() == before
    cleanup(host, dialog)
