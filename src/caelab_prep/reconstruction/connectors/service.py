"""Previewable connector card batches, committed through one native transaction."""
from __future__ import annotations
from dataclasses import dataclass,field
from pathlib import Path
import numpy as np
from ...cae_core import PrepError
from ...radioss.modeling import native_identity
from ..adoption import NativeIdAllocator,append_generated_cards
from .cards import PROP_TYPES,PROP_NAMES,block,i,r,title,property_rows,material_rows,element_row,group_block,rbe2_rows,rbe3_rows

@dataclass
class ConnectorPlan:
    document_id:str
    revision:int
    texts:list[str]
    points:dict[int,tuple]
    edges:list[tuple[int,int]]
    name:str
    metadata:dict=field(default_factory=dict)


def _plan(session,texts,points,edges,name,metadata=None):
    return ConnectorPlan(session.describe()['document_id'],session.document.revision,texts,points,edges,name,metadata or {})


def _node_index(session):
    view=session.mesh_view()
    return dict(zip(view['node_ids'],view['points'])),session._raw_node_counts()


def _nodes(session,ids,*,index=None):
    points,counts=_node_index(session) if index is None else index
    wanted=list(map(_id,ids))
    if any(n not in points for n in wanted):raise ValueError('Every selected node must exist')
    # Display geometry collapses duplicates even inside a single NODE block.
    # Every referenced native node must have exactly one raw definition.
    if any(counts.get(n,0)!=1 for n in wanted):raise ValueError('Ambiguous native node ID')
    return {n:tuple(map(float,points[n])) for n in wanted}


def _id(value):
    if isinstance(value,(bool,np.bool_)) or not str(value).isdigit() or int(value)<1:raise ValueError('Native IDs must be positive integers')
    return int(value)

def _material_type(keyword):return keyword.upper().split('/')[2]

def _material(session,reference):
    _,card,identity=session._unique_card(reference,'MAT')
    if _material_type(card.keyword) not in ('LAW1','LAW2','ELAST','PLAS_JOHNS'):raise ValueError('1D connectors require an elastic LAW1 or plastic LAW2 material')
    return identity[1]

def _property_type(card):
    kind=card.keyword.upper().split('/')[2]
    return int(kind[4:]) if kind.startswith('TYPE') and kind[4:].isdigit() else PROP_NAMES.get(kind)


def _part(session,reference,kind):
    resource,card,identity=session._unique_card(reference,'PART')
    row=resource.lines[card.data[1]];prop=int(row[:10]);mat=int(row[10:20])
    matches=session._native_matches('PROP',prop)
    if len(matches)!=1:raise ValueError('Part property is missing or ambiguous')
    property_card=session._unique_card(matches[0]['id'],'PROP')[1]
    if _property_type(property_card) not in PROP_TYPES[kind]:raise ValueError(f'Part property is incompatible with {kind}')
    if _property_type(property_card) in (2,3,18,23):
        matches=session._native_matches('MAT',mat)
        if len(matches)!=1:raise ValueError('Part material is missing or ambiguous')
        _material(session,matches[0]['id'])
    return identity[1]


def line_plan(session,n1,n2,*,kind='BEAM',orientation=None,part_id=None,property_id=None,material_id=None,new_property=None,new_material=None,name='1D connector'):
    kind=kind.upper();ids=[_id(n1),_id(n2)]+([_id(orientation)] if orientation is not None and kind=='BEAM' else [])
    orientation=ids[2] if len(ids)>2 else None
    if kind not in PROP_TYPES:raise ValueError('Unsupported 1D family')
    points=_nodes(session,ids)
    if ids[0]==ids[1]:raise ValueError('Two distinct node IDs are required')
    delta=np.asarray(points[ids[1]])-points[ids[0]]
    if np.linalg.norm(delta)<1e-12 and kind!='SPRING':raise ValueError('Beam/truss endpoints must have different coordinates')
    if orientation and (orientation in ids[:2] or np.linalg.norm(np.cross(delta,np.asarray(points[orientation])-points[ids[0]]))<1e-12):raise ValueError('Beam orientation node must be noncollinear with its endpoints')
    allocator=NativeIdAllocator(session);texts=[]
    if part_id is not None:pid=_part(session,part_id,kind)
    else:
        if property_id is not None:
            _,card,identity=session._unique_card(property_id,'PROP');ptype=_property_type(card);prop=identity[1]
            if ptype not in PROP_TYPES[kind]:raise ValueError('Incompatible property type')
        else:
            if new_property is None:raise ValueError('Choose a property or enter its required values')
            ptype=int(new_property['type']);prop=allocator.reserve('PROP')[0]
            if ptype not in PROP_TYPES[kind]:raise ValueError('Incompatible new property type')
            texts.append(block(f'/PROP/TYPE{ptype}/{prop}',*property_rows(ptype,name,new_property)))
        mat=0
        if material_id is not None:mat=_material(session,material_id)
        elif new_material is not None:
            mat=allocator.reserve('MAT')[0];texts.append(block(f'/MAT/LAW1/{mat}',*material_rows(name,new_material)))
        if ptype in (2,3,18,23) and mat==0:raise ValueError('This property requires a material')
        pid=allocator.reserve('PART')[0];texts.append(block(f'/PART/{pid}',title(name),i(prop)+i(mat)+i(0)))
    eid=allocator.reserve('ELEMENT')[0];texts.append(block(f'/{kind}/{pid}',element_row(kind,eid,ids)))
    return _plan(session,texts,points,[(ids[0],ids[1])],name,{'family':kind,'part_id':pid,'element_ids':[eid]})


def rbe2_plan(session,dependents,*,master=None,flags=(True,)*6,name='Rigid connector'):
    deps=list(dict.fromkeys(map(_id,dependents)))
    if master is not None:master=_id(master)
    if not deps:raise ValueError('Select dependent nodes')
    if master is not None and int(master) in deps:raise ValueError('Master must not be a dependent node')
    points=_nodes(session,deps+([int(master)] if master is not None else []));allocator=NativeIdAllocator(session);texts=[]
    if master is None:
        master=allocator.reserve('NODE')[0];points[master]=tuple(np.mean([points[n] for n in deps],axis=0))
        texts.append(block('/NODE',i(master)+''.join(r(v) for v in points[master])))
    gid=allocator.reserve('GRNOD')[0];eid=allocator.reserve('RBE2')[0]
    texts.extend([group_block(gid,deps,name),block(f'/RBE2/{eid}',*rbe2_rows(master,gid,flags,name))])
    return _plan(session,texts,points,[(master,n) for n in deps],name,{'master':master,'dependent_nodes':deps,'constraint_ids':[eid]})


def rbe3_plan(session,reference,sets,*,flags=(True,)*6,name='Weighted connector',modification=2):
    """sets: [{'nodes':[...], 'weight':float, 'flags':six bools}, ...]."""
    reference=_id(reference);allnodes=[];groups=[];allocator=NativeIdAllocator(session);texts=[]
    for item in sets:
        nodes=list(dict.fromkeys(map(_id,item['nodes'])))
        if not nodes or reference in nodes:raise ValueError('Reference must be distinct from each nonempty independent set')
        if set(nodes)&set(allnodes):raise ValueError('Independent sets must not repeat nodes')
        allnodes.extend(nodes);gid=allocator.reserve('GRNOD')[0];groups.append((gid,item['weight'],item.get('flags',(True,)*6)))
        texts.append(group_block(gid,nodes,name))
    points=_nodes(session,[reference]+allnodes);eid=allocator.reserve('RBE3')[0]
    texts.append(block(f'/RBE3/{eid}',*rbe3_rows(reference,groups,flags,name,modification)))
    return _plan(session,texts,points,[(reference,n) for n in allnodes],name,{'reference':reference,'independent_nodes':allnodes,'constraint_ids':[eid]})


def adopt_plan(session,plan):
    with session._lock:
        session._check_model_edit(plan.revision,plan.document_id)
        return append_generated_cards(session,plan.texts,label=plan.name,expected_revision=plan.revision)


def export_plan(path,plan):
    from ..sph.export import _atomic_text
    # This is an include for the parent deck: selected nodes and reused cards
    # already exist there. Only generated nodes/cards are emitted.
    return _atomic_text(path,''.join(plan.texts))
