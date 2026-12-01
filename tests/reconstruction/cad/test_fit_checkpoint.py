import json
import sys

import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI',reason='pythonocc-core CAD runtime required')
from fixture_geometry import box
from caelab_prep.reconstruction.cad import freeform
from caelab_prep.reconstruction.cad.audit import surface_area,surface_samples
from caelab_prep.reconstruction.cad.midsurface import _faces,ExtractionCancelled


def pair(shape):return sorted(_faces(shape),key=surface_area,reverse=True)[:2]


def stop_after_points(event,**state):
    if event=='fit_enter':raise ExtractionCancelled('intentional interruption after durable points')


def solve_calls(function):
    calls=0
    def profile(frame,event,arg):
        nonlocal calls
        if event=='call' and frame.f_code is freeform._middle.__code__:calls+=1
    previous=sys.getprofile();sys.setprofile(profile)
    try:result=function()
    finally:sys.setprofile(previous)
    return result,calls


def test_interrupted_points_resume_without_resolving_but_fit_checks_run_again(tmp_path,monkeypatch):
    solid=box(10,10,2);sources=pair(solid)
    with pytest.raises(ExtractionCancelled):
        freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path,
                                   input_sha256='a'*64,observer=stop_after_points)
    manifest=json.loads((tmp_path/'checkpoint.json').read_text())
    assert manifest['solved_point_count']==169
    fitted=[];original=freeform._tensor_surface
    def observe_fit(*args):
        fitted.append(True);return original(*args)
    monkeypatch.setattr(freeform,'_tensor_surface',observe_fit)
    result,calls=solve_calls(lambda:freeform.fit_medial_surface(*sources,solid,
        checkpoint_directory=tmp_path,input_sha256='a'*64))
    assert calls==0 and result.solved_points==0 and result.checkpoint_reused_points==169
    assert fitted and result.maximum_sampled_balance_error<1e-10
    assert surface_area(result.shape)==pytest.approx(100.)


@pytest.mark.parametrize('change',['geometry','input_hash','point_tolerance','payload'])
def test_mismatched_or_damaged_checkpoint_recomputes_current_geometry(tmp_path,change):
    solid=box(10,10,2);sources=pair(solid);input_hash='a'*64;tolerance=1e-4
    with pytest.raises(ExtractionCancelled):
        freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path,
                                   input_sha256=input_hash,observer=stop_after_points)
    if change=='geometry':solid=box(10,10,3);sources=pair(solid)
    elif change=='input_hash':input_hash='b'*64
    elif change=='point_tolerance':tolerance=1e-6
    else:
        manifest=json.loads((tmp_path/'checkpoint.json').read_text())
        (tmp_path/manifest['payload']).write_bytes(b'damaged payload')
    states=[]
    def observer(event,**state):
        if event=='checkpoint_loaded':states.append(state['state'])
    result,calls=solve_calls(lambda:freeform.fit_medial_surface(*sources,solid,
        checkpoint_directory=tmp_path,input_sha256=input_hash,balance_tolerance=tolerance,observer=observer))
    assert calls==169 and result.checkpoint_reused_points==0 and result.solved_points==169
    assert states and states[0]!='matched'
    expected=1.5 if change=='geometry' else 1.
    assert all(point.Z()==pytest.approx(expected) for point in surface_samples(result.shape,5))


def test_concurrent_writers_never_associate_another_fingerprint_with_points(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    import numpy as np
    from caelab_prep.reconstruction.cad import fit_checkpoint
    barrier=Barrier(2);original=fit_checkpoint.np.savez_compressed
    def simultaneous_payloads(stream,**arrays):
        original(stream,**arrays);stream.flush();barrier.wait(timeout=5)
    monkeypatch.setattr(fit_checkpoint.np,'savez_compressed',simultaneous_payloads)
    grid=np.linspace(0.,1.,5)
    def publish(label,height):
        cache={(float(u),float(v)):(np.array([u,v,height]),2.,True) for u in grid for v in grid}
        fit_checkpoint.MedialPointCheckpoint(tmp_path,{'solid':label}).save(grid,grid,cache)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(publish,'A',1.),pool.submit(publish,'B',8.)]
        for future in futures:future.result()
    manifest=json.loads((tmp_path/'checkpoint.json').read_text())
    selected=manifest['fingerprint']['solid'];expected=1. if selected=='A' else 8.
    checkpoint=fit_checkpoint.MedialPointCheckpoint(tmp_path,{'solid':selected})
    _,_,cache=checkpoint.load()
    assert checkpoint.state=='matched' and all(point[2]==expected for point,_,_ in cache.values())
    other=fit_checkpoint.MedialPointCheckpoint(tmp_path,{'solid':'B' if selected=='A' else 'A'})
    assert other.load() is None and other.state=='fingerprint_mismatch'
    assert len(list(tmp_path.glob('points-*.npz')))==2


@pytest.mark.parametrize('manifest',['[]','null','123','"bad"'])
def test_nonobject_manifest_is_an_explicit_cache_miss(tmp_path,manifest):
    from caelab_prep.reconstruction.cad.fit_checkpoint import MedialPointCheckpoint
    (tmp_path/'checkpoint.json').write_text(manifest)
    checkpoint=MedialPointCheckpoint(tmp_path,{})
    assert checkpoint.load() is None and checkpoint.state.startswith('invalid:')


def test_reused_points_are_reclassified_with_the_current_solid_policy(tmp_path):
    from caelab_prep.reconstruction.cad.fit_checkpoint import MedialPointCheckpoint
    solid=box(10,10,2);sources=pair(solid)
    with pytest.raises(ExtractionCancelled):
        freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path,observer=stop_after_points)
    manifest=json.loads((tmp_path/'checkpoint.json').read_text())
    checkpoint=MedialPointCheckpoint(tmp_path,manifest['fingerprint'])
    u,v,cache=checkpoint.load()
    # Simulate a previous classification policy. Point coordinates and their
    # geometry/solver fingerprint remain identical and are reusable.
    checkpoint.save(u,v,{key:(point,thickness,False) for key,(point,thickness,_) in cache.items()})
    result,calls=solve_calls(lambda:freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path))
    assert calls==0 and result.checkpoint_reused_points==169
    assert result.checkpoint_reclassified_points==169 and len(result.thickness_samples)>50
