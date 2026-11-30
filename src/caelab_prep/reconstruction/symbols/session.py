"""Capture current native cards and geometry, without modifying a document."""
import re
from collections import defaultdict
import numpy as np
from .core import NativeCard, ModelGeometry, GroupIndex, read_symbols, FAMILIES, integer_rows
from ..cards import CardDocument, CardRegistry
from ..cards.session import declared_version
from ..cards.model import display_text


def read_session(session,version=None):
    from ..shell_targets import resolve_surface
    with session._lock:
        session._require()
        registry=CardRegistry.builtin();version=version or declared_version(session) or 2026
        cards=[];view=session.mesh_view();part_nodes=defaultdict(set);source_lines={}
        for cell in view['cells']:
            if cell.get('parse_error'):continue
            part_nodes[cell.get('part_id')].update(cell['nodes'])
        ambiguous=[identity for identity,count in session._raw_node_counts().items() if count!=1]
        geometry=ModelGeometry(view['node_ids'],view['points'],part_nodes,ambiguous)
        resources=session._deck_resources()
        for resource,native in ((r,c) for r in resources for c in r.cards):
            header=native.keyword;family=header.strip('/').split('/')[0].upper()
            if family not in (*FAMILIES,'GRNOD','SURF','BOX','FUNCT'):continue
            parts=header.strip('/').split('/');id_position=next((i for i,p in enumerate(parts) if p.isdecimal()),None)
            identity=int(parts[id_position]) if id_position is not None else 0
            keyword='/'+'/'.join(parts[:id_position]) if id_position is not None else header
            card=NativeCard(keyword,identity,card_id=native.id,title=display_text(native.title))
            cards.append(card)
            if resource.id not in source_lines:
                from ...application.storage import require_memory
                rendered=resource.render()
                require_memory(len(rendered)*2+len(resource.lines)*64,label='Native symbol card capture')
                source_lines[resource.id]=rendered.decode('latin1').splitlines(keepends=True)
            lines=source_lines[resource.id];text=''.join(lines[native.start:native.stop])
            # Data indices omit native comment records. All supported group and
            # surface list layouts begin with their title, including blank titles.
            card.lines=tuple(lines[i].rstrip('\r\n') for i in native.data[1:])
            try:
                if identity<=0:raise ValueError('The card needs an explicit positive native identity.')
                schema=registry.get(header,version);parsed=CardDocument(text,schema,version)
                values={};xy=defaultdict(dict)
                for value in parsed.fields:
                    if value.error:raise ValueError(f'{value.path}: {value.error}')
                    if value.spec.name in ('X','Y') and family=='FUNCT':
                        xy[value.path.rsplit('.',1)[0]][value.spec.name]=value.value
                    else:values.setdefault(value.spec.name,value.value)
                card.values=values
                if family=='FUNCT':
                    values['points']=[[r.get('X'),r.get('Y')] for r in xy.values()]
                # Header unit IDs change the interpretation of dimensional
                # values. Never silently label those as global model units.
                unit_id=next((v for k,v in values.items() if k.lower()=='unit_id'),None)
                if unit_id not in (None,0,'0') and family not in ('BCS','GRNOD','SURF'):raise ValueError('An explicit card unit system needs resolved symbol conversion.')
            except ValueError as exc:card.error=str(exc)
        # Resolve PART lists against complete native records, not the viewport's
        # projection, which intentionally omits malformed/unsupported elements.
        from ...application.contracts import ObjectRef
        for card in cards:
            if card.keyword.upper()!='/GRNOD/PART' or card.error:continue
            try:
                for part_id in [v for row in integer_rows(card) for v in row if v]:
                    matches=session._native_matches('PART',part_id)
                    if len(matches)!=1:raise ValueError(f'PART {part_id} is missing or ambiguous.')
                    match=matches[0]
                    cells=session._part_cells(ObjectRef(session.document.id,match['resource_id'],match['id'],'rad-card',match['keyword']))
                    geometry.parts[part_id]={n for cell in cells for n in cell['nodes']}
            except Exception as exc:
                from ...application.storage import ResourceCapacityError
                if isinstance(exc,ResourceCapacityError):raise
                card.error=str(exc)
        groups=defaultdict(list)
        for card in cards:
            if card.family=='SURF':groups[card.native_id].append(card)
        def surface(identity):
            matches=groups[identity]
            if len(matches)!=1:raise ValueError(f'SURF {identity} is missing or ambiguous.')
            if matches[0].error:raise ValueError(matches[0].error)
            # A native explicit segment is geometric, even when it is not a
            # whole-element selectable contact target. Keep that original
            # display contract and let the reader report missing nodes.
            if matches[0].keyword.upper()=='/SURF/SEG':return GroupIndex(cards,geometry).segments(identity)
            try:result=resolve_surface(session,matches[0].card_id)
            except Exception as exc:
                from ...application.storage import ResourceCapacityError
                if isinstance(exc,ResourceCapacityError):raise
                raise ValueError(str(exc)) from exc
            cells=[]
            for nodes in result['segments']:
                if len(nodes) not in (3,4):raise ValueError('A pressure display requires triangular or quadrilateral segments.')
                cells.append(tuple(nodes)+(nodes[-1],) if len(nodes)==3 else tuple(nodes))
            return np.asarray(cells,np.int64).reshape(-1,4)
        units=session._model_resource(None).unit_context().get('global',{})
        return read_symbols(cards,geometry,units=units,surface_resolver=surface)
