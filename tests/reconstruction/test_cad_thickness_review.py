"""Independent multi-region physical thickness and boundary validation."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace
import numpy as np
import pytest

from caelab_prep.reconstruction.cad_thickness import validate_field, interpolate_face


@pytest.fixture
def two_body_field(tmp_path):
    if not os.environ.get('CAELAB_NETGEN_ROOT'):
        pytest.skip('Configure the public Netgen CAD runtime.')
    from caelab_prep.reconstruction.netgen_fill import _runtime
    python, env, _ = _runtime()
    code = '''from netgen.occ import Box,Compound,Pnt,OCCGeometry
import numpy as np,sys,json,hashlib
from pathlib import Path
p=Path(sys.argv[1]); path=p/'two-bodies.brep'
Compound([Box(Pnt(0,0,0),Pnt(3,2,1)),Box(Pnt(5,0,0),Pnt(7,2,1))]).WriteBrep(str(path))
g=OCCGeometry(str(path),dim=2); samples=[]
for face_id in (7,2):
 face=g.faces[face_id]; origin,du,dv=face.surf.D1(0,0)
 basis=np.column_stack(([du.x,du.y,du.z],[dv.x,dv.y,dv.z])); origin=np.array(tuple(origin))
 points=np.unique(np.array([tuple(v.p) for v in face.vertices]),axis=0)
 points=np.vstack((points,points.mean(axis=0)))
 for position in points:
  uv=np.linalg.lstsq(basis,position-origin,rcond=None)[0]
  samples.append(dict(face_id=face_id,position=position.tolist(),uv=uv.tolist(),thickness=1+face_id*.2+position@[.1,.2,.3]))
field=dict(schema=1,state='current',geometry_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),coordinate_space='cad',length_unit='mm',samples=samples,coverage_verified=False)
(p/'field.json').write_text(json.dumps(field))
'''
    subprocess.run([python, '-c', code, str(tmp_path)], env=env, check=True, capture_output=True)
    return tmp_path / 'two-bodies.brep', json.loads((tmp_path / 'field.json').read_text())


def _await_mesh(dialog):
    from PySide6.QtWidgets import QApplication
    deadline = time.monotonic() + 45
    while dialog.task is not None and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.01)
    assert dialog.mesh is not None, dialog.status.text()


@pytest.mark.parametrize('mode,grouping,cad_unit', [('tri-only','body','mm'), ('quad-dom','body','m'), ('quad-dom','all','mm')])
def test_multibody_per_face_thickness_masks_adopt_and_remesh(two_body_field, qt_widgets, mode, grouping, cad_unit):
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
    from caelab_prep.reconstruction.cad_bindings import model_bindings
    sys.path.insert(0, str(Path(__file__).parents[1]))
    from test_node_morph import opened_grid
    source, field = two_body_field
    field['length_unit'] = cad_unit
    folder = source.parent / 'model'
    opened_grid(folder)
    host = MainWindow(enable_viewport=False)
    host.session.open_rad(folder / 'model/morph_0000.rad')
    dialog = CadMeshingDialog(host, source=source, enable_preview=False, cad_metadata={'thickness_field': field})
    dialog.unit.setCurrentText(cad_unit)
    dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData(mode))
    dialog.grouping.setCurrentIndex(dialog.grouping.findData(grouping))
    dialog.faces.setText('7, 2')
    before = host.session.document.tokens()
    try:
        retained = None
        for operation in ('append', 'replace'):
            dialog.operation.setCurrentIndex(dialog.operation.findData(operation))
            dialog.size.setValue(.9 if operation == 'append' else .65)
            dialog.start(); _await_mesh(dialog)
            mesh = dialog.mesh
            assert mesh.report['thickness_mapping']['adoptable']
            assert mesh.report['selected_face_ids'] == [7, 2]
            assert dialog.regions.rowCount() == (1 if grouping == 'all' else 2)
            factor = 1000. if cad_unit == 'm' else 1.
            expected = []
            for _, blocks, _, faces in dialog._parts:
                values = []
                for kind, cells in blocks.items():
                    tags = mesh.face_ids if kind == 'triangle' else mesh.quad_face_ids
                    selected = tags[np.isin(tags, faces)]
                    centres = mesh.points[cells].mean(axis=1)
                    values.extend((1 + selected * .2 + centres @ [.1,.2,.3]) * factor)
                expected.append(values)
            result = dialog.adopt()
            assert result, dialog.status.text()
            ids = [part['part_id'] for part in result['parts']]
            if retained is not None:
                assert ids == retained
            retained = ids
            bindings = model_bindings(host.session)
            assert len(bindings) == len(ids)
            assert {owner for binding in bindings for owner in binding['body_ids']} == {'solid:0','solid:1'}
            for part, expected_values in zip(result['parts'], expected):
                by_id = {}
                for resource in host.session._deck_resources():
                    for card in resource.cards:
                        if card.keyword in (f"/SHELL/{part['part_id']}", f"/SH3N/{part['part_id']}"):
                            for index in card.data:
                                row = resource.lines[index]
                                by_id[int(row[:10])] = float(row[80:100])
                assert [by_id[eid] for eid in part['element_ids']] == pytest.approx(expected_values, rel=1e-10)
            if operation == 'append': appended = host.session.document.tokens()
        host.session.undo(); assert host.session.document.tokens() == appended
        host.session.undo(); assert host.session.document.tokens() == before
    finally:
        dialog.close(); host._allow_close = True; host.close()


class _Plane:
    def Value(self, u, v): return (u, v, 0.)
    def D1(self, u, v):
        return tuple(SimpleNamespace(x=x,y=y,z=z) for x,y,z in ((u,v,0.),(1.,0.,0.),(0.,1.,0.)))


def _samples():
    return [{'face_id':0,'position':[x,y,0.],'uv':[x,y],'thickness':1+x+2*y}
            for x,y in ((0.,0.),(1.,0.),(1.,1.),(0.,1.))]


def test_explicit_uv_must_match_xyz_and_conflicts_are_not_averaged():
    reference=np.array([row['position'] for row in _samples()]); uv=reference[:,:2]
    records=_samples();records[0]['uv']=[.1,.1]
    with pytest.raises(ValueError,match='not on the stated'):
        interpolate_face(_Plane(),records,[[.5,.5,0.]],reference,uv)
    records=_samples();records.append({**records[0],'thickness':9.})
    with pytest.raises(ValueError,match='Conflicting'):
        interpolate_face(_Plane(),records,[[.5,.5,0.]],reference,uv)


def test_stale_schema_unit_and_periodic_sample_fields_rejected():
    field=dict(schema=1,state='current',geometry_sha256='a'*64,coordinate_space='cad',length_unit='mm',samples=_samples())
    for changes in ({'schema':2},{'state':'stale_geometry'},{'geometry_sha256':'b'*64},
                    {'length_unit':'m'},{'faces':[{'face_id':0,'periodic':True}]}):
        with pytest.raises(ValueError):
            validate_field({**field,**changes},source_sha256='a'*64,length_unit='mm')


def test_thickness_interpolation_preflights_actual_available_memory(monkeypatch):
    from caelab_prep.application import storage
    samples = _samples()
    reference = np.array([row['position'] for row in samples])
    monkeypatch.setattr(storage, 'available_memory', lambda: 0)
    with pytest.raises(storage.ResourceCapacityError, match='memory'):
        interpolate_face(_Plane(), samples, [[.5,.5,0.]], reference, reference[:,:2])


@pytest.mark.parametrize('failure_call',[1,2,3])
def test_mesh_mapping_propagates_capacity_failure_at_every_stage(monkeypatch,failure_call):
    from caelab_prep.application import storage
    from caelab_prep.reconstruction.cad_thickness import map_mesh_thickness
    samples = _samples(); points = np.array([row['position'] for row in samples])
    triangles = np.array([[0,1,2],[0,2,3]],dtype=int); faces = np.array([0,0])
    field = {'samples':samples}; geometry=SimpleNamespace(faces=[SimpleNamespace(surf=_Plane())])
    original = storage.require_memory; calls = []
    def preflight(required_bytes, **kwargs):
        calls.append(kwargs.get('label'))
        if len(calls) == failure_call:
            return original(required_bytes, available_bytes=0, **kwargs)
        return original(required_bytes, available_bytes=10**9, **kwargs)
    monkeypatch.setattr(storage,'require_memory',preflight)
    with pytest.raises(storage.ResourceCapacityError,match='memory'):
        map_mesh_thickness(geometry,field,points,triangles,faces,np.empty((0,4),int),np.empty(0,int),
                           points,triangles,faces,points[triangles][:,:,:2])
    assert len(calls) == failure_call


def test_current_mesh_adoption_rechecks_source_bytes(two_body_field, qt_widgets):
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
    sys.path.insert(0, str(Path(__file__).parents[1]))
    from test_node_morph import opened_grid
    source, field = two_body_field
    folder = source.parent / 'stale-model'
    opened_grid(folder)
    host = MainWindow(enable_viewport=False)
    host.session.open_rad(folder / 'model/morph_0000.rad')
    dialog = CadMeshingDialog(host, source=source, enable_preview=False, cad_metadata={'thickness_field':field})
    dialog.faces.setText('7,2')
    try:
        before = host.session.document.tokens()
        dialog.start(); _await_mesh(dialog)
        source.write_bytes(source.read_bytes() + b'\n')
        assert dialog.adopt() is None
        assert 'changed since generation' in dialog.status.text()
        assert host.session.document.tokens() == before
    finally:
        dialog.close(); host._allow_close = True; host.close()
