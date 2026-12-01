"""Independent face-pair midsurface construction on Open CASCADE.

This module contains no vendor code and does not import the private reference
runtime. It samples inward normal rays, groups reciprocal thin-wall skins,
constructs analytic medial surfaces, extends planar boundaries to wall
junctions, and imprints the resulting faces. Unsupported surface families are
explicit result regions, never silently treated as a complete extraction.
"""
from __future__ import annotations

from collections import Counter,defaultdict
from dataclasses import dataclass,field
import math
import time
from typing import Any,Callable

import numpy as np


@dataclass(frozen=True)
class MidsurfaceConfig:
    samples_per_direction:int=5
    ray_tolerance:float=1e-7
    angular_opposition:float=.8
    thickness_to_face_width:float=.8
    grouping_relative_tolerance:float=.30
    sewing_tolerance:float=1e-6
    thickness_step:float=.1
    time_limit_seconds:float|None=300.
    fit_variable_walls:bool=True

    def __post_init__(self):
        if type(self.fit_variable_walls) is not bool:raise ValueError('fit_variable_walls must be boolean')
        if not isinstance(self.samples_per_direction,int) or isinstance(self.samples_per_direction,bool):raise ValueError('samples_per_direction must be an integer')
        numbers=[self.ray_tolerance,self.angular_opposition,self.thickness_to_face_width,self.grouping_relative_tolerance,self.sewing_tolerance,self.thickness_step]+([] if self.time_limit_seconds is None else [self.time_limit_seconds])
        if not all(math.isfinite(x) for x in numbers):raise ValueError('extraction settings must be finite')
        if not 0<self.grouping_relative_tolerance<1:raise ValueError('grouping_relative_tolerance must be between 0 and 1')
        if self.samples_per_direction<3:raise ValueError('samples_per_direction must be at least 3')
        if self.ray_tolerance<=0 or self.sewing_tolerance<=0:raise ValueError('geometric tolerances must be positive')
        if not 0<self.angular_opposition<1:raise ValueError('angular_opposition must be between 0 and 1')
        if self.thickness_to_face_width<=0 or self.thickness_step<=0 or (self.time_limit_seconds is not None and self.time_limit_seconds<=0):raise ValueError('positive extraction settings required')


@dataclass
class OmittedRegion:
    source_faces:list[int]
    reason:str
    area_mm2:float
    location:tuple[float,float,float]


@dataclass
class MidFace:
    shape:Any
    wall_id:int
    thickness:float
    source_faces:tuple[int,...]


@dataclass
class MidsurfaceResult:
    shape:Any=None
    faces:list[MidFace]=field(default_factory=list)
    regions:list[OmittedRegion]=field(default_factory=list)
    junctions:list[dict]=field(default_factory=list)
    diagnostics:list[str]=field(default_factory=list)
    status:str='failed'
    timing:dict[str,float]=field(default_factory=dict)
    wall_count:int=0
    source_face_count:int=0
    coverage_verified:bool=False
    source_face_audit:list[dict]=field(default_factory=list)
    thickness_samples:list[dict]=field(default_factory=list)
    thickness_field_info:list[dict]=field(default_factory=list)

    def thickness_groups(self,step=.1):
        if not math.isfinite(step) or step<=0:raise ValueError('positive thickness step required')
        grouped=defaultdict(list)
        for i,face in enumerate(self.faces):
            value=math.floor(face.thickness/step+.5)*step
            grouped[round(value,10)].append(i)
        return [{'thickness':t,'face_indices':indices} for t,indices in sorted(grouped.items())]


@dataclass
class _Skin:
    index:int
    shape:Any
    adaptor:Any
    kind:int
    area:float
    width:float
    centre:np.ndarray
    normal:np.ndarray
    hits:list=field(default_factory=list)
    thickness:float=math.nan
    ray_kernel_fallbacks:int=0
    sample_count:int=0
    sample_area_measure:float=0.
    hit_area_measure:dict[int,float]=field(default_factory=dict)


@dataclass
class _Wall:
    index:int
    members:list[int]
    sources:list[int]
    thickness:float
    kind:str
    normal:np.ndarray|None=None
    constant:float|None=None
    cylinder:Any=None
    support_faces:tuple[int,...]=()
    preserve_extent:bool=False


class ExtractionCancelled(RuntimeError):pass


def _check_deadline(deadline,cancel):
    if cancel is not None and cancel():raise ExtractionCancelled('midsurface extraction cancelled')
    if time.monotonic()>deadline:raise TimeoutError('midsurface extraction time limit exceeded')


def _point(point):return np.array([point.X(),point.Y(),point.Z()],dtype=float)


def _faces(shape):
    from OCC.Core.TopAbs import TopAbs_FACE
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    result=[];it=TopExp_Explorer(shape,TopAbs_FACE)
    while it.More():
        face=topods.Face(it.Current())
        if not any(face.IsSame(old) for old in result):result.append(face)
        it.Next()
    return result


def _normal(face,adaptor,u,v,with_density=False):
    from OCC.Core.gp import gp_Pnt,gp_Vec
    from OCC.Core.TopAbs import TopAbs_REVERSED
    point=gp_Pnt();du=gp_Vec();dv=gp_Vec();adaptor.D1(u,v,point,du,dv)
    n=np.cross(_point(du),_point(dv));length=np.linalg.norm(n)
    if length<1e-14:raise ValueError('undefined surface normal')
    n/=length
    if face.Orientation()==TopAbs_REVERSED:n=-n
    return (point,n,float(length)) if with_density else (point,n)


def _measure(face,index):
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
    from OCC.Core.BRepGProp import brepgprop
    from OCC.Core.GProp import GProp_GProps
    from OCC.Core.BRepTools import breptools
    a=GProp_GProps();p=GProp_GProps();brepgprop.SurfaceProperties(face,a);brepgprop.LinearProperties(face,p)
    adaptor=BRepAdaptor_Surface(face);u0,u1,v0,v1=breptools.UVBounds(face)
    try:_,normal=_normal(face,adaptor,(u0+u1)/2,(v0+v1)/2)
    except ValueError:normal=np.zeros(3)
    return _Skin(index,face,adaptor,int(adaptor.GetType()),a.Mass(),2*a.Mass()/max(p.Mass(),1e-12),_point(a.CentreOfMass()),normal)


def _sample_walls(shape,skins,config,deadline,cancel,*,sample_indices=None):
    from OCC.Core.BRepClass import BRepClass_FaceClassifier
    from OCC.Core.BRepTools import breptools
    from OCC.Core.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON
    from OCC.Core.gp import gp_Pnt,gp_Pnt2d,gp_Dir,gp_Lin
    from OCC.Core.Bnd import Bnd_Box
    from OCC.Core.BRepBndLib import brepbndlib
    from ...application.storage import require_memory
    import sys
    _check_deadline(deadline,cancel)
    # Each accepted ray retains a tuple, a distance and two XYZ lists. Include
    # their floats, list slots and the temporary distance vectors used below.
    # Admission follows current machine capacity, never a fixed grid ceiling.
    record_bytes=(sys.getsizeof((0,0.,[],[]))+sys.getsizeof(0.)
                  +2*(sys.getsizeof([0.,0.,0.])+3*sys.getsizeof(0.))+24)
    count=config.samples_per_direction
    require_memory(len(skins)*count*count*record_bytes+count*24,
                   label='CAD wall sampling estimated records and grid arrays')
    bounds=Bnd_Box();brepbndlib.Add(shape,bounds)
    ext=bounds.Get();maxdist=float(np.linalg.norm(np.array(ext[3:])-np.array(ext[:3]))*2)
    from .rays import RobustShapeIntersector
    intersector=RobustShapeIntersector(shape,[s.shape for s in skins],config.ray_tolerance)
    grid=(np.arange(config.samples_per_direction)+.5)/config.samples_per_direction
    hash_buckets=defaultdict(list)
    for face in skins:hash_buckets[face.shape.HashCode(2147483647)].append(face)
    for skin in skins:
        if sample_indices is not None and skin.index not in sample_indices:continue
        _check_deadline(deadline,cancel)
        u0,u1,v0,v1=breptools.UVBounds(skin.shape)
        from OCC.Core.GeomAbs import GeomAbs_Plane
        for sampling_stage in range(2):
            if sampling_stage:
                if skin.kind!=int(GeomAbs_Plane):break
                distances=np.array([h[1] for h in skin.hits])
                sparse=len(skin.hits)<max(4,config.samples_per_direction**2//4)
                multimodal=len(distances)>1 and np.quantile(distances,.9)-np.quantile(distances,.1)>max(np.median(distances)*config.grouping_relative_tolerance,1e-6)
                if not sparse and not multimodal:break
                size=2*config.samples_per_direction-1
                require_memory(size*size*record_bytes+size*24,
                               label='CAD adaptive wall sampling estimated additional records and grid arrays')
                current_grid=(np.arange(size)+.5)/size
            else:current_grid=grid
            for a in current_grid:
                _check_deadline(deadline,cancel)
                for b in current_grid:
                    u=u0+(u1-u0)*a;v=v0+(v1-v0)*b
                    classifier=BRepClass_FaceClassifier(skin.shape,gp_Pnt2d(float(u),float(v)),config.ray_tolerance)
                    if classifier.State() not in (TopAbs_IN,TopAbs_ON):continue
                    skin.sample_count+=1
                    try:point,normal,density=_normal(skin.shape,skin.adaptor,u,v,with_density=True)
                    except ValueError:continue
                    area_measure=density*abs((u1-u0)*(v1-v0))/len(current_grid)**2
                    skin.sample_area_measure+=area_measure
                    xyz=_point(point);start=xyz-normal*config.ray_tolerance*10
                    fallbacks_before=intersector.fallback_count
                    intersector.Perform(gp_Lin(gp_Pnt(*start),gp_Dir(*(-normal))),0,maxdist)
                    skin.ray_kernel_fallbacks+=intersector.fallback_count-fallbacks_before
                    candidates=[]
                    for k in range(1,intersector.NbPnt()+1):
                        distance=intersector.WParameter(k)+config.ray_tolerance*10
                        if distance<=config.ray_tolerance*20:continue
                        hit=intersector.Face(k)
                        index=next((s.index for s in hash_buckets.get(hit.HashCode(2147483647),[]) if s.shape.IsSame(hit)),None)
                        if index is None or index==skin.index:continue
                        candidates.append((distance,index,k))
                    if not candidates:continue
                    distance,index,k=min(candidates)
                    target=skins[index]
                    try:_,opposite=_normal(target.shape,target.adaptor,intersector.UParameter(k),intersector.VParameter(k))
                    except ValueError:continue
                    if float(np.dot(normal,opposite))>-config.angular_opposition:continue
                    skin.hits.append((index,float(distance),xyz.tolist(),(xyz-normal*distance/2).tolist()))
                    skin.hit_area_measure[index]=skin.hit_area_measure.get(index,0.)+area_measure
        if skin.hits:skin.thickness=float(np.median([h[1] for h in skin.hits]))


def _group(skins,config,edge_owners=None):
    from OCC.Core.GeomAbs import GeomAbs_Plane,GeomAbs_Cylinder,GeomAbs_Cone
    eligible={s.index for s in skins if math.isfinite(s.thickness) and 0<s.thickness<s.width*config.thickness_to_face_width}
    # A wider opposite skin can support a narrow annular flange fragment.
    # Require measured reciprocal thin separation; do not classify a long cap
    # merely because it projects onto an existing wall.
    recovered=set()
    for s in skins:
        if s.index in eligible or s.kind!=int(GeomAbs_Plane) or not math.isfinite(s.thickness):continue
        for h in s.hits:
            target=skins[h[0]]
            if target.index not in eligible or target.kind!=int(GeomAbs_Plane):continue
            if abs(h[1]-target.thickness)>max(config.grouping_relative_tolerance*target.thickness,1e-6):continue
            if abs(float(np.dot(s.normal,target.normal)))<.999999:continue
            if any(q[0]==s.index for q in target.hits):recovered.add(s.index);break
    # A short continuation of an established thin wall can be narrower than
    # its thickness. Require an exact opposite plane and a topologically
    # adjoining established wall with the same measured separation.
    pending=[s for s in skins if s.index not in eligible|recovered and s.kind==int(GeomAbs_Plane) and math.isfinite(s.thickness)]
    if pending and eligible:
        if edge_owners is None:_,edge_owners=_edge_adjacency(skins)
        neighbours=defaultdict(set)
        for owners in edge_owners:
            for owner in owners:neighbours[owner].update(owners-{owner})
        for skin in pending:
            for target_id,distance,*_ in skin.hits:
                target=skins[target_id]
                tolerance=max(config.grouping_relative_tolerance*distance,1e-6)
                if target.kind!=int(GeomAbs_Plane) or float(np.dot(skin.normal,target.normal))>-.999999:continue
                if not math.isfinite(target.thickness) or abs(distance-target.thickness)>tolerance or abs(distance-skin.thickness)>tolerance:continue
                if not any(hit[0]==skin.index for hit in target.hits):continue
                adjacent=(neighbours[skin.index]|neighbours[target_id])&eligible
                if not any(abs(skins[index].thickness-distance)<=tolerance for index in adjacent):continue
                recovered.update((skin.index,target_id));break
    eligible|=recovered
    parent={i:i for i in eligible}
    def root(i):
        while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
        return i
    for i in eligible:
        skin=skins[i]
        for j,d,*_ in skin.hits:
            if j not in eligible:continue
            if skin.kind not in (int(GeomAbs_Plane),int(GeomAbs_Cylinder)) or skins[j].kind not in (int(GeomAbs_Plane),int(GeomAbs_Cylinder)):
                dominant=Counter(h[0] for h in skin.hits).most_common(1)[0][0]
                reverse=Counter(h[0] for h in skins[j].hits).most_common(1)[0][0]
                if j!=dominant or reverse!=i:continue
            if abs(d-skin.thickness)>max(config.grouping_relative_tolerance*skin.thickness,1e-6):continue
            if not any(h[0]==i for h in skins[j].hits):continue
            parent[root(i)]=root(j)
    groups=defaultdict(list)
    for i in sorted(eligible):groups[root(i)].append(i)
    walls=[]
    for members in groups.values():
        if len(members)<2:continue
        from .bends import partition_mixed_wall
        fragments=partition_mixed_wall(skins,members)
        if fragments is not None:
            for fragment in fragments:
                skin=skins[fragment.source]
                wall=_Wall(len(walls),[fragment.source],[fragment.source],fragment.thickness,fragment.kind,
                           support_faces=(fragment.opposite,),preserve_extent=True)
                if fragment.kind=='plane':
                    wall.normal=skin.normal.copy()
                    wall.constant=float(np.dot(skin.normal,skin.centre)-fragment.thickness/2)
                walls.append(wall)
            continue
        largest=max(members,key=lambda i:skins[i].area)
        n=skins[largest].normal
        if all(skins[i].kind==int(GeomAbs_Plane) and abs(float(np.dot(skins[i].normal,n)))>.999999 for i in members):
            level={i:round(float(np.dot(n,skins[i].centre)),7) for i in members}
            if len(set(level.values()))>2:
                pair_hits=defaultdict(list)
                for i in members:
                    for hit in skins[i].hits:
                        j=hit[0]
                        if j in level and level[i]!=level[j]:pair_hits[tuple(sorted((level[i],level[j])))].append(hit[1])
                usage=Counter(value for pair in pair_hits for value in pair)
                for pair,distances in sorted(pair_hits.items()):
                    chosen=min(pair,key=lambda value:(usage[value],-sum(skins[i].area for i in members if level[i]==value)))
                    selected=[i for i in members if level[i]==chosen]
                    paired_members=[i for i in members if level[i] in pair]
                    walls.append(_Wall(len(walls),paired_members,selected,float(np.median(distances)),'plane',n.copy(),sum(pair)/2))
                continue
        sources=[i for i in members if np.dot(skins[i].normal,n)>.5]
        others=[i for i in members if i not in sources]
        if not others:continue
        # Choose complete skins, including all their fragments. Tiny area
        # roundoff must not change the orientation of a symmetric wall.
        def side_rank(indices):
            return (round(math.fsum(skins[i].area for i in indices),3),-len(indices),-min(indices))
        if side_rank(others)>side_rank(sources):sources,others=others,sources
        largest=max(sources,key=lambda i:(round(skins[i].area,3),-i))
        n=skins[largest].normal
        t=float(np.median([skins[i].thickness for i in members]))
        kinds={skins[i].kind for i in members}
        wall=_Wall(len(walls),members,sources,t,'unsupported')
        if kinds=={int(GeomAbs_Plane)}:
            a=skins[largest];other=max(others,key=lambda i:skins[i].area);b=skins[other]
            m=a.normal-b.normal;length=np.linalg.norm(m)
            if length<1e-8:continue
            wall.normal=m/length
            wall.constant=float((np.dot(a.normal,a.centre)-np.dot(b.normal,b.centre))/length)
            wall.kind='plane'
        elif kinds=={int(GeomAbs_Cylinder)}:
            wall.kind='cylinder'
        elif kinds=={int(GeomAbs_Cone)}:
            wall.kind='cone'
        walls.append(wall)
    paired={i:wall for wall in walls for i in (*wall.members,*wall.support_faces)}
    for i in sorted(eligible-set(paired)):
        skin=skins[i]
        if skin.kind!=int(GeomAbs_Plane) or not skin.hits:continue
        target,count=Counter(h[0] for h in skin.hits).most_common(1)[0]
        if target not in paired or skins[target].kind!=int(GeomAbs_Plane) or count<.8*len(skin.hits):continue
        if abs(float(np.dot(skin.normal,skins[target].normal)))<.999999:continue
        thickness=float(np.median([h[1] for h in skin.hits if h[0]==target]))
        opposite=paired[target]
        # A large opposite skin may span several thickness terraces. Construct
        # from the narrower side rather than offsetting that whole large skin.
        if target in opposite.sources:
            alternatives=[j for j in opposite.members if np.dot(skins[j].normal,skins[target].normal)<-.5]
            if alternatives:opposite.sources=alternatives
        wall=_Wall(len(walls),[i],[i],thickness,'plane',skin.normal.copy(),float(np.dot(skin.normal,skin.centre)-thickness/2))
        walls.append(wall)
    return walls


def _edge_adjacency(skins):
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopExp import TopExp_Explorer
    edges=[];owners=[]
    for skin in skins:
        it=TopExp_Explorer(skin.shape,TopAbs_EDGE)
        while it.More():
            edge=it.Current();found=next((i for i,x in enumerate(edges) if x.IsSame(edge)),None)
            if found is None:edges.append(edge);owners.append({skin.index})
            else:owners[found].add(skin.index)
            it.Next()
    return edges,owners


def _adjacent_walls(edge,wall,skins,walls,edges,owners):
    index=next((i for i,e in enumerate(edges) if e.IsSame(edge)),None)
    if index is None:return []
    mapping={face:w.index for w in walls for face in w.members}
    found={mapping[f] for f in owners[index] if f in mapping and mapping[f]!=wall.index}
    # Walk one transition face (e.g. a root fillet), keeping geometry proximity.
    if not found:
        from OCC.Core.GeomAbs import GeomAbs_Plane
        transitions=[f for f in owners[index] if f not in mapping]
        for f in transitions:
            if skins[f].area>max(skins[i].area for i in wall.members):continue
            for adjacent in owners:
                if f not in adjacent:continue
                for j in adjacent:
                    if j not in mapping or mapping[j]==wall.index:continue
                    if skins[f].kind==int(GeomAbs_Plane):
                        # A coplanar fragment can continue a wall across the end
                        # of another wall. Ordinary end caps are not junctions.
                        def coplanar(index):
                            return skins[index].kind==int(GeomAbs_Plane) and abs(float(np.dot(skins[f].normal,skins[index].normal)))>.999999 and abs(float(np.dot(skins[f].normal,skins[index].centre-skins[f].centre)))<1e-6
                        if not coplanar(j) and not any(coplanar(member) for member in wall.members):continue
                    found.add(mapping[j])
    return [walls[i] for i in sorted(found)]


def _linear_cylinder_point(point,a,b,cylinder):
    """Intersect a rank-two affine constraint line with an exact cylinder."""
    _,singular,right=np.linalg.svd(a,full_matrices=True)
    rank=int(np.count_nonzero(singular>1e-10))
    if rank!=2:return None
    base=point+np.linalg.lstsq(a,b-a@point,rcond=None)[0]
    if np.linalg.norm(a@base-b)>1e-7:return None
    direction=right[-1]
    axis=_point(cylinder.Axis().Direction());origin=_point(cylinder.Location())
    radial=base-origin;radial-=axis*np.dot(radial,axis)
    drift=direction-axis*np.dot(direction,axis)
    aa=float(np.dot(drift,drift));radius=cylinder.Radius()
    if aa<1e-14:return base if abs(np.linalg.norm(radial)-radius)<1e-12 else None
    # Measure the closest point on the line before solving for the two radial
    # offsets. A quadratic discriminant loses the radius when the input point
    # is far along the same line, even though the intersection is well posed.
    along=-float(np.dot(radial,drift))/aa
    closest=base+along*direction
    closest_radial=radial+along*drift
    squared=float(np.dot(closest_radial,closest_radial))
    remaining=radius*radius-squared
    error=128*np.finfo(float).eps*max(radius*radius,squared)
    if abs(remaining)<=error:remaining=0.
    if remaining<0:return None
    offset=math.sqrt(remaining/aa)
    return closest+(offset if along<0 else -offset)*direction


def _plane_face(skin,wall,skins,walls,edges,owners,junctions):
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools,BRepTools_WireExplorer
    from OCC.Core.TopAbs import TopAbs_WIRE
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.GeomAbs import GeomAbs_Line
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakePolygon,BRepBuilderAPI_MakeFace,BRepBuilderAPI_GTransform,BRepBuilderAPI_Transform
    from OCC.Core.gp import gp_Pnt,gp_Dir,gp_Pln,gp_GTrsf,gp_Mat,gp_XYZ,gp_Trsf,gp_Vec
    from OCC.Core.GeomAbs import GeomAbs_Plane
    from OCC.Core.ShapeFix import ShapeFix_Face
    if wall.preserve_extent:
        transform=gp_Trsf();transform.SetTranslation(gp_Vec(*(-skin.normal*wall.thickness/2)))
        return topods.Face(BRepBuilderAPI_Transform(skin.shape,transform,True).Shape())
    n=skin.normal;m=wall.normal;dot=float(np.dot(m,n))
    if abs(dot)<.1:raise ValueError('unstable planar medial projection')
    matrix=np.eye(3)-np.outer(n,m)/dot+np.outer(n,n)
    offset=n*(wall.constant/dot-float(np.dot(n,skin.centre)))
    transform=gp_GTrsf(gp_Mat(*matrix.ravel()),gp_XYZ(*offset))
    outer=breptools.OuterWire(skin.shape)
    wires=[];it=TopExp_Explorer(skin.shape,TopAbs_WIRE)
    while it.More():
        wire=topods.Wire(it.Current());it.Next()
        loop=BRepTools_WireExplorer(wire,skin.shape);verts=[];loopedges=[]
        while loop.More():
            loopedges.append(topods.Edge(loop.Current()))
            verts.append(_point(BRep_Tool.Pnt(loop.CurrentVertex())))
            loop.Next()
        if loopedges and all(BRepAdaptor_Curve(e).GetType()==GeomAbs_Line for e in loopedges):
            targets=[_adjacent_walls(e,wall,skins,walls,edges,owners) for e in loopedges]
            cap_constraints=[]
            paired={f for w in walls for f in w.members}
            for edge,nearby in zip(loopedges,targets):
                edge_index=next((i for i,e in enumerate(edges) if e.IsSame(edge)),None)
                caps=[]
                if not nearby and edge_index is not None:
                    for face_index in owners[edge_index]:
                        face=skins[face_index]
                        if face_index not in paired and face.kind==int(GeomAbs_Plane):
                            caps.append((face.normal,float(np.dot(face.normal,face.centre))))
                cap_constraints.append(caps)
            points=[]
            for i,v in enumerate(verts):
                point=matrix@v+offset
                neighbours={w.index:w for w in targets[i-1]+targets[i] if w.kind=='plane' and abs(float(np.dot(w.normal,wall.normal)))<.999999}
                constraints=[(wall.normal,wall.constant)]+[(w.normal,w.constant) for w in neighbours.values()]
                constraints+=cap_constraints[i-1]+cap_constraints[i]
                a=np.array([n for n,d in constraints]);b=np.array([d for n,d in constraints])
                point=point+np.linalg.lstsq(a,b-a@point,rcond=None)[0]
                cylinder_targets={w.index:w for w in targets[i-1]+targets[i] if w.kind=='cylinder' and w.cylinder is not None}
                for cylinder_wall in cylinder_targets.values():
                    cyl=cylinder_wall.cylinder;axis=_point(cyl.Axis().Direction());origin=_point(cyl.Location())
                    exact=_linear_cylinder_point(point,a,b,cyl)
                    if exact is not None:
                        point=exact;continue
                    for _ in range(12):
                        radial=point-origin;radial-=axis*np.dot(radial,axis);radius=np.linalg.norm(radial)
                        if radius<1e-12:break
                        jacobian=np.vstack([a,radial/radius]);residual=np.append(b-a@point,cyl.Radius()-radius)
                        correction=np.linalg.lstsq(jacobian,residual,rcond=None)[0];point+=correction
                        if np.linalg.norm(correction)<1e-10:break
                points.append(point)
            polygon=BRepBuilderAPI_MakePolygon()
            for point in points:polygon.Add(gp_Pnt(*point))
            polygon.Close()
            if not polygon.IsDone():raise ValueError('medial boundary polygon failed')
            new_wire=polygon.Wire()
            for k,adjacent in enumerate(targets):
                for target in adjacent:
                    if target.kind=='plane' and abs(float(np.dot(target.normal,wall.normal)))<.999999:junctions.append({'wall':wall.index,'target':target.index,'start':points[k].tolist(),'end':points[(k+1)%len(points)].tolist()})
        else:
            if np.allclose(matrix,np.eye(3),atol=1e-12):
                rigid=gp_Trsf();rigid.SetTranslation(gp_Vec(*offset))
                new_wire=topods.Wire(BRepBuilderAPI_Transform(wire,rigid,True).Shape())
            else:new_wire=topods.Wire(BRepBuilderAPI_GTransform(wire,transform,True).Shape())
        wires.append((wire.IsSame(outer),new_wire))
    outer_wire=next(w for is_outer,w in wires if is_outer)
    plane=gp_Pln(gp_Pnt(*(wall.normal*wall.constant)),gp_Dir(*wall.normal))
    maker=BRepBuilderAPI_MakeFace(plane,outer_wire,True)
    for is_outer,wire in wires:
        if not is_outer:maker.Add(wire)
    if not maker.IsDone():raise ValueError('medial face construction failed')
    fixed=ShapeFix_Face(maker.Face());fixed.Perform()
    return fixed.Face()


def _cylinder_face(wall,skins,walls,edges,owners,solid=None):
    from OCC.Core.Geom import Geom_CylindricalSurface
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepTools import breptools
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from .curved_trims import has_nonrectangular_trims,clip_cylinder_to_solid
    source=skins[max(wall.sources if wall.preserve_extent else wall.members,key=lambda i:skins[i].area)]
    cylinder=source.adaptor.Cylinder();axis=_point(cylinder.Axis().Direction());origin=_point(cylinder.Location())
    cylinders=[skins[i].adaptor.Cylinder() for i in (*wall.members,*wall.support_faces)]
    if any(abs(float(np.dot(_point(c.Axis().Direction()),axis)))<.999999 for c in cylinders):raise ValueError('non-coaxial cylinder pair')
    radius=(min(c.Radius() for c in cylinders)+max(c.Radius() for c in cylinders))/2
    cylinder.SetRadius(radius);wall.cylinder=cylinder
    u0,u1,v0,v1=breptools.UVBounds(source.shape)
    preserve_trims=any(has_nonrectangular_trims(skins[i].shape) for i in (*wall.members,*wall.support_faces))
    if wall.preserve_extent:
        maker=BRepBuilderAPI_MakeFace(Geom_CylindricalSurface(cylinder),u0,u1,v0,v1,1e-7)
        if not maker.IsDone():raise ValueError('analytic cylindrical wall fragment could not be offset')
        faces=clip_cylinder_to_solid(maker.Face(),solid) if preserve_trims else [maker.Face()]
        if not faces:raise ValueError('Cylindrical wall contains no remaining material faces')
        return faces
    it=TopExp_Explorer(source.shape,TopAbs_EDGE)
    endpoints=[v0,v1]
    while it.More():
        edge=it.Current();curve=BRepAdaptor_Curve(edge)
        centre=_point(curve.Value((curve.FirstParameter()+curve.LastParameter())/2))
        for target in _adjacent_walls(edge,wall,skins,walls,edges,owners):
            if target.kind!='plane':continue
            denom=float(np.dot(target.normal,axis))
            if abs(denom)<.99:continue
            level=(target.constant-float(np.dot(target.normal,origin)))/denom
            which=min(range(2),key=lambda j:abs(float(np.dot(centre-origin,axis))-endpoints[j]))
            endpoints[which]=level
        it.Next()
    # Continue rib attachment curves across the curved support. A dangling
    # internal edge is not a reliable boundary for downstream surface meshing.
    nearby={}
    for member in wall.members:
        iterator=TopExp_Explorer(skins[member].shape,TopAbs_EDGE)
        while iterator.More():
            for target in _adjacent_walls(iterator.Current(),wall,skins,walls,edges,owners):nearby[target.index]=target
            iterator.Next()
    levels=[float(u0),float(u1)]
    xdir=_point(cylinder.Position().XDirection());ydir=_point(cylinder.Position().YDirection())
    for target in nearby.values():
        if target.kind!='plane' or abs(float(np.dot(target.normal,axis)))>1e-6:continue
        a=radius*float(np.dot(target.normal,xdir));b=radius*float(np.dot(target.normal,ydir));c=target.constant-float(np.dot(target.normal,origin))
        amplitude=math.hypot(a,b)
        if amplitude<1e-12:continue
        error=128*np.finfo(float).eps*max(amplitude,abs(c))
        if abs(abs(c)-amplitude)<=error:
            ratio=math.copysign(1.,c)
        elif abs(c)>amplitude:continue
        else:ratio=c/amplitude
        # acos amplifies the last bit of a tangent plane into a spurious thin
        # band. After a rigid transform that band can be lost by imprinting.
        phase=math.atan2(b,a);angle=math.acos(max(-1.,min(1.,ratio)))
        for value in (phase-angle,phase+angle):
            for turn in range(-2,3):
                parameter=value+turn*2*math.pi
                if u0+1e-8<parameter<u1-1e-8:levels.append(parameter)
    levels=sorted(set(round(v,12) for v in levels));faces=[]
    for first,last in zip(levels,levels[1:]):
        face=BRepBuilderAPI_MakeFace(Geom_CylindricalSurface(cylinder),first,last,min(endpoints),max(endpoints),1e-7)
        if not face.IsDone():raise ValueError('cylindrical medial face failed')
        faces.extend(clip_cylinder_to_solid(face.Face(),solid) if preserve_trims else [face.Face()])
    if not faces:raise ValueError('Cylindrical wall contains no remaining trimmed faces')
    return faces


def _cone_face(wall,skins):
    from OCC.Core.Geom import Geom_ConicalSurface
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepTools import breptools
    source=skins[max(wall.members,key=lambda i:skins[i].area)]
    cone=source.adaptor.Cone();axis=_point(cone.Axis().Direction());origin=_point(cone.Location())
    cones=[skins[i].adaptor.Cone() for i in wall.members]
    if any(abs(float(np.dot(_point(c.Axis().Direction()),axis)))<.999999 or abs(c.SemiAngle()-cone.SemiAngle())>1e-7 for c in cones):
        raise NotImplementedError('nonparallel conical wall requires a fitted medial surface')
    radii=[c.RefRadius()-math.tan(c.SemiAngle())*float(np.dot(_point(c.Location())-origin,axis)) for c in cones]
    cone.SetRadius((min(radii)+max(radii))/2)
    u0,u1,v0,v1=breptools.UVBounds(source.shape)
    maker=BRepBuilderAPI_MakeFace(Geom_ConicalSurface(cone),u0,u1,v0,v1,1e-7)
    if not maker.IsDone():raise ValueError('conical medial face failed')
    wall.kind='offset'
    return maker.Face()


def _offset_face(skin,wall):
    """Construct a trimmed constant-distance support using the geometry kernel.

    Check both orientation signs against measured medial sample positions;
    this also rejects offsets that travel away from the wall interior.
    """
    from OCC.Core.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.gp import gp_Pnt
    measurements=[h for h in skin.hits if h[0] in wall.members]
    if not measurements:raise ValueError('curved wall lacks reciprocal thickness measurements')
    values=np.array([h[1] for h in measurements])
    spread=float(np.quantile(values,.9)-np.quantile(values,.1))
    if spread>wall.thickness*.15:raise NotImplementedError('curved wall thickness variation requires a fitted medial surface')
    sampled=measurements[::max(1,len(measurements)//20)]
    choices=[]
    for sign in (-1,1):
        try:
            operation=BRepOffsetAPI_MakeOffsetShape();operation.PerformBySimple(skin.shape,sign*wall.thickness/2)
            candidate=operation.Shape()
            if candidate.IsNull() or not BRepCheck_Analyzer(candidate).IsValid():continue
            distances=[]
            for record in sampled:
                query=BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(gp_Pnt(*record[3])).Vertex(),candidate)
                if not query.IsDone():raise ValueError('curved midpoint projection failed')
                distances.append(query.Value())
            choices.append((float(np.mean(distances)),candidate))
        except RuntimeError:continue
    if not choices:raise ValueError('geometry kernel could not offset curved wall')
    distance,candidate=min(choices,key=lambda item:item[0])
    if distance>max(wall.thickness*.08,1e-5):raise ValueError('curved offset does not agree with sampled wall midpoints')
    # Store generic offsets as spline supports for consistent downstream CAD
    # evaluation. Analytic wall constructors keep their exact analytic types.
    from OCC.Core.ShapeCustom import shapecustom
    converted=shapecustom.ConvertToBSpline(candidate,True,True,True,True)
    if converted.IsNull() or not BRepCheck_Analyzer(converted).IsValid():
        raise ValueError('Offset B-spline conversion produced invalid topology')
    wall.kind='offset'
    return _faces(converted)


def _imprint(faces,tolerance,history=None):
    from OCC.Core.BOPAlgo import BOPAlgo_Builder
    from OCC.Core.TopTools import TopTools_ListOfShape,TopTools_ListIteratorOfListOfShape
    from OCC.Core.BRep import BRep_Builder
    from OCC.Core.TopoDS import TopoDS_Compound
    if len(faces)==1:
        if history is not None:history.append((faces[0],0))
        return faces[0]
    arguments=TopTools_ListOfShape()
    for face in faces:arguments.Append(face)
    op=BOPAlgo_Builder();op.SetArguments(arguments);op.SetNonDestructive(True);op.SetFuzzyValue(tolerance);op.SetRunParallel(False);op.Perform()
    if op.HasErrors():raise ValueError('mid-surface intersection/imprinting failed')
    shape=op.Shape()
    if shape.IsNull():raise ValueError('imprinting returned an empty shape')
    if history is not None:
        for index,face in enumerate(faces):
            history.append((face,index))
            iterator=TopTools_ListIteratorOfListOfShape(op.Modified(face))
            while iterator.More():
                child=iterator.Value();iterator.Next()
                history.extend((part,index) for part in _faces(child))
    return shape


def _step_bridges(built,built_walls,tolerance):
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.GeomAbs import GeomAbs_Line
    from OCC.Core.TopoDS import topods
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakePolygon,BRepBuilderAPI_MakeFace
    from OCC.Core.gp import gp_Pnt
    candidates=[]
    for face,wall in zip(built,built_walls):
        if wall.kind!='plane':continue
        explorer=TopExp_Explorer(face,TopAbs_EDGE)
        while explorer.More():
            curve=BRepAdaptor_Curve(topods.Edge(explorer.Current()));explorer.Next()
            if curve.GetType()!=GeomAbs_Line:continue
            p=_point(curve.Value(curve.FirstParameter()));q=_point(curve.Value(curve.LastParameter()))
            candidates.append((wall,p,q))
    bridges=[];owners=[];seen=set()
    for i,(a,p,q) in enumerate(candidates):
        for b,r,s in candidates[i+1:]:
            if a.index==b.index or abs(float(np.dot(a.normal,b.normal)))<.999999:continue
            if abs(float(np.dot(a.normal,r))-a.constant)<tolerance:continue
            if min(np.linalg.norm(p-r)+np.linalg.norm(q-s),np.linalg.norm(p-s)+np.linalg.norm(q-r))>2*max(a.thickness,b.thickness):continue
            if np.dot(q-p,s-r)<0:r,s=s,r
            length=np.linalg.norm(q-p);other=np.linalg.norm(s-r)
            if length<1e-8 or other<1e-8 or abs(length-other)>tolerance*10:continue
            if abs(float(np.dot((q-p)/length,(s-r)/other)))<.999999:continue
            if abs(float(np.dot(r-p,(q-p)/length)))>tolerance*10:continue
            key=tuple(sorted((a.index,b.index)))+tuple(np.round((p+q+r+s)/4,6))
            if key in seen:continue
            seen.add(key)
            polygon=BRepBuilderAPI_MakePolygon()
            for point in (p,q,s,r):polygon.Add(gp_Pnt(*point))
            polygon.Close()
            maker=BRepBuilderAPI_MakeFace(polygon.Wire())
            if maker.IsDone():bridges.append(maker.Face());owners.append(a)
    return bridges,owners


def extract_midsurface(shape,config=None,cancel:Callable[[],bool]|None=None,*,checkpoint_directory=None,input_sha256=None):
    """Return geometry, thickness, junctions and explicit unresolved regions.

    ``candidate`` means all detected walls were constructed and topology is
    valid; coverage and independent comparison remain separate required gates.
    """
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.BRepGProp import brepgprop
    from OCC.Core.GProp import GProp_GProps
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
    from OCC.Core.GeomAbs import GeomAbs_Plane,GeomAbs_Cylinder
    config=config or MidsurfaceConfig();result=MidsurfaceResult();started=time.monotonic();deadline=math.inf if config.time_limit_seconds is None else started+config.time_limit_seconds
    if shape is None or shape.IsNull():raise ValueError('a non-empty CAD solid is required')
    if not BRepCheck_Analyzer(shape).IsValid():raise ValueError('input CAD shape is invalid')
    from OCC.Core.TopAbs import TopAbs_SOLID
    from OCC.Core.TopExp import TopExp_Explorer
    solids=[];explorer=TopExp_Explorer(shape,TopAbs_SOLID)
    while explorer.More():
        solid=explorer.Current()
        if not any(solid.IsSame(old) for old in solids):solids.append(solid)
        explorer.Next()
    if len(solids)!=1:raise ValueError('extract_midsurface requires one solid; split assemblies into individual solids first')
    skins=[_measure(face,i) for i,face in enumerate(_faces(shape))];result.source_face_count=len(skins)
    _sample_walls(shape,skins,config,deadline,cancel)
    edges,owners=_edge_adjacency(skins)
    walls=_group(skins,config,owners);result.wall_count=len(walls);result.timing['sampling_seconds']=time.monotonic()-started
    mapping=defaultdict(set)
    for wall in walls:
        for index in (*wall.members,*wall.support_faces):mapping[index].add(wall.index)
    for skin in skins:
        wall_ids=sorted(mapping.get(skin.index,()))
        result.source_face_audit.append({'index':skin.index,'surface_type':skin.kind,'area':skin.area,'normal_ray_hits':len(skin.hits),'normal_ray_samples':skin.sample_count,'ray_kernel_fallbacks':skin.ray_kernel_fallbacks,'median_thickness':skin.thickness if math.isfinite(skin.thickness) else None,'wall_id':wall_ids[0] if len(wall_ids)==1 else None,'wall_ids':wall_ids,'classification':('shared_wall_support' if len(wall_ids)>1 else 'paired_wall_skin') if wall_ids else 'unpaired_requires_cap_or_transition_audit'})
    fallback_count=sum(skin.ray_kernel_fallbacks for skin in skins)
    if fallback_count:result.diagnostics.append(f'{fallback_count} failed trimmed-face ray intersections were recovered by exact support intersections and face trim classification.')
    built=[];built_walls=[]
    # Establish curved medial supports before extending planar rib boundaries.
    cylinder_faces={}
    for wall in walls:
        if wall.kind=='cylinder':
            try:cylinder_faces[wall.index]=_cylinder_face(wall,skins,walls,edges,owners,shape)
            except (ValueError,RuntimeError):pass
    for wall in walls:
        _check_deadline(deadline,cancel)
        try:
            if wall.kind=='plane':
                for index in wall.sources:
                    face=_plane_face(skins[index],wall,skins,walls,edges,owners,result.junctions)
                    built.append(face);built_walls.append(wall)
            elif wall.kind=='cylinder':
                faces=cylinder_faces[wall.index] if wall.index in cylinder_faces else _cylinder_face(wall,skins,walls,edges,owners,shape)
                built.extend(faces);built_walls.extend([wall]*len(faces))
            elif wall.kind=='cone':
                built.append(_cone_face(wall,skins));built_walls.append(wall)
            else:
                for index in wall.sources:
                    source=skins[index]
                    values=np.array([h[1] for h in source.hits if h[0] in wall.members])
                    spread=float(np.quantile(values,.9)-np.quantile(values,.1)) if len(values) else math.inf
                    if config.fit_variable_walls and spread>wall.thickness*.15:
                        if len(wall.members)!=2 or len(wall.sources)!=1:raise NotImplementedError('Variable curved walls with fragmented opposite skins require multi-face fitting')
                        other=next(i for i in wall.members if i!=index)
                        ratio=source.area/skins[other].area
                        if not .5<ratio<2:raise NotImplementedError('Variable curved wall has unmatched skin extent; multi-face fitting is required')
                        for face_index,target in [(index,other),(other,index)]:
                            paired_hits=sum(h[0]==target for h in skins[face_index].hits)
                            if paired_hits<.5*skins[face_index].sample_count:raise NotImplementedError('Variable curved wall lacks sufficient reciprocal overlap for one-face fitting')
                        from .freeform import fit_medial_surface
                        from pathlib import Path
                        checkpoint=None if checkpoint_directory is None else Path(checkpoint_directory)/f'wall-{wall.index:04d}'
                        fitted=fit_medial_surface(source.shape,skins[other].shape,shape,time_limit_seconds=None if math.isinf(deadline) else max(1e-6,deadline-time.monotonic()),cancel=cancel,
                                                 checkpoint_directory=checkpoint,input_sha256=input_sha256)
                        wall.kind='fitted';faces=_faces(fitted.shape)
                        built.extend(faces);built_walls.extend([wall]*len(faces))
                        if fitted.thickness_samples:wall.thickness=float(np.median([sample['thickness'] for sample in fitted.thickness_samples]))
                        result.thickness_samples.extend({'wall_id':wall.index,**sample} for sample in fitted.thickness_samples)
                        result.thickness_field_info.append({'wall_id':wall.index,'max_sampled_balance_error':fitted.maximum_sampled_balance_error,'balance_tolerance':fitted.balance_tolerance,'sampling_grid':fitted.sampling_grid,'periodic':False,'source_faces':list(wall.members),'source_surfaces':(source.shape,skins[other].shape)})
                        result.timing['freeform_fitting_seconds']=result.timing.get('freeform_fitting_seconds',0.)+fitted.elapsed_seconds
                        result.diagnostics.append(f'Wall {wall.index}: fitted variable-thickness surface; nominal face thickness is not a substitute for its spatial thickness field. Junction coverage remains unverified.')
                        if checkpoint is not None:
                            result.diagnostics.append(f'Wall {wall.index}: solved {fitted.solved_points} medial points and reused {fitted.checkpoint_reused_points} points from a matching geometry/algorithm checkpoint; final fit and boundary checks were rerun.')
                    else:
                        for face in _offset_face(source,wall):
                            built.append(face);built_walls.append(wall)
        except (ExtractionCancelled,TimeoutError):raise
        except (ValueError,RuntimeError,NotImplementedError) as exc:
            centre=np.mean([skins[i].centre for i in wall.members],axis=0)
            result.regions.append(OmittedRegion(wall.members,str(exc),sum(skins[i].area for i in wall.sources),tuple(centre)))
    if not built:
        result.diagnostics.append('No medial face was constructed. Source wall coverage has not been achieved.')
        result.timing['total_seconds']=time.monotonic()-started
        return result
    bridges,bridge_owners=_step_bridges(built,built_walls,config.sewing_tolerance)
    built.extend(bridges);built_walls.extend(bridge_owners)
    from .bends import bend_bridges
    def check_bend_work():
        _check_deadline(deadline,cancel)
        return False
    bridges,bridge_owners,unresolved=bend_bridges(built,built_walls,skins,owners,shape,config.sewing_tolerance,cancel=check_bend_work)
    built.extend(bridges);built_walls.extend(bridge_owners)
    for a,b,reason in unresolved:
        indices=sorted(set(a.members+b.members));centre=np.mean([skins[i].centre for i in indices],axis=0)
        result.regions.append(OmittedRegion(indices,reason,sum(skins[i].area for i in indices),tuple(centre)))
    history=[];result.shape=_imprint(built,config.sewing_tolerance,history)
    for face in _faces(result.shape):
        props=GProp_GProps();brepgprop.SurfaceProperties(face,props);centre=_point(props.CentreOfMass());adaptor=BRepAdaptor_Surface(face)
        def distance(w):
            if w.kind=='plane':return abs(float(np.dot(w.normal,centre))-w.constant)
            if w.cylinder is not None:
                axis=_point(w.cylinder.Axis().Direction());point=centre-_point(w.cylinder.Location());return abs(np.linalg.norm(point-axis*np.dot(axis,point))-w.cylinder.Radius())

            from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
            from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
            from OCC.Core.gp import gp_Pnt
            vertex=BRepBuilderAPI_MakeVertex(gp_Pnt(*centre)).Vertex()
            return min((BRepExtrema_DistShapeShape(vertex,source).Value() for source,owner in zip(built,built_walls) if owner.index==w.index),default=math.inf)
        candidates=[w for w in built_walls if (w.kind=='plane' and adaptor.GetType()==GeomAbs_Plane) or (w.kind=='cylinder' and adaptor.GetType()==GeomAbs_Cylinder) or w.kind in ('offset','fitted')]
        exact_owners={built_walls[index].index:built_walls[index] for child,index in history if child.IsSame(face)}
        wall=next(iter(exact_owners.values())) if len(exact_owners)==1 else min(candidates or built_walls,key=distance)
        result.faces.append(MidFace(face,wall.index,wall.thickness,tuple(dict.fromkeys((*wall.members,*wall.support_faces)))))
    from .thickness import analytic_constant_thickness,planar_variable_supports
    field_walls={info['wall_id'] for info in result.thickness_field_info}
    for face in result.faces:
        if face.wall_id in field_walls:continue
        pair=planar_variable_supports([skins[i].shape for i in face.source_faces],face.shape)
        if pair is not None:
            result.thickness_field_info.append({'wall_id':face.wall_id,'support_kind':'plane','sampling_grid':9,'source_surfaces':pair,
                                               'value_method':'sum of exact normal distances to paired plane supports'})
            field_walls.add(face.wall_id)
    if result.thickness_field_info:
        fitted_walls={info['wall_id'] for info in result.thickness_field_info}
        for face_id,face in enumerate(result.faces):
            if face.wall_id in fitted_walls:continue
            constant=analytic_constant_thickness([skins[i].shape for i in face.source_faces],face.shape)
            if constant is not None:
                result.thickness_field_info.append({'face_id':face_id,'wall_id':face.wall_id,'value_kind':'constant',**constant})
    valid=BRepCheck_Analyzer(result.shape).IsValid()
    if not valid:result.diagnostics.append('Constructed midsurface contains invalid topology.')
    result.status='candidate' if valid and not result.regions else 'partial'
    result.diagnostics.append('Coverage of source faces not identified as wall skins requires the independent coverage audit.')
    result.timing['total_seconds']=time.monotonic()-started
    return result
