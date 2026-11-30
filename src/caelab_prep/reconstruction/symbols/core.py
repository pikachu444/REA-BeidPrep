"""Read-only native model-definition symbols.

Directions express the first nonzero function ordinate, not the current solver
time. Unsupported coordinate systems remain explicit diagnostics.
"""
from dataclasses import dataclass, field
import re
import numpy as np

FAMILIES = ('BCS','CLOAD','IMPVEL','IMPDISP','INIVEL','PLOAD','GRAV','RWALL')
COLORS = {'support':'#1D4ED8','motion':'#1D4ED8','force':'#C81E3A','pressure':'#C81E3A',
          'gravity':'#0E7490','initial':'#15803D','wall':'#475569'}
PIXELS = {'dot':4,'cone':14,'encastre':16,'arcstop':18,'arrow':48,'arrow_open':48,
          'arrow_dashed':48,'arrow_end':40,'spin':34,'spin_dashed':34}


@dataclass
class NativeCard:
    keyword: str
    native_id: int
    values: dict = field(default_factory=dict)
    lines: tuple = ()
    card_id: str = ''
    title: str = ''
    error: str = ''

    @property
    def family(self):
        return self.keyword.strip('/').split('/')[0].upper()

    def get(self, name, default=None):
        key=name.casefold()
        return next((value for field,value in self.values.items() if field.casefold()==key and value is not None),default)

    def number(self, name, default=0.):
        value=self.get(name,default)
        try:value=float(value)
        except (TypeError,ValueError) as exc:raise ValueError(f'{name} is not numeric.') from exc
        if not np.isfinite(value):raise ValueError(f'{name} is not finite.')
        return value

    def integer(self,name):
        value=self.number(name)
        if value!=int(value):raise ValueError(f'{name} is not an integer.')
        return int(value)


@dataclass
class Symbol:
    card: NativeCard
    kind: str = ''
    node_ids: np.ndarray = field(default_factory=lambda:np.empty(0,np.int64))
    positions: np.ndarray = field(default_factory=lambda:np.empty((0,3)))
    missing_nodes: tuple = ()
    translation: tuple = (False,False,False)
    rotation_axes: tuple = (False,False,False)
    code: str = ''
    direction: object = None
    is_rotation: bool = False
    tag: str = ''
    changes_sign: bool = False
    initial_magnitude: float = 0.
    pressure_centres: np.ndarray = field(default_factory=lambda:np.empty((0,3)))
    pressure_directions: np.ndarray = field(default_factory=lambda:np.empty((0,3)))
    segments: np.ndarray = field(default_factory=lambda:np.empty((0,4,3)))
    wall: dict = field(default_factory=dict)
    diagnostic: str = ''
    warnings: list = field(default_factory=list)
    unit: str = 'unknown'

    @property
    def key(self):return self.card.family,self.card.native_id


class ModelGeometry:
    def __init__(self,node_ids,points,part_nodes=None,ambiguous=()):
        from ...application.storage import require_memory
        require_memory(len(node_ids)*128,label='Model symbol node index')
        ids=np.asarray(node_ids,dtype=np.int64);xyz=np.asarray(points,dtype=float)
        if ids.ndim!=1 or xyz.shape!=(len(ids),3) or not np.isfinite(xyz).all():
            raise ValueError('Symbols need finite coordinates with one node identity per point.')
        if len(np.unique(ids))!=len(ids):raise ValueError('Symbol coordinates have repeated node identities.')
        order=np.argsort(ids);self.ids=ids[order];self.points=xyz[order]
        self.parts=part_nodes or {};self.ambiguous=set(ambiguous)

    def coordinates(self,ids):
        ids=np.asarray(ids,dtype=np.int64)
        indices=np.searchsorted(self.ids,ids)
        present=indices<len(self.ids)
        if len(self.ids):present&=self.ids[np.minimum(indices,len(self.ids)-1)]==ids
        if self.ambiguous:present&=~np.isin(ids,list(self.ambiguous))
        return self.points[indices[present]],present


def integer_rows(card):
    """Ten-column public native integer lists, including blank slots."""
    result=[]
    for line in card.lines:
        if line.lstrip().startswith(('#','$')) or not line.strip():continue
        if line[100:].strip():raise ValueError('A group record exceeds its ten native integer fields.')
        row=[]
        for start in range(0,min(len(line),100),10):
            token=line[start:start+10].strip()
            if token:
                if not re.fullmatch(r'[+-]?\d+',token):raise ValueError('A group member is not a native integer.')
                row.append(int(token))
        result.append(row)
    return result


class GroupIndex:
    def __init__(self,cards,geometry):
        self.geometry=geometry;self.cards={};self.memo={}
        for card in cards:self.cards.setdefault((card.family,card.native_id),[]).append(card)

    def unique(self,family,identity):
        matches=self.cards.get((family,identity),[])
        if len(matches)!=1:raise ValueError(f'{family} {identity} is missing or ambiguous.')
        if matches[0].error:raise ValueError(matches[0].error)
        return matches[0]

    def nodes(self,identity,stack=()):
        if identity in stack:raise ValueError(f'GRNOD {identity} contains a cycle.')
        if identity in self.memo:return self.memo[identity]
        card=self.unique('GRNOD',identity);kind=card.keyword.strip('/').split('/')[1].upper()
        rows=integer_rows(card);members=[value for row in rows for value in row if value]
        if kind=='NODE':answer=np.unique(members).astype(np.int64)
        elif kind=='GENE':
            selected=np.zeros(len(self.geometry.ids),bool)
            for row in rows:
                if len(row)%2:raise ValueError('A GENE row needs complete first/last node pairs.')
                for first,last in zip(row[::2],row[1::2]):selected|=(self.geometry.ids>=first)&(self.geometry.ids<=last)
            answer=self.geometry.ids[selected]
        elif kind=='PART':
            chunks=[]
            for part in members:
                if part not in self.geometry.parts:raise ValueError(f'PART {part} has no uniquely readable element membership.')
                chunks.append(np.asarray(self.geometry.parts[part],np.int64))
            answer=np.unique(np.concatenate(chunks)) if chunks else np.empty(0,np.int64)
        elif kind=='GRNOD':
            included=[];excluded=[]
            for group in members:
                (included if group>0 else excluded).append(self.nodes(abs(group),stack+(identity,)))
            a=np.unique(np.concatenate(included)) if included else np.empty(0,np.int64)
            b=np.unique(np.concatenate(excluded)) if excluded else np.empty(0,np.int64)
            answer=np.setdiff1d(a,b,assume_unique=True)
        elif kind=='BOX':
            if len(members)!=1:raise ValueError('A BOX node group requires exactly one box identity.')
            box=self.unique('BOX',members[0])
            if box.keyword.upper()!='/BOX/RECTA':raise ValueError(f'{box.keyword} coordinates are not resolved for symbols.')
            if box.integer('skew_ID'):raise ValueError('A skewed box requires local-coordinate resolution.')
            ends=[box.integer('N1'),box.integer('N2')]
            if min(ends)>0:
                xyz,present=self.geometry.coordinates(ends)
                if not present.all():raise ValueError('A box corner node is missing or ambiguous.')
            else:xyz=np.array([[box.number(axis+'_p'+str(i)) for axis in 'XYZ'] for i in (1,2)])
            selected=np.all((self.geometry.points>=xyz.min(axis=0))&(self.geometry.points<=xyz.max(axis=0)),axis=1)
            answer=self.geometry.ids[selected]
        else:raise ValueError(f'{card.keyword} node membership is not supported by model symbols.')
        answer=np.asarray(answer,np.int64);answer.setflags(write=False);self.memo[identity]=answer
        return answer

    def segments(self,identity):
        card=self.unique('SURF',identity)
        if card.keyword.upper()!='/SURF/SEG':raise ValueError(f'{card.keyword} requires an oriented surface resolver.')
        result=[]
        for line in card.lines:
            if not line.strip() or line.lstrip().startswith(('#','$')):continue
            row=[int(line[k:k+10].strip() or 0) for k in range(0,50,10)]
            nodes=row[1:];nodes[3]=nodes[3] or nodes[2]
            if min(nodes)<=0:raise ValueError('A surface segment is missing a node identity.')
            result.append(nodes)
        return np.asarray(result,np.int64).reshape(-1,4)


def function_start(curve,scale=1.):
    """Sign, magnitude and reversal on the first nonzero ordinate."""
    scale=float(scale) if scale else 1.
    if not np.isfinite(scale):raise ValueError('Function scale is not finite.')
    if curve is None:return np.sign(scale),abs(scale),False
    points=np.asarray(curve,float)
    if points.ndim!=2 or points.shape[1]!=2 or not np.isfinite(points).all():raise ValueError('The function needs finite XY points.')
    ordinates=points[:,1];nonzero=ordinates[ordinates!=0]
    if not len(nonzero):raise ValueError('The function is zero everywhere; this card applies nothing.')
    with np.errstate(over='ignore'):start=scale*nonzero[0]
    if not np.isfinite(start):raise ValueError('The scaled function magnitude exceeds finite numeric range.')
    return np.sign(start),abs(start),bool(np.min(nonzero)<0<np.max(nonzero))


def _direction(text):
    text=str(text or '').strip().upper()
    if text in ('X','Y','Z'):return 'XYZ'.index(text),False
    if text in ('XX','YY','ZZ'):return 'XYZ'.index(text[0]),True
    raise ValueError(f'Direction {text!r} is not X, Y, Z, XX, YY or ZZ.')


def _unit_vector(vector,description):
    vector=np.asarray(vector,float)
    if not np.isfinite(vector).all():raise ValueError(f'{description} exceeds finite coordinate-difference range.')
    scale=np.max(abs(vector))
    if not scale:raise ValueError(f'{description} is degenerate.')
    scaled=vector/scale
    return scaled/np.linalg.norm(scaled)


def read_symbols(cards,geometry,*,units=None,surface_resolver=None):
    """Read every candidate, retaining named diagnostics and missing IDs."""
    cards=tuple(cards);groups=GroupIndex(cards,geometry);result=[]
    from ..results.units import coherent_units
    labels=coherent_units(units or {})
    def start(card,fid,scale):
        identity=card.integer(fid);curve=None
        if identity:
            function=groups.unique('FUNCT',identity)
            curve=function.get('points',[])
        return function_start(curve,card.number(scale))
    def targets(symbol,group):
        if not group:raise ValueError('No node group is specified.')
        ids=groups.nodes(group);xyz,present=geometry.coordinates(ids)
        symbol.node_ids=ids[present];symbol.positions=xyz
        symbol.missing_nodes=tuple(map(int,ids[~present]))
    for card in cards:
        family=card.family
        if family not in FAMILIES:continue
        symbol=Symbol(card);result.append(symbol)
        try:
            if card.error:raise ValueError(card.error)
            if len(groups.cards[symbol.key])!=1:raise ValueError('This native card identity is duplicated; symbol ownership is ambiguous.')
            if family=='BCS':
                symbol.kind='support';code=str(card.get('Trarot','')).strip().split()
                if len(code)==1:
                    raw=code[0];code=[raw[:3],raw[3:]] if len(raw)==6 else [raw,'000'] if len(raw)<=3 else ['000','000']
                if len(code)!=2:code=['000','000']
                code=[word.zfill(3)[-3:] for word in code];symbol.code=' '.join(code)
                symbol.translation=tuple(v=='1' for v in code[0]);symbol.rotation_axes=tuple(v=='1' for v in code[1])
                targets(symbol,card.integer('grnd_ID'))
                if not any(symbol.translation+symbol.rotation_axes):raise ValueError('This boundary condition locks no direction.')
            elif family in ('CLOAD','IMPVEL','IMPDISP','GRAV'):
                if family=='IMPDISP' and card.keyword.upper()!='/IMPDISP':raise ValueError('This imposed-position subtype needs a per-node target representation.')
                symbol.kind={'CLOAD':'force','IMPVEL':'motion','IMPDISP':'motion','GRAV':'gravity'}[family]
                target_error=None
                try:targets(symbol,card.integer('grnd_ID'))
                except ValueError as exc:target_error=exc
                axis,symbol.is_rotation=_direction(card.get('Dir'))
                fid='fct_IDT' if family=='GRAV' else 'fct_ID_T'
                sign,symbol.initial_magnitude,symbol.changes_sign=start(card,fid,'FscaleY' if family=='GRAV' else 'Fscale_y')
                symbol.direction=np.eye(3)[axis]*sign
                symbol.tag={'CLOAD':('F','M'),'IMPVEL':('v','ω'),'IMPDISP':('d','θ'),'GRAV':('g','g')}[family][symbol.is_rotation]
                quantity={'CLOAD':('force','moment'),'IMPVEL':('velocity','angular_velocity'),'IMPDISP':('length','angle'),'GRAV':('acceleration','acceleration')}[family][symbol.is_rotation]
                symbol.unit=labels.get(quantity,'unknown')
                if target_error:raise target_error
            elif family=='INIVEL':
                symbol.kind='initial';symbol.tag='v0'
                if card.keyword.upper()!='/INIVEL/TRA':raise ValueError('Only global translational initial velocity has a resolved symbol.')
                vector=np.array([card.number('V_'+axis) for axis in 'XYZ']);scale=np.max(abs(vector))
                if not scale:raise ValueError('Initial velocity is zero.')
                length=np.linalg.norm(vector/scale)
                with np.errstate(over='ignore'):magnitude=scale*length
                if not np.isfinite(magnitude):raise ValueError('Initial velocity magnitude exceeds finite numeric range.')
                symbol.direction=(vector/scale)/length;symbol.initial_magnitude=float(magnitude);symbol.unit=labels.get('velocity','unknown')
                targets(symbol,card.integer('grnd_ID'))
            elif family=='PLOAD':
                symbol.kind='pressure';symbol.tag='p';symbol.unit=labels.get('stress','unknown')
                sign,symbol.initial_magnitude,symbol.changes_sign=start(card,'fct_IDT','Fscaley')
                sid=card.integer('surf_ID')
                cells=np.asarray(surface_resolver(sid) if surface_resolver else groups.segments(sid),np.int64).reshape(-1,4)
                coordinates,present=geometry.coordinates(cells.ravel());valid=present.reshape(-1,4).all(axis=1)
                symbol.missing_nodes=tuple(map(int,np.unique(cells.ravel()[~present])))
                complete=np.full((cells.size,3),np.nan);complete[present]=coordinates
                xyz=complete.reshape(-1,4,3)[valid]
                with np.errstate(over='ignore',invalid='ignore'):
                    a=xyz[:,2]-xyz[:,0];b=xyz[:,3]-xyz[:,1]
                    scale=np.maximum(np.max(abs(a),axis=1),np.max(abs(b),axis=1))
                    nonzero=(scale>0)&np.isfinite(scale);safe=np.where(nonzero,scale,1.)
                    normal=np.cross(a/safe[:,None],b/safe[:,None])
                norm=np.linalg.norm(normal,axis=1);good=nonzero&(norm>0)&np.isfinite(norm)
                symbol.segments=xyz[good];symbol.pressure_centres=(xyz[good]*.25).sum(axis=1)
                symbol.pressure_directions=normal[good]/norm[good,None]*sign
                symbol.node_ids=np.unique(cells.ravel()[present]);symbol.positions=geometry.coordinates(symbol.node_ids)[0]
                if len(xyz) and not good.all():symbol.warnings.append(f'{int((~good).sum())} degenerate pressure segments have no defined normal.')
            else:
                symbol.kind='wall';kind=card.keyword.upper().split('/')[2]
                if kind not in ('PLANE','PARAL','CYL','SPHER'):raise ValueError('This rigid-wall subtype has no defined display geometry.')
                centre=np.array([card.number(axis+'_M') for axis in 'XYZ'])
                moving=card.integer('node_ID')
                if moving:
                    xyz,present=geometry.coordinates([moving])
                    if not present.all():raise ValueError('The rigid-wall moving node is missing or ambiguous.')
                    centre=xyz[0]
                wall={'type':kind,'M':centre};symbol.wall=wall
                if kind!='SPHER':
                    point=np.array([card.number(axis+'_M1') for axis in 'XYZ'])
                    with np.errstate(over='ignore'):direction=point-centre
                    direction=_unit_vector(direction,'Rigid-wall normal or axis')
                    if kind=='PARAL':
                        second=np.array([card.number(axis+'_M2') for axis in 'XYZ'])
                        with np.errstate(over='ignore'):other=second-centre
                        wall.update(M1=point,M2=second)
                        direction=_unit_vector(np.cross(direction,_unit_vector(other,'Rigid-wall second edge')),'Rigid-wall plane normal')
                    wall['axis' if kind=='CYL' else 'normal']=direction
                if kind in ('SPHER','CYL'):
                    wall['diameter']=card.number('phi')
                    if wall['diameter']<=0:raise ValueError('The rigid-wall diameter must be positive.')
                group=card.integer('grnd_ID_1')
                if group:
                    try:targets(symbol,group)
                    except ValueError as exc:symbol.warnings.append(str(exc))
            if card.integer('skew_ID'):raise ValueError('Local skew directions are not resolved for model symbols.')
            if card.integer('frame_ID'):raise ValueError('Local frame directions are not resolved for model symbols.')
        except (ValueError,KeyError,IndexError) as exc:
            symbol.diagnostic=str(exc)
    return tuple(result)
