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


def test_cancellation_inside_a_grid_preserves_each_completed_point(tmp_path):
    solid=box(10,10,2);sources=pair(solid);solves=0
    def profile(frame,event,arg):
        nonlocal solves
        if event=='call' and frame.f_code is freeform._middle.__code__:solves+=1
    previous=sys.getprofile();sys.setprofile(profile)
    try:
        with pytest.raises(ExtractionCancelled):
            freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path,cancel=lambda:solves>=11)
    finally:sys.setprofile(previous)
    manifest=json.loads((tmp_path/'checkpoint.json').read_text())
    assert manifest['point_layout']=='sparse-v1' and manifest['solved_point_count']==11
    result,calls=solve_calls(lambda:freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path))
    assert result.checkpoint_reused_points==11 and calls==158 and result.solved_points==158
    assert surface_area(result.shape)==pytest.approx(100.,abs=1e-8)


def test_periodic_partial_save_is_durable_before_the_grid_finishes(tmp_path,monkeypatch):
    solid=box(10,10,2);sources=pair(solid);solves=0
    def profile(frame,event,arg):
        nonlocal solves
        if event=='call' and frame.f_code is freeform._middle.__code__:solves+=1
    def stop(event,**state):
        if event=='checkpoint_saved':raise ExtractionCancelled('interrupt immediately after periodic commit')
    previous=sys.getprofile();sys.setprofile(profile)
    try:
        with monkeypatch.context() as context:
            context.setattr(freeform.time,'monotonic',lambda:float(solves))
            with pytest.raises(ExtractionCancelled):
                freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path,observer=stop,time_limit_seconds=None)
    finally:sys.setprofile(previous)
    manifest=json.loads((tmp_path/'checkpoint.json').read_text())
    assert manifest['point_layout']=='sparse-v1' and manifest['solved_point_count']==5
    result,calls=solve_calls(lambda:freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path))
    assert result.checkpoint_reused_points==5 and calls==164


def test_finite_group_checkpoint_is_distinct_and_resumes_its_own_metric(tmp_path):
    solid=box(10,10,2);sources=pair(solid)
    groups=((sources[0],),(sources[1],))
    with pytest.raises(ExtractionCancelled):
        freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path,
                                   support_groups=groups,observer=stop_after_points)
    manifest=json.loads((tmp_path/'checkpoint.json').read_text())
    assert manifest['fingerprint']['schema']==2
    assert manifest['fingerprint']['distance_domain']=='trimmed_original_face_groups'
    result,calls=solve_calls(lambda:freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path,support_groups=groups))
    assert calls==0 and result.checkpoint_reused_points==169
    assert result.support_groups==groups and surface_area(result.shape)==pytest.approx(100.,abs=1e-8)
    states=[]
    def stop(event,**state):
        if event=='checkpoint_loaded':
            states.append(state['state'])
            raise ExtractionCancelled('checked incompatible distance semantics')
    with pytest.raises(ExtractionCancelled):
        freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path,observer=stop)
    assert states==['fingerprint_mismatch']


@pytest.mark.parametrize('checkpoint',[False,True])
def test_group_membership_is_checked_without_a_checkpoint(tmp_path,checkpoint):
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.gp import gp_Pln,gp_Pnt,gp_Dir
    solid=box(10,10,2);sources=pair(solid)
    interior=BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0,0,1),gp_Dir(0,0,1)),0.,10.,0.,10.).Face()
    groups=((sources[0],),(sources[1],interior))
    with pytest.raises(ValueError,match='original solid faces'):
        freeform.fit_medial_surface(*sources,solid,support_groups=groups,
                                   checkpoint_directory=tmp_path if checkpoint else None)


def test_normal_group_checkpoint_cannot_reuse_unconstrained_newton_points(tmp_path):
    solid=box(10,10,2);sources=pair(solid);groups=((sources[0],),(sources[1],))
    with pytest.raises(ExtractionCancelled):
        freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path,
                                   support_groups=groups,observer=stop_after_points)
    states=[]
    def observe(event,**state):
        if event=='checkpoint_loaded':states.append(state['state'])
        if event=='fit_enter':raise ExtractionCancelled('normal points saved')
    with pytest.raises(ExtractionCancelled):
        freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path,support_groups=groups,
                                   group_point_method='normal_first_exit',observer=observe)
    assert states==['fingerprint_mismatch']
    manifest=json.loads((tmp_path/'checkpoint.json').read_text())
    assert manifest['fingerprint']['schema']==3
    assert manifest['fingerprint']['group_point_method']=='normal_first_exit'
    result=freeform.fit_medial_surface(*sources,solid,checkpoint_directory=tmp_path,support_groups=groups,
                                      group_point_method='normal_first_exit')
    assert result.solved_points==0 and result.checkpoint_reused_points==169
    assert result.source_parameter_bounds is None and result.source_parameterization=='original_trim_coons'
    assert surface_area(result.shape)==pytest.approx(100.,abs=1e-8)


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
