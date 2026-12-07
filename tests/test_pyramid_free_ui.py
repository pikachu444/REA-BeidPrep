"""Real Qt menu, saved mixed-mesh recovery and complete CalculiX output."""
import os
import time
import pytest

from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.pyramid_free_workflow import PyramidFreeMeshDialog, _BoundaryCells
from test_pyramid_free_application import mixed_package


def settle(dialog):
    deadline = time.monotonic() + 20
    while dialog.task is not None and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.005)
    QApplication.processEvents()
    assert dialog.task is None, dialog.status.text()


def host():
    session = PrepSession()
    session.new_document('Mixed CAD workflow', {'mass': 'Mg', 'length': 'mm', 'time': 's'})
    session.create_material('Steel', 7.8e-9, 210000., .3)
    session.create_solid_property('Solid', element_family='hexa8')
    return MainWindow(session=session, enable_viewport=False)


def test_real_menu_file_open_and_all_family_export(mixed_package, tmp_path, qt_widgets):
    window = host()
    window.show()
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
    errors = []
    output = tmp_path / 'complete.inp'
    before = window.session.describe()['revision']

    def interact():
        dialog = window.mesh_workflow.dialog
        try:
            assert isinstance(dialog, PyramidFreeMeshDialog)

            def select_file():
                picker = QApplication.activeModalWidget()
                assert isinstance(picker, QFileDialog)
                picker.selectFile(str(mixed_package / 'report.json'))
                picker.accept()

            QTimer.singleShot(0, select_file)
            QTest.mouseClick(dialog.open_button, Qt.MouseButton.LeftButton)
            settle(dialog)
            assert dialog.candidate is not None, dialog.status.text()
            assert all(family in dialog.summary.text() for family in ('Hex8:', 'Wedge6:', 'Tet4:'))
            assert not dialog.adopt_button.isEnabled()  # Stock solid Wedge mass is unverified.
            assert dialog.export_button.isEnabled()
            rows = _BoundaryCells(dialog.candidate.arrays)
            assert {row['type'] for row in rows} == {'triangle', 'quad'}
            expected = dialog.candidate.element_count
            dialog.export_calculix(output)
            settle(dialog)
            text = output.read_text()
            assert all(f'TYPE={family}' in text for family in ('C3D4', 'C3D6', 'C3D8'))
            lines = text.split('*ELEMENT,', 1)[1].splitlines()
            assert sum(bool(line and line[0].isdigit()) for line in lines) == expected
            previous = dialog.candidate
            dialog.open_saved(tmp_path / 'missing' / 'report.json')
            settle(dialog)
            assert dialog.candidate is previous and dialog.export_button.isEnabled()
        except BaseException as error:
            errors.append(error)
        finally:
            dialog.reject()

    action = window.mesh_workflow.pyramid_free_action
    menus = [entry for entry in window.menuBar().actions() if entry.menu() and action in entry.menu().actions()]
    assert len(menus) == 1
    menu = menus[0].menu()
    QTest.mouseClick(window.menuBar(), Qt.MouseButton.LeftButton,
                     pos=window.menuBar().actionGeometry(menus[0]).center())
    QTimer.singleShot(0, interact)
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    assert not errors, errors
    assert output.is_file() and window.session.describe()['revision'] == before
    window.session.save_project(str(tmp_path / 'workflow.caeprep'))
    window.close()


def test_verified_wedge_profile_adopt_undo_save_reopen_export(mixed_package, tmp_path, qt_widgets):
    from caelab_prep.application.solver_capabilities import select_solver_profile, EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID
    starter = os.environ.get('CAELAB_SOLID_WEDGE_STARTER')
    engine = os.environ.get('CAELAB_SOLID_WEDGE_ENGINE')
    if not starter or not engine:
        pytest.skip('The verified solid-Wedge executable pair is required for this actual UI adoption.')
    selection = select_solver_profile(EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID, starter, engine)
    window = host()
    dialog = PyramidFreeMeshDialog(window, enable_preview=False)
    dialog.solver_selection.set_selection(selection)
    dialog.open_saved(mixed_package)
    settle(dialog)
    assert dialog.candidate is not None, dialog.status.text()
    dialog._create_experimental_property()
    assert dialog.property.currentText() == 'Hex8 / Wedge6 / Tet4', dialog.status.text()
    assert dialog.adopt_button.isEnabled()
    cells = dialog.candidate.element_count
    before = window.session.describe()['revision']
    QTest.mouseClick(dialog.adopt_button, Qt.MouseButton.LeftButton)
    settle(dialog)
    assert window.session.describe()['revision'] == before + 1, dialog.status.text()
    assert window.session.describe()['element_count'] == cells
    window.session.undo()
    assert window.session.describe()['element_count'] == 0
    window.session.redo()
    assert window.session.describe()['element_count'] == cells
    project = tmp_path / 'mixed.caeprep'
    window.session.save_project(str(project))
    reopened = PrepSession()
    reopened.open_project(str(project))
    assert reopened.describe()['element_count'] == cells
    families = {cell['type'] for cell in reopened.mesh_view()['cells']}
    assert families == {'tetra', 'hexahedron', 'wedge'}
    with pytest.raises(Exception, match='profile|solver|프로필'):
        reopened.export_solver_inputs(str(tmp_path / 'stock' / 'mixed_0000.rad'), 1e-6, 1e-7)
    exported = reopened.export_solver_inputs(str(tmp_path / 'verified' / 'mixed_0000.rad'), 1e-6, 1e-7,
                                            solver_selection=selection)
    from pathlib import Path
    text = Path(exported['starter_path']).read_text()
    assert '/BRICK' in text and '/TETRA4' in text and '/PENTA6' not in text
    assert EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID in text
    original = mixed_package / 'original-input.brep'
    before_original = original.read_bytes()
    with pytest.raises(Exception):
        reopened.export_rad(str(original), solver_selection=selection)
    assert original.read_bytes() == before_original
    dialog.reject()
    window.close()


def test_failed_and_cancelled_load_retain_preview_candidate(mixed_package, tmp_path, qt_widgets):
    window = host()
    dialog = PyramidFreeMeshDialog(window, enable_preview=False)
    dialog.open_saved(mixed_package)
    settle(dialog)
    previous = dialog.candidate
    assert previous is not None, dialog.status.text()
    dialog.open_saved(mixed_package)
    dialog.cancel_event.set()
    settle(dialog)
    assert dialog.candidate is previous
    assert dialog.export_button.isEnabled()
    dialog.reject()
    window.session.save_project(str(tmp_path / 'cancelled.caeprep'))
    window.close()
