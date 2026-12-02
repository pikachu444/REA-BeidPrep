"""Interior improvement may never buy quality by changing the fixed domain."""
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from caelab_prep.reconstruction.cad_volume_quality import (
    _assess_candidate, _metrics, improve_volume_mesh,
)


def star_mesh(*, regular=False):
    points = np.array(((0., 0., 0.), (1., 0., 0.), (.5, np.sqrt(3)/2, 0.),
                       (.5, np.sqrt(3)/6, np.sqrt(2/3))))
    center = points.mean(axis=0) * (1. if regular else .04)
    points = np.vstack((points, center))
    skin = np.array(((1, 2, 3), (0, 3, 2), (0, 1, 3), (0, 2, 1)), np.int64)
    return dict(points=points, tetrahedra=np.column_stack((np.full(4, 4), skin)),
                body_ids=np.zeros(4, np.int64), triangles=skin, face_ids=np.zeros(4, np.int64),
                quads=np.empty((0, 4), np.int64), quad_face_ids=np.empty(0, np.int64),
                boundary_edges=np.empty((0, 2), np.int64), boundary_edge_ids=np.empty(0, np.int64))


def test_real_quality_improvement_keeps_fixed_domain():
    before, after = star_mesh(), star_mesh(regular=True)
    original = {key: value.copy() for key, value in before.items()}
    result = _assess_candidate(before, after, _metrics(before))
    assert result['0']['below_threshold'] == 0
    assert result['0']['minimum_quality'] > _metrics(before)['0']['minimum_quality']
    assert all(np.array_equal(value, before[key]) for key, value in original.items())


@pytest.mark.parametrize('change, message', [
    ('boundary_node', 'boundary node'), ('face_owner', 'facet, edge or owner'),
    ('remove_cell', 'body volume'), ('inverted_cell', 'positive signed volume'),
    ('duplicate_cell', 'equally oriented shared faces'),
])
def test_invalid_candidate_is_rejected_even_when_other_cells_improve(change, message):
    before, after = star_mesh(), star_mesh(regular=True)
    if change == 'boundary_node': after['points'][0, 0] = -.001
    elif change == 'face_owner': after['face_ids'][0] = 1
    elif change == 'remove_cell':
        after['tetrahedra'] = after['tetrahedra'][:-1]
        after['body_ids'] = after['body_ids'][:-1]
    elif change == 'inverted_cell': after['tetrahedra'][0, [1, 2]] = after['tetrahedra'][0, [2, 1]]
    elif change == 'duplicate_cell': after['tetrahedra'][0] = after['tetrahedra'][1]
    with pytest.raises(ValueError, match=message):
        _assess_candidate(before, after, _metrics(before))


def test_equal_volume_and_quality_cannot_swap_cad_body_ownership():
    def pair(regular):
        a, b = star_mesh(regular=regular), star_mesh(regular=regular)
        b['points'] = b['points'] + [3., 0., 0.]
        for key in ('tetrahedra', 'triangles'): b[key] += 5
        b['body_ids'] += 1
        b['face_ids'] += 1
        return {key: np.concatenate((a[key], b[key])) for key in a}
    before, after = pair(False), pair(True)
    after['body_ids'] = 1 - after['body_ids']
    with pytest.raises(ValueError, match='oriented boundary of a CAD body'):
        _assess_candidate(before, after, _metrics(before))


def test_worse_minimum_quality_does_not_pass():
    before, after = star_mesh(), star_mesh()
    after['points'][4] *= .5
    with pytest.raises(ValueError, match='worsened a body quality'):
        _assess_candidate(before, after, _metrics(before))


def test_rejected_native_candidate_returns_original_arrays_and_uv(monkeypatch):
    from caelab_prep.reconstruction import cad_mesh_pipeline
    monkeypatch.setitem(sys.modules, 'netgen.meshing', SimpleNamespace(MeshingParameters=lambda **values: values))
    before, after = star_mesh(), star_mesh(regular=True)
    after['points'][0, 0] = -.001
    monkeypatch.setattr(cad_mesh_pipeline, 'read_netgen_mesh', lambda *args: (after, None))
    calls = []
    native = SimpleNamespace(OptimizeVolumeMesh=lambda parameters: calls.append(parameters))
    uv = object()
    retained, retained_uv, report = improve_volume_mesh(native, None, before, uv, {'maxh': 1.})
    assert retained is before and retained_uv is uv
    assert report['status'] == 'retained_original' and not report['accepted']
    assert len(calls) == 1 and calls[0]['optimize3d'] == 'ms' and calls[0]['optsteps3d'] == 3


def test_unreadable_native_result_fails_the_recovery(monkeypatch):
    from caelab_prep.reconstruction import cad_mesh_pipeline
    monkeypatch.setitem(sys.modules, 'netgen.meshing', SimpleNamespace(MeshingParameters=dict))
    calls = []
    pending = SimpleNamespace(run_pending=lambda: calls.append('native'))

    def unreadable(*args):
        raise ValueError('Cannot read native result arrays.')

    monkeypatch.setattr(cad_mesh_pipeline, 'read_netgen_mesh', unreadable)
    with pytest.raises(ValueError, match='Cannot read native result arrays'):
        improve_volume_mesh(None, None, star_mesh(), None, {}, pending=pending)
    assert calls == ['native']


def test_native_optimizer_retains_original_local_size_field_and_surface(tmp_path):
    from caelab_prep.reconstruction.geometry_runtime import load_configuration, netgen_runtime
    if not (os.environ.get('CAELAB_NETGEN_ROOT') or os.environ.get('CAELAB_NETGEN_PYTHON')
            or load_configuration().get('netgen')):
        pytest.skip('Configure Netgen OCC for the real native integration.')
    python, env, _ = netgen_runtime()
    env['PYTHONPATH'] = str(Path(__file__).resolve().parents[2] / 'src') + os.pathsep + env.get('PYTHONPATH', '')
    source = tmp_path / 'star.npz'
    np.savez(source, **star_mesh())
    script = '''import json,sys,numpy as np
from types import SimpleNamespace
from netgen.meshing import Mesh,FaceDescriptor
import pyngcore
from caelab_prep.reconstruction.cad_mesh_pipeline import read_netgen_mesh
from caelab_prep.reconstruction.cad_volume_quality import improve_volume_mesh
pyngcore.SetNumThreads(1)
a=dict(np.load(sys.argv[1]));m=Mesh(dim=3);m.AddPoints(a['points'])
fd=m.Add(FaceDescriptor(surfnr=1,domin=1,domout=0,bc=1))
m.AddElements(2,fd,a['triangles'],0,False)
m.AddElements(3,1,a['tetrahedra'][:,[0,2,1,3]],0,False)
m.CalcLocalH(.3,1);local=m.GetLocalH(1)
topology=SimpleNamespace(face_map=[0],edge_map=[])
before,uv=read_netgen_mesh(m,topology)
result,result_uv,report=improve_volume_mesh(m,topology,before,uv,{'maxh':1.,'grading':.3,'nthreads':1})
assert m.GetLocalH(1) is local
assert report['accepted'] and report['candidate']['0']['below_threshold']==0
assert np.array_equal(result['points'][:4],before['points'][:4])
assert result['triangles'] is before['triangles'] and result_uv is uv
open(sys.argv[2],'w').write(json.dumps(report))
'''
    result_path = tmp_path / 'result.json'
    subprocess.run([python, '-c', script, str(source), str(result_path)], env=env,
                   check=True, capture_output=True, timeout=30)
    report = json.loads(result_path.read_text())
    assert report['before']['0']['below_threshold'] == 3
    assert report['candidate']['0']['below_threshold'] == 0
