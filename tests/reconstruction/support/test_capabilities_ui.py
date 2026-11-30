"""Actual native capability navigation preserves advanced model ownership."""
import time
from pathlib import Path
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMainWindow, QPushButton
from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_capabilities import CapabilitiesDialog, open_capabilities
from caelab_prep.reconstruction.support.capabilities import FEATURES

pytestmark = pytest.mark.usefixtures('qt_widgets')


def pump(predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate(): return
        QTest.qWait(10)
    raise AssertionError('Capability UI did not settle.')


def test_actual_qprocess_runtime_rows_and_configuration_navigation(tmp_path):
    from caelab_prep.ui.reconstruction_runner import install_runner_action
    host = QMainWindow(); host.command_menus = {'Conditions': host.menuBar().addMenu('Conditions')}
    install_runner_action(host); host.show()
    dialog = CapabilitiesDialog(host); dialog.show()
    try:
        assert all(row['eligible'] for row in dialog.rows)
        dialog.refresh_checks(['numerics', 'vtk', 'hdf5', 'solver'])
        pump(lambda: dialog.refresh_button.isEnabled())
        assert all(dialog.probes[key]['state'] == 'passed' for key in ('numerics', 'vtk', 'hdf5'))
        assert dialog.probes['solver']['state'] == 'unconfigured'
        index = next(i for i, row in enumerate(dialog.rows) if row['id'] == 'solver.manual')
        dialog.features.selectRow(index); QTest.mouseClick(dialog.navigate_button, Qt.MouseButton.LeftButton)
        pump(lambda: host.reconstruction_runner_dialog is not None)
        assert host.reconstruction_runner_dialog.isVisible()
        service = host.reconstruction_runner_dialog.service
        assert service is None or (service._process is None and service._thread is None)
        assert 'not checked' not in dialog.runtimes.item(0, 1).text()
    finally:
        dialog.close(); host.close(); QApplication.processEvents()


def test_help_about_status_preserves_advanced_sph_export_and_document(tmp_path):
    from caelab_prep.reconstruction.sph.geometry import box
    from caelab_prep.reconstruction.sph.model import make_cloud
    from caelab_prep.reconstruction.sph.units import Units
    from caelab_prep.reconstruction.sph.export import adopt_cloud
    session = PrepSession(); session.new_document('Own advanced model', {'mass': 'kg', 'length': 'mm', 'time': 'ms'})
    points, _ = box([0, 0, 0], [1, 1, 1], [1, 0, 0], .5)
    cloud = make_cloud(points, .5, 'cubic', Units(), density_kg_m3=1000, geometric_volume=1., velocity_m_s=(2, 0, -3))
    adopt_cloud(session, cloud)
    host = MainWindow(session, enable_viewport=False, settings=QSettings(str(tmp_path / 'main.ini'), QSettings.Format.IniFormat)); host._allow_close = True; host.show()
    before = session.document.tokens(); undo = session.describe()['can_undo']
    QApplication.processEvents()
    actions = {a: a.isEnabled() for a in (host.save_action, host.export_action, host.reconstruction_runner_action, host.sph_action, host.reconstruction_fibre_action)}
    try:
        host.support_actions['capabilities'].trigger(); pump(lambda: host.capabilities_dialog is not None)
        dialog = host.capabilities_dialog
        dialog.probes = {key: {'state': 'missing', 'detail': 'Own deliberately unavailable test runtime'} for key in ('numerics', 'native', 'solver')}
        dialog.refresh_context()
        assert all(row['eligible'] for row in dialog.rows)
        assert session.document.tokens() == before and session.describe()['can_undo'] == undo
        assert all(a.isEnabled() == enabled for a, enabled in actions.items())
        project = tmp_path / 'advanced.caeprep'; session.save_project(project)
        native = tmp_path / 'advanced_0000.rad'; session.export_rad(native)
        reopened = PrepSession(); reopened.open_project(project)
        assert len(reopened.mesh_view()['node_ids']) == len(points)
        assert '/SPHCEL/' in native.read_text() and '/INIVEL/TRA/' in native.read_text()
        dialog.close(); pump(lambda: host.capabilities_dialog is None)
        host.support_actions['about'].trigger(); support = host.support.dialog
        button = next(b for b in support.findChildren(QPushButton) if b.text() == 'Capabilities and runtime status…')
        QTest.mouseClick(button, Qt.MouseButton.LeftButton); pump(lambda: host.capabilities_dialog is not None)
        assert host.capabilities_dialog.isVisible() and host.capabilities_dialog.reference.rowCount() == 24
        assert len(host.capabilities_dialog.rows) == len(FEATURES)
    finally:
        host.close(); QApplication.processEvents()
