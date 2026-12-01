"""Normal file-picker recovery and candidate lifetime, without recomputing a mesh."""
from functools import partial
import json
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Event, get_ident
import time

import numpy as np
import pytest
from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog

from caelab_prep.application import PrepSession
from caelab_prep.application.feature_archives import load_feature
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.cad_mesh_archive import ARRAYS, CadMeshArchive
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui import reconstruction_cad_mesh as ui
from test_cad_mesh_archive import candidate, legacy_package


def host_window(dimension):
    session = PrepSession()
    session.new_document('Saved CAD mesh recovery', {'mass': 'Mg', 'length': 'mm', 'time': 's'})
    session.create_material('Steel', 7.8e-9, 210000, .3)
    if dimension == 3:
        session.create_solid_property('Solid')
    else:
        session.create_shell_property('Shell', 1.)
    return MainWindow(session=session, enable_viewport=False)


def wait_for_task(dialog):
    deadline = time.monotonic() + 10
    while dialog.task is not None and time.monotonic() < deadline:
        QTest.qWait(10)
    assert dialog.task is None, dialog.status.text()


def open_with_picker(host, path, app):
    host.reconstruction_cad_meshing_action.trigger()
    app.processEvents()
    dialog = host.reconstruction_cad_mesh_dialog
    accepted = []
    watchdog = QTimer()
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(lambda: app.activeModalWidget().reject() if app.activeModalWidget() else None)
    def select():
        picker = app.activeModalWidget()
        if not isinstance(picker, QFileDialog):
            QTimer.singleShot(10, select)
            return
        picker.setDirectory(str(path.parent))
        picker.selectFile(str(path))
        picker.accept()
        accepted.append(True)
    watchdog.start(5000)
    QTimer.singleShot(10, select)
    QTest.mouseClick(dialog.open_button, Qt.MouseButton.LeftButton)
    watchdog.stop()
    assert accepted, 'The actual QFileDialog must accept the saved report file.'
    wait_for_task(dialog)
    assert dialog.mesh is not None, dialog.status.text()
    return dialog


@pytest.mark.parametrize('dimension', [2, 3])
def test_menu_file_picker_relocated_candidate_adopt_history_save_fresh_process(tmp_path, qt_widgets, monkeypatch, dimension):
    mesh = candidate(tmp_path, dimension)
    package = legacy_package(tmp_path / 'old-package', mesh)
    Path(mesh.report['source_path']).unlink()
    moved = tmp_path / 'relocated-package'
    package.rename(moved)
    # Real production action/button/file dialog/worker. VTK rendering is covered
    # by the separate large-CAD run; this test isolates file and native lifetime.
    monkeypatch.setattr(ui, 'CadMeshingDialog', partial(ui.CadMeshingDialog, enable_preview=False))
    monkeypatch.setattr(ui, 'mesh_cad', lambda *a, **kw: pytest.fail('Recovery must not regenerate the mesh.'))
    previous = qt_widgets.testAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
    qt_widgets.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
    host = host_window(dimension)
    host.show()
    before = host.session.document.tokens()
    try:
        dialog = open_with_picker(host, moved / 'report.json', qt_widgets)
        assert dialog._candidate_options is None
        assert 'not recorded' in dialog.status.text()
        assert dialog.regions.rowCount() == (1 if dimension == 3 else 2)
        assert dialog.source.text() == str(moved / 'source.brep')
        for name in ARRAYS:
            np.testing.assert_array_equal(getattr(dialog.mesh, name), getattr(mesh, name))
        result = dialog.adopt()
        assert result, dialog.status.text()
        assert host.session.describe()['element_count'] == (1 if dimension == 3 else 2)
        after = host.session.document.tokens()
        feature = load_feature(host.session, 'cad-mesh-sources')
        assert not feature['data'].get('recipes'), 'Unknown generation options must not become GUI defaults in history.'
        assert feature['files']
        host.session.undo()
        assert host.session.document.tokens() == before
        host.session.redo()
        assert host.session.document.tokens() == after
        project = tmp_path / 'saved.caeprep'
        host.session.save_project(project)
        shutil.rmtree(moved)
        script = '''import json, sys
from pathlib import Path
from caelab_prep.application import PrepSession
from caelab_prep.application.feature_archives import load_feature
from caelab_prep.reconstruction.cad_bindings import model_bindings
s=PrepSession();s.open_project(sys.argv[1])
bindings=model_bindings(s)
assert bindings and all(Path(b['shape_path']).is_file() for b in bindings)
assert all(s._protected(Path(b['shape_path'])) for b in bindings)
assert s._protected(Path(sys.argv[3])) and s._protected(Path(sys.argv[4]))
assert not load_feature(s,'cad-mesh-sources')['data'].get('recipes')
s.export_rad(sys.argv[2])
r=PrepSession();r.open_rad(sys.argv[2])
assert r.describe()['element_count']==s.describe()['element_count']
print(json.dumps({'count':s.describe()['element_count'],'bodies':[b['body_id'] for b in bindings], 'types':[c['type'] for c in r.mesh_view()['cells']]}))
'''
        target = tmp_path / 'export/recovered_0000.rad'
        process = subprocess.run([sys.executable, '-c', script, str(project), str(target),
                                  mesh.report['source_path'], str(moved / 'source.brep')],
                                 capture_output=True, text=True, timeout=30)
        assert process.returncode == 0, process.stdout + process.stderr
        output = json.loads(process.stdout)
        assert output['bodies'] == (['solid:0'] if dimension == 3 else ['face:0', 'face:1'])
        assert sorted(output['types']) == (['tetra'] if dimension == 3 else ['quad', 'triangle'])
        if dimension == 2:
            native = '\n'.join(path.read_text() for path in target.parent.glob('*') if path.is_file())
            assert '.75' in native and '1.25' in native
        dialog.close()
    finally:
        qt_widgets.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, previous)


def test_failed_open_keeps_previous_candidate_and_assignments(tmp_path, qt_widgets):
    mesh = candidate(tmp_path)
    package = legacy_package(tmp_path / 'package', mesh)
    host = host_window(3)
    dialog = ui.CadMeshingDialog(host, enable_preview=False)
    dialog.open_saved_mesh(package)
    wait_for_task(dialog)
    retained = dialog.mesh
    before = host.session.document.tokens()
    (package / 'source.brep').write_text('changed source')
    dialog.open_saved_mesh(package)
    wait_for_task(dialog)
    assert 'source hash' in dialog.status.text()
    assert dialog.mesh is retained and dialog.regions.rowCount() == 1
    assert dialog.adopt_button.isEnabled()
    assert host.session.document.tokens() == before
    dialog.close()


def test_display_failure_restores_prior_candidate_controls_and_choices(tmp_path, qt_widgets, monkeypatch):
    mesh = candidate(tmp_path)
    package = legacy_package(tmp_path / 'package', mesh)
    host = host_window(3)
    second_mat = host.session.create_material('Other steel', 7.9e-9, 220000, .3)['card_id']
    dialog = ui.CadMeshingDialog(host, enable_preview=False)
    dialog.open_saved_mesh(package)
    wait_for_task(dialog)
    retained = dialog.mesh
    dialog.regions.cellWidget(0, 2).setCurrentIndex(dialog.regions.cellWidget(0, 2).findData(second_mat))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a, **kw: ('', ''))
    dialog.open_saved_mesh()
    assert dialog.mesh is retained and dialog.task is None
    def fail_new_preview():
        if dialog.mesh is not retained:
            raise RuntimeError('Simulated new preview failure')
    monkeypatch.setattr(dialog, '_display', fail_new_preview)
    dialog.open_saved_mesh(package)
    wait_for_task(dialog)
    assert dialog.mesh is retained and dialog.adopt_button.isEnabled()
    assert dialog.source.text() == str(package / 'source.brep')
    assert dialog.regions.cellWidget(0, 2).currentData() == second_mat
    assert 'Simulated new preview failure' in dialog.status.text()
    dialog.close()


@pytest.mark.parametrize('change', ['cancel', 'document', 'controls', 'close'])
def test_open_respects_cancel_document_controls_and_close_lifetime(tmp_path, qt_widgets, monkeypatch, change):
    package = legacy_package(tmp_path / 'package', candidate(tmp_path))
    host = host_window(3)
    dialog = ui.CadMeshingDialog(host, enable_preview=False)
    dialog.show()
    dialog.open_saved_mesh(package)
    wait_for_task(dialog)
    retained = dialog.mesh
    release = Event(); entered = Event()
    real_load = CadMeshArchive.load
    worker_threads = []
    def held_load(path, cancel=None):
        worker_threads.append(get_ident())
        entered.set()
        assert release.wait(5)
        return real_load(path, cancel=cancel)
    monkeypatch.setattr(CadMeshArchive, 'load', held_load)
    dialog.open_saved_mesh(package)
    assert entered.wait(2)
    if change == 'cancel':
        dialog.cancel.click()
    elif change == 'document':
        host.session.create_material('New revision', 1., 2., .3)
    elif change == 'controls':
        dialog.size.setValue(3.)
    else:
        dialog.reject()
        assert not getattr(dialog, '_native_done_emitted', False)
    release.set()
    wait_for_task(dialog)
    assert worker_threads[0] != get_ident()
    if change == 'controls':
        assert dialog.mesh is None and not dialog.adopt_button.isEnabled()
    else:
        assert dialog.mesh is retained
    if change == 'document':
        assert not dialog.adopt_button.isEnabled() and 'model changed' in dialog.status.text()
    if change == 'close':
        QTest.qWait(50)
        assert getattr(dialog, '_native_done_emitted', False)
    dialog.close()


def test_save_button_uses_generation_snapshot_and_worker_then_reopens(tmp_path, qt_widgets, monkeypatch):
    mesh = candidate(tmp_path)
    host = host_window(3)
    dialog = ui.CadMeshingDialog(host, source=mesh.report['source_path'], enable_preview=False)
    dialog.dimension.setCurrentIndex(dialog.dimension.findData(3))
    dialog.size.setValue(.375)
    monkeypatch.setattr(ui, 'mesh_cad', lambda *a, **kw: mesh)
    dialog.start()
    wait_for_task(dialog)
    assert dialog._candidate_options['size'] == .375
    # Even a signal-blocked UI preference change must not rewrite mesh history.
    with QSignalBlocker(dialog.size):
        dialog.size.setValue(99.)
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *a, **kw: str(tmp_path))
    thread_ids = []
    real_save = CadMeshArchive.save
    def tracked_save(self, *args, **kwargs):
        thread_ids.append(get_ident())
        return real_save(self, *args, **kwargs)
    monkeypatch.setattr(CadMeshArchive, 'save', tracked_save)
    dialog.save_button.click()
    wait_for_task(dialog)
    packages = list(tmp_path.glob('cad-mesh-*'))
    assert len(packages) == 1, dialog.status.text()
    assert thread_ids[0] != get_ident()
    dialog.open_saved_mesh(packages[0])
    wait_for_task(dialog)
    assert dialog.mesh is not None, dialog.status.text()
    assert dialog.size.value() == .375 and dialog._candidate_options['size'] == .375
    result = dialog.adopt()
    assert result, dialog.status.text()
    recipes = load_feature(host.session, 'cad-mesh-sources')['data']['recipes']
    assert len(recipes) == 1 and next(iter(recipes.values()))['options']['size'] == .375
    dialog.close()


def test_original_and_packaged_cad_are_protected_through_history_project_and_callbacks(tmp_path, qt_widgets):
    mesh = candidate(tmp_path)
    package = legacy_package(tmp_path / 'package', mesh)
    paths = [Path(mesh.report['source_path']), package / 'source.brep']
    original = {path: path.read_bytes() for path in paths}
    host = host_window(3)
    dialog = ui.CadMeshingDialog(host, enable_preview=False)
    dialog.open_saved_mesh(package)
    wait_for_task(dialog)
    observations = []
    def observe(event):
        observations.append(all(host.session._protected(path) for path in paths))
    host.session.subscribe(observe)
    assert dialog.adopt(), dialog.status.text()
    assert observations and all(observations)
    def assert_protected(session, targets):
        for path in targets:
            for action in (session.save_project, session.export_rad):
                with pytest.raises(PrepError) as error:
                    action(path)
                assert error.value.code == 'source_overwrite'
    assert_protected(host.session, paths)
    host.session.undo()
    assert_protected(host.session, paths)
    host.session.redo()
    project = tmp_path / 'protected.caeprep'
    host.session.save_project(project)
    reopened = PrepSession(); reopened.open_project(project)
    assert_protected(reopened, paths)
    assert all(path.read_bytes() == raw for path, raw in original.items())
    # Removing the external package materializes the archived input, which is
    # protected as well as the historical original/package paths.
    shutil.rmtree(package)
    from caelab_prep.reconstruction.cad_bindings import model_bindings
    materialized = Path(model_bindings(reopened)[0]['shape_path'])
    assert materialized.is_file()
    assert_protected(reopened, [*paths, materialized])
    dialog.close()


@pytest.mark.parametrize('dimension', [2, 3])
def test_reopen_same_cad_requires_review_and_replaces_saved_arrays_without_meshing(tmp_path, qt_widgets, monkeypatch, dimension):
    mesh = candidate(tmp_path, dimension)
    package = legacy_package(tmp_path / 'package', mesh)
    host = host_window(dimension)
    dialog = ui.CadMeshingDialog(host, enable_preview=False)
    monkeypatch.setattr(ui, 'mesh_cad', lambda *a, **kw: pytest.fail('Saved replacement must never regenerate a mesh.'))
    dialog.open_saved_mesh(package)
    wait_for_task(dialog)
    first = dialog.adopt()
    assert first, dialog.status.text()
    before = host.session.document.tokens()
    part_ids = [part['part_id'] for part in first['parts']]
    count = host.session.describe()['element_count']
    dialog.open_saved_mesh(package)
    wait_for_task(dialog)
    assert dialog.mesh is not None, dialog.status.text()
    assert dialog._pending_replacement and dialog.generation_state == 'awaiting_review'
    assert not dialog.adopt_button.isEnabled()
    assert dialog.adopt() is None  # Calling the slot directly cannot bypass review.
    assert host.session.document.tokens() == before
    dialog.replace_cancel.click()
    assert host.session.document.tokens() == before and not dialog.adopt_button.isEnabled()
    dialog.open_saved_mesh(package)
    wait_for_task(dialog)
    saved = dialog.mesh
    dialog.replace_confirm.click()
    assert dialog.task is None and dialog.mesh is saved and dialog.adopt_button.isEnabled(), dialog.status.text()
    replacement = dialog.adopt()
    assert replacement, dialog.status.text()
    assert [part['part_id'] for part in replacement['parts']] == part_ids
    assert host.session.describe()['element_count'] == count
    after = host.session.document.tokens()
    host.session.undo(); assert host.session.document.tokens() == before
    host.session.redo(); assert host.session.document.tokens() == after
    assert all(host.session._protected(path) for path in [Path(mesh.report['source_path']), package / 'source.brep'])
    dialog.close()


@pytest.mark.parametrize('operation', ['append', 'replace'])
def test_failed_native_publication_rolls_back_only_new_source_protection(tmp_path, qt_widgets, monkeypatch, operation):
    mesh = candidate(tmp_path)
    package = legacy_package(tmp_path / 'first-package', mesh)
    host = host_window(3)
    dialog = ui.CadMeshingDialog(host, enable_preview=False)
    if operation == 'replace':
        dialog.open_saved_mesh(package);wait_for_task(dialog)
        assert dialog.adopt(), dialog.status.text()
    second = legacy_package(tmp_path / 'second-package', mesh)
    dialog.open_saved_mesh(second);wait_for_task(dialog)
    if operation == 'replace':
        dialog.replace_confirm.click()
    before = host.session.document.tokens()
    protected = host.session._source_paths.copy()
    assert str(second / 'source.brep') not in protected
    def fail_publish(*args, **kwargs):
        assert host.session._protected(second / 'source.brep')
        raise RuntimeError('Simulated publication failure')
    monkeypatch.setattr(host.session.dispatcher, 'execute_many', fail_publish)
    assert dialog.adopt() is None
    assert 'Simulated publication failure' in dialog.status.text()
    assert host.session.document.tokens() == before
    assert host.session._source_paths == protected
    dialog.close()
