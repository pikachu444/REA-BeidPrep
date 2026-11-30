"""Cylindrical soft projectile with a hemispherical nose, independently sampled.

NASA shot values describe experiments. These generators do not certify a
simulation or claim agreement with measured force histories.
"""
from __future__ import annotations
import math
import numpy as np
from .geometry import CUBIC,HCP,cartesian_blocks,collect_blocks,frame,lattice_blocks,positive,triangles,unit,vector,require_memory


def bird_shape_volume(D,L):
    D=positive(D,'Diameter');L=positive(L,'Length')
    if L<D/2:raise ValueError('Length must be at least the nose radius')
    return math.pi*D*D*(L/4-D/24)


def bird_dimensions(mass,density,aspect):
    volume=positive(mass,'Mass')/positive(density,'Density')
    if not math.isfinite(aspect) or aspect<=.5:raise ValueError('Length/diameter must exceed 0.5')
    diameter=(volume/(math.pi*(aspect/4-1/24)))**(1/3)
    return diameter,aspect*diameter


def solve_d(L,V):
    L=positive(L,'Length');V=positive(V,'Volume')
    if L<=1 or V>bird_shape_volume(L,L):raise ValueError('No diameter in the supported millimetre bracket [1, length]')
    lower,upper=1.,L
    for _ in range(80):
        mid=(lower+upper)/2
        if bird_shape_volume(mid,L)<V:lower=mid
        else:upper=mid
    return (lower+upper)/2


def stretched(D,L,k):
    if not math.isfinite(k) or not .5<=k<=3:raise ValueError('Length factor must be between 0.5 and 3')
    return solve_d(k*L,bird_shape_volume(D,L)),k*L


def validated_particles(D,L,h,*,check_cancelled=None):
    """The reference-shot integer lattice, streamed without extent/count caps."""
    positive(h,'Spacing');bird_shape_volume(D,L)
    extent=max(L,D)/h
    if not math.isfinite(extent):raise ValueError('Particle spacing is not representable at this coordinate extent')
    n=int(math.ceil(extent))+2
    def axis(lower,upper,offset=0.):
        first=max(-n,math.floor((lower-offset)/h)-2)
        last=min(n,math.ceil((upper-offset)/h)+2)
        require_memory(max(0,last-first+1)*16,label='Projectile lattice axis')
        values=np.arange(first,last+1)*h+offset
        return values[(values>=lower)&(values<=upper)]
    transverse=axis(-D/2,D/2,.5*h)
    if not len(transverse):return np.empty((0,3))
    z=axis(-L/2,L/2);radius=D/2;join=-L/2+radius
    def accepted():
        for p in cartesian_blocks([transverse,transverse,z],check_cancelled=check_cancelled):
            radial=p[:,0]**2+p[:,1]**2
            cylinder=(p[:,2]>=join)&(p[:,2]<=L/2)&(radial<=radius**2)
            nose=(p[:,2]<join)&(radial+(p[:,2]-join)**2<=radius**2)
            yield p[cylinder|nose]
    return collect_blocks(accepted())


def bird_points(D,L,s,packing=CUBIC,*,check_cancelled=None):
    if packing==CUBIC:
        p=validated_particles(D,L,s,check_cancelled=check_cancelled)
        return np.column_stack((-p[:,2]-L/2,p[:,0],p[:,1]))
    bird_shape_volume(D,L);positive(s,'Spacing')
    if s>D:return np.empty((0,3))
    radius=D/2;inside=(radius-s/2)**2
    def accepted():
        for p in lattice_blocks([-L,-radius,-radius],[0,radius,radius],s,packing,check_cancelled=check_cancelled):
            radial=p[:,1]**2+p[:,2]**2
            keep=((p[:,0]>=-L+s/2)&(p[:,0]<=-radius)&(radial<=inside))|((p[:,0]>-radius)&((p[:,0]+radius)**2+radial<=inside))
            yield p[keep]
    return collect_blocks(accepted())


def ray_hits(origin,d,tris):
    a=triangles(tris);d=unit(d);origin=vector(origin)
    if not len(a):return np.empty(0),np.empty(0,dtype=int)
    e=a[:,1]-a[:,0];f=a[:,2]-a[:,0];cross=np.cross(d,f)
    determinant=np.einsum('ij,ij->i',e,cross);valid=np.abs(determinant)>1e-14
    inverse=np.divide(1.,determinant,out=np.zeros_like(determinant),where=valid)
    q=origin-a[:,0];u=np.einsum('ij,ij->i',q,cross)*inverse
    cross=np.cross(q,e);v=cross@d*inverse;distance=np.einsum('ij,ij->i',f,cross)*inverse
    ids=np.flatnonzero(valid&(u>=0)&(v>=0)&(u+v<=1)&(distance>=0));order=np.argsort(distance[ids])
    return distance[ids][order],ids[order]


def place_bird(aim,direction,tris,tri_part,target_part,D,gap,n_rings=4,n_around=16):
    d=unit(direction);aim=vector(aim);a=triangles(tris);D=positive(D,'Diameter')
    parts=np.asarray(tri_part,dtype=int)
    if parts.shape!=(len(a),) or not len(a):raise ValueError('Every target triangle needs a part ID')
    if not math.isfinite(gap) or gap<0:raise ValueError('Gap must be finite and nonnegative')
    if not 1<=n_rings<=100 or not 3<=n_around<=360:raise ValueError('Invalid sweep sampling')
    back=float(np.ptp(np.vstack((a.reshape(-1,3),aim)),axis=0).max())+10*D
    origin=aim-back*d;dist,indices=ray_hits(origin,d,a)
    if target_part not in parts[indices]:raise ValueError('Flight line misses the selected target part')
    first=int(indices[0]);normal=unit(np.cross(a[first,1]-a[first,0],a[first,2]-a[first,0]))
    angle=math.degrees(math.asin(min(1.,abs(float(normal@d)))))
    _,e,f=frame(d);radius=D/2;clearance=float(dist[0])
    for ring in range(1,n_rings+1):
        r=radius*ring/n_rings;lag_r=radius*(ring-1)/n_rings
        lag=radius-math.sqrt(max(0.,radius**2-lag_r**2))
        for phi in np.linspace(0,2*math.pi,n_around,endpoint=False):
            hits,_=ray_hits(origin+r*(math.cos(phi)*e+math.sin(phi)*f),d,a)
            if len(hits):clearance=min(clearance,float(hits[0])+lag)
    first_part=int(parts[first]);blocked=None if first_part==target_part else first_part
    return {'tip':origin+(clearance-gap)*d,'d':d,'first_part':first_part,'first_point':origin+dist[0]*d,
            'angle_deg':angle,'target_hit':True,'blocked_by':blocked,
            'message':f'First centre-line contact: part {first_part}, {angle:.1f} degrees',
            'sampling':{'rings':n_rings,'rays_per_ring':n_around}}


def bird_cloud(placement,D,L,s,packing=CUBIC,*,check_cancelled=None):
    return vector(placement['tip'])+bird_points(D,L,s,packing,check_cancelled=check_cancelled)@np.asarray(frame(placement['d']))


def case_geometry(case):
    length=float(case['L0_mm']);diameter=case.get('D0_mm')
    if diameter is None:diameter=solve_d(length,case['mass_kg']/(case['density_gcc']*1e-6))
    spacing=3. if case['spacing']=='3' else float(f'{diameter/31:.4f}')
    d,l=stretched(diameter,length,case['length_factor'])
    return diameter,length,d,l,spacing


def case_points(case,gap=1.):
    _,_,d,l,s=case_geometry(case);p=validated_particles(d,l,s)
    if not len(p):raise ValueError('No projectile particles at this spacing')
    p[:,2]+=gap-p[:,2].min()
    return p
