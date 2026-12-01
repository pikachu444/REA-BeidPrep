"""Native failure ownership and transport; no failed face becomes a candidate."""

import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from caelab_prep.reconstruction.cad_meshing import CadMeshingError, _failure_face_bounds, _triangulation_failure, mesh_cad
from caelab_prep.reconstruction.cad_mesh_job import source_digest


NATIVE = "OCC-Triangulation could not be built for face 2 [occt_status=6; occt_reasons=SelfIntersectingWire|Failure]"


def diagnostic():
    return _triangulation_failure(RuntimeError(NATIVE), SimpleNamespace(
        face_map=[8, 3], face_count=10, chosen=[3, 8]))


def test_native_number_uses_actual_face_map_not_requested_order():
    result = diagnostic()
    assert result['native_face_id'] == 2
    assert result['failed_face_ids'] == [3]
    assert result['face_id_base'] == 0
    assert result['occt_status'] == 6
    assert result['occt_reasons'] == ['SelfIntersectingWire', 'Failure']
    assert result['geometry_changed'] is result['tolerance_changed'] is False


@pytest.mark.parametrize('message', [
    'Another native failure on face 2',
    'OCC-Triangulation could not be built for face 0',
    'OCC-Triangulation could not be built for face 3',
])
def test_unknown_or_out_of_range_failure_never_guesses_a_face(message):
    assert _triangulation_failure(RuntimeError(message), SimpleNamespace(face_map=[8, 3])) is None


def test_legacy_native_failure_keeps_face_but_does_not_invent_wire_diagnosis():
    result = _triangulation_failure(RuntimeError(NATIVE.split(' [')[0]),
                                   SimpleNamespace(face_map=[8, 3], face_count=10, chosen=[3, 8]))
    assert result['failed_face_ids'] == [3]
    assert result['occt_status'] is None and result['occt_reasons'] == []
    assert 'intersecting' not in str(CadMeshingError(result))


def test_location_bounds_use_original_faces_and_unavailable_bounds_remain_absent():
    low, high = SimpleNamespace(x=1., y=2., z=3.), SimpleNamespace(x=4., y=6., z=8.)
    faces = [object(), object(), object(), SimpleNamespace(bounding_box=(low, high))]
    topology = SimpleNamespace(complete=SimpleNamespace(faces=faces))
    assert _failure_face_bounds(topology, [3, 1]) == {'3': [[1., 2., 3.], [4., 6., 8.]]}


@pytest.mark.parametrize('corrupt', [None, 'source', 'reasons'])
def test_isolated_failure_preserves_input_and_never_publishes(tmp_path, monkeypatch, corrupt):
    from caelab_prep.reconstruction import netgen_fill, worker_paths

    source = tmp_path / 'source.brep'
    source.write_bytes(b'unchanged source')
    details = diagnostic()
    details['source_sha256'] = 'wrong input' if corrupt == 'source' else source_digest(source)
    if corrupt == 'reasons':
        details['occt_reasons'] = None
    script = tmp_path / 'failure_worker.py'
    script.write_text(
        'import json,sys\nfrom pathlib import Path\n'
        f'details={details!r}\n'
        "(Path(sys.argv[2])/'failure.json').write_text(json.dumps(details))\n"
        "print('native traceback retained')\nraise SystemExit(7)\n"
    )
    monkeypatch.setattr(netgen_fill, '_runtime', lambda: (sys.executable, os.environ.copy(), 'protocol'))
    monkeypatch.setattr(worker_paths, 'worker_script', lambda module: script)
    with pytest.raises(RuntimeError) as result:
        mesh_cad(source, size=3, face_ids=[3, 8], output=tmp_path / 'never-published')
    assert source.read_bytes() == b'unchanged source'
    assert not (tmp_path / 'never-published').exists()
    if corrupt:
        assert type(result.value) is RuntimeError
        assert 'exit 7' in str(result.value)
    else:
        assert isinstance(result.value, CadMeshingError)
        assert result.value.diagnostics['failed_face_ids'] == [3]
        assert result.value.diagnostics['source_path'] == str(source)
        assert 'native traceback retained' in result.value.worker_output


@pytest.mark.parametrize('mode', ['tri-only', 'quad-dom'])
def test_real_native_failed_subset_keeps_original_brep_and_global_face_id(tmp_path, mode):
    if not os.environ.get('CAELAB_NETGEN_ROOT'):
        pytest.skip('Configure the patched Netgen runtime for actual CAD integration.')
    from caelab_prep.reconstruction.netgen_fill import _runtime

    python, env, _ = _runtime()
    source = tmp_path / 'crossing-trim.brep'
    code = '''from netgen.occ import WorkPlane, Compound, Box, Pnt
import sys
bad=WorkPlane().MoveTo(0,0).LineTo(2,2).LineTo(0,2).LineTo(2,0).Close().Face()
Compound([Box(Pnt(5,0,0),Pnt(6,1,1)),bad]).WriteBrep(sys.argv[1])
'''
    subprocess.run([python, '-c', code, str(source)], env=env, capture_output=True, check=True)
    before = source.read_bytes()
    with pytest.raises(CadMeshingError) as result:
        mesh_cad(source, size=3, curvature_safety=2, face_ids=[2, 6], surface_mode=mode,
                 structured=mode != 'tri-only',
                 output=tmp_path / 'never-published')
    details = result.value.diagnostics
    assert details['native_face_id'] == 2 and details['failed_face_ids'] == [6]
    assert details['occt_status'] == 6
    assert set(details['failed_face_bounds']) == {'6'}
    low, high = details['failed_face_bounds']['6']
    assert low == pytest.approx([0., 0., 0.], abs=2e-7)
    assert high == pytest.approx([2., 2., 0.], abs=2e-7)
    assert source.read_bytes() == before
    assert not (tmp_path / 'never-published').exists()
