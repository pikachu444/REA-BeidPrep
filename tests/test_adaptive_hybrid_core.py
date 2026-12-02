"""Rigid-motion, original CAD ownership and mixed-fill retry regressions."""
import json

import numpy as np

import pytest

from caelab_prep.adapters import hybrid_hex_core_worker as worker
from caelab_prep.adapters.msh_worker import read_msh
from caelab_prep.adapters.netgen_hybrid_worker import _unpack
from caelab_prep.application.hybrid_hex_core import generate_hybrid_hex_core
from caelab_prep.cae_core.errors import PrepError


def _box(path, *, sizes=(8, 4, 3), rotate=False, duplicate=False, stray=False):
    gmsh = pytest.importorskip('gmsh')
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        occ = gmsh.model.occ
        solid = occ.addBox(0, 0, 0, *sizes)
        if rotate:
            occ.rotate([(3, solid)], 0, 0, 0, 1, 2, 3, .68)
        occ.synchronize()
        if duplicate:
            occ.copy([gmsh.model.getEntities(2)[0]])
        if stray:
            occ.addPoint(-10, 0, 0)
        occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    return path


def test_same_physical_pitch_is_equivariant_under_rigid_rotation(tmp_path):
    results = []
    for angle in (False, True):
        src = _box(tmp_path / f'bar{angle}.brep', rotate=angle)
        candidate = generate_hybrid_hex_core(src, tmp_path, length_unit='mm', adaptive_core=True,
                                            core_size=1., boundary_size=.8)
        assert candidate.fallback_reason is None
        assert set(candidate.quality) == {'tet4', 'pyramid5', 'hex8'}
        assert candidate.face_audit['pyramid_tet_faces'] == 4*candidate.quality['pyramid5']['count']
        assert candidate.core_audit['attempts'][-1]['status'] == 'mixed_accepted'
        results.append(candidate)
    assert results[1].core_audit['frame'] in {'surface-covariance', 'surface-normal'}
    assert results[1].quality['hex8']['count'] == results[0].quality['hex8']['count']
    assert results[1].core_audit['hex_volume_fraction'] == pytest.approx(results[0].core_audit['hex_volume_fraction'])


def test_adaptive_core_shrinks_before_permitted_tet_fallback(tmp_path):
    source = _box(tmp_path / 'thin.brep', sizes=(3, 2, .6), rotate=True)
    result = generate_hybrid_hex_core(source, tmp_path, length_unit='mm', core_size=1., boundary_size=.55,
                                     adaptive_core=True, allow_tet_fallback=True)
    assert result.core_audit['pitch'] < result.core_audit['requested_pitch']
    assert result.quality['hex8']['count'] > 0 and result.fallback_reason is None
    assert result.quality['tet4']['minimum_sicn'] >= .08


def test_trimmed_duplicate_faces_transfer_all_source_identities_and_orphans_still_reject(tmp_path):
    source = _box(tmp_path / 'with-copy.brep', duplicate=True)
    result = generate_hybrid_hex_core(source, tmp_path, length_unit='mm', core_size=1., adaptive_core=True)
    report = json.loads(result.report_path.read_text())
    aliases = report['source_boundary_aliases']
    assert [sum(row['dimension'] == d for row in aliases) for d in (0, 1, 2)] == [4, 4, 1]
    owner, = [row['boundary_tag'] for row in aliases if row['dimension'] == 2]
    faces = {b['entity_tag'] for b in read_msh(result.mesh_path)['blocks'] if b['dimension'] == 2}
    assert owner in faces and len(faces) == 6
    assert result.mesh_volume == pytest.approx(96.)
    stray = _box(tmp_path / 'with-orphan.brep', duplicate=True, stray=True)
    with pytest.raises(PrepError, match='unowned faces, curves or points'):
        generate_hybrid_hex_core(stray, tmp_path, length_unit='mm', core_size=1., adaptive_core=True)


def test_saved_spare_survives_serialization_and_rejection_of_first_fill(tmp_path, monkeypatch):
    gmsh = pytest.importorskip('gmsh')
    src = _box(tmp_path / 'fixed.brep')
    settings = dict(core_size=1., boundary_size=.8, adaptive_core=True, allow_tet_fallback=True,
                    safety_margin=0., min_scaled_jacobian=.025, min_tet_sicn=.08, relative_volume_tolerance=.03)
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        gmsh.option.setNumber('General.NumThreads', 1)
        skin, _ = worker._cad_skin(gmsh, src, settings)
        prepared = worker.prepare_solid(gmsh.model, skin, settings)
        assert not set(prepared['alternate']['nodes']) & set(skin[2])
        skin, prepared = _unpack(json.loads(json.dumps(dict(skin=skin, prepared=prepared))))
        original = worker._candidate
        def reject_first(gmsh, nodes, cells, *args):
            if cells == prepared['cells']:
                raise PrepError('hybrid_hex_core', 'Controlled annulus rejection')
            return original(gmsh, nodes, cells, *args)
        monkeypatch.setattr(worker, '_candidate', reject_first)
        result = worker.fill_prepared_solid(gmsh, skin, prepared, settings)
        assert result['fallback_reason'] is None
        assert result['core_audit']['pitch'] < settings['core_size']
        assert [a['status'] for a in result['core_audit']['attempts']] == ['fill_rejected', 'mixed_accepted']
        assert {k for k, _, _ in result['cells']} == {4, 5, 7}
    finally:
        gmsh.finalize()


@pytest.mark.usefixtures('qt_widgets')
def test_dialog_default_generates_real_mixed_candidate_in_worker(tmp_path):
    pytest.importorskip('PySide6')
    from caelab_prep.ui.mesh_workflow import MeshCandidateDialog
    from test_mesh_workflow_ui import choose, pump_until, setup_session
    source = _box(tmp_path / 'oblique.brep', sizes=(3, 2, .6), rotate=True)
    session, _, _ = setup_session(3)
    dialog = MeshCandidateDialog(session, enable_viewport=False, initial_source_kind='hybrid_hex_core')
    dialog.show()
    assert dialog.adaptive_core.isChecked()
    dialog.source.setText(str(source))
    dialog.output.setText(str(tmp_path / 'result'))
    choose(dialog.source_unit, 'mm')
    dialog.core_size.accept_value('1')
    dialog.boundary_size.accept_value('.55')
    assert dialog.generate()
    pump_until(dialog)
    candidate = dialog.candidate
    assert candidate is not None, dialog.error.text()
    assert candidate.quality['hex8']['count'] > 0 and candidate.fallback_reason is None
    assert dialog.hybrid_topology.currentData() == 'auto'
    dialog.apply_ui_language('ko')
    assert dialog.hybrid_topology.currentData() == 'auto'
    chosen = candidate.core_audit['method_selection']
    assert chosen['selected'] in {'cartesian', 'hxt'}
    assert any(a['method'] == 'cartesian' and a['status'] == 'mixed' for a in chosen['attempts'])


def test_thin_wall_column_screen_preserves_admissible_points_with_nested_shell():
    from itertools import product
    from caelab_prep.adapters.hybrid_lattice_columns import interior_lattice_cells
    from caelab_prep.adapters.hybrid_hex_core_geometry import CORNERS, HEX_FACES

    nodes, skin = {}, []
    for part, (lo, hi) in enumerate(((-2., 2.), (-.7, .7))):
        start = 8 * part
        nodes.update({start+i: tuple(lo+(hi-lo)*v for v in corner) for i, corner in enumerate(CORNERS)})
        for indices in HEX_FACES:
            a, b, c, d = (start+i for i in indices)
            skin.extend([(a, b, c), (a, c, d)])
    pitch, clearance = .45, .1
    dimensions = (14, 13, 12)
    origin = np.array((-2.9, -2.76, -2.61))
    eligible = set(interior_lattice_cells(skin, nodes, origin, dimensions, pitch, clearance))
    for index in product(*(range(n) for n in dimensions)):
        center = origin + (np.array(index)+.5)*pitch
        dx = np.abs(center)
        if max(dx) < 2.-clearance and np.linalg.norm(np.maximum(dx-.7, 0.)) > clearance:
            assert index in eligible
    # The cavity and unambiguous exterior columns are pruned.
    assert len(eligible) < np.prod(dimensions) * .6
    hollow = [pos for pos in eligible if max(abs(origin+(np.array(pos)+.5)*pitch)) < .5]
    assert not hollow
