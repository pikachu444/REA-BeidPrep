"""Actual small VTK lifetime checks; CAD assets are opaque archive fixtures."""
from copy import deepcopy
import gc
import weakref

import pytest

from caelab_prep.ui import reconstruction_cad_mesh as ui
from test_cad_mesh_archive import candidate, legacy_package
from test_cad_mesh_archive_ui import host_window, wait_for_task


def loaded_dialog(tmp_path, qt_widgets, dimension):
    mesh = candidate(tmp_path, dimension)
    package = legacy_package(tmp_path / 'package', mesh)
    host = host_window(dimension)
    dialog = ui.CadMeshingDialog(host, enable_preview=True)
    dialog.show()
    dialog.open_saved_mesh(package)
    wait_for_task(dialog)
    assert dialog.mesh is not None and dialog.adopt_button.isEnabled(), dialog.status.text()
    assert dialog.viewport._grid.GetNumberOfCells() == (1 if dimension == 3 else 2)
    assert not dialog.viewport._render_failed
    return host, dialog


@pytest.mark.parametrize('dimension', [2, 3])
def test_adoption_releases_candidate_projection_then_shares_native_projection(tmp_path, qt_widgets, monkeypatch, dimension):
    host, dialog = loaded_dialog(tmp_path, qt_widgets, dimension)
    original = dialog.mesh
    original_arrays = {name: getattr(original, name).copy() for name in ('points', 'triangles', 'quads', 'tetrahedra')}
    before = host.session.document.tokens()
    publish = ui.adopt_generated_parts
    checked = []

    def check_release(*args, **kwargs):
        assert dialog.mesh is original
        assert len(dialog.viewport._cells) == 0
        assert dialog.viewport._grid.GetNumberOfCells() == 0
        assert not dialog.viewport._element_index
        checked.append(True)
        return publish(*args, **kwargs)

    monkeypatch.setattr(ui, 'adopt_generated_parts', check_release)
    result = dialog.adopt()
    assert result and checked, dialog.status.text()
    assert dialog.mesh is None and not dialog._parts
    assert dialog.viewport._cells is host.session.mesh_view()['cells']
    assert dialog.viewport._grid.GetNumberOfCells() == (1 if dimension == 3 else 2)
    assert not dialog.viewport._render_failed
    import numpy as np
    for name, value in original_arrays.items():
        np.testing.assert_array_equal(getattr(original, name), value)
    after = host.session.document.tokens()
    host.session.undo()
    assert host.session.document.tokens() == before
    host.session.redo()
    assert host.session.document.tokens() == after
    dialog.close()


@pytest.mark.parametrize('dimension', [2, 3])
def test_failed_adoption_restores_actual_preview_camera_selection_and_candidate(tmp_path, qt_widgets, monkeypatch, dimension):
    host, dialog = loaded_dialog(tmp_path, qt_widgets, dimension)
    original = dialog.mesh
    before = host.session.document.tokens()
    viewport = dialog.viewport
    camera = viewport._renderer.GetActiveCamera()
    camera.SetPosition(4., 3., 9.)
    camera.SetFocalPoint(.2, .3, .4)
    camera.SetParallelScale(3.)
    selection = {'kind': 'element', 'ids': [1], **viewport._projection_stamp}
    viewport.set_selection(selection)
    cells = deepcopy(viewport._cells)
    node_ids = list(viewport._node_ids)
    expected_camera = (camera.GetPosition(), camera.GetFocalPoint(), camera.GetParallelScale())
    choices = [[dialog.regions.cellWidget(row, column).currentData() for column in (2, 3)]
               for row in range(dialog.regions.rowCount())]
    def fail(*args, **kwargs):
        assert viewport._grid.GetNumberOfCells() == 0 and not viewport._cells
        raise ValueError('Publication refused before modifying the document')
    monkeypatch.setattr(ui, 'adopt_generated_parts', fail)
    assert dialog.adopt() is None
    assert 'Publication refused' in dialog.status.text()
    assert dialog.mesh is original and dialog.adopt_button.isEnabled()
    assert host.session.document.tokens() == before
    assert viewport._cells == cells and list(viewport._node_ids) == node_ids
    assert viewport._selection['kind'] == 'element' and viewport._selection['ids'] == [1]
    assert (camera.GetPosition(), camera.GetFocalPoint(), camera.GetParallelScale()) == expected_camera
    assert [[dialog.regions.cellWidget(row, column).currentData() for column in (2, 3)]
            for row in range(dialog.regions.rowCount())] == choices
    assert not viewport._render_failed
    dialog.close()


def test_restore_render_failure_locks_retained_candidate(tmp_path, qt_widgets, monkeypatch):
    host, dialog = loaded_dialog(tmp_path, qt_widgets, 3)
    original = dialog.mesh
    before = host.session.document.tokens()
    def fail(*args, **kwargs):
        raise ValueError('Refused')
    monkeypatch.setattr(ui, 'adopt_generated_parts', fail)
    monkeypatch.setattr(dialog, '_display', fail)
    assert dialog.adopt() is None
    assert dialog.mesh is original and host.session.document.tokens() == before
    assert not dialog.adopt_button.isEnabled() and 'Preview restoration failed' in dialog.status.text()
    assert dialog.adopt() is None
    assert host.session.document.tokens() == before
    dialog.close()


def test_display_error_after_commit_does_not_report_failed_adoption(tmp_path, qt_widgets, monkeypatch):
    host, dialog = loaded_dialog(tmp_path, qt_widgets, 3)
    before = host.session.document.tokens()
    observed = []
    dialog.adopted.connect(observed.append)
    def fail(*args, **kwargs):
        raise RuntimeError('Display unavailable')
    monkeypatch.setattr(host, 'refresh_document', fail)
    result = dialog.adopt()
    assert result and observed == [result]
    assert dialog.mesh is None and not dialog.adopt_button.isEnabled()
    assert 'Mesh adopted; display refresh failed' in dialog.status.text()
    assert host.session.describe()['element_count'] == 1
    host.session.undo()
    assert host.session.document.tokens() == before
    dialog.close()


def test_completed_worker_does_not_retain_closed_menu_dialog_or_vtk_mesh(tmp_path, qt_widgets):
    from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
    from shiboken6 import isValid
    mesh = candidate(tmp_path)
    package = legacy_package(tmp_path / 'package', mesh)
    host = host_window(3)
    # The exact menu owner creates the dialog, clears its pointer on finished,
    # and schedules deleteLater. Do not replace that ownership with a test host.
    host.reconstruction_cad_meshing_action.trigger()
    dialog = host.reconstruction_cad_mesh_dialog
    dialog.open_saved_mesh(package)
    task_ref = weakref.ref(dialog.task)
    wait_for_task(dialog)
    dialog_ref, viewport_ref = weakref.ref(dialog), weakref.ref(dialog.viewport)
    grid_ref = weakref.ref(dialog.viewport._grid)
    assert dialog.adopt(), dialog.status.text()
    dialog.close()
    assert host.reconstruction_cad_mesh_dialog is None
    del dialog
    loop = QEventLoop()
    QTimer.singleShot(0, loop.quit)
    loop.exec()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    # NativeDialog deliberately keeps Python owners until the event following
    # Qt's child destruction, protecting against destructor reentrancy.
    QTimer.singleShot(0, loop.quit)
    loop.exec()
    gc.collect()
    assert task_ref() is None, 'The completed Qt signal must release its task/dialog closure.'
    assert dialog_ref() is None and viewport_ref() is None and grid_ref() is None
    assert not any(isinstance(child, ui.CadMeshingDialog) and isValid(child) for child in host.children())
