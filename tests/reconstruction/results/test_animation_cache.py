from dataclasses import replace
from pathlib import Path
import os
import numpy as np
import pytest
from caelab_prep.reconstruction.results import ResultField,Provenance,ResultError
from caelab_prep.reconstruction.results.animation_cache import update_animation_cache,AnimationCacheSource,cache_manifest
from test_strengths import solid_fixture


def setup(tmp_path):
    paths=[tmp_path/f'ownA{i:03d}' for i in [1,2,3]]
    for i,p in enumerate(paths):p.write_bytes(bytes([i])*8)
    base,_,_=solid_fixture();frames={p:replace(base,time=float(i),points=base.points+[0,0,i],provenance=Provenance.of(p,'authored','1')) for i,p in enumerate(paths)}
    reads=[]
    def reader(path,units=None):reads.append(path);return frames[path]
    return paths,frames,reads,reader


def same(actual,expected):
    for name in ['points','cell_types','node_ids','element_ids','part_ids']:np.testing.assert_array_equal(getattr(actual,name),getattr(expected,name))
    assert actual.cells==expected.cells and actual.time==expected.time and actual.provenance==expected.provenance
    assert actual.geometry_state==expected.geometry_state and actual.length_unit==expected.length_unit
    assert actual.fields.keys()==expected.fields.keys()
    for key in actual.fields:
        a,b=actual.fields[key],expected.fields[key];np.testing.assert_array_equal(a.values,b.values);np.testing.assert_array_equal(a.coverage,b.coverage)
        assert (a.unit,a.quantity,a.basis,a.components,a.value_form)==(b.unit,b.quantity,b.basis,b.components,b.value_form)


def test_incremental_cache_reuses_existing_frames_and_vtk_reads_every_step(tmp_path):
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy
    paths,frames,reads,reader=setup(tmp_path);target=tmp_path/'own.vtkhdf'
    result=update_animation_cache(paths[:1],target,reader=reader);assert result['rebuilt'] and result['files']==1
    source=AnimationCacheSource(target);same(source.frame(0),frames[paths[0]])
    result=update_animation_cache(paths,target,reader=reader);assert not result['rebuilt'] and result['appended']==2 and reads==paths
    same(source.frame(0),frames[paths[0]])  # old prefix snapshot remains readable
    source=AnimationCacheSource(target)
    for i,path in enumerate(paths):
        same(source.frame(i),frames[path]);r=vtk.vtkHDFReader();r.SetFileName(str(target));r.SetStep(i);r.Update();grid=r.GetOutput()
        assert r.GetNumberOfSteps()==3;np.testing.assert_array_equal(vtk_to_numpy(grid.GetPoints().GetData()),frames[path].points)
        np.testing.assert_array_equal(vtk_to_numpy(grid.GetPointData().GetArray('NativeNodeId')),frames[path].node_ids)
    update_animation_cache(paths,target,reader=reader);assert reads==paths


def test_cache_build_and_append_flush_through_writable_descriptor(tmp_path,monkeypatch):
    """Exercise Windows' write-access requirement on every platform."""
    paths,frames,reads,reader=setup(tmp_path);target=tmp_path/'own.vtkhdf'
    original=os.fsync
    def require_write_access(fd):
        os.write(fd,b'')  # A read-only descriptor raises EBADF without altering data.
        original(fd)
    monkeypatch.setattr(os,'fsync',require_write_access)
    update_animation_cache(paths[:1],target,reader=reader)
    update_animation_cache(paths,target,reader=reader)
    source=AnimationCacheSource(target)
    assert len(source)==3 and reads==paths
    for index,path in enumerate(paths):same(source.frame(index),frames[path])


def test_failed_append_rolls_back_exact_existing_dataset_and_source_rewrite_rebuilds(tmp_path):
    paths,frames,reads,reader=setup(tmp_path);target=tmp_path/'own.vtkhdf';update_animation_cache(paths[:1],target,reader=reader);before=cache_manifest(target)
    def bad(path,units=None):
        if path==paths[2]:raise RuntimeError('injected malformed partial frame')
        return reader(path,units)
    with pytest.raises(RuntimeError,match='partial'):update_animation_cache(paths,target,reader=bad)
    assert cache_manifest(target)==before and len(AnimationCacheSource(target))==1;same(AnimationCacheSource(target).frame(0),frames[paths[0]])
    paths[0].write_bytes(b'changed source');frames[paths[0]]=replace(frames[paths[0]],provenance=Provenance.of(paths[0],'authored','1'))
    result=update_animation_cache(paths[:2],target,reader=reader);assert result['rebuilt'] and result['files']==2


def test_changed_source_during_read_and_cancel_cannot_publish_half_frame(tmp_path):
    paths,frames,reads,reader=setup(tmp_path);target=tmp_path/'own.vtkhdf'
    def changed(path,units=None):
        value=reader(path,units);path.write_bytes(b'still writing');return value
    with pytest.raises(ResultError,match='SOURCE_CHANGED'):update_animation_cache(paths[:1],target,reader=changed)
    assert not target.exists()
    def cancelled():raise InterruptedError('cancelled')
    with pytest.raises(InterruptedError):update_animation_cache(paths,target,reader=reader,check_cancelled=cancelled)
    assert not target.exists()


def test_variable_topology_new_field_nan_and_exact_uint64(tmp_path):
    paths,frames,reads,reader=setup(tmp_path);large=2**63+9
    for p in paths:frames[p]=replace(frames[p],node_ids=np.arange(large,large+5,dtype=np.uint64))
    f=frames[paths[1]];frames[paths[1]]=replace(f,cells=f.cells[:1],cell_types=f.cell_types[:1],element_ids=f.element_ids[:1],part_ids=f.part_ids[:1],fields={'S':replace(f.fields['S'],values=f.fields['S'].values[:1],coverage=None),'phase':ResultField('phase','node',[0,10,np.nan,30,40],'deg',value_form='component_phase')})
    target=tmp_path/'own.vtkhdf';update_animation_cache(paths,target,reader=reader);source=AnimationCacheSource(target)
    for i,path in enumerate(paths):same(source.frame(i),frames[path])


def test_interrupted_journal_is_rebuilt_and_native_id_availability_never_filled(tmp_path):
    paths,frames,reads,reader=setup(tmp_path);target=tmp_path/'own.vtkhdf';update_animation_cache(paths[:1],target,reader=reader)
    Path(str(target)+'.incomplete').write_text('interrupted write')
    with pytest.raises(ResultError,match='INCOMPLETE'):AnimationCacheSource(target)
    assert update_animation_cache(paths[:1],target,reader=reader)['rebuilt']
    frames[paths[1]]=replace(frames[paths[1]],node_ids=None)
    with pytest.raises(ResultError,match='CACHE_IDS'):update_animation_cache(paths[:2],target,reader=reader)
    assert len(AnimationCacheSource(target))==1


def test_public_animation_binary_to_cache_exact_source_and_native_vtk_frames(tmp_path):
    root=os.environ.get('BEIDPREP_PUBLIC_RESULTS')
    if not root:pytest.skip('pinned public animation corpus not configured')
    from caelab_prep.reconstruction.results import read_animation
    paths=[Path(root)/'columnA001',Path(root)/'columnA002'];target=tmp_path/'column.vtkhdf';units={'length':'mm','time':'ms','stress':'GPa'}
    update_animation_cache(paths[:1],target,units=units);update_animation_cache(paths,target,units=units);source=AnimationCacheSource(target)
    for i,p in enumerate(paths):same(source.frame(i),read_animation(p,units=units))


def test_1024_frames_appendable_manifest_large_metadata_and_native_reader(tmp_path,monkeypatch):
    import h5py,json,time,vtk
    from vtk.util.numpy_support import vtk_to_numpy
    from caelab_prep.reconstruction.results import animation_cache as cache
    base,_,_=solid_fixture();paths=[tmp_path/f'ownA{i:04d}' for i in range(1024)]
    for path in paths:path.write_bytes(b'own frame')
    large='Native provenance annotation Ελληνικά 한국어. '*6000
    reads=[];manifest_writes=[];original=cache._append_json
    def append(group,name,value):
        if name=='manifest':manifest_writes.append(len(json.dumps(value)))
        return original(group,name,value)
    monkeypatch.setattr(cache,'_append_json',append)
    def reader(path,units=None):
        index=int(path.name[4:]);reads.append(index)
        return replace(base,time=float(index),points=base.points+[0,0,index],metadata={'native_note':large if index in (0,1023) else str(index)},provenance=Provenance.of(path,'authored','1'))
    target=tmp_path/'long.vtkhdf';started=time.monotonic()
    update_animation_cache(paths[:512],target,reader=reader);first=time.monotonic()-started
    started=time.monotonic();update_animation_cache(paths,target,reader=reader);second=time.monotonic()-started
    assert reads==list(range(1024)) and len(manifest_writes)==1024 and max(manifest_writes)<1024
    with h5py.File(target,'r') as handle:
        replica=handle['Replica'];assert replica.attrs['schema']==3
        assert replica['manifest'].shape==replica['metadata'].shape==(1024,)
        assert sum(len(v) for v in replica['manifest'][:])>100_000
        assert len(replica['metadata'][0])>100_000
        assert 'manifest' not in replica.attrs and 'metadata' not in replica.attrs
    source=AnimationCacheSource(target)
    for index in (0,511,512,1023):
        actual=source.frame(index);assert actual.time==index
        assert actual.metadata['native_note']==(large if index in (0,1023) else str(index))
        np.testing.assert_array_equal(actual.points,base.points+[0,0,index])
    native=vtk.vtkHDFReader();native.SetFileName(str(target));native.SetStep(1023);native.Update()
    assert native.GetNumberOfSteps()==1024
    np.testing.assert_array_equal(vtk_to_numpy(native.GetOutput().GetPoints().GetData()),base.points+[0,0,1023])
    print(json.dumps({'cache_frames':1024,'first_512_seconds':first,'append_512_seconds':second,'bytes':target.stat().st_size,'max_manifest_row_bytes':max(manifest_writes),'large_metadata_bytes':len(large.encode())}))
