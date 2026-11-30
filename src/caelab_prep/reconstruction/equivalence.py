"""Scoped node clustering and shell-edge collapse decisions.

The numerical functions below never mutate a model. Nearest pairs use stable
native-ID ties; complete linkage prevents a tolerance from joining a long chain.
Short-edge collapse is a separate sequential operation with a travel bound.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import heapq
import math
from collections.abc import Mapping

import numpy as np
from scipy.spatial import cKDTree


def _coordinates(coords):
    if not isinstance(coords, Mapping):
        raise ValueError('Coordinates must map positive native node IDs to three values.')
    result = {}
    for key, point in coords.items():
        if type(key) is not int or key <= 0:
            raise ValueError('Node IDs must be positive integers.')
        value = np.asarray(point, dtype=float)
        if value.shape != (3,) or not np.isfinite(value).all():
            raise ValueError('Every node needs three finite coordinates.')
        result[key] = value.copy()
    return result


def _positive(value, name):
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise ValueError(name + ' must be positive and finite.')
    return float(value)


def _elements(elements, coords):
    result = {}
    for key, values in elements.items():
        nodes = tuple(values)
        if not nodes or any(type(n) is not int or n not in coords for n in nodes):
            raise ValueError('Use nonempty native connectivity with existing node IDs.')
        result[key] = nodes
    return result


@dataclass(frozen=True)
class EquivalenceDecision:
    clusters: tuple[tuple[int, ...], ...]
    remap: dict[int, int]
    positions: dict[int, tuple[float, float, float]]
    rejected_pairs: int = 0


def nearest_clusters(coords, tolerance, *, survivor='centroid', max_cluster=16, forbid=None):
    """Clustering over exactly the supplied nodes; empty scope stays empty."""
    points = _coordinates(coords); tolerance = _positive(tolerance, 'Tolerance')
    if survivor not in ('centroid', 'keep'):
        raise ValueError('Choose centroid or keep for the survivor position.')
    if type(max_cluster) is not int or max_cluster < 2:
        raise ValueError('Maximum cluster size must be an integer of at least two.')
    if len(points) < 2:
        return EquivalenceDecision((), {}, {})
    ids = sorted(points); xyz = np.array([points[n] for n in ids])
    pairs = cKDTree(xyz).query_pairs(tolerance, output_type='ndarray')
    ordered = sorted((float(np.linalg.norm(xyz[i]-xyz[j])), ids[i], ids[j]) for i,j in pairs)
    parent = {n:n for n in ids}; groups = {n:[n] for n in ids}; rejected = 0
    def root(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]; node = parent[node]
        return node
    for _, a, b in ordered:
        a, b = root(a), root(b)
        if a == b:
            continue
        first, second = groups[a], groups[b]
        blocked = len(first)+len(second) > max_cluster
        if not blocked and forbid:
            blocked = any(forbid(i,j) for i in first for j in second)
        if not blocked:
            delta = np.array([points[n] for n in first])[:,None,:]-np.array([points[n] for n in second])[None,:,:]
            blocked = bool(np.max(np.linalg.norm(delta,axis=2)) > tolerance)
        if blocked:
            rejected += 1; continue
        keeper, gone = min(a,b), max(a,b)
        parent[gone] = keeper
        groups[keeper] = sorted(first+second); del groups[gone]
    clusters = tuple(sorted(tuple(v) for v in groups.values() if len(v)>1))
    positions = {group[0]:tuple(float(x) for x in (np.sum([points[n] for n in group],axis=0)/len(group)
                if survivor=='centroid' else points[group[0]])) for group in clusters}
    remap = {node:group[0] for group in clusters for node in group[1:]}
    return EquivalenceDecision(clusters, remap, positions, rejected)


def shell_edges(elements):
    edges = set()
    for values in elements.values():
        nodes = list(values)
        if len(nodes)==4 and nodes[2]==nodes[3]:
            nodes.pop()
        for a,b in zip(nodes,nodes[1:]+nodes[:1]):
            if a!=b:
                edges.add(tuple(sorted((a,b))))
    return edges


@dataclass(frozen=True)
class CollapseDecision:
    order: tuple[tuple[int,int], ...]
    remap: dict[int,int]
    positions: dict[int,tuple[float,float,float]]
    refused_travel: int = 0
    refused_thin: int = 0
    cascaded: int = 0


def collapse_short_edges(coords, elements, threshold, *, cascade=False, travel_factor=2., forbid=None):
    points = _coordinates(coords); elements = _elements(elements,points)
    threshold = _positive(threshold,'Short-edge threshold')
    travel_factor = _positive(travel_factor,'Travel factor')
    if type(cascade) is not bool:
        raise ValueError('Cascade must be an explicit boolean.')
    original = {n:p.copy() for n,p in points.items()}; neighbors = {n:set() for n in points}
    edges = shell_edges(elements); initially_short = set(); queue = []
    for a,b in sorted(edges):
        neighbors[a].add(b); neighbors[b].add(a)
        length = float(np.linalg.norm(points[a]-points[b]))
        if length < threshold:
            initially_short.add((a,b)); queue.append((length,a,b))
    heapq.heapify(queue); remap = {}; positions = {}; order = []; refused_travel = refused_thin = cascaded = 0
    owner = getattr(forbid,'__self__',None)
    if owner is not None and hasattr(owner,'use_positions'):
        owner.use_positions(points)
    while queue:
        _,a,b = heapq.heappop(queue)
        while a in remap:a=remap[a]
        while b in remap:b=remap[b]
        if a==b:continue
        a,b=sorted((a,b))
        length = float(np.linalg.norm(points[a]-points[b]))
        if length >= threshold:
            continue
        if forbid and forbid(a,b):
            refused_thin += 1; continue
        midpoint = (points[a]+points[b])*.5
        if max(float(np.linalg.norm(midpoint-original[n])) for n in (a,b)) > travel_factor*threshold:
            refused_travel += 1; continue
        order.append((a,b)); remap[b] = a; points[a] = midpoint; del points[b]
        positions[a] = tuple(float(x) for x in midpoint); positions.pop(b,None)
        cascaded += int((a,b) not in initially_short)
        adjacent = (neighbors[a]|neighbors[b])-{a,b}
        for node in adjacent:
            neighbors[node].discard(b); neighbors[node].add(a)
        neighbors[a] = adjacent; del neighbors[b]
        if cascade:
            for node in sorted(adjacent):
                low,high = sorted((a,node)); new_length = float(np.linalg.norm(points[low]-points[high]))
                if new_length < threshold:
                    heapq.heappush(queue,(new_length,low,high))
    for node in remap:
        target = remap[node]
        while target in remap: target = remap[target]
        remap[node] = target
    return CollapseDecision(tuple(order),remap,positions,refused_travel,refused_thin,cascaded)


def node_normals(coords, elements):
    points = _coordinates(coords); elements = _elements(elements,points)
    accum = {n:np.zeros(3) for n in points}
    for conn in elements.values():
        if len(conn)<3: continue
        p = [points[n] for n in conn]
        normal = np.cross(p[1]-p[0],p[2]-p[0])
        length = float(np.linalg.norm(normal))
        if length<=1e-12: continue
        normal /= length
        for n in dict.fromkeys(conn): accum[n] += normal
    return {n:value/np.linalg.norm(value) for n,value in accum.items() if np.linalg.norm(value)>1e-9}


class ThinWallGuard:
    """Reject a separated pair whose gap follows either averaged shell normal."""
    def __init__(self,coords,elements,tolerance,*,align_min=.7,sep_fraction=.05):
        self.coords = _coordinates(coords); self.normals = node_normals(coords,elements)
        self.sep_min = _positive(tolerance,'Tolerance')*float(sep_fraction)
        if not math.isfinite(align_min) or not 0<=align_min<=1 or not math.isfinite(sep_fraction) or not 0<=sep_fraction<=1:
            raise ValueError('Normal alignment and separation fraction must lie between zero and one.')
        self.align_min = float(align_min); self.refused = set(); self.unjudged = set()

    def use_positions(self,points):
        self.coords = points

    def alignment(self,a,b):
        gap = np.asarray(self.coords[b])-np.asarray(self.coords[a]); length = float(np.linalg.norm(gap))
        if length<=1e-12: return 0.
        direction = gap/length
        return max((abs(float(np.dot(self.normals[n],direction))) for n in (a,b) if n in self.normals),default=0.)

    def forbids(self,a,b):
        distance = float(np.linalg.norm(np.asarray(self.coords[b])-np.asarray(self.coords[a])))
        if distance<self.sep_min or distance<=1e-12: return False
        if a not in self.normals and b not in self.normals:
            self.unjudged.add(tuple(sorted((a,b)))); return False
        result = self.alignment(a,b)>=self.align_min
        if result: self.refused.add(tuple(sorted((a,b))))
        return result

    def thinnest_over(self,pairs):
        refused,unjudged=set(self.refused),set(self.unjudged)
        try:
            values=[float(np.linalg.norm(np.asarray(self.coords[b])-self.coords[a]))
                    for a,b in pairs if self.forbids(a,b)]
            return min(values) if values else None
        finally:
            self.refused,self.unjudged=refused,unjudged


def compose(first, second):
    """Compose sequential maps and retain only final survivor coordinates."""
    mapping = dict(first.remap)
    mapping.update(second.remap)
    for node in mapping:
        target = mapping[node]
        while target in mapping: target = mapping[target]
        mapping[node] = target
    positions = {**first.positions,**second.positions}
    return mapping,{n:p for n,p in positions.items() if n not in mapping}


def reduce_shells(elements, remap):
    """Map shell rows, preserving the native repeated-last-node triangle form."""
    updated = {}; removed = []
    for eid,(family,nodes) in elements.items():
        if family not in ('SHELL','SH4N','QUAD','SH3N','TRIA'):
            raise ValueError('Shell reduction needs a linear triangle or quadrilateral family.')
        mapped = tuple(remap.get(n,n) for n in nodes)
        if mapped==tuple(nodes): continue
        unique = tuple(dict.fromkeys(mapped))
        if family in ('QUAD','TRIA'):
            # These are plane solids, not shell aliases.  Their degeneracy is
            # a visible service blocker; do not silently turn them into shells.
            updated[eid] = (family,mapped)
            continue
        if len(unique)<3:
            removed.append(eid); continue
        if family in ('SHELL','SH4N') and len(unique)==3:
            mapped = (*unique,unique[-1])
        updated[eid] = (family,mapped)
    return updated,tuple(removed)


def local_node_size(points,elements,node):
    """Longest distance to a node in an incident element, including diagonals."""
    if node not in points:return 1.
    p=np.asarray(points[node],float)
    return max((float(np.linalg.norm(np.asarray(points[n],float)-p))
                for conn in elements.values() if node in conn for n in conn if n in points),default=0.) or 1.


def snap_target(points,position,project,world_per_pixel,local_size,*,excluded=()):
    """Mesh-relative screen pick with the observed 12–28 pixel reach limits."""
    world_per_pixel=_positive(world_per_pixel,'World distance per pixel')
    local_size=_positive(local_size,'Local element size')
    ids=sorted(points)
    if not ids:return None,None
    xyz=np.asarray([points[n] for n in ids],float);position=np.asarray(position,float)
    cursor=project(position)
    if cursor is None:return None,None
    radius=max(world_per_pixel*28.,local_size*2.)*1.5
    allowed=float(np.clip(.3*local_size/world_per_pixel,12.,28.));excluded=set(excluded)
    candidates=cKDTree(xyz).query_ball_point(position,radius)
    best=None;distance=float('inf')
    for index in candidates:
        nid=ids[index]
        if nid in excluded:continue
        screen=project(xyz[index])
        if screen is None:continue
        d=float(np.linalg.norm(np.asarray(screen)-cursor))
        if d<=allowed and d<distance:best=nid;distance=d
    return (best,distance) if best is not None else (None,None)


@dataclass(frozen=True)
class CombinedDecision:
    remap: dict
    positions: dict
    clusters: tuple
    collapsed: tuple
    thin_refused: int
    refused_travel: int
    cascaded: int
    thinnest_wall: float|None=None
    refusal: str=''


def equivalence(coords,elements,tolerance,*,survivor='centroid',thin_wall=True,
                short_threshold=None,cascade=False,guard=None):
    """Merge the selected point cloud, then optionally collapse short shell edges."""
    points=_coordinates(coords);cells=_elements(elements,points)
    if type(thin_wall) is not bool:raise ValueError('Thin-wall protection must be an explicit boolean.')
    guard=(guard or ThinWallGuard(points,cells,tolerance)) if thin_wall else None
    first=nearest_clusters(points,tolerance,survivor=survivor,forbid=guard.forbids if guard else None)
    second=CollapseDecision((),{},{} );thinnest=None
    if short_threshold is not None:
        short_threshold=_positive(short_threshold,'Short-edge threshold')
        live={n:tuple(first.positions.get(n,p)) for n,p in points.items() if n not in first.remap}
        # Keep the native row, including duplicate mapped nodes.  Its remaining
        # outline edges still participate in the second, sequential stage.
        mapped={eid:tuple(first.remap.get(n,n) for n in conn) for eid,conn in cells.items()}
        second_guard=ThinWallGuard(live,mapped,tolerance) if thin_wall else None
        if second_guard:
            thinnest=second_guard.thinnest_over(shell_edges(mapped))
            if thinnest is not None and short_threshold>thinnest:
                return CombinedDecision({}, {}, first.clusters, (), len(guard.refused), 0, 0,
                    thinnest, f'Short-edge threshold {short_threshold:g} exceeds the measured wall thickness {thinnest:g}.')
        second=collapse_short_edges(live,mapped,short_threshold,cascade=cascade,
                                    forbid=second_guard.forbids if second_guard else None)
    remap,positions=compose(first,second)
    return CombinedDecision(remap,positions,first.clusters,second.order,
                            (len(guard.refused) if guard else 0)+second.refused_thin,
                            second.refused_travel,second.cascaded,thinnest)


@dataclass
class EquivalenceCandidate:
    stamp:tuple
    operation:str
    points:dict
    cells:dict
    remap:dict
    positions:dict
    removed_elements:tuple
    decision:CombinedDecision|None=None
    diagnostics:list=field(default_factory=list)
    blocked:list=field(default_factory=list)
    excluded_nodes:tuple=()
    _states:dict=field(default_factory=dict,repr=False)
    ended:bool=False
    other_cells:tuple=()

    @property
    def admissible(self):return bool(self._states) and not self.blocked and not self.ended

    def cancel(self):self.ended=True


class EquivalenceEdit:
    """Native shell/node/reference transaction using the existing history owner.

    PARTs must be explicit. Shared nodes belong to the selected node union and
    every incident element receives the same remap. Typed scalar references
    and explicit membership lists are rewritten without numeric text searching.
    """
    def __init__(self,session):
        from .shell_session import ShellEdit
        self.base=ShellEdit(session);self.session=session
        self._surface_identities={(r.resource_id,r.card_id,r.id):r for r in self.base.records.values()}

    def prepare(self,part_ids,*,tolerance=.01,short_threshold=None,cascade=False,
                thin_wall=True,survivor='centroid',protect_unchecked=False):
        from ..cae_core import PrepError
        parts=tuple(part_ids)
        if type(protect_unchecked) is not bool:raise ValueError('Unchecked-part protection must be an explicit boolean.')
        if not parts or any(type(p) is not int or p<=0 for p in parts) or len(set(parts))!=len(parts):
            raise PrepError('empty_scope','Choose distinct native PART IDs; an empty scope never means all.')
        records={eid:r for eid,r in self.base.records.items() if r.part in parts}
        scoped=[c for c in self.base.all_cells if c.get('part_id') in parts]
        if set(parts)-{c.get('part_id') for c in scoped}:
            raise PrepError('invalid_part','Every selected part must contain displayed native elements.')
        if any(c.get('parse_error') for c in scoped):raise PrepError('invalid_native_element','A selected native element has unreadable connectivity.')
        selected={n for c in scoped for n in c['nodes']}
        if any(len(self.base.node_owners.get(n,()))!=1 for n in selected):
            raise PrepError('ambiguous_node','Selected nodes need unique native definitions across the model.')
        outside={n for c in self.base.all_cells if c.get('part_id') not in parts for n in c['nodes']}
        excluded=(selected&outside) if protect_unchecked else set();selected-=excluded
        points={n:self.base.points[n] for n in sorted(selected)}
        # Complete selected faces define normals. A partial face cannot define
        # a different shell; protected shared-boundary nodes remain fixed.
        cells={i:tuple(c['nodes']) for i,c in enumerate(scoped) if set(c['nodes'])<=selected}
        normal_points={n:self.base.points[n] for n in selected|excluded}
        guard=ThinWallGuard(normal_points,{i:tuple(c['nodes']) for i,c in enumerate(scoped)},tolerance) if thin_wall else None
        decision=equivalence(points,cells,tolerance,survivor=survivor,thin_wall=thin_wall,
                             short_threshold=short_threshold,cascade=cascade,guard=guard)
        result=self._prepare('Equivalence selected native nodes',decision.remap,decision.positions,
                             decision=decision,excluded=excluded)
        if decision.refusal:result.blocked.append({'reason':decision.refusal})
        return result

    def _surface_record(self,cell):
        return self._surface_identities.get((cell.get('resource_id'),cell.get('card_id'),cell['id']))

    def prepare_drag_merge(self,source,target,*,midpoint=False,max_distance=None,release_position=None):
        from ..cae_core import PrepError
        if any(type(n) is not int or n not in self.base.points for n in (source,target)) or source==target:
            raise PrepError('invalid_merge_pair','Choose distinct existing source and target node IDs.')
        if any(len(self.base.node_owners.get(n,()))!=1 for n in (source,target)):
            raise PrepError('ambiguous_node','Merge nodes need unique native definitions.')
        incident=[c for c in self.base.all_cells if source in c['nodes']]
        if not incident:raise PrepError('node_without_elements','The dragged node must belong to native elements.')
        if max_distance is None:
            max_distance=self.capture_distance(source)
        max_distance=_positive(max_distance,'Capture distance')
        released=self.base.points[source] if release_position is None else tuple(_coordinates({source:release_position})[source])
        if np.linalg.norm(np.array(released)-self.base.points[target])>max_distance:
            raise PrepError('outside_capture_distance','The target is beyond the mesh-size-based merge distance.')
        position=tuple((np.asarray(self.base.points[source])+self.base.points[target])*.5) if midpoint else self.base.points[target]
        return self._prepare('Merge dragged node at midpoint' if midpoint else 'Merge dragged node into target',
                             {source:target},{target:position})

    def capture_distance(self,node):
        incident={i:c['nodes'] for i,c in enumerate(self.base.all_cells) if node in c['nodes']}
        if not incident:raise ValueError('The dragged node needs incident elements.')
        return .3*local_node_size(self.base.points,incident,node)

    def prepare_move(self,node,position):
        if type(node) is not int or node not in self.base.points:raise ValueError('Choose an existing node.')
        return self._prepare('Move native node',{}, {node:tuple(_coordinates({node:position})[node])})

    def _prepare(self,operation,remap,positions,*,decision=None,excluded=()):
        from collections import defaultdict
        from copy import copy
        from ..cae_core import PrepError
        from ..radioss.modeling import integer,real
        from .cards.session import is_readonly
        base=self.base;changed=defaultdict(dict);blocked=[];notes=[]
        moved={n for n,p in positions.items() if tuple(p)!=tuple(base.points[n])}
        changed_nodes=set(remap)|moved
        extra_removed=set();other_cells=[];retired_families=defaultdict(set)
        for cell in base.all_cells:
            if self._surface_record(cell) is not None:continue
            future={**cell,'nodes':[remap.get(n,n) for n in cell['nodes']]}
            family=cell.get('formulation','').upper()
            if family=='SPHCEL' and future['nodes']:
                # Particle rows identify their node directly. Retain every row
                # and its Type/Mass payload; this is a node-reference rewrite.
                future['id']=future['nodes'][0]
            if not set(cell['nodes'])&changed_nodes:
                other_cells.append(future);continue
            if len(set(future['nodes']))<len(cell['nodes']):
                if family in ('TRUSS','BEAM','SPRING'):
                    owner=base.resources[cell['resource_id']];card=owner.card(cell['card_id'])
                    for line in card.data:
                        if int(base.lines[owner.id][line][:10])==cell['id']:changed[owner.id][line]=''
                    extra_removed.add(cell['id']);retired_families[family].add(cell['id']);continue
                blocked.append({'element_id':cell['id'],'reason':'The merge would collapse distinct solid nodes; no solid-to-another-family conversion is implied.'})
            other_cells.append(future)
        particle_rows=defaultdict(int)
        for cell in other_cells:
            if cell.get('formulation','').upper()=='SPHCEL':particle_rows[cell['id']]+=1
        for node,count in particle_rows.items():
            if count>1 and node in set(remap.values()):
                notes.append(f'SPHCEL: {count} particle rows remain at node {node}; row Type/Mass fields are preserved without mass consolidation.')
        families={eid:(r.family,r.nodes) for eid,r in base.records.items()}
        updates,removed=reduce_shells(families,remap);removed=set(removed)
        for eid,(family,nodes) in updates.items():
            r=base.records[eid];text=base.lines[r.resource_id][r.line]
            arity=4 if family in ('SHELL','SH4N','QUAD') else 3
            changed[r.resource_id][r.line]=text[:10]+''.join(integer(n) for n in nodes)+text[(arity+1)*10:]
        for eid in removed:
            r=base.records[eid];changed[r.resource_id][r.line]='';retired_families[r.family].add(r.id)
        for owner in base.resources.values():
            for card in owner.cards:
                if card.keyword.upper()!='/NODE':continue
                for line in card.data:
                    text=base.lines[owner.id][line];nid=int(text[:10])
                    if nid in remap:changed[owner.id][line]=''
                    elif nid in positions:
                        changed[owner.id][line]=text[:10]+''.join(real(float(x)) for x in positions[nid])+text[70:]
        # Keep every native card identity. Empty explicit lists keep their title
        # and comments; no matching numbers in material values are touched.
        list_groups={'GRNOD/NODE':'NODE','GRSHEL/SHEL':'ELEM','GRSH3N/SH3N':'ELEM','GRQUAD/QUAD':'ELEM',
                     'GRBEAM/BEAM':'ELEM','GRTRUS/TRUS':'ELEM','GRBRIC/BRIC':'ELEM','GRSPRI/SPRI':'ELEM'}
        all_removed={base.records[key].id for key in removed}|extra_removed
        group_families={'GRSHEL':{'SHELL','SH4N'},'GRSH3N':{'SH3N'},'GRQUAD':{'QUAD'},
                        'GRTRIA':{'TRIA'},'GRBEAM':{'BEAM'},'GRTRUS':{'TRUSS'},
                        'GRBRIC':{'BRICK','TETRA','TETRA4','TETRA10','PENTA6','PYRA5'},'GRSPRI':{'SPRING'}}
        count_refs=0
        for owner,card,parsed in base.parsed:
            words=card.keyword.upper().strip('/').split('/');family=words[0];pair='/'.join(words[:2])
            if family in ('NODE','SHELL','SH4N','QUAD','SH3N','TRIA'):continue
            retiring=set().union(*(retired_families[f] for f in group_families[family])) if family in group_families else all_removed
            fields=[v for v in parsed.fields if v.spec.role=='reference' and v.spec.reference in ('NODE','ELEM') and isinstance(v.value,int)]
            if remap and parsed.unmodeled_lines and any(v.spec.reference=='NODE' for v in fields):
                blocked.append({'keyword':card.keyword,'reason':'Unmodeled rows prevent proving that every node reference is updated.'})
            affected=[v for v in fields if (v.spec.reference=='NODE' and abs(v.value) in remap) or (v.spec.reference=='ELEM' and abs(v.value) in retiring)]
            if not affected:continue
            if parsed.errors:
                blocked.append({'keyword':card.keyword,'reason':'Invalid typed fields prevent a complete native reference update.'});continue
            node_rows=defaultdict(list)
            for value in fields:
                if value.spec.reference=='NODE':node_rows[value.line].append(value)
            for line,values in node_rows.items():
                if changed[owner.id].get(card.start+line) == '':continue
                if not any(abs(v.value) in remap for v in values):continue
                mapped=[(-1 if v.value<0 else 1)*remap.get(abs(v.value),abs(v.value)) for v in values]
                if pair=='SURF/SEG' and len(set(mapped))<3:
                    changed[owner.id][card.start+line]=''
                    notes.append(f'{card.keyword}: removed a surface segment with fewer than three distinct node references at row {line+1}.')
                elif pair not in list_groups and len(set(mapped))<len(mapped) and len(values)>1:
                    notes.append(f'{card.keyword}: equal node references remain at row {line+1}; the definition is retained.')
            seen=set()
            for v in fields:
                value=v.value;ns=v.spec.reference;identifier=abs(value)
                replacement=remap.get(identifier,identifier) if ns=='NODE' else identifier
                value=(-1 if value<0 else 1)*replacement
                drop=ns=='ELEM' and identifier in retiring
                if pair in list_groups:
                    # Signed exclusions retain their sign and ordering; repeated
                    # positive links coalesce after an explicit node merge.
                    if value<0:seen.discard(-value)
                    else:drop=drop or value in seen;seen.add(value)
                elif drop:
                    blocked.append({'keyword':card.keyword,'reason':'A retiring element has a scalar reference that needs an explicit repair.','field':v.path});continue
                if value!=v.value or drop:
                    row=card.start+v.line;text=changed[owner.id].get(row,base.lines[owner.id][row])
                    if not text:continue
                    token=' '*v.spec.width if drop else v.spec.format(value,version=parsed.version)
                    changed[owner.id][row]=text[:v.start]+token+text[v.stop:];count_refs+=1
        for owner,card,error in base.unparsed:
            words=card.keyword.upper().strip('/').split('/')
            if words[0] in ('BEGIN','END','NODE','SHELL','QUAD','SH3N','TRIA'):continue
            # Unknown reference-bearing cards are a visible blocker. Unsupported
            # material/property payloads cannot directly own node connectivity.
            if words[0] not in ('MAT','PROP','FUNCT','PART','UNIT','TITLE'):
                blocked.append({'keyword':card.keyword,'reason':'The complete native reference layout is unavailable.'})
        touched={rid for rid,rows in changed.items() if rows};states={}
        for rid in touched:
            owner=base.resources[rid]
            if is_readonly(owner):blocked.append({'resource_id':rid,'reason':'Initial-state files are read-only.'})
            draft=copy(owner);lines=base.lines[rid]
            for card in owner.cards:
                rows={i:v for i,v in changed[rid].items() if card.start<=i<card.stop}
                if rows:draft.restore(draft.replaced_state(card.id,''.join(rows.get(i,lines[i]) for i in range(card.start,card.stop))))
            states[rid]=draft.snapshot()
        relations=self.session._relations_resource();relation_state=relations.snapshot()
        for rid in touched:relation_state['mesh_revisions'][rid]=relation_state['mesh_revisions'].get(rid,0)+1
        if touched:states[relations.id]=relation_state
        final_points={n:positions.get(n,p) for n,p in base.points.items() if n not in remap}
        final_cells={eid:updates.get(eid,(r.family,r.nodes))[1] for eid,r in base.records.items() if eid not in removed}
        for eid,nodes in final_cells.items():
            original=base.records[eid].nodes
            if not (set(original)&changed_nodes):continue
            if base.records[eid].family in ('QUAD','TRIA') and len(set(nodes))<len(set(original)):
                blocked.append({'element_id':base.records[eid].id,'reason':'The merge collapses a plane-solid element; no shell-style reduction is implied.'})
                continue
            p=np.asarray([final_points[n] for n in dict.fromkeys(nodes)])
            old=np.asarray([base.points[n] for n in dict.fromkeys(original)])
            after=np.cross(p[1]-p[0],p[2]-p[0]);before=np.cross(old[1]-old[0],old[2]-old[0])
            scale=max(float(np.linalg.norm(p[i]-p[j])) for i in range(len(p)) for j in range(i))
            if np.linalg.norm(after)<=max(scale*scale*1e-12,1e-30) or (np.linalg.norm(before)>0 and np.dot(before,after)<=0):
                blocked.append({'element_id':eid,'reason':'The proposed motion flattens or reverses a surviving shell.'})
        if states:
            planned=self.session._planning_snapshot()
            for rid,state in states.items():planned.document.resources[rid].restore(state)
            planned._projection_cache=None;planned._raw_node_counts_cache=None;planned._projection_index={}
            rendered=planned.mesh_view();actual={int(n):tuple(p) for n,p in zip(rendered['node_ids'],rendered['points'])}
            if set(actual)!=set(final_points) or any(not np.allclose(actual[n],p,rtol=1e-11,atol=1e-13) for n,p in final_points.items()):
                raise PrepError('native_equivalence_mismatch','The rendered node model does not match the reviewed merge.')
            from .cards.document import CardDocument
            revised_lines={rid:planned.document.resources[rid].render().decode('latin1').splitlines(keepends=True)
                           for rid in base.resources}
            for owner,card,parsed in base.parsed:
                draft=planned.document.resources[owner.id]
                revised=draft.card(card.id)
                text=''.join(revised_lines[owner.id][revised.start:revised.stop])
                updated=CardDocument(text,parsed.schema,parsed.version)
                remaining=[v.path for v in updated.fields if v.spec.role=='reference' and v.spec.reference=='NODE'
                           and isinstance(v.value,int) and abs(v.value) in remap]
                if remaining:
                    raise PrepError('native_equivalence_mismatch','A typed node reference still targets a merged node.',
                                    {'keyword':card.keyword,'fields':remaining})
        notes.append(f'{len(remap)} nodes merged; {len(all_removed)} collapsed surface/line elements removed; {count_refs} native reference fields changed.')
        if excluded:notes.append(f'{len(excluded)} shared nodes excluded because unchecked elements also use them.')
        if decision:notes.append(f'{decision.thin_refused} thickness pairs blocked; {decision.refused_travel} travel-limit refusals; {decision.cascaded} newly short edges collapsed.')
        result=EquivalenceCandidate(base.stamp,operation,final_points,final_cells,dict(remap),dict(positions),tuple(sorted(all_removed)),
                                    decision,notes,blocked,tuple(sorted(excluded)),states)
        result.other_cells=tuple(other_cells)
        return result

    def commit(self,candidate):
        from copy import deepcopy
        from ..cae_core import PrepError
        from .shell_session import _stamp
        session=self.session
        with session._lock:
            session._check_model_edit(candidate.stamp[1],candidate.stamp[0])
            if candidate.ended or _stamp(session)!=candidate.stamp:
                raise PrepError('stale_equivalence_candidate','Prepare a fresh equivalence preview; the model changed.')
            if candidate.blocked:raise PrepError('equivalence_reference_repair','Resolve the listed references before merging.',{'blocked':candidate.blocked})
            if not candidate._states:raise PrepError('no_change','The selected scope has no merge or collapse candidates.')
            change=session.dispatcher.execute_many(deepcopy(candidate._states),candidate.operation,
                expected_revision=session.document.revision,kind='structure')
            candidate.ended=True
            return {'merged_nodes':len(candidate.remap),'removed_elements':list(candidate.removed_elements),
                    'mapping':dict(candidate.remap),'change':change.to_dict(),'diagnostics':candidate.diagnostics}
