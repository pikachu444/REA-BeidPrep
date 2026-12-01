"""CAD preview warnings reuse quality inspection without modifying a mesh."""
from dataclasses import replace
from hashlib import sha256
from threading import Event, get_ident
import time

import numpy as np
import pytest

from caelab_prep.reconstruction.cad_meshing import CadMesh
from caelab_prep.reconstruction.cad_mesh_quality import inspect_cad_surface_quality


def mesh(points, triangles=(), quads=(), *, face_ids=None, quad_face_ids=None):
    triangles = np.asarray(triangles, np.int64).reshape(-1, 3)
    quads = np.asarray(quads, np.int64).reshape(-1, 4)
    return CadMesh(np.asarray(points, float), triangles,
        np.zeros(len(triangles), int) if face_ids is None else np.asarray(face_ids),
        np.empty((0, 4), int), np.empty(0, int), np.empty((0, 2), int),
        {'dimension': 2}, quads=quads,
        quad_face_ids=np.zeros(len(quads), int) if quad_face_ids is None else np.asarray(quad_face_ids))


def test_skinny_positive_area_triangles_are_flagged_with_original_faces():
    value = mesh([[0, 0, 0], [1, 0, 0], [.5, 1e-6, 0], [0, 1, 0]],
                 [[0, 1, 2], [0, 1, 3]], face_ids=[17, 3])
    original = value.points.copy()
    summary = inspect_cad_surface_quality(value, chunk_size=1)
    assert summary.warning_count == summary.failure_count == 1
    assert summary.face_ids == (17,)
    assert summary.families[0].minimum_angle < .001
    assert "Fail 1" in summary.text() and "17" in summary.text()
    assert "Tri-Only or Quad-Dom" in summary.text()
    np.testing.assert_array_equal(value.points, original)


def test_quad_corner_ratio_is_not_mislabeled_as_scaled_jacobian():
    value = mesh([[0, 0, 0], [1, 0, 0], [1e-5, 1, 0], [0, 1, 0]], quads=[[0, 1, 2, 3]], quad_face_ids=[8])
    summary = inspect_cad_surface_quality(value)
    assert summary.failure_count == 1 and summary.face_ids == (8,)
    assert summary.families[0].minimum_corner_jacobian_ratio < .001
    assert "corner Jacobian ratio" in summary.text()
    assert "not scaled Jacobian" in summary.text()


def test_zero_edge_and_undefined_values_are_not_reported_as_good():
    value = mesh([[0, 0, 0], [0, 0, 0], [1, 1, 0], [0, 1, 0]], quads=[[0, 1, 2, 3]])
    summary = inspect_cad_surface_quality(value)
    assert summary.failure_count == summary.warning_count == 1
    assert summary.families[0].nonpositive_count == 1
    assert summary.families[0].invalid_count == 1
    assert "zero edge/nonpositive Jacobian 1" in summary.text()


def test_clean_mesh_shows_zero_warnings_without_claiming_solver_acceptance():
    value = mesh([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], quads=[[0, 1, 2, 3]])
    summary = inspect_cad_surface_quality(value)
    assert summary.warning_count == 0 and not summary.face_ids
    assert "0/1" in summary.text()
    assert "not solver acceptance" in summary.text()
    boundary = inspect_cad_surface_quality(replace(value, report={'dimension': 3}))
    assert "Interior tetrahedron quality is not assessed" in boundary.text()
    poor_boundary = inspect_cad_surface_quality(replace(
        mesh([[0, 0, 0], [1, 0, 0], [.5, 1e-6, 0]], [[0, 1, 2]]), report={"dimension": 3}))
    assert "Tri-Only" not in poor_boundary.text()
    assert "Local face sizes" in poor_boundary.text()


def test_quality_inspection_honors_cancellation():
    cancel = Event(); cancel.set()
    with pytest.raises(InterruptedError):
        inspect_cad_surface_quality(mesh([[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]]), cancel=cancel)


def test_volume_warning_keeps_native_height_metric_and_original_body_ids():
    points = np.array([[0., 0., 0.], [1., 0., 0.], [.5, np.sqrt(3) / 2, 0.],
                       [.5, np.sqrt(3) / 6, np.sqrt(2 / 3)], [0., 0., 1e-6]])
    value = replace(mesh(points), report={"dimension": 3},
                    tetrahedra=np.array([[0, 1, 2, 3], [0, 1, 2, 4]], np.int64),
                    body_ids=np.array([7, 11], np.int64))
    before = {name: getattr(value, name).copy() for name in ("points", "tetrahedra", "body_ids")}
    summary = inspect_cad_surface_quality(value, chunk_size=1)
    assert summary == inspect_cad_surface_quality(value, chunk_size=64)
    assert summary.tetrahedra.count == 2 and summary.tetrahedra.below_threshold == 1
    assert 0 < summary.tetrahedra.minimum_quality < 1e-5
    assert summary.tetrahedra.body_ids == (11,)
    assert "TET QUALITY WARNING — 1/2" in summary.text()
    assert "normalized height/longest edge" in summary.text()
    assert "body IDs (zero-based): 11" in summary.text()
    assert "not scaled Jacobian" in summary.text() and "not solver acceptance" in summary.text()
    assert "not assessed" not in summary.text()
    for name, original in before.items():
        np.testing.assert_array_equal(getattr(value, name), original)


def test_volume_inspection_can_cancel_between_native_batches(monkeypatch):
    from caelab_prep.reconstruction.native import tetra
    value = replace(mesh([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 0., 1e-6]]),
                    report={"dimension": 3}, tetrahedra=np.array([[0, 1, 2, 3]] * 2, np.int64),
                    body_ids=np.zeros(2, np.int64))
    cancel = Event()
    native = tetra.quality_values
    calls = []
    def interrupt(points, cells):
        calls.append(len(cells))
        result = native(points, cells)
        cancel.set()
        return result
    monkeypatch.setattr(tetra, "quality_values", interrupt)
    with pytest.raises(InterruptedError):
        inspect_cad_surface_quality(value, chunk_size=1, cancel=cancel)
    assert calls == [1]


def test_background_warning_is_visible_without_blocking_adoption(tmp_path, qt_widgets, monkeypatch):
    from PySide6.QtTest import QTest
    from caelab_prep.ui.main_window import MainWindow
    import caelab_prep.ui.reconstruction_cad_mesh as ui
    import caelab_prep.reconstruction.cad_mesh_quality as quality
    from test_cad_meshing import opened_grid

    opened_grid(tmp_path)
    host = MainWindow(enable_viewport=False)
    host.session.open_rad(tmp_path / 'model/morph_0000.rad')
    source = tmp_path / 'part.step'; source.write_text('synthetic source for worker wiring')
    value = mesh([[0, 0, 0], [1, 0, 0], [.5, 1e-6, 0]], [[0, 1, 2]])
    report = dict(dimension=2, cad_bodies={'face:0': {'face_ids': [0]}}, cad_face_bodies=[['face:0']],
                  cad_body_volumes=[], cad_face_areas=[5e-7], selected_face_ids=[0], mesh_area=5e-7,
                  source_sha256=sha256(source.read_bytes()).hexdigest(), source_path=str(source), coordinate_unit='mm')
    value = replace(value, report=report)
    monkeypatch.setattr(ui, 'mesh_cad', lambda *a, **kw: value)
    worker_threads = []
    inspect = quality.inspect_cad_surface_quality
    def tracked(*args, **kwargs):
        worker_threads.append(get_ident())
        return inspect(*args, **kwargs)
    monkeypatch.setattr(quality, 'inspect_cad_surface_quality', tracked)
    dialog = ui.CadMeshingDialog(host, source=source, enable_preview=False)
    dialog.show(); dialog.start()
    deadline = time.monotonic() + 5
    while dialog.task is not None and time.monotonic() < deadline:
        QTest.qWait(10)
    assert dialog.mesh is value, dialog.status.text()
    assert worker_threads and worker_threads[0] != get_ident()
    assert "QUALITY WARNING" in dialog.quality_warning.text()
    assert "Fail 1" in dialog.quality_warning.text()
    assert dialog.adopt_button.isEnabled()
    assert not dialog.quality_warning.isHidden()
    dialog.size.setValue(3)
    assert dialog.quality_warning.isHidden() and dialog.quality_summary is None
    dialog.close()
