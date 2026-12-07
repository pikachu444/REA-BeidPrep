"""Publish generated mixed meshes without mesher-specific admission limits."""
from __future__ import annotations

from pathlib import Path
import os
import tempfile
import numpy as np

from ..cae_core import PrepError
from ..radioss.modeling import native_identity, real, title, integer


FAMILIES = {"triangle":("SH3N",3,2),"quad":("SHELL",4,2),
    "tetra":("TETRA4",4,3),"tetra10":("TETRA10",10,3),
    "hexahedron":("BRICK",8,3),"wedge":("BRICK",6,3),
    "pyramid":("PYRA5",5,3),"line":("TRUSS",2,1)}

PROPERTY_FAMILIES_BY_DIMENSION = {
    2: frozenset({'SHELL','TYPE1','SH_ORTH','TYPE9','SH_COMP','TYPE10','SH_SANDW','TYPE11','SH_FABR','TYPE16','TYPE19'}),
    3: frozenset({'SOLID','TYPE14','SOL_ORTH','TYPE6','SOL_ORTH2','TYPE21','SOLID_COMP','TYPE22'}),
}


class NativeIdAllocator:
    """Reserve independent native namespaces before publishing a batch."""
    def __init__(self,session):
        self.used={}
        for resource in session._deck_resources():
            for card in resource.cards:
                identity=native_identity(card.keyword)
                if identity:
                    self.used.setdefault(identity[0],set()).add(identity[1])
                family=card.keyword.upper().strip("/").split("/")[0]
                if family=="TETRA10":
                    from ..radioss.tetra10 import records
                    self.used.setdefault("ELEMENT",set()).update(row[0] for row in records(resource.lines,card.data))
                elif family in {"NODE","SHELL","SH4N","SH3N","QUAD","TRIA","BRICK","TETRA4","TETRA","BEAM","TRUSS","SPRING","PENTA6","PYRA5","SPHCEL"}:
                    namespace="NODE" if family=="NODE" else "ELEMENT"
                    used=self.used.setdefault(namespace,set())
                    for index in card.data:
                        try:used.add(int(resource.lines[index][:10]))
                        except ValueError as exc:raise PrepError("mesh_inventory_incomplete",card.keyword) from exc

    def reserve(self,namespace,count=1):
        if type(count) is not int or count<1:
            raise PrepError("invalid_count","ID count must be positive.")
        return _allocate(count,self.used.setdefault(namespace,set()))


def append_generated_cards(session,texts,*,label="Create model entities",expected_revision=None):
    """Append already validated native blocks atomically to the model resource."""
    if not isinstance(texts,(list,tuple)) or not texts or any(not isinstance(t,str) for t in texts):
        raise PrepError("invalid_cards","Provide native card text blocks.")
    with session._lock:
        session._check_model_edit(expected_revision,None)
        resource=session._model_resource(None)
        state,identities=resource.inserted_states(texts)
        change=session.dispatcher.execute_many({resource.id:state},label,expected_revision=session.document.revision,kind="structure")
        return {"card_ids":identities,"change":change.to_dict() if change else None}


def _validated_points(points):
    xyz=np.asarray(points,dtype=np.float64)
    if xyz.ndim!=2 or xyz.shape[1]!=3 or not len(xyz) or not np.isfinite(xyz).all():
        raise PrepError("invalid_generated_mesh","Expected finite Nx3 coordinates.")
    return xyz.copy()


def _validated_blocks(node_count,blocks):
    cells={}
    for kind,values in blocks.items():
        if kind not in FAMILIES:
            raise PrepError("unsupported_mesh_family",kind)
        a=np.asarray(values)
        if a.size==0: continue
        if a.ndim!=2 or a.shape[1]!=FAMILIES[kind][1] or a.dtype.kind not in "iu" or a.min()<0 or a.max()>=node_count:
            raise PrepError("invalid_connectivity",kind)
        if any(len(set(row))!=len(row) for row in a.tolist()):
            raise PrepError("invalid_connectivity","Repeated nodes in an element.")
        cells[kind]=a.astype(np.int64,copy=True)
    if not cells:
        raise PrepError("empty_mesh","No physical elements were generated.")
    return cells


def validated_mesh(points,blocks):
    xyz=_validated_points(points)
    return xyz,_validated_blocks(len(xyz),blocks)


def _allocate(count,used):
    # Native creation appends above the highest identity, including invisible
    # and otherwise unused rows. Holes are not reused after deletion.
    candidate=max(used,default=0)+1
    integer(candidate);integer(candidate+count-1)
    result=list(range(candidate,candidate+count))
    used.update(result)
    return result


def _solver_requirement(blocks, solver_selection):
    """A solid wedge cannot silently become a PENTA6 thick shell."""
    if solver_selection is None:
        if "wedge" in blocks:
            raise PrepError("solver_element_unsupported", "Solid Wedge6 requires its explicitly verified solver profile; PENTA6 is a thick shell.")
        return None
    from ..application.solver_capabilities import requirement_for_selection, EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID
    requirement = requirement_for_selection(solver_selection)
    if "wedge" in blocks and requirement["profile_id"] != EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID:
        raise PrepError("solver_profile_mismatch", "Choose the measured solid Wedge6 solver profile.")
    return requirement


def _validate_profile_trial(session, target, state, solver_selection):
    """Check actual referenced materials and properties before publication."""
    if solver_selection is None and not any("REA solver requirement" in line
            for source in session._deck_resources() for line in source.lines):
        return
    from copy import copy
    trial = copy(target)
    trial.restore(state)
    session._validate_solver_profile([(source.name, (trial if source.id == target.id else source).render())
                                     for source in session._deck_resources()], solver_selection)


def _texts(xyz,blocks,node_ids,element_ids,part_id,material_id,property_id,name,newline="\n",*,include_nodes=True,solver_requirement=None):
    result=[]
    if include_nodes:
        rows=["/NODE"]
        rows.extend(integer(node)+"".join(real(float(v)) for v in point) for node,point in zip(node_ids,xyz))
        result.append(newline.join(rows)+newline)
    part_rows = [f"/PART/{part_id}", title(name)]
    if solver_requirement is not None:
        from ..application.solver_capabilities import requirement_comment
        part_rows.append(requirement_comment(solver_requirement))
    part_rows.extend([integer(property_id)+integer(material_id)+f"{0:10d}", ""])
    result.append(newline.join(part_rows))
    offset=0
    for kind,connectivity in blocks.items():
        keyword=FAMILIES[kind][0]
        rows=[f"/{keyword}/{part_id}"]
        for row in connectivity:
            eid=element_ids[offset];offset+=1
            nodes=[node_ids[int(n)] for n in row]
            if kind=="wedge":
                from ..radioss.solid_wedge import native_solid_wedge_nodes
                from ..application.solver_capabilities import EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID
                if solver_requirement is None or solver_requirement["profile_id"] != EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID:
                    raise PrepError("solver_element_unsupported", "Unverified solid Wedge6 native mapping.")
                rows.append(f"# REA solid Wedge6 element {eid}")
                rows.append(integer(eid)+"".join(integer(n) for n in native_solid_wedge_nodes(nodes)))
            elif kind=="tetra10":
                from ..application.tet10_geometry import native_tet10_nodes
                rows.extend([integer(eid),"".join(integer(n) for n in native_tet10_nodes(nodes))])
            else:
                rows.append(integer(eid)+"".join(integer(n) for n in nodes))
        result.append(newline.join(rows)+newline)
    return result


def adopt_generated_mesh(session,points,blocks,*,length_unit,material_id,property_id,
                         name="Generated mesh",expected_revision=None,solver_selection=None):
    """Append one physical part and its mixed elements as a single Undo command.

    IDs are allocated from every native mesh row, including invisible elements.
    A mixed surface/volume body needs distinct properties and must be supplied
    as separate parts; mixed triangles/quads or tetrahedra/hexahedra are valid.
    """
    xyz,cells=validated_mesh(points,blocks)
    requirement = _solver_requirement(cells, solver_selection)
    dimensions={FAMILIES[k][2] for k in cells}
    if len(dimensions)!=1:
        raise PrepError("incompatible_property","Surface, line and volume elements require separate physical parts.")
    with session._lock:
        session._check_model_edit(expected_revision,None)
        target=session._model_resource(None)
        units=target.unit_context().get("global") or {}
        if units.get("length")!=length_unit:
            raise PrepError("unit_mismatch","Generated and document coordinates must use the same length unit.")
        _,_,mat=session._unique_card(material_id,"MAT")
        _,prop_card,prop=session._unique_card(property_id,"PROP")
        propname=prop_card.keyword.upper().strip("/").split("/")[1]
        dimension=next(iter(dimensions))
        if dimension in PROPERTY_FAMILIES_BY_DIMENSION and propname not in PROPERTY_FAMILIES_BY_DIMENSION[dimension]:
            raise PrepError("incompatible_property",f"Choose a compatible {dimension}D property.")
        allocator=NativeIdAllocator(session)
        node_ids=allocator.reserve("NODE",len(xyz))
        element_ids=allocator.reserve("ELEMENT",sum(len(v) for v in cells.values()))
        part_id=allocator.reserve("PART")[0]
        texts=_texts(xyz,cells,node_ids,element_ids,part_id,mat[1],prop[1],name,target.newline,solver_requirement=requirement)
        state,card_ids=target.inserted_states(texts)
        _validate_profile_trial(session, target, state, solver_selection)
        change=session.dispatcher.execute_many({target.id:state},"Adopt generated mesh",expected_revision=session.document.revision,kind="structure")
        return {"node_ids":node_ids,"element_ids":element_ids,"part_id":part_id,"card_ids":card_ids,
                "change":change.to_dict() if change else None}


def write_generated_rad(path,points,blocks,*,material_id,property_id,name="Generated mesh",part_id=1,solver_selection=None):
    """Write a mesh INCLUDE; MAT/PROP definitions remain in its parent deck.

    A solid-wedge INCLUDE retains the measured solver requirement. Adoption or
    execution must validate its parent's actual LAW1/Isolid17 definitions.
    """
    xyz,cells=validated_mesh(points,blocks)
    requirement = _solver_requirement(cells, solver_selection)
    node_ids=list(range(1,len(xyz)+1));element_ids=list(range(1,1+sum(map(len,cells.values()))))
    content="".join(_texts(xyz,cells,node_ids,element_ids,part_id,material_id,property_id,name,solver_requirement=requirement))
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix=".mesh-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="latin1",newline="") as stream:
            stream.write(content);stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)
    return path


def adopt_generated_parts(session, points, parts, *, length_unit, expected_revision=None,
                          label="Adopt CAD analysis mesh",recipe=None,solver_selection=None):
    """Adopt CAD regions in one transaction, sharing interface node identities.

    Each part declares blocks, material_id/property_id (document UUIDs), name,
    and an optional CAD source binding. Bindings are native comments, so both
    project save and solver export preserve them without adding solver cards.
    """
    parts = tuple(parts)
    if not parts:
        raise PrepError('empty_mesh', 'No CAD regions were supplied.')
    xyz=_validated_points(points)
    prepared = []
    for part in parts:
        blocks = _validated_blocks(len(xyz),part['blocks'])
        dimensions = {FAMILIES[k][2] for k in blocks}
        if len(dimensions) != 1:
            raise PrepError('incompatible_property', 'A physical part requires elements of one dimension.')
        prepared.append((part, blocks, dimensions.pop()))
    requirements = [_solver_requirement(blocks, solver_selection) for _, blocks, _ in prepared]
    with session._lock:
        session._check_model_edit(expected_revision, None)
        target = session._model_resource(None)
        if (target.unit_context().get('global') or {}).get('length') != length_unit:
            raise PrepError('unit_mismatch', 'CAD mesh and document length units must match.')
        allocator = NativeIdAllocator(session)
        node_ids = allocator.reserve('NODE', len(xyz))
        text = []
        records = []
        ancestry = []
        for (part, blocks, dimension), requirement in zip(prepared, requirements):
            _, _, mat = session._unique_card(part['material_id'], 'MAT')
            _, prop_card, prop = session._unique_card(part['property_id'], 'PROP')
            propname = prop_card.keyword.upper().strip('/').split('/')[1]
            if dimension in PROPERTY_FAMILIES_BY_DIMENSION and propname not in PROPERTY_FAMILIES_BY_DIMENSION[dimension]:
                raise PrepError('incompatible_property', f'Property {propname} cannot be used for {dimension}D CAD mesh.')
            part_id = allocator.reserve('PART')[0]
            element_ids = allocator.reserve('ELEMENT', sum(map(len, blocks.values())))
            blocks_text = _texts(xyz, blocks, node_ids, element_ids, part_id, mat[1], prop[1],
                                 part.get('name', f'CAD region {part_id}'), target.newline,include_nodes=not text,
                                 solver_requirement=requirement)
            if part.get('thickness') is not None:
                from .thickness import apply_shell_thickness
                blocks_text=apply_shell_thickness(blocks_text,blocks,element_ids,part['thickness'],property_keyword=prop_card.keyword)
            if not text:
                text.append(blocks_text.pop(0))
            binding = part.get('cad_binding')
            if binding is not None:
                from .cad_bindings import validate_binding, encode_binding
                binding = dict(binding, native_part_id=part_id,
                               length_unit=binding.get('length_unit', length_unit))
                validate_binding(binding)
                # Keep the comment inside its PART block, before numeric data.
                lines = blocks_text[0].splitlines()
                lines.insert(2, encode_binding(binding))
                blocks_text[0] = target.newline.join(lines) + target.newline
                from .cad_mesh_ancestry import ancestry_spec
                ancestry.append(ancestry_spec(part, blocks, element_ids, binding))
            text.extend(blocks_text)
            records.append({'part_id': part_id, 'element_ids': element_ids, 'cad_binding': binding})
        state, card_ids = target.inserted_states(text)
        _validate_profile_trial(session, target, state, solver_selection)
        states={target.id:state};additions=[]
        bound=[record['cad_binding'] for record in records if record['cad_binding'] is not None]
        if bound:
            from hashlib import sha256
            from pathlib import Path
            from ..application.feature_archives import FeatureArchive,load_feature
            archive=load_feature(session,'cad-mesh-sources') or {'data':{'sources':{}},'files':{}}
            checked_sources=set()
            for binding in bound:
                source=Path(binding['shape_path']);key=(str(source.resolve()),binding['shape_sha256'])
                if key in checked_sources:continue
                raw=source.read_bytes();digest=sha256(raw).hexdigest()
                if digest!=binding['shape_sha256']:
                    raise PrepError('cad_source_changed','The CAD source changed before mesh adoption.')
                checked_sources.add(key)
                suffix=source.suffix.lower();asset=digest+'/source'+suffix
                archive['files'][asset]=raw
                archive['data']['sources'][digest]={'asset':asset,'length_unit':binding['length_unit'],'original_name':source.name}
            if recipe is not None:
                from uuid import uuid4
                from copy import deepcopy
                entry=deepcopy(recipe)
                entry.update(part_ids=[record['part_id'] for record in records],
                             source_sha256=bound[0]['shape_sha256'])
                archive['data'].setdefault('recipes',{})[str(uuid4())]=entry
            from .cad_mesh_ancestry import stage_ancestry
            stage_ancestry(session, states, archive, ancestry)
            feature=FeatureArchive(session.document.id,'cad-mesh-sources',archive['data'],archive['files'])
            states[feature.id]=feature.snapshot()
            if feature.id not in session.document.resources:additions.append(feature)
        from .cad_bindings import protect_cad_sources
        with protect_cad_sources(session, bound):
            change = session.dispatcher.execute_many(states, label,additions=tuple(additions),
                      expected_revision=session.document.revision, kind='structure')
        return {'node_ids': node_ids, 'parts': records, 'card_ids': card_ids,
                'change': change.to_dict() if change else None}
