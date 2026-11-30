from types import SimpleNamespace

import pytest

from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.cad_boundary_constraints import native_boundary_constraints
from test_cad_mesh_ancestry import fixture


def test_exact_face_pair_and_native_connectivity_define_interface(tmp_path):
    session, digest, points, part, result = fixture(tmp_path)
    pid = result['parts'][0]['part_id']
    before = session.document.tokens()
    boundary = native_boundary_constraints(session, {pid: [0]})
    assert boundary['source_sha256'] == digest and boundary['cad_uid'] == 'cad-body'
    assert boundary['segments'] == [{'nodes': [2, 3], 'faces': [0, 1]}]
    assert boundary['nodes'] == {'2': [1., 0., 0.], '3': [1., 1., 0.]}
    assert native_boundary_constraints(session, {pid: [0, 1]}) is None
    assert session.document.tokens() == before


def test_legacy_whole_part_still_reaches_replace_review_without_automatic_seed(tmp_path, qt_widgets):
    from PySide6.QtWidgets import QWidget
    from test_surface_session import fixture as legacy_fixture
    from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
    session, parts, points = legacy_fixture(tmp_path, shared=True)
    with pytest.raises(PrepError, match='legacy'):
        native_boundary_constraints(session, {parts[0]['part_id']: [0]})
    host = QWidget();host.session = session
    host.file_edits = SimpleNamespace(has_draft=lambda:False);host.modeling=SimpleNamespace(active=False)
    dialog = CadMeshingDialog(host, source=parts[0]['cad_binding']['shape_path'], enable_preview=False)
    dialog.faces.setText('0');before=session.document.tokens();dialog.start()
    assert dialog._pending_replacement is not None and dialog.task is None
    assert dialog._pending_replacement['boundary'] is None
    assert 'legacy mesh' in dialog.replacement_note.text()
    dialog.replace_cancel.click();assert session.document.tokens()==before
    dialog.close();host.close()
