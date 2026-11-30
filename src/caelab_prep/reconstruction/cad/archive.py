"""Portable CAD document assets, persisted through native project undo history.

This module does not import OCCT. The GUI uses metadata and display caches while
all exact geometry work runs in the configured CAD worker process.
"""
from __future__ import annotations
from copy import deepcopy
import math
from pathlib import Path,PurePosixPath
from uuid import uuid4
from ...application.feature_archives import FeatureArchive,load_feature,store_feature

FEATURE='cad-document'


def load_document(session):
    snapshot=load_feature(session,FEATURE)
    if snapshot is None:return {'data':{'schema':1,'bodies':[],'parts':{},'properties':{},'subsets':{}},'files':{}}
    if snapshot['data'].get('schema')!=1:raise ValueError('Unsupported CAD document schema')
    return snapshot


def _asset_path(name):
    if not isinstance(name,str) or not name or '\\' in name or '\0' in name or ':' in name:raise ValueError('Invalid CAD asset path')
    value=PurePosixPath(name)
    if value.is_absolute() or any(part in ('.','..') for part in value.parts) or not value.parts or value.as_posix()!=name:raise ValueError('CAD assets require canonical relative POSIX paths')
    return value.as_posix()


def materialize(session,folder,uid=None):
    snapshot=load_document(session);folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    bodies=snapshot['data']['bodies'] if uid is None else [body for body in snapshot['data']['bodies'] if body['uid']==uid]
    if uid is not None and len(bodies)!=1:raise ValueError('Select an existing CAD body')
    for body in bodies:
        names=[body['brep']]
        if isinstance(body.get('preview'),dict) and body['preview'].get('file'):names.append(body['preview']['file'])
        for name in names:
            destination=folder/_asset_path(name)
            if not destination.resolve().is_relative_to(folder):raise ValueError('CAD materialization escaped its destination folder')
            raw=snapshot['files'][name];destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(raw)
    return [(deepcopy(body),folder/body['brep']) for body in bodies]


def store_worker_result(session,report,folder,*,mode='append',replace_uids=(),expected_revision=None,source_opacity=.15,thickness_step=.1):
    if report.get('status') not in ('completed','partial') or not report.get('adoptable'):raise ValueError('Only a completed adoptable CAD operation can be stored')
    if mode not in ('append','replace'):raise ValueError('CAD adoption mode must be append or replace')
    if not .05<=source_opacity<=.5:raise ValueError('Source opacity must be in 0.05..0.50')
    if not math.isfinite(thickness_step) or thickness_step<=0:raise ValueError('Thickness step must be positive')
    snapshot=load_document(session);data,files=snapshot['data'],snapshot['files'];folder=Path(folder).resolve();prefix='jobs/'+uuid4().hex
    native_texts=[];native_records=[]
    if report.get('operation')=='midsurface':
        from ..adoption import NativeIdAllocator
        allocator=NativeIdAllocator(session)
        for key in data.get('parts',{}):allocator.used.setdefault('PART',set()).add(int(key))
        for key in data.get('properties',{}):allocator.used.setdefault('PROP',set()).add(int(key))
    replace_uids=list(dict.fromkeys(replace_uids));existing={body['uid']:body for body in data['bodies']}
    if any(uid not in existing for uid in replace_uids):raise ValueError('A selected CAD body no longer exists')
    incoming=deepcopy(report['bodies']);old_source=deepcopy(existing[replace_uids[0]]) if replace_uids else None
    if mode=='replace' and not replace_uids:raise ValueError('Replacement requires selected CAD bodies')
    if mode=='replace':data['bodies']=[body for body in data['bodies'] if body['uid'] not in replace_uids]
    used={body['uid'] for body in data['bodies']}
    for index,body in enumerate(incoming):
        old_uid=body['uid']
        if mode=='replace' and index<len(replace_uids) and report.get('operation')!='midsurface':body['uid']=replace_uids[index]
        elif mode=='replace' and index==0:body['uid']=replace_uids[0]
        elif body['uid'] in used:body['uid']=old_uid+'-'+uuid4().hex[:12]
        used.add(body['uid'])
        body_source=existing.get(replace_uids[index],old_source) if mode=='replace' and index<len(replace_uids) else old_source
        if mode=='replace' and body_source is not None:
            for key in ('name','color','visible','style','opacity','part_id'):body[key]=body_source.get(key,body.get(key))
        asset=body['brep'];path=folder/_asset_path(asset)
        if not path.resolve().is_relative_to(folder):raise ValueError('Worker BREP escaped output folder')
        name=prefix+'/'+asset;files[name]=path.read_bytes();body['brep']=name
        preview=body.get('preview')
        if isinstance(preview,dict) and preview.get('file'):
            asset=preview['file'];path=folder/_asset_path(asset)
            if not path.resolve().is_relative_to(folder):raise ValueError('Worker preview escaped output folder')
            name=prefix+'/'+asset;files[name]=path.read_bytes();preview['file']=name
        for region in body.get('region_previews',[]):
            preview=region['preview'];asset=preview['file'];path=folder/_asset_path(asset)
            if not path.resolve().is_relative_to(folder):raise ValueError('Region preview escaped output folder')
            name=prefix+'/'+asset;files[name]=path.read_bytes();preview['file']=name
        body.setdefault('recipe',{})['input_assets']=[existing[uid]['brep'] for uid in replace_uids]
        body.setdefault('metadata',{})['last_operation']=report.get('operation')
        body['metadata']['geometry_revision']=int((body_source or {}).get('metadata',{}).get('geometry_revision',0))+(report.get('operation')!='tessellate')
        body['metadata']['analysis_binding_requires_revalidation']=(body_source or {}).get('metadata',{}).get('analysis_binding_requires_revalidation',False) if report.get('operation')=='tessellate' else True
        data['bodies'].append(body)
    combined=report.get('combined_brep')
    if combined:
        path=folder/_asset_path(combined)
        if not path.resolve().is_relative_to(folder):raise ValueError('Combined BREP escaped output folder')
        name=prefix+'/'+combined;files[name]=path.read_bytes();data['combined_brep']=name
        data['combined_body_uids']=[body['uid'] for body in incoming]
    elif replace_uids and report.get('operation')!='tessellate':
        data.pop('combined_brep',None);data.pop('combined_body_uids',None)
    for body in incoming if report.get('operation')=='midsurface' else []:
        body['provenance']='midsurface';source_uid=body.get('metadata',{}).get('source_uid');source=existing.get(source_uid,old_source or {});source_name=source.get('name',body['name']);body['name']=source_name+'_midsurface'
        body.setdefault('metadata',{}).update(source_brep=source.get('brep'),source_preview=deepcopy(source.get('preview')),source_preview_opacity=source_opacity)
        if mode=='append' and source:
            next(item for item in data['bodies'] if item['uid']==source['uid'])['opacity']=source_opacity
        groups={}
        for face in body.get('metadata',{}).get('face_properties',report.get('metadata',{}).get('face_properties',[])):
            value=face.get('thickness');thickness=round(math.floor(float(value)/thickness_step+.5)*thickness_step,10) if value is not None and math.isfinite(value) and value>0 else 0.
            groups.setdefault(thickness,[]).append(face['index'])
        def next_id(registry):return str(max([int(k) for k in registry]+[0])+1)
        parts=data.setdefault('parts',{});properties=data.setdefault('properties',{});subsets=data.setdefault('subsets',{});part_ids=[];face_parts={}
        variable_faces={item['face_id'] for item in body.get('metadata',{}).get('thickness_field',{}).get('faces',[]) if item.get('value_kind')!='constant'}
        active_field=body.get('metadata',{}).get('thickness_field')
        if active_field and active_field.get('state')!='current':
            variable_faces={face['index'] for face in body.get('metadata',{}).get('face_properties',[])}
        for thickness,indices in sorted(groups.items()):
            property_id=str(allocator.reserve('PROP')[0]);part_id=str(allocator.reserve('PART')[0]);name=source_name+'_'+(f't{thickness:g}' if thickness else 't_unknown')
            nominal_only=bool(variable_faces.intersection(indices))
            if nominal_only:name+='_nominal'
            properties[property_id]={'id':int(property_id),'name':name,'type':'shell','thickness':thickness,'material_id':None}
            parts[part_id]={'id':int(part_id),'name':name,'property_id':int(property_id),'material_id':None,'cad_uid':body['uid'],'face_indices':indices};part_ids.append(int(part_id))
            if nominal_only:
                properties[property_id].update(nominal_only=True,spatial_thickness_cad_uid=body['uid'])
                parts[part_id]['requires_spatial_thickness_field']=True
            from ...radioss.modeling import shell_block,real,title
            unit=(session._model_resource(None).unit_context().get('global') or {}).get('length')
            scales={'mm':1.,'m':1000.,'cm':10.,'um':.001,'in':25.4}
            source_unit=body.get('metadata',{}).get('units','mm')
            if unit not in scales or source_unit not in scales:raise ValueError('Declare supported CAD and document length units before creating shell properties')
            native_thickness=thickness*scales[source_unit]/scales[unit];native_name=_native_name(name)
            block=shell_block(int(property_id),native_name,native_thickness or 1.)
            if not native_thickness:
                lines=block.splitlines();lines[4]=lines[4][:20]+real(0)+lines[4][40:];block='\n'.join(lines)+'\n'
            native_records.append(('properties',property_id,len(native_texts)));native_texts.append(block)
            native_records.append(('parts',part_id,len(native_texts)));native_texts.append(f'/PART/{part_id}\n'+title(native_name)+'\n'+f'{int(property_id):10d}'+' '*10+f'{0:10d}\n')
            properties[property_id].update(native_thickness=native_thickness,native_length_unit=unit)
            face_parts.update({str(index):int(part_id) for index in indices})
        subset_id=next_id(subsets);subsets[subset_id]={'id':int(subset_id),'name':'midsurface_'+source_name,'part_ids':part_ids,'cad_uid':body['uid']}
        body['metadata'].update(face_part_ids=face_parts,subset_id=int(subset_id),thickness_groups_locked=True,thickness_step=thickness_step,coverage_verified=False,
                                analysis_requires_spatial_thickness_field=bool(variable_faces),
                                regions=body.get('metadata',{}).get('regions',report.get('metadata',{}).get('regions',[])))
        body['part_id']=part_ids[0] if len(part_ids)==1 else None
    data['last_operation']={'operation':report.get('operation'),'status':report['status'],'warnings':report.get('warnings',[]),'failures':report.get('failures',[])}
    if native_texts:return _store_native_cards(session,data,files,native_texts,native_records,expected_revision=expected_revision,label='CAD midsurface and shell properties')
    return store_feature(session,FEATURE,data,files,expected_revision=expected_revision,label='CAD '+str(report.get('operation','edit')))


def update_properties(session,uid,*,expected_revision=None,**values):
    from .document import CadBody
    snapshot=load_document(session);bodies=snapshot['data']['bodies'];index=next((i for i,body in enumerate(bodies) if body['uid']==uid),None)
    if index is None:raise ValueError('Unknown CAD body')
    if set(values)-{'name','color','visible','style','opacity'}:raise ValueError('Only CAD display properties are editable; UID is read-only')
    candidate={**bodies[index],**deepcopy(values)}
    if 'color' in values and candidate.get('metadata',{}).get('face_colors'):
        candidate['metadata']=deepcopy(candidate['metadata']);candidate['metadata']['original_face_colors']=candidate['metadata']['face_colors'];candidate['metadata']['face_colors']=[]
    CadBody.from_metadata(None,candidate);bodies[index]=candidate
    return store_feature(session,FEATURE,snapshot['data'],snapshot['files'],expected_revision=expected_revision,label='Edit CAD properties')


def promote_body(session,uid,*,expected_revision=None):
    snapshot=load_document(session);data=snapshot['data'];body=next((item for item in data['bodies'] if item['uid']==uid),None)
    if body is None:raise ValueError('Unknown CAD body')
    parts=data.setdefault('parts',{});part_id=body.get('part_id')
    if part_id is not None and str(part_id) in parts:return {'part':parts[str(part_id)],'reused':True}
    from ..adoption import NativeIdAllocator
    allocator=NativeIdAllocator(session);allocator.used.setdefault('PART',set()).update(int(key) for key in parts);part_id=allocator.reserve('PART')[0];part={'id':part_id,'name':body['name'],'property_id':None,'material_id':None,'cad_uid':uid};parts[str(part_id)]=part;body['part_id']=part_id
    from ...radioss.modeling import title
    text=f'/PART/{part_id}\n'+title(_native_name(body['name']))+'\n'+' '*20+f'{0:10d}\n'
    value=_store_native_cards(session,data,snapshot['files'],[text],[('parts',str(part_id),0)],expected_revision=expected_revision,label='Promote CAD body to part');return {**value,'part':part,'reused':False}


def _native_name(name):
    name=str(name).replace('\r',' ').replace('\n',' ').replace('\0',' ').strip()
    if name.startswith(('/', '#')):name='CAD '+name
    return name.encode('utf-8')[:100].decode('utf-8','ignore') or 'CAD body'


def _store_native_cards(session,data,files,texts,records,*,expected_revision,label):
    """Native deck definitions and exact CAD archive share one undo command."""
    with session._lock:
        session._check_model_edit(expected_revision,None);document=session._require();target=session._model_resource(None)
        deck_state,identities=target.inserted_states(texts)
        for registry,key,index in records:data[registry][key]['native_card_id']=identities[index]
        candidate=FeatureArchive(document.id,FEATURE,data,files);existing=document.resources.get(candidate.id)
        if existing is not None and not isinstance(existing,FeatureArchive):raise ValueError('CAD feature identity conflicts with another resource')
        change=session.dispatcher.execute_many({target.id:deck_state,candidate.id:candidate.snapshot()},label,
            additions=() if existing is not None else (candidate,),expected_revision=document.revision,kind='structure')
        return {'resource_id':candidate.id,'native_card_ids':identities,'change':change.to_dict() if change else None}


def materialize_combined(session,folder,uids):
    snapshot=load_document(session);data=snapshot['data'];expected=set(data.get('combined_body_uids',[]))
    if not expected or set(uids)!=expected or not data.get('combined_brep'):raise ValueError('A current combined BREP for this exact body selection is required; import with General Fuse to retain shared interfaces')
    name=_asset_path(data['combined_brep']);folder=Path(folder).resolve();destination=folder/name
    if not destination.resolve().is_relative_to(folder):raise ValueError('Combined CAD materialization escaped its destination folder')
    raw=snapshot['files'][name];destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(raw)
    bodies=[body for body in data['bodies'] if body['uid'] in expected];units={body.get('metadata',{}).get('units') for body in bodies}
    if len(units)!=1 or None in units:raise ValueError('Combined CAD bodies require one declared coordinate unit')
    return destination,units.pop()
