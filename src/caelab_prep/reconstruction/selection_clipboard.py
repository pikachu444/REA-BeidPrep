"""Deterministic native selection text, independent of the system clipboard."""
from __future__ import annotations
from dataclasses import dataclass
from ..cae_core import PrepError


@dataclass(frozen=True)
class FaceSegment:
    seg_id: int
    node_ids: tuple[int, int, int, int]


def _id(value, *, zero=False):
    if type(value) is not int or not (0 if zero else 1)<=value<=9999999999:
        raise ValueError('Native identifiers must be integers fitting ten columns.')
    return value


def selection_text(*,faces=(),elements=(),nodes=(),parts=()):
    """Faces take precedence, then elements, nodes and parts.

    Numeric identities are sorted and deduplicated. Segment winding and an
    explicitly repeated/zero fourth node are preserved. Conflicting segment
    identities cannot be represented by a native text selection.
    """
    segments={}
    for item in faces:
        segment=item if isinstance(item,FaceSegment) else FaceSegment(item['seg_id'],tuple(item['node_ids']))
        _id(segment.seg_id)
        if len(segment.node_ids)!=4:raise ValueError('A face segment needs four native node fields.')
        for index,node in enumerate(segment.node_ids):_id(node,zero=index==3)
        if len(set(segment.node_ids[:3]))<3:raise ValueError('A face needs three distinct corner nodes.')
        old=segments.setdefault(segment.seg_id,segment)
        if old!=segment:raise ValueError('A segment ID refers to different node connectivity.')
    if segments:
        rows=['/SURF/SEG/1','Selected face segments']
        rows.extend(''.join(f'{value:10d}' for value in (key,*segments[key].node_ids)) for key in sorted(segments))
        return {'kind':'face','count':len(segments),'text':'\n'.join(rows)}
    for kind,values in [('element',elements),('node',nodes),('part',parts)]:
        ids=sorted({_id(value) for value in values})
        if not ids:continue
        if kind=='element':rows=[f'# Selected elements: {len(ids)}']
        else:rows=['/GRNOD/NODE/1' if kind=='node' else '/GRPART/1',f'Selected {kind}s']
        rows.extend(f'{value:10d}' for value in ids)
        return {'kind':kind,'count':len(ids),'text':'\n'.join(rows)}
    return {'kind':None,'count':0,'text':''}


def _selected_surface(session,selected):
    faces=[];notes=[];active=session.active_object()
    if active is not None:
        resource,card=session._object_card(active)
        if card.keyword.upper().startswith('/SURF/SEG/'):
            lines=resource.render().decode('latin1').splitlines();rows=[]
            for number in card.data[1:]:
                line=lines[number]
                if line.strip():rows.append([int(line[i:i+10].strip() or 0) for i in range(0,50,10)])
            used={row[0] for row in rows if row[0]>0};next_id=1
            for sid,*nodes in rows:
                if nodes[2]==0:raise PrepError('clipboard_geometry','A 2D boundary is not a three- or four-corner face.')
                if sid<=0:
                    while next_id in used:next_id+=1
                    sid=next_id;used.add(sid)
                    if not notes:notes.append('Missing segment IDs were assigned unused positive IDs in surface row order.')
                faces.append(FaceSegment(sid,tuple(nodes)))
            return faces,notes
    for index,nodes in enumerate(selected['surface_segments'],1):
        if len(nodes) not in (3,4):raise PrepError('clipboard_geometry','Only three- or four-corner surface faces can be copied as face segments.')
        fields=tuple(nodes) if len(nodes)==4 else (*nodes,nodes[-1])
        faces.append(FaceSegment(index,fields))
    notes.append('Derived surface segment IDs follow current surface order; native node winding is preserved.')
    return faces,notes


def session_selection_text(session):
    """Capture current qualified references atomically without changing them."""
    with session._lock:
        selected=session.selection();notes=[]
        if selected.get('surface_segments'):
            faces,notes=_selected_surface(session,selected)
            result=selection_text(faces=faces)
        elif session._part_selection_active:
            values=[];owners={}
            for ref in session.selected_objects():
                _,card=session._object_card(ref);identifier=session._native_part_id(card.keyword)
                if identifier is None:raise PrepError('clipboard_selection','The selection contains a non-part object.')
                if identifier in owners and owners[identifier]!=ref.resource_id:raise PrepError('ambiguous_selection','Equal PART IDs from different sources cannot be represented by one ID list.')
                owners[identifier]=ref.resource_id;values.append(identifier)
            result=selection_text(parts=values)
        else:
            kind=selected['kind'];owners={}
            for ref in selected.get('refs',[]):
                identity=(ref['resource_id'],ref.get('formulation'))
                if ref['local_id'] in owners and owners[ref['local_id']]!=identity:raise PrepError('ambiguous_selection','Equal IDs with different source or element-family identities cannot be represented by one ID list.')
                owners[ref['local_id']]=identity
            result=selection_text(**{('elements' if kind=='element' else 'nodes'):selected['ids']}) if kind in ('node','element') else selection_text()
        return {**result,'notes':notes,'document_id':selected['document_id'],'revision':selected['revision']}
