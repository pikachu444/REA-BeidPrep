"""Failure selection is read-only and bound to the displayed exact CAD body."""

import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from caelab_prep.application import PrepSession
from caelab_prep.application.feature_archives import store_feature
from caelab_prep.reconstruction.cad.archive import load_document
from caelab_prep.reconstruction.cad_mesh_job import source_digest
from caelab_prep.reconstruction.cad_meshing import CadMeshingError
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_cad_document import CadDocumentDialog
from caelab_prep.ui import reconstruction_cad_mesh as ui
from test_cad_mesh_failures import diagnostic


@pytest.fixture
def failure_dialog(tmp_path, qt_widgets):
    # Deliberately non-CAD bytes: this fixture tests ownership/UI only. The
    # actual OCCT failure and face-map integration run in test_cad_mesh_failures.
    raw = b'exact archived CAD identity fixture'
    source = tmp_path / 'body.brep'
    source.write_bytes(raw)
    session = PrepSession()
    session.new_document('Failed face selection', {'mass': 'Mg', 'length': 'mm', 'time': 's'})
    body = {'uid': 'same-body', 'name': 'Body', 'brep': 'body.brep',
            'provenance': 'imported', 'metadata': {'units': 'mm'},
            'topology': {'face_count': 10, 'solid_count': 0}}
    store_feature(session, 'cad-document',
                  {'schema': 1, 'bodies': [body], 'parts': {}, 'properties': {}, 'subsets': {}},
                  {'body.brep': raw})
    host = MainWindow(session=session, enable_viewport=False)
    cad = CadDocumentDialog(host, enable_preview=False)
    host.reconstruction_cad_document_dialog = cad
    dialog = ui.CadMeshingDialog(host, source=source, cad_uid='same-body', enable_preview=False)
    details = diagnostic()
    details.update(source_path=str(source), source_sha256=source_digest(source))
    return host, cad, dialog, CadMeshingError(details), source


def test_actual_generate_failure_signal_and_select_button_keep_document(failure_dialog, monkeypatch):
    host, cad, dialog, failure, source = failure_dialog
    before = host.session.document.tokens()
    original = load_document(host.session)
    def fail(*args, **kwargs):
        raise failure
    monkeypatch.setattr(ui, 'mesh_cad', fail)
    QTest.mouseClick(dialog.generate, Qt.LeftButton)
    deadline = time.monotonic() + 5
    while dialog.task is not None and time.monotonic() < deadline:
        QTest.qWait(10)
    assert dialog.task is None
    assert dialog.generation_state == 'failed'
    assert dialog.mesh is None and not dialog.adopt_button.isEnabled()
    assert '3 (zero-based)' in dialog.status.text()
    assert str(source) in dialog.status.text()
    assert dialog._failure_details['failed_face_ids'] == [3]
    QTest.mouseClick(dialog.failure_select, Qt.LeftButton)
    assert cad.face_selection.ids == [3]  # Never the native face 2 or requested-order face 8.
    assert 'no location preview is available' in dialog.status.text()
    assert dialog.faces.text() == ''  # Inspection must not silently narrow the next mesh request.
    assert load_document(host.session) == original
    assert host.session.document.tokens() == before


@pytest.mark.parametrize('change', ['unloaded', 'different_body', 'source_changed', 'source_missing', 'archive_changed'])
def test_stale_or_other_cad_never_changes_selection(failure_dialog, change):
    host, cad, dialog, failure, source = failure_dialog
    dialog._show_failure(failure)
    cad.face_selection.select([1])
    if change == 'unloaded':
        host.reconstruction_cad_document_dialog = None
    elif change == 'different_body':
        cad.face_selection.key = ('other-body', failure.diagnostics['source_sha256'])
    elif change == 'source_changed':
        source.write_bytes(b'changed source')
    elif change == 'source_missing':
        source.unlink()
    else:
        snapshot = load_document(host.session)
        snapshot['files']['body.brep'] = b'changed archive'
        store_feature(host.session, 'cad-document', snapshot['data'], snapshot['files'])
    before = host.session.document.tokens()
    QTest.mouseClick(dialog.failure_select, Qt.LeftButton)
    assert cad.face_selection.ids == [1]
    assert 'selection unchanged' in dialog.status.text()
    assert host.session.document.tokens() == before


def test_changing_input_clears_failed_face_action(failure_dialog):
    _, _, dialog, failure, _ = failure_dialog
    dialog._show_failure(failure)
    dialog.source.setText('different.step')
    assert dialog._failure_details is None and dialog.failure_select.isHidden()


def test_cad_bounds_overlay_has_no_surface_and_replaces_or_removes_old_marker(failure_dialog):
    import vtk
    _, _, dialog, failure, _ = failure_dialog
    failure.diagnostics['failed_face_bounds'] = {'3': [[1., 2., 3.], [4., 6., 8.]]}
    dialog._show_failure(failure)
    renderer = vtk.vtkRenderer()
    class Target:pass
    target = Target()
    target.viewport=SimpleNamespace(_renderer=renderer, render=lambda: None)
    target._region_actors=[]
    assert dialog._show_failed_face_bounds(target)
    actor, kind = target._region_actors[0]
    actor.GetMapper().Update()
    assert kind == 'meshing_failure'
    assert actor.GetBounds() == pytest.approx([1, 4, 2, 6, 3, 8])
    assert actor.GetMapper().GetInput().GetNumberOfPolys() == 0
    assert actor.GetMapper().GetInput().GetNumberOfLines() == 12
    assert renderer.GetActiveCamera().GetFocalPoint() == pytest.approx([2.5, 4., 5.5])
    assert dialog._show_failed_face_bounds(target)
    assert len(target._region_actors) == renderer.GetActors().GetNumberOfItems() == 1
    for invalid in ({}, None, {'3': [[float('nan'), 2, 3], [4, 6, 8]]}):
        dialog._failure_details['failed_face_bounds'] = invalid
        assert not dialog._show_failed_face_bounds(target)
        assert target._region_actors == [] and renderer.GetActors().GetNumberOfItems() == 0


@pytest.mark.parametrize('change', ['source', 'controls', 'other_failure', 'close'])
def test_invalidated_failure_removes_owned_marker_only(failure_dialog, change):
    import vtk
    host, _, dialog, failure, _ = failure_dialog
    failure.diagnostics['failed_face_bounds'] = {'3': [[1., 2., 3.], [4., 6., 8.]]}
    dialog._show_failure(failure)
    class Target:pass
    target=Target();renderer=vtk.vtkRenderer()
    target.viewport=SimpleNamespace(_renderer=renderer,render=lambda:None)
    other=vtk.vtkActor();renderer.AddActor(other)
    target._region_actors=[(other,'source')]
    assert dialog._show_failed_face_bounds(target)
    before=host.session.document.tokens()
    if change=='source':dialog.source.setText('another.step')
    elif change=='controls':dialog.size.setValue(4.)
    elif change=='other_failure':dialog._show_failure('Other native error')
    else:dialog.close()
    assert target._region_actors==[(other,'source')]
    assert renderer.GetActors().GetNumberOfItems()==1 and renderer.HasViewProp(other)
    assert dialog._failure_location is None
    assert host.session.document.tokens()==before


@pytest.mark.parametrize('failure_mode', ['reported', 'exception'])
def test_failed_render_does_not_report_a_located_face_or_retain_marker(failure_dialog, failure_mode):
    import vtk
    _, _, dialog, failure, _ = failure_dialog
    failure.diagnostics['failed_face_bounds']={'3':[[1.,2.,3.],[4.,6.,8.]]}
    dialog._show_failure(failure)
    class Target:pass
    target=Target();target._region_actors=[]
    target.viewport=SimpleNamespace(_renderer=vtk.vtkRenderer(),_render_failed=False)
    def render():
        if failure_mode=='exception':raise RuntimeError('No graphics context')
        target.viewport._render_failed=True
    target.viewport.render=render
    assert not dialog._show_failed_face_bounds(target)
    assert target._region_actors==[] and target.viewport._renderer.GetActors().GetNumberOfItems()==0
    assert dialog._failure_location is None
