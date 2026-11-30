"""Assemble explicit fastener groups into rigid spiders and chosen shanks."""
from __future__ import annotations
import numpy as np
from ..adoption import NativeIdAllocator
from ..sph.export import document_units
from .cards import block,i,r,title,group_block,rbe2_rows,rbe3_rows,property_rows,material_rows,element_row
from .service import _node_index,_nodes,_plan


def bolt_plan(session,groups,*,spider='RBE2',shank='RBE2',new_property=None,new_material=None,name='Bolt {bin}',skip_unmeshed=False):
    if spider not in ('RBE2','RBE3') or shank not in ('RBE2','RBE3','BEAM','TRUSS','SPRING'):raise ValueError('Unsupported connector combination')
    if spider=='RBE3' and shank in ('RBE2','RBE3'):raise ValueError('An RBE3 spider requires a physical beam, truss or spring shank; rigid shanks overconstrain its centre')
    if shank in ('BEAM','TRUSS','SPRING') and new_property is None:raise ValueError('Physical shanks require explicit section/property values')
    allocator=NativeIdAllocator(session);texts=[];points={};edges=[];created=[];skipped=[];dep_nodes=set();properties={}
    node_index=_node_index(session)
    mm_to_model=1/(document_units(session).L*1000)
    for index,group in enumerate(groups):
        if group.suppressed:continue
        if not group.all_meshed:
            if skip_unmeshed:skipped.append(index);continue
            raise ValueError(f'Group {index+1} has an unmeshed rim; resolve it or explicitly choose Skip unmeshed')
        label=title(name.replace('{bin}',group.bin));axis=np.asarray(group.axis_unit);holes=sorted(group.holes,key=lambda h:np.dot(h.centroid,axis));centers=[]
        for hole in holes:
            rim=list(hole.node_ids)
            if set(rim)&dep_nodes:raise ValueError('Selected connector groups reuse dependent rim nodes')
            dep_nodes.update(rim);points.update(_nodes(session,rim,index=node_index))
            node=allocator.reserve('NODE')[0];centers.append(node);points[node]=tuple(np.asarray(hole.centroid)*mm_to_model)
            texts.append(block('/NODE',i(node)+''.join(r(v) for v in points[node])))
            gid=allocator.reserve('GRNOD')[0];eid=allocator.reserve(spider)[0]
            texts.append(group_block(gid,rim,label))
            body=rbe2_rows(node,gid,name=label) if spider=='RBE2' else rbe3_rows(node,[(gid,1.,(True,)*6)],name=label)
            texts.append(block(f'/{spider}/{eid}',*body));edges.extend((node,n) for n in rim)
        if shank in ('BEAM','TRUSS','SPRING'):
            if group.bin not in properties:
                kind=int(new_property['type'])
                from .cards import PROP_TYPES
                if kind not in PROP_TYPES[shank]:raise ValueError('Shank property type does not match the chosen family')
                prop=allocator.reserve('PROP')[0];mat=0
                texts.append(block(f'/PROP/TYPE{kind}/{prop}',*property_rows(kind,label,new_property)))
                if new_material is not None:
                    mat=allocator.reserve('MAT')[0];texts.append(block(f'/MAT/LAW1/{mat}',*material_rows(label,new_material)))
                if kind in (2,3,18,23) and not mat:raise ValueError('Beam/truss/material spring shanks require a material')
                part=allocator.reserve('PART')[0];texts.append(block(f'/PART/{part}',label,i(prop)+i(mat)+i(0)));properties[group.bin]=part
            part=properties[group.bin]
        for a,b in zip(centers,centers[1:]):
            if np.linalg.norm(np.asarray(points[a])-points[b])<1e-12:raise ValueError('Coincident hole centres cannot define a shank')
            if shank in ('RBE2','RBE3'):
                gid=allocator.reserve('GRNOD')[0];eid=allocator.reserve(shank)[0]
                independent,dependent=(a,b)
                texts.append(group_block(gid,[dependent if shank=='RBE2' else independent],label))
                body=rbe2_rows(independent,gid,name=label) if shank=='RBE2' else rbe3_rows(dependent,[(gid,1.,(True,)*6)],name=label)
                texts.append(block(f'/{shank}/{eid}',*body))
            else:
                eid=allocator.reserve('ELEMENT')[0];texts.append(block(f'/{shank}/{part}',element_row(shank,eid,[a,b])))
            edges.append((a,b))
        created.append({'index':index,'bin':group.bin,'centers':centers,'spider':spider,'shank':shank})
    if not created:raise ValueError('No meshed connector groups selected')
    return _plan(session,texts,points,edges,'Create fasteners',{'groups':created,'skipped_unmeshed':skipped,'original_product_support':spider=='RBE2' and shank in ('RBE2','RBE3')})
