"""Surface choices survive solid meshing without contaminating its request."""
import pytest

from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
from test_cad_meshing import opened_grid


def test_switching_to_solid_uses_complete_triangular_boundary(qt_widgets, tmp_path):
    host = MainWindow(enable_viewport=False)
    opened_grid(tmp_path)
    host.session.open_rad(tmp_path / 'model/morph_0000.rad')
    dialog = CadMeshingDialog(host, enable_preview=False,
                             cad_metadata={'thickness_field': {'surface': 'draft'}})
    dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData('quad-only'))
    dialog.faces.setText('0, 2')
    dialog.dimension.setCurrentIndex(dialog.dimension.findData(3))
    options = dialog._options()
    assert options['dimension'] == 3
    assert options['surface_mode'] == 'tri-only'
    assert options['face_ids'] is None
    assert options['thickness_field'] is None
    assert options['structured'] is False
    assert not dialog.surface_mode.isEnabled()
    assert not dialog.faces.isEnabled()
    assert not dialog.grouping.isEnabled()
    assert 'every CAD face' in dialog.surface_note.text()

    dialog.dimension.setCurrentIndex(dialog.dimension.findData(2))
    options = dialog._options()
    assert options['surface_mode'] == 'quad-only'
    assert options['face_ids'] == [0, 2]
    assert options['thickness_field'] == {'surface': 'draft'}
    assert dialog.structured.isEnabled()
    assert dialog.grouping.isEnabled()
    dialog.close()


def test_inactive_surface_face_draft_does_not_block_solid_request(qt_widgets, tmp_path):
    host = MainWindow(enable_viewport=False)
    opened_grid(tmp_path)
    host.session.open_rad(tmp_path / 'model/morph_0000.rad')
    dialog = CadMeshingDialog(host, enable_preview=False)
    dialog.faces.setText('unfinished surface selection')
    dialog.dimension.setCurrentIndex(dialog.dimension.findData(3))
    assert dialog._options()['face_ids'] is None
    dialog.dimension.setCurrentIndex(dialog.dimension.findData(2))
    assert dialog.faces.text() == 'unfinished surface selection'
    dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData('tri-only'))
    assert not dialog.structured.isEnabled()
    dialog.close()


@pytest.mark.parametrize('surface_operation', ['fill', 'replace'])
def test_assigned_surface_parts_do_not_enable_volume_fill(qt_widgets, tmp_path, surface_operation):
    host = MainWindow(enable_viewport=False)
    opened_grid(tmp_path)
    host.session.open_rad(tmp_path / 'model/morph_0000.rad')
    dialog = CadMeshingDialog(
        host, enable_preview=False, cad_uid='selected-body',
        cad_metadata={'face_part_ids': {'0': 7}, 'thickness_field': {'surface': 'draft'}},
    )
    dialog.operation.setCurrentIndex(dialog.operation.findData(surface_operation))
    dialog.dimension.setCurrentIndex(dialog.dimension.findData(3))
    fill_index = dialog.operation.findData('fill')
    assert not dialog.operation.model().item(fill_index).isEnabled()
    assert dialog.operation.currentData() == 'append'
    assert dialog._options()['thickness_field'] is None

    # A volume replacement choice survives visiting the surface settings.
    dialog.operation.setCurrentIndex(dialog.operation.findData('replace'))
    dialog.dimension.setCurrentIndex(dialog.dimension.findData(2))
    assert dialog.operation.currentData() == surface_operation
    assert dialog.operation.model().item(fill_index).isEnabled()
    if surface_operation == 'fill':
        assert dialog.grouping.currentData() == 'assigned'
    dialog.dimension.setCurrentIndex(dialog.dimension.findData(3))
    assert dialog.operation.currentData() == 'replace'

    # Legacy recipes/automation cannot put the dialog into unsupported solid fill.
    dialog.operation.setCurrentIndex(fill_index)
    assert dialog.operation.currentData() == 'replace'
    dialog.dimension.setCurrentIndex(dialog.dimension.findData(2))
    assert dialog.operation.currentData() == surface_operation
    dialog.close()
