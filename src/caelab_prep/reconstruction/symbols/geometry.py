"""Independent glyph placement and wall geometry; every target remains available."""
from dataclasses import dataclass
import math
import numpy as np
from .core import COLORS, PIXELS


@dataclass
class Batch:
    shape: str
    positions: np.ndarray
    directions: np.ndarray
    key: tuple
    color: str


def batches(symbols,visible=None,colors=None,compact=False):
    """Return instanced glyphs, badges and full target dots.

    Full mode has no entity cutoff. Compact mode places one group glyph and
    still renders every target as a dot; the full semantic arrays are retained.
    """
    from ...application.storage import require_memory
    require_memory(sum(len(s.positions)*768+len(s.segments)*512 for s in symbols),label='Model symbol instances')
    output=[];badges=[]
    for symbol in symbols:
        if symbol.diagnostic or (visible is not None and not visible.get(symbol.key,False)):continue
        color=(colors or {}).get(symbol.key,COLORS[symbol.kind]);positions=symbol.positions
        compact_group=compact and len(positions)>50
        if compact_group:
            output.append(Batch('dot',positions,np.tile([1.,0,0],(len(positions),1)),symbol.key,color))
            positions=positions[[np.argmin(np.linalg.norm(positions-positions.mean(axis=0),axis=1))]]
        def add(shape,direction,points=positions):
            if not len(points):return
            dirs=np.asarray(direction,float)
            if dirs.shape==(3,):dirs=np.tile(dirs,(len(points),1))
            output.append(Batch(shape,np.asarray(points,float),dirs,symbol.key,color))
        if symbol.kind=='support':
            if all(symbol.translation+symbol.rotation_axes):add('encastre',[0,0,1])
            else:
                for axis,active in enumerate(symbol.translation):
                    if active:add('cone',np.eye(3)[axis])
                for axis,active in enumerate(symbol.rotation_axes):
                    if active:add('arcstop',np.eye(3)[axis])
                if sum(symbol.translation+symbol.rotation_axes)>1 and len(positions):badges.append((symbol.key,positions[0],symbol.code,color))
        elif symbol.kind in ('force','motion','initial'):
            shape='spin' if symbol.is_rotation else {'force':'arrow','motion':'arrow_open','initial':'arrow_dashed'}[symbol.kind]
            add(shape,symbol.direction)
            if len(positions):badges.append((symbol.key,positions[0],symbol.tag+(' ±' if symbol.changes_sign else ''),color))
        elif symbol.kind=='pressure':
            add('arrow_end',symbol.pressure_directions,symbol.pressure_centres)
            if len(symbol.pressure_centres):badges.append((symbol.key,symbol.pressure_centres[0],'p'+(' ±' if symbol.changes_sign else ''),color))
        elif symbol.kind=='wall':
            direction=symbol.wall.get('normal',symbol.wall.get('axis'))
            if direction is not None:add('arrow',direction,np.array([symbol.wall['M']]))
            add('dot',[1,0,0])
    return output,badges


def gravity_vectors(symbols,visible=None):
    """Sum only gravity cards with exactly the same resolved target node set."""
    sums={}
    for s in symbols:
        if s.kind!='gravity' or s.diagnostic or (visible is not None and not visible.get(s.key,False)):continue
        key=tuple(s.node_ids.tolist())
        entry=sums.setdefault(key,{'vector':np.zeros(3),'cards':[],'unit':s.unit,'reverses':False})
        with np.errstate(over='ignore',invalid='ignore'):entry['vector']+=s.direction*s.initial_magnitude
        entry['cards'].append(s.key);entry['reverses']|=s.changes_sign
        if not np.isfinite(entry['vector']).all():entry['error']='Gravity sum exceeds finite numeric range'
    return tuple(sums.values())


def world_per_pixel(camera,height):
    if height<=0:return 0.
    if camera.GetParallelProjection():return 2*camera.GetParallelScale()/height
    distance=np.linalg.norm(np.asarray(camera.GetPosition())-camera.GetFocalPoint())
    return 2*distance*math.tan(math.radians(camera.GetViewAngle())/2)/height


def basis(axis):
    axis=np.asarray(axis,float);axis=axis/np.linalg.norm(axis)
    helper=np.eye(3)[np.argmin(abs(axis))];u=np.cross(axis,helper);u/=np.linalg.norm(u)
    return axis,u,np.cross(axis,u)


def wall_wire(wall,extent):
    """Physical wall dimensions; only infinite plane/cylinder extent is a viewport proxy."""
    centre=np.asarray(wall['M']);kind=wall['type'];extent=max(float(extent),np.finfo(float).eps)
    if kind=='PARAL':
        a=np.asarray(wall['M1']);b=np.asarray(wall['M2'])
        return [np.array([centre,a,a+b-centre,b,centre])]
    if kind=='PLANE':
        _,u,v=basis(wall['normal']);p=np.array([centre+extent*(a*u+b*v) for a,b in [(-1,-1),(1,-1),(1,1),(-1,1),(-1,-1)]])
        return [p]
    radius=wall['diameter']/2;t=np.linspace(0,2*np.pi,65);circle=np.column_stack([np.cos(t),np.sin(t)])
    if kind=='SPHER':
        return [centre+radius*(circle[:,0,None]*np.eye(3)[i]+circle[:,1,None]*np.eye(3)[j]) for i,j in ((0,1),(1,2),(0,2))]
    axis,u,v=basis(wall['axis']);ring=radius*(circle[:,0,None]*u+circle[:,1,None]*v)
    ends=[centre-extent*axis,centre+extent*axis]
    return [ends[0]+ring,ends[1]+ring,*[np.array([ends[0]+r,ends[1]+r]) for r in ring[:-1:16]]]
