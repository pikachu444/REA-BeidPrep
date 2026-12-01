"""Incremental, locked temporal VTKHDF animation cache.

The public VTKHDF temporal layout is written directly with h5py. A private
metadata group preserves native field semantics and provenance without asking
VTK to infer units. A journal marks incomplete mutations; normal failures roll
back appended extents, and interrupted writes require a rebuild.
"""
from dataclasses import asdict
from pathlib import Path
from collections.abc import Mapping
from contextlib import contextmanager
import hashlib,json,os,tempfile
from urllib.parse import quote
import numpy as np
from filelock import FileLock, Timeout
from .contracts import Provenance,ResultError,ResultField,ResultFrame


def _json(value):
    if isinstance(value,Mapping):return {str(k):_json(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):return [_json(v) for v in value]
    if isinstance(value,np.ndarray):return value.tolist()
    if isinstance(value,np.generic):return value.item()
    return value


def _dump(value):return json.dumps(_json(value),allow_nan=False,separators=(',',':'))


def file_signature(path):
    path=Path(path).resolve();stat=path.stat()
    return {'path':str(path),'size':stat.st_size,'mtime_ns':stat.st_mtime_ns}


def _lock(path):
    # Read-only delivered caches must not require writes beside the source.
    # Writers and readers use the same canonical-path key across processes.
    from ...product_identity import data_directory
    folder=data_directory('locks','animation-cache');folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    key=hashlib.sha256(os.fsencode(os.path.normcase(str(Path(path).resolve())))).hexdigest()
    return FileLock(str(folder/(key+'.lock')))
def _journal(path):return Path(str(path)+'.incomplete')


@contextmanager
def _read_lock(path,check_cancelled):
    lock=_lock(path)
    while True:
        check_cancelled()
        try:lock.acquire(timeout=.1);break
        except Timeout:continue
    try:
        check_cancelled();yield
    finally:lock.release()


def _cache_provenance(path,check_cancelled):
    digest=hashlib.sha256()
    with open(path,'rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            check_cancelled();digest.update(block)
    return Provenance(str(path),digest.hexdigest(),'replica-animation-cache','1')


def _text_dataset(group,name,value):
    import h5py
    if name not in group:group.create_dataset(name,data=_dump(value),dtype=h5py.string_dtype('utf-8'))
    else:group[name][()]=_dump(value)


def _read_json(group,name,default=None):
    if name in group:return json.loads(group[name][()])
    return json.loads(group.attrs.get(name,_dump(default)))  # schema 1 read compatibility


def _append_json(group,name,value):
    dataset=group[name];index=len(dataset);dataset.resize((index+1,));dataset[index]=_dump(value)


def _manifest(replica):
    if 'manifest' in replica:return [json.loads(value) for value in replica['manifest'].asstr()[:]]
    return _read_json(replica,'manifest',[])


def _frame_metadata(replica,index):
    if 'metadata' in replica:return json.loads(replica['metadata'][index])
    return json.loads(replica['Frames'][str(index)].attrs['metadata'])


def _init(handle):
    import h5py
    g=handle.create_group('VTKHDF');g.attrs['Version']=[2,0];g.attrs['Type']=np.bytes_('UnstructuredGrid')
    for name in ('PointData','CellData'):g.create_group(name)
    steps=g.create_group('Steps');steps.attrs['NSteps']=0
    for name in ('PointDataOffsets','CellDataOffsets'):steps.create_group(name)
    replica=handle.create_group('Replica');replica.attrs['schema']=3
    for name in ('manifest','metadata'):replica.create_dataset(name,shape=(0,),maxshape=(None,),chunks=(256,),dtype=h5py.string_dtype('utf-8'))
    _text_dataset(replica,'arrays',{})


def _append(group,name,data):
    data=np.asarray(data)
    if data.ndim==0:data=data.reshape(1)
    if name not in group:
        shape=(0,)+data.shape[1:];group.create_dataset(name,shape=shape,maxshape=(None,)+shape[1:],dtype=data.dtype,chunks=True)
    dataset=group[name];start=len(dataset);dataset.resize((start+len(data),)+dataset.shape[1:]);dataset[start:]=data
    return start


def _metadata(frame):
    return {'provenance':asdict(frame.provenance),'time':frame.time,'node_id_source':frame.node_id_source,'element_id_source':frame.element_id_source,'length_unit':frame.length_unit,'time_unit':frame.time_unit,'geometry_state':frame.geometry_state,'metadata':_json(frame.metadata),'node_ids':frame.node_ids is not None,'element_ids':frame.element_ids is not None,'part_ids':frame.part_ids is not None,'element_namespaces':frame.element_namespaces is not None,'element_namespace_names':frame.element_namespace_names,'element_id_coverage':frame.element_id_coverage is not None,'fields':{}}


def _append_frame(handle,frame,signature,check_cancelled):
    from ...application.storage import require_disk
    if frame.time is None or not np.isfinite(frame.time):raise ResultError('TIME','a temporal animation cache needs a finite native frame time')
    if frame.tables:raise ResultError('CACHE_TABLES','animation cache cannot discard native nonspatial tables')
    g=handle['VTKHDF'];steps=g['Steps'];replica=handle['Replica'];ordinal=int(steps.attrs['NSteps']);schemas=_read_json(replica,'arrays',{})
    meta=_metadata(frame);n=len(frame.points);m=len(frame.cells);flat=np.fromiter((v for cell in frame.cells for v in cell),dtype=np.int64);offsets=np.r_[0,np.cumsum([len(c) for c in frame.cells],dtype=np.int64)]
    total=n*3*8+len(flat)*8+len(offsets)*8+sum(f.values.nbytes+len(f.coverage) for f in frame.fields.values())+n*16+m*24
    require_disk(Path(handle.filename),total+1024*1024,label='Incremental animation cache')
    if ordinal:
        previous=_frame_metadata(replica,ordinal-1)
        if frame.time<previous['time']:raise ResultError('TIME','animation frame times cannot decrease')
        for name in ('node_ids','element_ids','part_ids','element_namespaces','element_id_coverage'):
            if meta[name]!=previous[name]:raise ResultError('CACHE_IDS',f'{name} availability changed; native identity cannot be filled with invented IDs')
    prior_n=len(g['Points']) if 'Points' in g else 0;prior_m=len(g['Types']) if 'Types' in g else 0;prior_conn=len(g['Connectivity']) if 'Connectivity' in g else 0
    _append(g,'NumberOfPoints',[n]);_append(g,'NumberOfCells',[m]);_append(g,'NumberOfConnectivityIds',[len(flat)])
    _append(g,'Points',frame.points);_append(g,'Types',frame.cell_types.astype(np.uint8));_append(g,'Connectivity',flat);_append(g,'Offsets',offsets)
    for key,value in {'Values':[frame.time],'PartOffsets':[ordinal],'NumberOfParts':[1],'PointOffsets':[prior_n],'CellOffsets':[[prior_m]],'ConnectivityIdOffsets':[[prior_conn]]}.items():_append(steps,key,value)
    arrays={}
    for association,name,value in [('node','NativeNodeId',frame.node_ids),('element','NativeElementId',frame.element_ids),('element','PART_ID',frame.part_ids),
                                   ('element','NativeElementNamespace',frame.element_namespaces),
                                   ('element','NativeElementIdCoverage',None if frame.element_id_coverage is None else frame.element_id_coverage.astype(np.uint8))]:
        if value is not None:arrays[(association,name)]=(np.asarray(value),None)
    for key,field in frame.fields.items():
        encoded=quote(key,safe='');encoded='Result_'+encoded if encoded in {'.','..',''} else encoded;base=encoded if encoded not in {'NativeNodeId','NativeElementId','PART_ID','NativeElementNamespace','NativeElementIdCoverage'} and not encoded.startswith('Coverage_') else 'Result_'+encoded
        signature_key=f'{field.association}:{key}:{field.values.dtype.str}:{field.values.shape[1]}'
        previous=next((name for name,value in schemas.items() if value.get('signature')==signature_key),None)
        group='PointData' if field.association=='node' else 'CellData'
        name=previous.split('/',1)[1] if previous is not None else base
        if previous is None:
            suffix=hashlib.sha256(signature_key.encode()).hexdigest()[:12];attempt=0
            while any(group+'/'+candidate in schemas or (field.association,candidate) in arrays for candidate in (name,'Coverage_'+name)):
                name=base+'__'+suffix+(f'_{attempt}' if attempt else '');attempt+=1
        arrays[(field.association,name)]=(field.values.astype(np.uint8) if field.values.dtype.kind=='b' else field.values,signature_key);arrays[(field.association,'Coverage_'+name)]=(field.coverage.astype(np.uint8),signature_key+':coverage')
        meta['fields'][key]={'array':name,'name':field.name,'association':field.association,'unit':field.unit,'quantity':field.quantity,'basis':field.basis,'components':field.components,'value_form':field.value_form,'dtype':field.values.dtype.str}
    for (association,name),(values,identity) in arrays.items():
        group='PointData' if association=='node' else 'CellData';key=group+'/'+name
        if key not in schemas:
            dtype=values.dtype;tail=values.shape[1:];prior=prior_n if association=='node' else prior_m
            g[group].create_dataset(name,shape=(prior,)+tail,maxshape=(None,)+tail,dtype=dtype,chunks=True,fillvalue=np.nan if dtype.kind=='f' else 0)
            schemas[key]={'association':association,'dtype':dtype.str,'tail':tail,'signature':identity}
            if ordinal:_append(steps[group+'Offsets'],name,steps['PointOffsets' if association=='node' else 'CellOffsets'][:ordinal].reshape(-1))
        elif np.dtype(schemas[key]['dtype'])!=values.dtype or tuple(schemas[key]['tail'])!=values.shape[1:]:raise ResultError('CACHE_DTYPE',f'native array layout changed for {name}')
    for key,schema in schemas.items():
        check_cancelled();group,name=key.split('/',1);association=schema['association'];count=n if association=='node' else m
        value=arrays.get((association,name))
        if value is None:
            dtype=np.dtype(schema['dtype']);data=np.full((count,)+tuple(schema['tail']),np.nan if dtype.kind=='f' else 0,dtype=dtype)
        else:data=value[0]
        _append(steps[group+'Offsets'],name,[len(g[group][name])]);_append(g[group],name,data)
    _append_json(replica,'metadata',meta)
    _append_json(replica,'manifest',{**signature,'sha256':frame.provenance.sha256});_text_dataset(replica,'arrays',schemas)
    steps.attrs['NSteps']=ordinal+1;handle.flush()


def cache_manifest(path):
    import h5py
    from .vtk_formats import _hdf_dependencies
    path=Path(path)
    if _journal(path).exists():raise ResultError('CACHE_INCOMPLETE','interrupted cache write requires rebuilding')
    _hdf_dependencies(path)
    with h5py.File(path,'r') as handle:
        if handle['Replica'].attrs.get('schema') not in (1,2,3):raise ResultError('CACHE_SCHEMA','unsupported animation cache schema')
        result=_manifest(handle['Replica'])
        if len(result)!=int(handle['VTKHDF/Steps'].attrs['NSteps']):raise ResultError('CACHE_INCOMPLETE','cache frame count is not committed')
        if 'metadata' in handle['Replica'] and len(handle['Replica/metadata'])!=len(result):raise ResultError('CACHE_INCOMPLETE','cache metadata count is not committed')
        return result


def update_animation_cache(paths,target,*,units=None,check_cancelled=lambda:None,reader=None):
    """Append only new states. Changed prefixes rebuild atomically, one frame at a time."""
    import h5py
    from .readers import read_animation, RADIOSS_ANIMATION_TOPOLOGY_VERSION
    reader=reader or read_animation
    reader_contract=({'reader':'radioss_anim','solid_topology_version':RADIOSS_ANIMATION_TOPOLOGY_VERSION}
                     if reader is read_animation else {})
    target=Path(target).resolve();target.parent.mkdir(parents=True,exist_ok=True);paths=tuple(Path(p).resolve() for p in paths)
    if not paths:raise ResultError('EMPTY','no animation files to cache')
    if target in paths:raise ResultError('CACHE_SOURCE','cache output cannot replace an animation source')
    if len(set(paths))!=len(paths):raise ResultError('CACHE_SOURCE','duplicate animation source')
    signatures=[file_signature(p) for p in paths]
    with _lock(target):
        check_cancelled();manifest=[]
        if target.exists():
            try:
                manifest=cache_manifest(target)
                with h5py.File(target,'r') as handle:
                    if (handle['Replica'].attrs.get('schema')!=3 or
                            _read_json(handle['Replica'],'units',{})!=_json(units or {}) or
                            _read_json(handle['Replica'],'reader_contract',{})!=reader_contract):manifest=[]
            except (OSError,KeyError,ValueError):manifest=[]
        prefix=len(manifest)<=len(signatures) and all({k:v for k,v in old.items() if k!='sha256'}==new for old,new in zip(manifest,signatures))
        append=bool(manifest) and prefix
        if append and len(manifest)==len(signatures):return {'files':len(manifest),'path':str(target),'appended':0,'rebuilt':False}
        temporary=None;work=target
        if not append:
            fd,name=tempfile.mkstemp(prefix=target.name+'.',suffix='.pending',dir=target.parent);os.close(fd);temporary=Path(name);work=temporary;manifest=[]
        journal=_journal(work)
        with journal.open('w') as stream:stream.write('Uncommitted append; never read this cache as ready.\n');stream.flush();os.fsync(stream.fileno())
        old_shapes={};old_attrs={};old_scalars={};old_objects=set();consistent=False
        try:
            with h5py.File(work,'r+' if append else 'w') as handle:
                if not append:
                    _init(handle);_text_dataset(handle['Replica'],'units',units or {})
                    _text_dataset(handle['Replica'],'reader_contract',reader_contract)
                def remember(name,obj):
                    old_objects.add(name)
                    if isinstance(obj,h5py.Dataset):
                        if obj.shape:old_shapes[name]=obj.shape
                        else:old_scalars[name]=obj[()]
                    old_attrs[name]=dict(obj.attrs)
                handle.visititems(remember)
                try:
                    for index in range(len(manifest),len(paths)):
                        check_cancelled();before=file_signature(paths[index]);frame=reader(paths[index],units=units or {})
                        if file_signature(paths[index])!=before or before!=signatures[index]:raise ResultError('SOURCE_CHANGED','animation was written during cache conversion')
                        _append_frame(handle,frame,before,check_cancelled)
                    if [file_signature(p) for p in paths]!=signatures:raise ResultError('SOURCE_CHANGED','animation series changed before cache commit')
                    check_cancelled();handle.flush()
                except BaseException:
                    names=[];handle.visit(names.append)
                    for name in sorted(set(names)-old_objects,key=lambda n:n.count('/'),reverse=True):
                        if name in handle:del handle[name]
                    for name,shape in old_shapes.items():handle[name].resize(shape)
                    for name,value in old_scalars.items():handle[name][()]=value
                    for name,attrs in old_attrs.items():
                        for key in list(handle[name].attrs):del handle[name].attrs[key]
                        for key,value in attrs.items():handle[name].attrs[key]=value
                    handle.flush();consistent=True;raise
            # Windows FlushFileBuffers requires a writable handle. The HDF5
            # writer is closed here; reopen without truncation before publishing.
            with work.open('r+b') as stream:os.fsync(stream.fileno())
            consistent=True
            if temporary is not None:os.replace(temporary,target);_journal(target).unlink(missing_ok=True)
            return {'files':len(paths),'path':str(target),'appended':len(paths)-len(manifest),'rebuilt':not append}
        finally:
            if consistent or temporary is not None:journal.unlink(missing_ok=True)
            if temporary is not None:temporary.unlink(missing_ok=True)


class AnimationCacheSource:
    """Read committed source semantics under the same mutation lock."""
    def __init__(self,path,*,check_cancelled=lambda:None):
        self.path=str(Path(path).resolve())
        import h5py
        with _read_lock(self.path,check_cancelled):
            self.manifest=cache_manifest(self.path);self.provenance=_cache_provenance(self.path,check_cancelled)
            with h5py.File(self.path,'r') as handle:self.units=_read_json(handle['Replica'],'units',{})
            self._signature=file_signature(self.path)
        self.descriptors=[{'step_index':i} for i in range(len(self.manifest))]
    def __len__(self):return len(self.manifest)

    def refreshed(self,*,check_cancelled=lambda:None):
        """Return a new committed-prefix snapshot, or None when unchanged/busy.

        Never mutate a snapshot being used by another frame-read worker. A
        rewritten prefix or unit contract must be explicitly reopened.
        """
        import h5py
        check_cancelled();lock=_lock(self.path)
        try:lock.acquire(timeout=.1)
        except Timeout:return None
        try:
            check_cancelled()
            if _journal(self.path).exists():raise ResultError('CACHE_INCOMPLETE','interrupted cache write requires rebuilding')
            signature=file_signature(self.path)
            if signature==self._signature:return None
            manifest=cache_manifest(self.path)
            if manifest[:len(self.manifest)]!=self.manifest:raise ResultError('SOURCE_CHANGED','animation cache source prefix changed; reopen the result explicitly')
            with h5py.File(self.path,'r') as handle:units=_read_json(handle['Replica'],'units',{})
            if units!=self.units:raise ResultError('SOURCE_CHANGED','cache unit declarations changed; reopen the result explicitly')
            snapshot=object.__new__(type(self));snapshot.path=self.path;snapshot.manifest=manifest;snapshot.units=units
            snapshot.provenance=_cache_provenance(self.path,check_cancelled);snapshot._signature=signature
            snapshot.descriptors=[{'step_index':i} for i in range(len(manifest))]
            check_cancelled();return snapshot
        finally:lock.release()

    def frame(self,index,*,expected_sha256=None,check_cancelled=lambda:None):
        import h5py
        if not 0<=index<len(self):raise ResultError('FRAME','animation cache frame is outside this snapshot')
        with _read_lock(self.path,check_cancelled):
            manifest=cache_manifest(self.path)
            if expected_sha256 is not None and _cache_provenance(self.path,check_cancelled).sha256!=expected_sha256:raise ResultError('SOURCE_CHANGED','cache changed after the saved run receipt')
            if manifest[:len(self.manifest)]!=self.manifest:raise ResultError('SOURCE_CHANGED','animation cache source prefix changed')
            with h5py.File(self.path,'r') as handle:
                if _read_json(handle['Replica'],'units',{})!=self.units:raise ResultError('SOURCE_CHANGED','cache unit declarations changed')
                g=handle['VTKHDF'];s=g['Steps'];meta=_frame_metadata(handle['Replica'],index);n=int(g['NumberOfPoints'][index]);m=int(g['NumberOfCells'][index]);p=int(s['PointOffsets'][index]);c=int(s['CellOffsets'][index,0]);k=int(s['ConnectivityIdOffsets'][index,0]);length=int(g['NumberOfConnectivityIds'][index])
                points=g['Points'][p:p+n];flat=g['Connectivity'][k:k+length];offsets=g['Offsets'][c+index:c+index+m+1];cells=tuple(tuple(map(int,flat[offsets[j]:offsets[j+1]])) for j in range(m));types=g['Types'][c:c+m]
                # Delivered schema 1–3 caches remain readable without changing
                # their bytes. Apply this format-specific fix only when the
                # saved provenance identifies a native Radioss animation.
                if meta['provenance']['reader']=='meshioplusplus/radioss_anim':
                    from .readers import _radioss_animation_cells, RADIOSS_ANIMATION_TOPOLOGY_VERSION
                    if meta['metadata'].get('radioss_animation_topology_version')!=RADIOSS_ANIMATION_TOPOLOGY_VERSION:
                        cells,types,collapsed=_radioss_animation_cells(cells,types)
                        meta['metadata']['radioss_tetra4_animation_collapses']=collapsed
                        meta['metadata']['radioss_animation_topology_version']=RADIOSS_ANIMATION_TOPOLOGY_VERSION
                def values(association,name):
                    group='PointData' if association=='node' else 'CellData';start=int(s[group+'Offsets'][name][index]);count=n if association=='node' else m
                    return g[group][name][start:start+count]
                fields={}
                for name,definition in meta['fields'].items():
                    check_cancelled()
                    a=definition['association'];v=values(a,definition['array']).astype(definition['dtype'],copy=False);coverage=values(a,'Coverage_'+definition['array']).astype(bool)
                    fields[name]=ResultField(definition['name'],a,v,definition['unit'],definition['quantity'],definition['basis'],tuple(definition['components']),coverage,definition['value_form'])
                check_cancelled()
                return ResultFrame(points,cells,types,fields,Provenance(**{**meta['provenance'],'notes':tuple(meta['provenance'].get('notes',()))}),meta['time'],values('node','NativeNodeId') if meta['node_ids'] else None,values('element','NativeElementId') if meta['element_ids'] else None,values('element','PART_ID') if meta['part_ids'] else None,meta['node_id_source'],meta['element_id_source'],meta['length_unit'],meta['time_unit'],meta['geometry_state'],meta['metadata'],
                    element_namespaces=values('element','NativeElementNamespace') if meta.get('element_namespaces') else None,
                    element_namespace_names=tuple(meta.get('element_namespace_names',())),
                    element_id_coverage=values('element','NativeElementIdCoverage').astype(bool) if meta.get('element_id_coverage') else None)


def is_animation_cache(path):
    import h5py
    from .vtk_formats import _hdf_dependencies
    with _lock(path):
        _hdf_dependencies(path)
        with h5py.File(path,'r') as handle:return 'Replica' in handle and handle['Replica'].attrs.get('schema') in (1,2,3)
