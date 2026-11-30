"""Session-local read/write grants and explicitly chosen file boundaries."""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass
from hashlib import sha256
import base64
import json
import re
from pathlib import Path, PureWindowsPath
import secrets
import time
from ...cae_core import PrepError

LEVELS={'local':0,'structure':1,'full':2}
_NATIVE_ROOTS=frozenset('MAT PROP PART NODE SHELL SHEL SH3N BRICK BRIC TETRA4 TETRA10 PENTA6 PYRA5 SPRING BEAM TRUSS RBODY RBE2 RBE3 GRNOD GRPART GRSHEL GRSH3N GRBRIC GRBEAM GRTRUS SURF FUNCT SKEW SUBSET TH BCS CLOAD INIVEL INISTA INTER BEGIN END RUN ANIM PRINT DT STOP TITLE TRANSFORM'.split())


def _redact_paths(text):
    protected=[]
    def keep(match):
        protected.append(match.group(0));return f'\x00URL{len(protected)-1}\x00'
    text=re.sub(r'[A-Za-z][A-Za-z0-9+.-]*://[^\s<>\"\x27]+',keep,text)
    # Quoted paths can contain spaces; consume them before token paths.
    text=re.sub(r'''(["'])(?:[A-Za-z]:[\\/]|\\\\|/)[^"'\r\n]*\1''','"[path]"',text)
    text=re.sub(r'(?<![\w])(?:[A-Za-z]:[\\/]|\\\\)[^\s<>\"\x27]+','[path]',text)
    def unix(match):
        token=match.group(0);root=token.split('/')[1]
        return token if root in _NATIVE_ROOTS else '[path]'
    text=re.sub(r'(?<![\w:/])/(?!/)[^\s<>\"\x27]+',unix,text)
    for index,value in enumerate(protected):text=text.replace(f'\x00URL{index}\x00',value)
    return text


def fingerprint(action,params):
    try:return sha256(json.dumps([action,params],sort_keys=True,allow_nan=False,separators=(',',':')).encode()).hexdigest()
    except (TypeError,ValueError) as exc:raise PrepError('invalid_request','Action parameters must be finite JSON data.') from exc


@dataclass(frozen=True)
class PendingApproval:
    id:str
    action:str
    params:dict
    fingerprint:str


class AutomationPolicy:
    """Permissions reset for every connection; clients cannot grant themselves access."""
    def __init__(self,*,working=None,templates=None,model=None,on_pending=None):
        self.read_level='local';self.write_mode='readonly'
        self.working=self._folder(working);self.templates=self._folder(templates);self.model=self._folder(model)
        self.on_pending=on_pending;self.pending={};self._approved={};self.log=deque(maxlen=1000)
        self.run_enabled=False;self.max_threads=1;self.max_run_seconds=None
        self.artifacts={}

    @staticmethod
    def _folder(path):
        if path is None:return None
        result=Path(path).expanduser().resolve(strict=True)
        if not result.is_dir():raise ValueError('Choose an existing folder.')
        return result

    def configure(self,*,read_level=None,write_mode=None,working=None,templates=None):
        read=self.read_level if read_level is None else read_level
        write=self.write_mode if write_mode is None else write_mode
        if read not in LEVELS:raise ValueError('Unknown automation read level.')
        if write not in {'readonly','ask','free'}:raise ValueError('Unknown automation write mode.')
        work=self.working if working is None else self._folder(working)
        template=self.templates if templates is None else self._folder(templates)
        changed=(read,write,work,template)!=(self.read_level,self.write_mode,self.working,self.templates)
        self.read_level,self.write_mode,self.working,self.templates=read,write,work,template
        if changed:self._approved.clear();self.pending.clear()

    def finish_request(self,action,params):
        # An approval is one execution attempt, including stale/failed attempts.
        try:self._approved.pop(fingerprint(action,params),None)
        except PrepError:pass

    def require_read(self,level):
        if level not in LEVELS:raise ValueError('Unknown action read level.')
        if LEVELS[self.read_level]<LEVELS[level]:
            raise PrepError('read_permission',f'This action requires {level} read access.')

    def require_write(self,action,params):
        key=fingerprint(action,params)
        if self.write_mode=='free':return
        if self.write_mode=='readonly':raise PrepError('read_only','This connection is read-only. Change permission in the application.')
        if key in self._approved:
            del self._approved[key];return
        existing=next((p for p in self.pending.values() if p.fingerprint==key),None)
        if existing is None:
            existing=PendingApproval(secrets.token_hex(16),action,json.loads(json.dumps(params)),key)
            self.pending[existing.id]=existing
            if self.on_pending:self.on_pending(existing)
        raise PrepError('approval_required','Approve or reject this exact action in the application.',{'approval_id':existing.id})

    def decide(self,identity,approve):
        pending=self.pending.pop(identity,None)
        if pending is None:raise PrepError('approval_expired','This approval is no longer pending.')
        if approve:self._approved[pending.fingerprint]=pending
        return pending

    def resolve_file(self,relative_name,*,write=False,template=False,model=False,directory=False):
        if not isinstance(relative_name,str) or not relative_name or '\x00' in relative_name:
            raise PrepError('invalid_file','Choose a relative file name.')
        # Enforce Windows and POSIX rules even when running on the other platform.
        windows=PureWindowsPath(relative_name)
        parts=relative_name.replace('\\','/').split('/')
        if directory and relative_name=='.':parts=[]
        if Path(relative_name).is_absolute() or windows.drive or windows.root or any(p in {'','..','.'} or ':' in p for p in parts):
            raise PrepError('file_boundary','File names must stay within a chosen folder.')
        if write and (template or model):raise PrepError('file_readonly','Template and model-source folders are read-only.')
        root=self.templates if template else self.model if model else self.working
        if root is None:raise PrepError('folder_required','Choose the allowed folder in the application first.')
        candidate=(root/Path(*parts)).resolve(strict=False)
        try:candidate.relative_to(root)
        except ValueError:raise PrepError('file_boundary','This file resolves outside its allowed folder.') from None
        correct_type=candidate.is_dir() if directory else candidate.is_file()
        if not write and not correct_type:raise PrepError('file_missing','The requested file or folder does not exist in its allowed folder.')
        if candidate.exists() and not correct_type:raise PrepError('invalid_file','The requested path has the wrong file type.')
        return candidate

    def list_files(self,*,template=False):
        root=self.templates if template else self.working
        if root is None:return []
        result=[]
        for path in sorted(root.rglob('*')):
            if path.is_file():
                name=path.relative_to(root).as_posix()
                try:self.resolve_file(name,template=template)
                except PrepError:continue
                result.append({'name':name,'bytes':path.stat().st_size,'type':path.suffix.lower()})
        return result

    def record(self,action,status,*,code=None):
        self.log.append({'time':time.time(),'action':action,'status':status,**({'code':code} if code else {})})

    def redact(self,value):
        """Remove machine paths and trace/code fields at every read level."""
        hidden={'path','source_path','project_path','shape_path','descriptor_path','runtime','traceback','trace','code','command','argv','cwd'}
        if isinstance(value,dict):
            # A PNG's base64 can contain slash sequences that look like paths.
            # Preserve only an exact image already owned by this connection;
            # a caller's arbitrary "data" key must not bypass path redaction.
            identity=value.get('capture_id')
            artifact=self.artifacts.get(identity) if isinstance(identity,str) else None
            encoded=(base64.b64encode(artifact['bytes']).decode('ascii')
                     if self.read_level=='full' and artifact and
                     artifact.get('mime_type')=='image/png' and
                     value.get('mime_type')=='image/png' and
                     isinstance(artifact.get('bytes'),bytes) else None)
            return {k:v if k=='data' and encoded is not None and v==encoded else self.redact(v)
                    for k,v in value.items() if k not in hidden and not k.endswith('_path')}
        if isinstance(value,(list,tuple)):return [self.redact(v) for v in value]
        if isinstance(value,Path):return value.name
        if isinstance(value,str):
            for root in (self.working,self.templates,self.model):
                if root:value=value.replace(str(root),'[folder]')
            value=_redact_paths(value)
        return value
