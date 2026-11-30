"""Capture must include geometry, auxiliary VTK renderers and Qt overlays."""
import base64
from types import SimpleNamespace

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from caelab_prep.reconstruction.automation.hub import AutomationHub
from caelab_prep.reconstruction.automation.policy import AutomationPolicy
from caelab_prep.ui.viewport import MeshViewport


def test_capture_preserves_native_geometry_secondary_renderer_and_visible_text(qt_widgets):
    viewport = MeshViewport(); viewport.resize(432, 288); viewport.show()
    qt_widgets.processEvents()
    vtk = viewport.vtk
    viewport._hint.hide()
    viewport._renderer.GradientBackgroundOff(); viewport._renderer.SetBackground(1, 1, 1)
    source = vtk.vtkCubeSource()
    mapper = vtk.vtkPolyDataMapper(); mapper.SetInputConnection(source.GetOutputPort())
    cube = vtk.vtkActor(); cube.SetMapper(mapper)
    cube.GetProperty().SetColor(1, 0, 0); cube.GetProperty().LightingOff()
    viewport._renderer.AddActor(cube); viewport._renderer.ResetCamera()
    hub = object.__new__(AutomationHub)
    hub.host = SimpleNamespace(viewport=viewport); hub.policy = AutomationPolicy()
    hub.policy.configure(read_level='full')
    hub.actions = {'view.capture': {}}; hub.schemas = {'view.capture': {}}; hub.adapters = {}

    def capture():
        reply = hub.policy.redact(hub.dispatch('view.capture', {}))
        image = QImage.fromData(base64.b64decode(reply['data'],validate=True)).convertToFormat(QImage.Format.Format_RGB888)
        pixels = np.asarray(image.constBits()).reshape(image.height(), image.bytesPerLine())[:, :image.width()*3]
        pixels = pixels.reshape(image.height(), image.width(), 3).copy()
        return reply, pixels

    def colors(pixels):
        red, green, blue = pixels.astype(float).transpose(2, 0, 1)
        return (np.count_nonzero((red > 180) & (green < 80) & (blue < 80)),
                np.count_nonzero((green > 150) & (red < 100) & (blue < 100)),
                np.count_nonzero((blue > 180) & (red < 80) & (green < 80)))

    try:
        reply, native = capture()
        assert reply['capture_scope'] == 'viewport' and colors(native)[0] > 1000
        # Axes/annotations may live in another renderer. A main-renderer-only
        # extraction would omit this independently colored native actor.
        auxiliary = vtk.vtkRenderer(); auxiliary.SetViewport(0, 0, .2, .2)
        auxiliary.SetLayer(1)
        marker = vtk.vtkActor(); marker.SetMapper(mapper)
        marker.GetProperty().SetColor(0, 0, 1); marker.GetProperty().LightingOff()
        auxiliary.AddActor(marker); auxiliary.ResetCamera()
        window = viewport._widget.GetRenderWindow(); window.SetNumberOfLayers(2); window.AddRenderer(auxiliary)
        _, layered = capture()
        assert colors(layered)[0] > 1000 and colors(layered)[2] > 100
        viewport._hint.setText('Visible overlay')
        viewport._hint.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        viewport._hint.setStyleSheet('background: transparent; color: #00ff00; font-size: 22px; font-weight: bold;')
        viewport._hint.show(); qt_widgets.processEvents()
        reply, combined = capture()
        assert reply['capture_method'] == 'vtk_framebuffer_with_qt_overlay'
        red, green, blue = colors(combined)
        assert red > 1000 and blue > 100 and green > 100
        assert hub.policy.artifacts[reply['capture_id']]['bytes'] == base64.b64decode(reply['data'])
    finally:
        viewport.shutdown(); viewport.close()
