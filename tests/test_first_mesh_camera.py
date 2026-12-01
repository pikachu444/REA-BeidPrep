"""Real Qt/VTK camera behavior after the first adopted mesh and later edits."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import adopt_generated_parts
from caelab_prep.ui.main_window import MainWindow

pytestmark = pytest.mark.usefixtures("qt_widgets")


@pytest.fixture
def empty_window(tmp_path):
    session = PrepSession()
    session.new_document("First mesh camera", {"mass": "Mg", "length": "mm", "time": "s"})
    material = session.create_material("Steel", 7.8e-9, 210000, .3)["card_id"]
    prop = session.create_solid_property("Solid")["card_id"]
    window = MainWindow(session=session, settings=QSettings(str(tmp_path / "gui.ini"), QSettings.IniFormat))
    window.showNormal()
    window.resize(1200, 800)
    QApplication.processEvents()
    try:
        yield window, material, prop
    finally:
        window._allow_close = True
        window.close()
        QApplication.processEvents()


def adopt_tet(window, material, prop, *, shift=0):
    points = np.array([[1000., 2000., -500.], [1010., 2000., -500.],
                       [1000., 2020., -500.], [1000., 2000., -470.]])
    points[:, 0] += shift
    adopt_generated_parts(window.session, points, [{"name": "Off-origin solid",
        "blocks": {"tetra": np.array([[0, 1, 2, 3]])}, "material_id": material,
        "property_id": prop}], length_unit="mm")
    # This is the same document refresh requested by the CAD adoption dialog.
    window.refresh_document(rebuild_viewport=True)
    QApplication.processEvents()
    return points


def camera_values(window):
    camera = window.viewport._renderer.GetActiveCamera()
    return (camera.GetPosition(), camera.GetFocalPoint(), camera.GetViewUp(), camera.GetParallelScale())


def test_first_adoption_fits_every_off_origin_vertex_without_a_fit_action(empty_window):
    window, material, prop = empty_window
    epoch = window.session.describe()["document_epoch"]
    assert window.viewport._grid.GetNumberOfCells() == 0
    points = adopt_tet(window, material, prop)
    assert window.session.describe()["document_epoch"] == epoch
    assert window.viewport._grid.GetNumberOfCells() == 1
    renderer = window.viewport._renderer
    assert renderer.GetActiveCamera().GetFocalPoint() == pytest.approx((1005., 2010., -485.))
    width, height = window.viewport._widget.GetRenderWindow().GetSize()
    for point in points:
        renderer.SetWorldPoint(*point, 1.)
        renderer.WorldToDisplay()
        x, y, depth = renderer.GetDisplayPoint()
        assert 0 < x < width and 0 < y < height and 0 <= depth <= 1
    assert not window.viewport._render_failed


def test_later_adoption_preserves_the_users_rotated_and_zoomed_camera(empty_window):
    window, material, prop = empty_window
    adopt_tet(window, material, prop)
    camera = window.viewport._renderer.GetActiveCamera()
    camera.Azimuth(29.)
    camera.Elevation(13.)
    camera.Zoom(1.4)
    before = camera_values(window)
    adopt_tet(window, material, prop, shift=40.)
    assert window.viewport._grid.GetNumberOfCells() == 2
    assert camera_values(window) == before
    assert not window.viewport._render_failed
