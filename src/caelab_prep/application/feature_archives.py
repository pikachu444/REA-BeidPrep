"""Editable feature state and binary assets in the native project container.

Native solver decks remain independent of CAD, fibre and other workflow data.
Every archive update participates in the existing document command history.
"""
from __future__ import annotations
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import PurePosixPath
import re
from uuid import UUID, uuid5
from ..cae_core import PrepError


def _json_copy(value):
    return json.loads(json.dumps(value, allow_nan=False, ensure_ascii=True))


def _file_name(name):
    if not isinstance(name,str) or '\\' in name or '\0' in name:
        raise ValueError('Feature asset names must be relative POSIX paths.')
    path=PurePosixPath(name)
    if not path.parts or path.is_absolute() or any(p in {'.','..'} or ':' in p for p in path.parts) or path.as_posix()!=name:
        raise ValueError('Feature asset paths must stay inside their archive.')
    return name


class FeatureArchive:
    kind='feature-archive'

    def __init__(self,document_id,feature,data=None,files=None,*,resource_id=None):
        if not isinstance(feature,str) or not re.fullmatch(r'[a-z][a-z0-9_-]*',feature):
            raise ValueError('Feature names use lower-case letters, digits, underscore and hyphen.')
        self.feature=feature
        self.id=str(uuid5(UUID(document_id),'feature:'+feature))
        if resource_id is not None and self.id!=resource_id:
            raise ValueError('Feature archive identity does not match its project.')
        self.restore({'data':{} if data is None else data,'files':{} if files is None else files})

    def prepare_state(self,state):
        if not isinstance(state,dict) or set(state)!={'data','files'} or not isinstance(state['data'],dict) or not isinstance(state['files'],dict):
            raise ValueError('Feature state requires JSON data and binary files.')
        data=_json_copy(state['data']);files={};names=set()
        for name,value in state['files'].items():
            _file_name(name)
            if not isinstance(value,bytes) or name.casefold() in names:
                raise ValueError('Feature assets must be bytes with unique portable names.')
            names.add(name.casefold());files[name]=value
        return {'data':data,'files':files}

    def restore(self,state):
        prepared=self.prepare_state(state)
        self.data,self.files=prepared['data'],prepared['files']
        self._token=sha256(json.dumps(self.manifest(),sort_keys=True,separators=(',',':')).encode('utf8')).hexdigest()

    def snapshot(self):
        return {'data':deepcopy(self.data),'files':dict(self.files)}

    def state_token(self):
        return self._token

    def manifest(self):
        return {'id':self.id,'feature':self.feature,'data':deepcopy(self.data),'files':[
            {'name':name,'bytes':len(raw),'sha256':sha256(raw).hexdigest()} for name,raw in sorted(self.files.items())]}

    @classmethod
    def read(cls,document_id,metadata,archive):
        if not isinstance(metadata,dict) or set(metadata)!={'id','feature','data','files'} or not isinstance(metadata['files'],list):
            raise ValueError('Invalid feature archive metadata.')
        UUID(metadata['id']);files={}
        for entry in metadata['files']:
            if not isinstance(entry,dict) or set(entry)!={'name','bytes','sha256'}:
                raise ValueError('Invalid feature asset record.')
            name=_file_name(entry['name'])
            if name in files or type(entry['bytes']) is not int or entry['bytes']<0:
                raise ValueError('Invalid or duplicate feature asset.')
            member=f"features/{metadata['id']}/{name}"
            if archive.getinfo(member).file_size!=entry['bytes']:
                raise ValueError('Feature asset size differs from its recorded size.')
            raw=archive.read(member)
            if sha256(raw).hexdigest()!=entry['sha256']:
                raise ValueError('Feature asset hash does not match the project manifest.')
            files[name]=raw
        return cls(document_id,metadata['feature'],metadata['data'],files,resource_id=metadata['id'])


def load_feature(session,feature):
    with session._lock:
        document=session._require()
        identity=str(uuid5(UUID(document.id),'feature:'+feature))
        resource=document.resources.get(identity)
        if resource is None:return None
        if not isinstance(resource,FeatureArchive):
            raise PrepError('resource_conflict','Feature resource identity collision.')
        return resource.snapshot()


def store_feature(session,feature,data,files=None,*,expected_revision=None,label=None):
    """Replace one workflow and all its assets as one undoable document change."""
    with session._lock:
        document=session._require()
        if expected_revision is not None and document.revision!=expected_revision:
            raise PrepError('revision_conflict','The model changed before the workflow update.')
        candidate=FeatureArchive(document.id,feature,data,files)
        existing=document.resources.get(candidate.id)
        if existing is not None and not isinstance(existing,FeatureArchive):
            raise PrepError('resource_conflict','Feature resource identity collision.')
        change=session.dispatcher.execute_many({candidate.id:candidate.snapshot()},label or f'Update {feature} workflow',
            additions=() if existing is not None else (candidate,),expected_revision=document.revision,kind='feature')
        return {'resource_id':candidate.id,'change':change.to_dict() if change else None}
