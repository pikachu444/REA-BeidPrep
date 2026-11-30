"""CAD body metadata, exact-shape handles and atomic undoable changes."""
from __future__ import annotations

from dataclasses import dataclass,field,replace
import copy
import math
import uuid
from typing import Any


@dataclass(frozen=True)
class CadBody:
    uid: str
    name: str
    shape: Any
    color: tuple[float,float,float]=(0.72,0.76,0.82)
    visible: bool=True
    style: str='shaded_edges'
    opacity: float=1.
    part_id: int|None=None
    source_file: str|None=None
    provenance: str='imported'
    recipe: dict=field(default_factory=dict)
    metadata: dict=field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.uid,str) or not self.uid:raise ValueError("CAD UID must be a nonempty string")
        if not isinstance(self.name,str) or not self.name.strip():raise ValueError("CAD name must be a nonempty string")
        if len(self.color)!=3 or any(not math.isfinite(x) or not 0<=x<=1 for x in self.color):raise ValueError("CAD color must contain three values in 0..1")
        if not isinstance(self.visible,bool):raise ValueError("CAD visibility must be boolean")
        if not math.isfinite(self.opacity) or not 0<=self.opacity<=1:raise ValueError("CAD opacity must be in 0..1")
        if self.style not in {"shaded","shaded_edges","wireframe","points"}:raise ValueError("Unknown CAD display style")

    def to_metadata(self):
        return {'uid':self.uid,'name':self.name,'color':list(self.color),'visible':self.visible,
                'style':self.style,'opacity':self.opacity,'part_id':self.part_id,'source_file':self.source_file,
                'provenance':self.provenance,'recipe':copy.deepcopy(self.recipe),'metadata':copy.deepcopy(self.metadata)}

    @classmethod
    def from_metadata(cls,shape,value):
        fields={key:copy.deepcopy(value[key]) for key in ('uid','name','visible','style','opacity','part_id','source_file','provenance','recipe','metadata') if key in value}
        fields['color']=tuple(value.get('color',(.72,.76,.82)))
        if 'uid' not in fields or 'name' not in fields:raise ValueError('Serialized CAD bodies require uid and name')
        return cls(shape=shape,**fields)


class CadDocument:
    """Shape handles are immutable inputs; all edits replace a complete body.

    The archive layer stores ``CadBody.to_metadata()`` plus an exact BREP per
    UID and restores them with ``CadBody.from_metadata(shape, metadata)``.
    Display tessellations are optional caches, never the geometry source.
    """
    def __init__(self,bodies=(),*,parts=None,properties=None,subsets=None):
        bodies=list(bodies)
        self.bodies={body.uid:body for body in bodies}
        if len(bodies)!=len(self.bodies):raise ValueError('CAD body UIDs must be unique')
        self.parts=copy.deepcopy(parts or {})
        self.properties=copy.deepcopy(properties or {})
        self.subsets=copy.deepcopy(subsets or {})
        self._undo=[];self._redo=[]

    def _snapshot(self):
        bodies={uid:replace(body,recipe=copy.deepcopy(body.recipe),metadata=copy.deepcopy(body.metadata)) for uid,body in self.bodies.items()}
        return bodies,copy.deepcopy(self.parts),copy.deepcopy(self.properties),copy.deepcopy(self.subsets)

    def _restore(self,state):self.bodies,self.parts,self.properties,self.subsets=state

    def _record(self):self._undo.append(self._snapshot());self._redo.clear()

    def undo(self):
        if not self._undo:return False
        self._redo.append(self._snapshot());self._restore(self._undo.pop());return True

    def redo(self):
        if not self._redo:return False
        self._undo.append(self._snapshot());self._restore(self._redo.pop());return True

    @staticmethod
    def _id(mapping):return max([int(k) for k in mapping]+[0])+1

    def add(self,shape,name,*,uid=None,record_undo=True,**metadata):
        uid=uid or str(uuid.uuid4())
        if uid in self.bodies:raise ValueError('CAD body UID already exists: '+uid)
        body=CadBody(uid,name,shape,**metadata)
        if record_undo:self._record()
        self.bodies[uid]=body;return body

    def replace_shape(self,uid,shape,*,provenance=None,recipe=None,record_undo=True):
        old=self.bodies[uid]
        new=replace(old,shape=shape,provenance=provenance or old.provenance,recipe=copy.deepcopy(recipe if recipe is not None else old.recipe))
        if record_undo:self._record()
        self.bodies[uid]=new;return new

    def remove(self,uids):
        uids=list(dict.fromkeys(uids))
        if not uids or any(uid not in self.bodies for uid in uids):raise ValueError('Select existing CAD body UIDs')
        self._record()
        for uid in uids:del self.bodies[uid]

    def update_properties(self,body_uid,**values):
        allowed={'name','color','visible','style','opacity'}
        if set(values)-allowed:raise ValueError('Only name, color, visible, style and opacity are editable; UID is read-only')
        if 'color' in values:
            color=tuple(float(x) for x in values['color'])
            if len(color)!=3 or any(not math.isfinite(x) or not 0<=x<=1 for x in color):raise ValueError('Color requires three values in 0..1')
            values['color']=color
        if 'opacity' in values:
            opacity=float(values['opacity'])
            if not math.isfinite(opacity) or not 0<=opacity<=1:raise ValueError('Opacity must be in 0..1')
            values['opacity']=opacity
        if values.get('style',self.bodies[body_uid].style) not in {'shaded','shaded_edges','wireframe','points'}:raise ValueError('Unknown CAD display style')
        updated=replace(self.bodies[body_uid],**values)
        self._record();self.bodies[body_uid]=updated;return updated

    def promote(self,uid):
        body=self.bodies[uid]
        if body.part_id is not None and body.part_id in self.parts:return self.parts[body.part_id]
        self._record();part_id=self._id(self.parts)
        part={'id':part_id,'name':body.name,'property_id':None,'material_id':None,'cad_uid':uid}
        self.parts[part_id]=part;self.bodies[uid]=replace(body,part_id=part_id);return part

    def apply_midsurface(self,source_uid,result,*,mode='new',thickness_step=.1,recipe=None,source_opacity=.15):
        if mode not in ('new','replace'):raise ValueError('Midsurface mode must be new or replace')
        if result.shape is None:raise ValueError('A midsurface with geometry is required')
        step=float(thickness_step)
        if not math.isfinite(step) or step<=0:raise ValueError('Thickness step must be positive')
        if not .05<=source_opacity<=.50:raise ValueError('Source preview opacity must be in 0.05..0.50')
        source=self.bodies[source_uid]
        groups={}
        for index,face in enumerate(result.faces):
            value=float(face.thickness) if face.thickness is not None else math.nan
            thickness=round(math.floor(value/step+.5)*step,10) if math.isfinite(value) and value>0 else 0.
            group=groups.setdefault(thickness,{'face_indices':[],'wall_ids':set()})
            group['face_indices'].append(index);group['wall_ids'].add(face.wall_id)
        self._record();uid=source_uid if mode=='replace' else str(uuid.uuid4())
        subset_id=self._id(self.subsets);parts=[];face_parts={}
        for thickness,group in sorted(groups.items()):
            suffix=f't{thickness:g}' if thickness else 't_unknown';name=f'{source.name}_{suffix}'
            property_id=self._id(self.properties);part_id=self._id(self.parts)
            self.properties[property_id]={'id':property_id,'name':name,'type':'shell','thickness':thickness,'material_id':None}
            part={'id':part_id,'name':name,'property_id':property_id,'material_id':None,'cad_uid':uid,
                  'face_indices':group['face_indices'],'wall_ids':sorted(group['wall_ids'])}
            self.parts[part_id]=part;parts.append(part_id)
            for index in group['face_indices']:face_parts[index]=part_id
        self.subsets[subset_id]={'id':subset_id,'name':'midsurface_'+source.name,'part_ids':parts,'cad_uid':uid}
        metadata={'source_uid':source_uid,'face_part_ids':face_parts,'subset_id':subset_id,'thickness_step':step,
                  'thickness_groups_locked':True,'coverage_verified':bool(result.coverage_verified)}
        body=CadBody(uid,source.name+'_midsurface',result.shape,source.color,True,source.style,1.,parts[0] if len(parts)==1 else None,
                     source.source_file,'midsurface',copy.deepcopy(recipe or {'operation':'midsurface','source_uid':source_uid}),metadata)
        self.bodies[uid]=body
        if mode=='new':self.bodies[source_uid]=replace(source,opacity=source_opacity)
        return body
