"""Independent native-dialog transaction checks; mesher output is controlled.

These tiny tests isolate native source/face identity and replacement review.
They do not assert Netgen geometric fidelity, which has separate real-worker tests.
"""
from types import SimpleNamespace
import threading
import time

import numpy as np
import pytest

from caelab_prep.reconstruction.cad_bindings import model_bindings
from caelab_prep.reconstruction.cad_meshing import CadMesh
from test_cad_mesh_ancestry import fixture, status


def dialog_fixture(tmp_path, qt_widgets, monkeypatch, *, subset, new_face=False):
    from PySide6.QtWidgets import QWidget
    from caelab_prep.ui import reconstruction_cad_mesh as ui

    session, digest, points, part, result = fixture(tmp_path)
    faces = [0] if subset else [0, 1]
    triangles = np.array(part['blocks']['triangle'], dtype=np.int64)
    quads = np.array(part['blocks']['quad'], dtype=np.int64)
    if subset:
        points = np.vstack([points, [.5, .5, 0]])
        triangles = np.array([[0, 1, 6], [1, 2, 6], [2, 3, 6], [3, 0, 6]])
        quads = np.empty((0, 4), np.int64)
    if new_face:
        assert not subset
        faces = [0, 1, 2]
        points = np.vstack([points, [3., 0, 0], [3., 1, 0]])
        quads = np.vstack([quads, [4, 6, 7, 5]])
    report = {'dimension': 2, 'source_path': part['cad_binding']['shape_path'],
        'source_sha256': digest, 'coordinate_unit': 'mm', 'selected_face_ids': faces,
        'cad_face_bodies': [['shell:0'], ['shell:0'], ['shell:0']], 'cad_face_areas': [1., 1., 1.],
        'mesh_area': float(len(faces))}
    mesh = CadMesh(points, triangles, np.zeros(len(triangles), np.int64),
        np.empty((0, 4), np.int64), np.empty(0, np.int64), np.empty((0, 2), np.int64),
        report, quads=quads, quad_face_ids=np.arange(1, len(quads) + 1, dtype=np.int64))
    calls = []
    def mesher(source, **options):
        calls.append((source, options))
        return mesh
    monkeypatch.setattr(ui, 'mesh_cad', mesher)
    host = QWidget()
    host.session = session
    host.file_edits = SimpleNamespace(has_draft=lambda: False)
    host.modeling = SimpleNamespace(active=False)
    host.refresh_document = lambda **kwargs: None
    dialog = ui.CadMeshingDialog(host, source=report['source_path'], enable_preview=False)
    if subset:
        dialog.faces.setText('0')
    return session, digest, result, dialog, calls


def wait_for_mesh(dialog, application):
    deadline = time.monotonic() + 5
    while dialog.task is not None and time.monotonic() < deadline:
        application.processEvents()
        time.sleep(.001)
    assert dialog.task is None, 'Tiny controlled worker did not deliver its result'
    assert dialog.mesh is not None, dialog.status.text()


@pytest.mark.parametrize('subset', [False, True])
def test_global_dialog_replacement_preserves_unique_archived_cad_identity(tmp_path, qt_widgets, monkeypatch, subset):
    session, digest, result, dialog, calls = dialog_fixture(tmp_path, qt_widgets, monkeypatch, subset=subset)
    before = session.document.tokens()
    dialog.start()
    assert dialog._pending_replacement is not None and dialog.task is None
    assert not calls and session.document.tokens() == before
    dialog.replace_confirm.click()
    wait_for_mesh(dialog, qt_widgets)
    assert len(calls) == 1
    assert dialog.regions.cellWidget(0, 4).currentData() == result['parts'][0]['part_id']
    adopted = dialog.adopt()
    assert adopted is not None, dialog.status.text()
    assert {binding.get('cad_uid') for binding in model_bindings(session)} == {'cad-body'}
    assert status(session, digest)['complete'] == (0, 1)
    session.undo()
    assert session.document.tokens() == before


def test_replacement_cancel_and_stale_confirmation_do_not_start_worker(tmp_path, qt_widgets, monkeypatch):
    session, _, _, dialog, calls = dialog_fixture(tmp_path, qt_widgets, monkeypatch, subset=True)
    before = session.document.tokens()
    dialog.start()
    original = dialog._pending_replacement['signature']
    dialog.replace_cancel.click()
    assert dialog._pending_replacement is None and dialog.task is None
    assert not calls and session.document.tokens() == before
    dialog.start()
    session.create_material('Concurrent material', 1e-6, 1000, .3)
    changed = session.document.tokens()
    dialog.replace_confirm.click()
    assert dialog.task is None and not calls
    assert dialog._pending_replacement is not None
    assert dialog._pending_replacement['signature'] != original
    assert session.document.tokens() == changed


@pytest.mark.parametrize('action', ['cancel', 'close'])
def test_finished_signal_cannot_publish_or_release_live_native_worker(tmp_path, qt_widgets, monkeypatch, action):
    from caelab_prep.ui import reconstruction_cad_mesh as ui

    session, _, _, dialog, _ = dialog_fixture(tmp_path, qt_widgets, monkeypatch, subset=True)
    before = session.document.tokens()
    tail = threading.Event()
    release = threading.Event()
    class TailTask(ui._MeshTask):
        def run(self):
            try:
                self.signals.finished.emit(ui.mesh_cad(self.source, **self.options), None)
                tail.set()
                assert release.wait(5), 'Test did not release the native worker tail'
            finally:
                self.completed.set()
    monkeypatch.setattr(ui, '_MeshTask', TailTask)
    finished = []
    dialog.finished.connect(finished.append)
    dialog.start()
    dialog.replace_confirm.click()
    task = dialog.task
    try:
        deadline = time.monotonic() + 5
        while not tail.is_set() and time.monotonic() < deadline:
            qt_widgets.processEvents()
            time.sleep(.001)
        assert tail.is_set()
        qt_widgets.processEvents()
        assert dialog.task is task and not task.completed.is_set()
        assert dialog.mesh is None and not dialog.generate.isEnabled()
        if action == 'close':
            dialog.close()
        else:
            dialog.cancel.click()
        qt_widgets.processEvents()
        assert dialog.task is task and not finished
    finally:
        release.set()
    deadline = time.monotonic() + 5
    while (dialog.task is not None or (action == 'close' and not finished)) and time.monotonic() < deadline:
        qt_widgets.processEvents()
        time.sleep(.001)
    assert task.completed.is_set() and dialog.task is None
    assert dialog.mesh is None and session.document.tokens() == before
    assert len(finished) == (1 if action == 'close' else 0)


@pytest.mark.parametrize('cad_uid', [None, 'unrelated-cad-body'])
def test_full_native_replacement_cannot_drop_or_switch_cad_body(tmp_path, cad_uid):
    from copy import deepcopy
    from caelab_prep.cae_core import PrepError
    from caelab_prep.reconstruction.surface_session import SurfaceRemesh

    session, _, points, part, result = fixture(tmp_path)
    row = deepcopy(part)
    row['part_id'] = result['parts'][0]['part_id']
    if cad_uid is None:
        row['cad_binding'].pop('cad_uid')
    else:
        row['cad_binding']['cad_uid'] = cad_uid
    before = session.document.tokens()
    service = SurfaceRemesh(session)
    candidate = service.prepare(points, [row], length_unit='mm')
    assert not candidate.admissible
    with pytest.raises(PrepError):
        service.commit(candidate)
    assert session.document.tokens() == before


def test_confirmed_replacement_and_unmeshed_faces_adopt_in_one_native_transaction(tmp_path, qt_widgets, monkeypatch):
    session, digest, result, dialog, calls = dialog_fixture(tmp_path, qt_widgets, monkeypatch,
        subset=False, new_face=True)
    existing_pid = result['parts'][0]['part_id']
    existing_card = session._native_matches('PART', existing_pid)[0]['id']
    original_part = session.card_text(existing_card)
    before = session.document.tokens()
    revision = session.document.revision
    dialog.start()
    assert dialog._pending_replacement is not None and not calls
    dialog.replace_confirm.click()
    wait_for_mesh(dialog, qt_widgets)
    assert dialog.regions.rowCount() == 2
    adopted = dialog.adopt()
    assert adopted is not None, dialog.status.text()
    assert session.document.revision == revision + 1
    assert len(adopted['parts']) == 2
    assert session.card_text(existing_card) == original_part
    bindings = model_bindings(session)
    assert {binding.get('cad_uid') for binding in bindings} == {'cad-body'}
    assert {tuple(binding['face_ids']) for binding in bindings} == {(0, 1), (2,)}
    assert status(session, digest)['complete'] == (0, 1, 2)
    new_pid = next(binding['native_part_id'] for binding in bindings if binding['native_part_id'] != existing_pid)
    cells = session.mesh_view()['cells']
    old_nodes = {node for cell in cells if cell['part_id'] == existing_pid for node in cell['nodes']}
    new_nodes = {node for cell in cells if cell['part_id'] == new_pid for node in cell['nodes']}
    assert len(old_nodes & new_nodes) == 2
    after = session.document.tokens()
    session.undo()
    assert session.document.tokens() == before
    session.redo()
    assert session.document.tokens() == after
