"""Independent SPH sampling in caller-defined consistent length units."""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
import math
import numpy as np

from ...application.storage import require_memory

CUBIC='cubic'
HCP='hexagonal'

# This controls temporary work buffers, never the accepted model size.
BLOCK_POINTS = 65536


def positive(value,name):
    value=float(value)
    if not math.isfinite(value) or value<=0:raise ValueError(f'{name} must be finite and positive')
    return value


def vector(value,name='vector'):
    a=np.asarray(value,dtype=float)
    if a.shape!=(3,) or not np.isfinite(a).all():raise ValueError(f'{name} must have three finite components')
    return a


def unit(value,what='direction'):
    a=vector(value,what);n=float(np.linalg.norm(a))
    if n<1e-12:raise ValueError(f'{what} must have nonzero length')
    return a/n


def frame(direction):
    x=unit(direction);basis=np.eye(3)[np.argmin(np.abs(x))]
    y=unit(basis-x*np.dot(x,basis))
    return x,y,np.cross(x,y)


def cell_volume(spacing,packing=CUBIC):
    s=positive(spacing,'Spacing')
    if packing not in (CUBIC,HCP):raise ValueError('Packing must be cubic or hexagonal')
    return s*s*s/(math.sqrt(2) if packing==HCP else 1)


def _axis_count(start,stop,step):
    ratio=(float(stop)-float(start))/float(step)
    if not math.isfinite(ratio):raise ValueError('Particle spacing is not representable at this coordinate extent')
    return max(0,math.ceil(ratio))


def _axis(start, stop, step):
    count=_axis_count(start,stop,step)
    require_memory(count*8,label='Particle lattice axis')
    return np.arange(start,stop,step)


def cartesian_blocks(axes,*,block_points=BLOCK_POINTS,check_cancelled=None):
    """Cartesian product in NumPy ij meshgrid order, with bounded temporaries."""
    counts=tuple(len(a) for a in axes);total=math.prod(counts)
    if not total:return
    block_points=max(1,int(block_points))
    yz=counts[1]*counts[2]
    for start in range(0,total,block_points):
        if check_cancelled is not None:check_cancelled()
        require_memory(min(total-start,block_points)*96,label='Particle generation block')
        indices=np.arange(start,min(total,start+block_points),dtype=np.int64)
        p=np.empty((len(indices),3))
        p[:,0]=axes[0][indices//yz]
        p[:,1]=axes[1][(indices//counts[2])%counts[1]]
        p[:,2]=axes[2][indices%counts[2]]
        yield p


def collect_blocks(blocks):
    """Retain only accepted points; check the final contiguous allocation."""
    pieces=[];count=0
    for block in blocks:
        if not len(block):continue
        pieces.append(block);count+=len(block)
    if not pieces:return np.empty((0,3))
    if len(pieces)==1:return pieces[0]
    require_memory(count*24,label='Particle cloud')
    return np.concatenate(pieces)


def lattice_blocks(lo,hi,s,packing=CUBIC,*,block_points=BLOCK_POINTS,check_cancelled=None):
    s=positive(s,'Spacing');cell_volume(s,packing)
    low,high=vector(lo),vector(hi)
    if np.any(high<low):return
    steps=np.array([s,s if packing==CUBIC else s*math.sqrt(3)/2,s if packing==CUBIC else s*math.sqrt(2/3)])
    if not np.isfinite(high-low+2*s).all():raise ValueError('Particle extent is outside finite coordinate range')
    axes=[_axis(a-s,b+s+1e-9,d) for a,b,d in zip(low,high,steps)]
    if packing==CUBIC:
        yield from cartesian_blocks(axes,block_points=block_points,check_cancelled=check_cancelled)
        return
    block_points=max(1,int(block_points))
    xs_by_shift={};used=0;buffer=None
    for iz,z in enumerate(axes[2]):
        for iy,y in enumerate(axes[1]):
            if check_cancelled is not None:check_cancelled()
            shift=iy%2+iz%2
            if shift not in xs_by_shift:
                xs_by_shift[shift]=_axis(low[0]-s+shift*s/2,high[0]+s+1e-9,s)
            xs=xs_by_shift[shift];start=0
            while start<len(xs):
                if check_cancelled is not None:check_cancelled()
                if buffer is None:
                    require_memory(block_points*24,label='Particle generation block')
                    buffer=np.empty((block_points,3))
                count=min(len(xs)-start,block_points-used)
                buffer[used:used+count,0]=xs[start:start+count]
                buffer[used:used+count,1]=y+(iz%2)*steps[1]/3
                buffer[used:used+count,2]=z
                used+=count;start+=count
                if used==block_points:
                    yield buffer
                    used=0;buffer=None
    if used:yield buffer[:used].copy()


def lattice(lo,hi,s,packing=CUBIC,*,check_cancelled=None):
    s=positive(s,'Spacing');cell_volume(s,packing)
    low,high=vector(lo),vector(hi)
    if np.any(high<low):return np.empty((0,3))
    steps=[s,s if packing==CUBIC else s*math.sqrt(3)/2,s if packing==CUBIC else s*math.sqrt(2/3)]
    counts=[_axis_count(a-s,b+s+1e-9,d) for a,b,d in zip(low,high,steps)]
    # All Cartesian candidates are the requested result of this API. Other
    # shape generators filter each block before collecting their output.
    if packing==CUBIC:require_memory(math.prod(counts)*24,label='Particle lattice')
    return collect_blocks(lattice_blocks(low,high,s,packing,check_cancelled=check_cancelled))


def box(c1,c2,edge_dir,s,packing=CUBIC,*,check_cancelled=None):
    s=positive(s,'Spacing');origin=vector(c1);axes=np.asarray(frame(edge_dir))
    delta=axes@(vector(c2)-origin);width=np.abs(delta)
    if np.any(width<1e-9):raise ValueError('Box corners and direction produce a flat box')
    low=np.minimum(delta,0)
    def accepted():
        for p in lattice_blocks(low+s/2,low+width-s/2,s,packing,check_cancelled=check_cancelled):
            keep=np.all((p>=low+s/2-1e-9)&(p<=low+width-s/2+1e-9),axis=1)
            yield origin+p[keep]@axes
    return collect_blocks(accepted()),float(np.prod(width))


def sphere(centre,r,s,packing=CUBIC,*,check_cancelled=None):
    r=positive(r,'Radius');s=positive(s,'Spacing')
    # A particle cell must fit within the sphere; oversized spacing has no cells.
    if s>2*r:return np.empty((0,3)),4*math.pi*r**3/3
    origin=vector(centre)
    def accepted():
        for p in lattice_blocks([-r]*3,[r]*3,s,packing,check_cancelled=check_cancelled):
            yield origin+p[np.sum(p*p,axis=1)<=(r-s/2)**2+1e-9]
    return collect_blocks(accepted()),4*math.pi*r**3/3


@dataclass(frozen=True)
class SurfaceCheck:
    closed:bool
    volume:float
    open_edges:int
    nonmanifold_edges:int
    orientation_consistent:bool
    message:str


def triangles(values):
    a=np.asarray(values,dtype=float)
    if a.ndim!=3 or a.shape[1:]!=(3,3) or not np.isfinite(a).all():raise ValueError('Expected finite triangle coordinates M×3×3')
    return a


def surface_check(values):
    a=triangles(values)
    if not len(a):return SurfaceCheck(False,0,0,0,False,'No triangles')
    extent=max(float(np.ptp(a.reshape(-1,3),axis=0).max()),1e-12)
    merged=np.rint((a-a[0,0])/(extent*1e-6)).astype(np.int64)
    _,ids=np.unique(merged.reshape(-1,3),axis=0,return_inverse=True);ids=ids.reshape(-1,3)
    counts=Counter();directions=Counter()
    for tri in ids:
        for i,j in zip(tri,np.roll(tri,-1)):
            key=tuple(sorted((int(i),int(j))));counts[key]+=1;directions[key]+=1 if i<j else -1
    open_count=sum(v==1 for v in counts.values());nonmanifold=sum(v>2 for v in counts.values())
    reference=a[0,0];shift=a-reference
    volume=abs(float(np.einsum('ij,ij->i',shift[:,0],np.cross(shift[:,1],shift[:,2])).sum()/6))
    oriented=all(v==0 for v in directions.values())
    closed=not(open_count or nonmanifold) and all(len(set(row))==3 for row in ids)
    return SurfaceCheck(closed,volume,open_count,nonmanifold,oriented,'Closed surface' if closed else f'{open_count} open and {nonmanifold} nonmanifold edges')


def closed_check(tris):
    r=surface_check(tris);return r.closed,r.volume,r.message


def inside_closed(points,tris,chunk=4096,*,check_cancelled=None):
    p=np.asarray(points,dtype=float).reshape(-1,3);a=triangles(tris)
    if not len(a):raise ValueError('Surface has no triangles')
    if not np.isfinite(p).all():raise ValueError('Non-finite point')
    # Limit the point/triangle matrix even for large CAD skins.
    chunk=max(1,min(int(chunk),1_000_000//max(len(a),1)))
    e=a[:,1]-a[:,0];f=a[:,2]-a[:,0]
    determinant=e[:,1]*f[:,2]-e[:,2]*f[:,1]
    determinant=np.where(np.abs(determinant)>1e-30,determinant,np.nan)
    epsilon=1e-9*max(1,float(np.ptp(a.reshape(-1,3),axis=0).max()))
    result=np.zeros(len(p),dtype=bool)
    for start in range(0,len(p),chunk):
        if check_cancelled is not None:check_cancelled()
        q=p[start:start+chunk,None,:]-a[None,:,0]
        u=((q[:,:,1]+epsilon*.618)*f[:,2]-(q[:,:,2]+epsilon*.383)*f[:,1])/determinant
        v=(e[:,1]*(q[:,:,2]+epsilon*.383)-e[:,2]*(q[:,:,1]+epsilon*.618))/determinant
        hits=(u>=0)&(v>=0)&(u+v<=1)&((u*e[:,0]+v*f[:,0])>q[:,:,0])
        result[start:start+chunk]=np.count_nonzero(hits,axis=1)%2==1
    return result


def fill_closed(tris,s,packing=CUBIC,fraction=1.,direction=(0,0,1),*,check_cancelled=None):
    a=triangles(tris);check=surface_check(a)
    if not check.closed:raise ValueError(check.message)
    if not check.orientation_consistent or check.volume<=0:raise ValueError('Surface must be consistently oriented with nonzero volume')
    if not math.isfinite(fraction) or not 0<=fraction<=1:raise ValueError('Fill fraction must be 0..1')
    s=positive(s,'Spacing');d=unit(direction);flat=a.reshape(-1,3)
    projection=flat@d;ceiling=projection.min()+fraction*np.ptp(projection)+1e-9
    def accepted():
        for p in lattice_blocks(flat.min(axis=0)+s/2,flat.max(axis=0)-s/2,s,packing,check_cancelled=check_cancelled):
            p=p[p@d<=ceiling]
            yield p[inside_closed(p,a,check_cancelled=check_cancelled)]
    p=collect_blocks(accepted())
    return p,len(p)*cell_volume(s,packing),check.volume
