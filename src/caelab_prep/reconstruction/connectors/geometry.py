"""Independent fastener-hole fitting and seed-based concentric grouping."""
from __future__ import annotations
from dataclasses import dataclass,field
from collections import Counter,defaultdict
import math
import numpy as np

NOMINAL_HOLES={'M3':(3,3.2,3.4),'M4':(4,4.3,4.5),'M5':(5,5.3,5.5),'M6':(6,6.4,6.6,7),'M8':(8,8.4,9),'M10':(10,10.5,11,12),'M12':(13,13.5,14),'M14':(15,15.5,16),'M16':(17,17.5,18),'M20':(21,22,24)}


def classify_diameter(diameter,absolute=.4,relative=.05):
    if not math.isfinite(diameter) or diameter<=0:raise ValueError('Positive hole diameter required')
    candidates=[(abs(diameter-d),name,d) for name,values in NOMINAL_HOLES.items() for d in values]
    for relative_pass in (False,True):
        valid=[item for item in candidates if item[0]<=(relative*item[2] if relative_pass else absolute)]
        if valid:return min(valid,key=lambda item:item[0])[1]
    return 'OTHER'


@dataclass(frozen=True)
class Hole:
    body_uid:str
    face_id:int
    centroid:tuple
    axis_unit:tuple
    inscribed_radius_mm:float
    circumscribed_radius_mm:float
    nominal_bin:str
    is_meshed:bool
    node_ids:tuple=()
    part_id:int|None=None
    @property
    def diameter_mm(self):return 2*self.inscribed_radius_mm
    @property
    def circularity(self):return self.inscribed_radius_mm/self.circumscribed_radius_mm


@dataclass
class HoleGroup:
    holes:list[Hole]
    axis_unit:tuple
    bin:str
    span_mm:float
    suppressed:bool=False
    @property
    def all_meshed(self):return all(h.is_meshed and len(h.node_ids)>=3 for h in self.holes)


def build_group(holes):
    anchor=np.asarray(holes[0].axis_unit,float);axis=sum((np.asarray(h.axis_unit)*(-1 if np.dot(h.axis_unit,anchor)<0 else 1) for h in holes),np.zeros(3));axis/=np.linalg.norm(axis)
    counts=Counter(h.nominal_bin for h in holes);maximum=max(counts.values())
    bins=[key for key,value in counts.items() if value==maximum]
    chosen=max(bins,key=lambda key:np.mean([h.diameter_mm for h in holes if h.nominal_bin==key]))
    projections=[np.dot(h.centroid,axis) for h in holes]
    return HoleGroup(list(holes),tuple(axis),chosen,float(max(projections)-min(projections)))


def group_concentric(holes,*,axis_parallel_tol_deg=10.,lateral_tol_mm=1.,max_axial_span_mm=20.,min_axial_span_mm=0.,max_diameter_ratio=3.):
    if not 0<=axis_parallel_tol_deg<=90 or not 0<=min_axial_span_mm<=max_axial_span_mm or lateral_tol_mm<0 or max_diameter_ratio<1:raise ValueError('Invalid grouping tolerances')
    cosine=math.cos(math.radians(axis_parallel_tol_deg));used=set();groups=[]
    for first,seed in enumerate(holes):
        if first in used:continue
        used.add(first);cluster=[seed];bodies={seed.body_uid};axis=np.asarray(seed.axis_unit)
        for index,candidate in enumerate(holes[first+1:],first+1):
            if index in used or candidate.body_uid in bodies:continue
            if abs(float(axis@candidate.axis_unit))<cosine:continue
            delta=np.asarray(candidate.centroid)-seed.centroid;axial=float(delta@axis)
            if np.linalg.norm(delta-axial*axis)>max(lateral_tol_mm,seed.inscribed_radius_mm):continue
            if not min_axial_span_mm<=abs(axial)<=max_axial_span_mm:continue
            sizes=(seed.diameter_mm,candidate.diameter_mm)
            if min(sizes)<=0 or max(sizes)/min(sizes)>max_diameter_ratio:continue
            cluster.append(candidate);bodies.add(candidate.body_uid);used.add(index)
        if len(cluster)>1:groups.append(build_group(cluster))
    return groups


def fit_loop(points):
    p=np.asarray(points,float)
    if p.ndim!=2 or p.shape[1]!=3 or len(p)<3 or not np.isfinite(p).all():raise ValueError('A rim needs three finite points')
    following=np.roll(p,-1,axis=0);lengths=np.linalg.norm(following-p,axis=1)
    if np.any(lengths<=1e-12):raise ValueError('Repeated rim point')
    center=np.sum((p+following)*.5*lengths[:,None],axis=0)/lengths.sum()
    _,singular,axes=np.linalg.svd(p-center,full_matrices=False)
    if singular[1]<1e-10:raise ValueError('Collinear rim')
    normal=axes[-1];relative=p-center
    area_vector=np.cross(relative,np.roll(relative,-1,axis=0)).sum(axis=0)/2
    if np.dot(normal,area_vector)<0:normal=-normal
    edges=following-p;fraction=np.clip(-np.einsum('ij,ij->i',relative,edges)/lengths**2,0,1)
    inner=float(np.min(np.linalg.norm(relative+fraction[:,None]*edges,axis=1)))
    outer=float(np.max(np.linalg.norm(relative,axis=1)))
    return center,normal,inner,outer,float(np.linalg.norm(area_vector))


def discover_mesh_holes(view,*,part_ids=None,diameter_range=(2.,30.),circularity=.3,max_area_ratio=15.,length_to_mm=1.):
    coordinates=dict(zip(view['node_ids'],view['points']));by_part=defaultdict(list)
    for cell in view['cells']:
        if part_ids is not None and cell.get('part_id') not in part_ids:continue
        if cell['type'].lower() in ('triangle','triangle3','tri3','quad','quad4','shell4'):by_part[cell['part_id']].append(cell)
    holes=[]
    for part,cells in by_part.items():
        count=Counter();directed={};area=0.;normals={}
        for cell in cells:
            nodes=list(cell['nodes']);p=np.asarray([coordinates[n] for n in nodes],float)*length_to_mm
            normal=np.cross(p[1]-p[0],p[2]-p[0]);area+=np.linalg.norm(normal)/2
            if len(nodes)==4:area+=np.linalg.norm(np.cross(p[2]-p[0],p[3]-p[0]))/2
            for a,b in zip(nodes,nodes[1:]+nodes[:1]):
                key=tuple(sorted((a,b)));count[key]+=1;directed[key]=(a,b);normals[key]=normal
        boundary={key for key,value in count.items() if value==1};adjacency=defaultdict(list)
        for edge in boundary:
            for node in edge:adjacency[node].append(edge)
        while boundary:
            first=min(boundary);a,b=directed[first];loop=[a];current=b;edge=first;normal=np.zeros(3)
            while True:
                boundary.remove(edge);normal+=normals[edge]
                if current==loop[0]:break
                loop.append(current);choices=[e for e in adjacency[current] if e in boundary]
                if len(choices)!=1:loop=[];break
                edge=choices[0];current=edge[0] if edge[1]==current else edge[1]
            if len(loop)<3:continue
            p=np.asarray([coordinates[n] for n in loop],float)*length_to_mm
            try:center,axis,inner,outer,hole_area=fit_loop(p)
            except ValueError:continue
            # Inner boundary winds opposite to the surrounding oriented shell.
            if np.dot(axis,normal)>=0:continue
            if not diameter_range[0]<=2*inner<=diameter_range[1] or inner/outer<circularity or area/max(hole_area,1e-30)>max_area_ratio:continue
            holes.append(Hole(str(part),len(holes),tuple(center),tuple(-axis),inner,outer,classify_diameter(2*inner),True,tuple(loop),part))
    return holes
