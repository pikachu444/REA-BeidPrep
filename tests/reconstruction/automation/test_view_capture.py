import base64
from types import SimpleNamespace

from PySide6.QtGui import QImage
from caelab_prep.reconstruction.automation.hub import AutomationHub
from caelab_prep.reconstruction.automation.policy import AutomationPolicy
from caelab_prep.ui.viewport import MeshViewport


def test_native_framebuffer_capture_preserves_viewport_overlay(qt_widgets, monkeypatch):
    viewport = MeshViewport(); viewport.resize(360, 240); viewport.show()
    qt_widgets.processEvents()
    hub = object.__new__(AutomationHub)
    hub.host = SimpleNamespace(viewport=viewport)
    hub.policy = AutomationPolicy(); hub.actions = {'view.capture': {}}
    hub.schemas = {'view.capture': {}}; hub.adapters = {}
    # Reproduce the native-child gap: QWidget's grab cannot supply the image.
    def missing_native_child():
        raise AssertionError('The viewport image must come from its native renderer')
    monkeypatch.setattr(viewport, 'grab', missing_native_child)
    try:
        viewport._hint.hide()
        raw = hub.dispatch('view.capture', {})
        assert raw['capture_method'] == 'vtk_framebuffer'
        assert raw['capture_scope'] == 'viewport'
        assert raw['renderer'] == viewport._widget.GetRenderWindow().GetClassName()
        image = QImage.fromData(base64.b64decode(raw['data']))
        assert not image.isNull() and image.width() == raw['width'] and image.height() == raw['height']
        assert raw['framebuffer_range'][1] > raw['framebuffer_range'][0]
        viewport._hint.setText('Visible rendering message'); viewport._hint.show()
        qt_widgets.processEvents()
        overlay = hub.dispatch('view.capture', {})
        assert overlay['capture_method'] == 'vtk_framebuffer_with_qt_overlay'
        assert overlay['data'] != raw['data']
        assert overlay['framebuffer_rgb_sha256'] == raw['framebuffer_rgb_sha256']
        assert hub.policy.artifacts[overlay['capture_id']]['bytes'] == base64.b64decode(overlay['data'])
    finally:
        viewport.shutdown(); viewport.close()
