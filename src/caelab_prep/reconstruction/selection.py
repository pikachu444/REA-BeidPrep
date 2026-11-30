"""Screen regions and mesh adjacency, independent of rendering and GUI state."""
from __future__ import annotations
from collections import defaultdict,deque
import numpy as np


def screen_points(points,matrix,width,height):
    p=np.asarray(points,float);m=np.asarray(matrix,float)
    if p.ndim!=2 or p.shape[1]!=3 or m.shape!=(4,4) or not np.isfinite(p).all() or not np.isfinite(m).all() or not np.isfinite([width,height]).all() or min(width,height)<=0:
        raise ValueError('Finite coordinates, a 4×4 camera matrix and positive viewport size are required.')
    clip=np.column_stack((p,np.ones(len(p))))@m.T
    valid=clip[:,3]>np.finfo(float).tiny
    ndc=np.zeros((len(p),3));np.divide(clip[:,:3],clip[:,3,None],out=ndc,where=valid[:,None])
    valid&=(ndc[:,2]>=-1)&(ndc[:,2]<=1)
    return np.column_stack(((ndc[:,0]+1)*width/2,(1-ndc[:,1])*height/2)),valid


def points_in_polygon(points,polygon):
    p=np.asarray(points,float);q=np.asarray(polygon,float)
    if p.ndim!=2 or p.shape[1]!=2 or not np.isfinite(p).all() or q.ndim!=2 or q.shape[1]!=2 or len(q)<3 or not np.isfinite(q).all():
        raise ValueError('A region needs at least three finite screen points.')
    if not len(p):return np.zeros(0,bool)
    inside=np.zeros(len(p),bool);boundary=np.zeros(len(p),bool)
    scale=max(np.ptp(q,axis=0).max(),1.);tolerance=1e-10*scale
    for a,b in zip(q,np.roll(q,-1,axis=0)):
        edge=b-a;den=np.dot(edge,edge)
        if den==0:continue
        t=np.clip((p-a)@edge/den,0,1);boundary|=np.linalg.norm(p-(a+t[:,None]*edge),axis=1)<=tolerance
        if edge[1]!=0:
            crosses=(a[1]>p[:,1])!=(b[1]>p[:,1]);x=a[0]+(p[:,1]-a[1])*edge[0]/edge[1]
            inside^=crosses&(p[:,0]<x)
    return inside|boundary


def circle_polygon(centre,radius,segments=96):
    if not np.isfinite(radius) or radius<=0:raise ValueError('A circle needs a positive radius.')
    centre=np.asarray(centre,float)
    if centre.shape!=(2,) or not np.isfinite(centre).all() or type(segments) is not int or segments<3:
        raise ValueError('A circle needs a finite screen centre and at least three segments.')
    theta=np.linspace(0,2*np.pi,segments,endpoint=False)
    return centre+radius*np.column_stack((np.cos(theta),np.sin(theta)))


def _segments_inside(a,b,polygon):
    """Check intervals split by boundary intersections, including concave lassos."""
    q=np.asarray(polygon,float);other=np.roll(q,-1,axis=0)-q
    result=np.ones(len(a),bool)
    # Bound temporary edge × lasso storage without limiting mesh/region size.
    batch=max(1,65536//(len(q)+2))
    def cross(u,v):return u[...,0]*v[...,1]-u[...,1]*v[...,0]
    for start in range(0,len(a),batch):
        stop=min(start+batch,len(a));origin=a[start:stop];edge=b[start:stop]-origin
        delta=q[None,:,:]-origin[:,None,:]
        denominator=cross(edge[:,None,:],other[None,:,:]);usable=np.abs(denominator)>1e-14
        t=np.zeros_like(denominator);u=np.zeros_like(denominator)
        np.divide(cross(delta,other[None,:,:]),denominator,out=t,where=usable)
        np.divide(cross(delta,edge[:,None,:]),denominator,out=u,where=usable)
        cuts=np.where(usable&(t>0)&(t<1)&(u>=0)&(u<=1),t,np.inf)
        cuts=np.sort(np.column_stack((np.zeros(len(origin)),np.ones(len(origin)),cuts)),axis=1)
        left,right=cuts[:,:-1],cuts[:,1:];active=np.isfinite(right)&(right>left)
        rows,cols=np.nonzero(active);mid=(left[rows,cols]+right[rows,cols])*.5
        samples=origin[rows]+mid[:,None]*edge[rows]
        outside=~points_in_polygon(samples,q)
        result[start+rows[outside]]=False
    return result


def select_region(points,cells,polygon,*,criterion='centroid',valid=None,centres=None,centre_valid=None):
    """Return node mask and element mask; boundary points count as inside."""
    p=np.asarray(points,float);inside=points_in_polygon(p,polygon)
    valid=np.ones(len(p),bool) if valid is None else np.asarray(valid,bool)
    if valid.shape!=(len(p),):raise ValueError('Invalid projected-point visibility mask.')
    inside&=valid
    if criterion not in ('centroid','inside','touching'):raise ValueError('Choose centroid, inside or touching selection.')
    if len(cells)==0:return inside,np.zeros(0,bool)
    sizes=np.asarray([len(c) for c in cells],int)
    if np.any(sizes<1):raise ValueError('An element requires connectivity.')
    arrays=[np.asarray(c) for c in cells]
    if any(c.ndim!=1 or c.dtype.kind not in 'iu' for c in arrays):raise ValueError('Element connectivity must contain integer indices.')
    ids=np.concatenate(arrays).astype(np.int64);offsets=np.r_[0,np.cumsum(sizes)[:-1]]
    if ids.min()<0 or ids.max()>=len(p):raise ValueError('Element connectivity is out of range.')
    if criterion=='centroid':
        if centres is None:
            centres=np.add.reduceat(p[ids],offsets,axis=0)/sizes[:,None]
            centre_valid=np.logical_and.reduceat(valid[ids],offsets)
        else:
            centres=np.asarray(centres,float);centre_valid=np.asarray(centre_valid,bool)
            if centres.shape!=(len(cells),2) or centre_valid.shape!=(len(cells),):raise ValueError('Projected element centres must match connectivity.')
        chosen=points_in_polygon(centres,polygon)&centre_valid
    elif criterion=='inside':
        chosen=np.logical_and.reduceat(inside[ids],offsets)
        owners=np.repeat(np.arange(len(cells)),sizes)
        selected_edges=chosen[owners]
        ends=np.concatenate([np.roll(c,-1) for c in cells])
        edge_inside=np.ones(len(ids),bool)
        edge_inside[selected_edges]=_segments_inside(p[ids[selected_edges]],p[ends[selected_edges]],polygon)
        chosen&=np.logical_and.reduceat(edge_inside,offsets)
    elif criterion=='touching':
        chosen=np.logical_or.reduceat(inside[ids],offsets)
        # Test projected element segments against region segments. Each row is
        # processed in vectorized edge batches; there is no entity-count cap.
        ends=np.concatenate([np.roll(c,-1) for c in cells]);a=p[ids];b=p[ends];edge=b-a
        hit=np.zeros(len(ids),bool)
        def cross(u,v):return u[...,0]*v[...,1]-u[...,1]*v[...,0]
        q=np.asarray(polygon,float)
        for c,d in zip(q,np.roll(q,-1,axis=0)):
            other=d-c;den=cross(edge,other);usable=np.abs(den)>1e-12
            delta=c-a;t=np.zeros(len(a));u=np.zeros(len(a))
            np.divide(cross(delta,other),den,out=t,where=usable);np.divide(cross(delta,edge),den,out=u,where=usable)
            hit|=usable&(t>=0)&(t<=1)&(u>=0)&(u<=1)&valid[ids]&valid[ends]
        chosen|=np.logical_or.reduceat(hit,offsets)
        # A region entirely inside a projected shell still touches that shell.
        for index,cell in enumerate(cells):
            if not chosen[index] and len(cell)>=3 and np.all(valid[np.asarray(cell)]):
                chosen[index]=bool(points_in_polygon(q[:1],p[np.asarray(cell)]).any())
    return inside,chosen


def projected_region(points,cells,polygon,matrix,width,height,*,criterion='centroid'):
    """Select projected faces/lines, clipping at the camera near/far planes.

    The centre criterion projects the world-space arithmetic centre. For
    solid intersection tests callers pass the displayed boundary faces and
    combine their results by source element identity.
    """
    p=np.asarray(points,float);m=np.asarray(matrix,float)
    screen,valid=screen_points(p,m,width,height)
    centres=None;centre_valid=None
    if criterion=='centroid' and len(cells):
        # Validate connectivity before indexing the world-space coordinates.
        select_region(screen,cells,polygon,criterion='centroid',valid=valid)
        sizes=np.asarray([len(c) for c in cells],int)
        ids=np.concatenate(cells);starts=np.r_[0,np.cumsum(sizes)[:-1]]
        world=np.add.reduceat(p[ids],starts,axis=0)/sizes[:,None]
        centres,centre_valid=screen_points(world,m,width,height)
    nodes,chosen=select_region(screen,cells,polygon,criterion=criterion,valid=valid,centres=centres,centre_valid=centre_valid)
    if criterion!='touching':return nodes,chosen
    clip=np.column_stack((p,np.ones(len(p))))@m.T
    planes=(np.array([0,0,1,1.]),np.array([0,0,-1,1.]),np.array([0,0,0,1.]))
    for index,cell in enumerate(cells):
        ids=np.asarray(cell,dtype=np.int64)
        if chosen[index] or np.all(valid[ids]):continue
        vertices=clip[ids]
        for plane in planes:
            if not len(vertices):break
            distance=vertices@plane
            if np.all(distance>=0):continue
            if np.all(distance<0):vertices=np.empty((0,4));break
            result=[]
            for i,b in enumerate(vertices):
                a=vertices[i-1];da=distance[i-1];db=distance[i]
                if (da>=0)!=(db>=0):result.append(a+(b-a)*(da/(da-db)))
                if db>=0:result.append(b)
            vertices=np.asarray(result).reshape(-1,4)
        vertices=vertices[vertices[:,3]>np.finfo(float).tiny]
        if not len(vertices):continue
        ndc=vertices[:,:2]/vertices[:,3,None]
        projected=np.column_stack(((ndc[:,0]+1)*width/2,(1-ndc[:,1])*height/2))
        chosen[index]=select_region(projected,[np.arange(len(projected))],polygon,criterion='touching')[1][0]
    return nodes,chosen


def grow_shells(points,cells,seeds,*,angle=35.,by_part=False,parts=None,one_ring=False):
    """Grow through shared edges with an explicit normal-angle criterion."""
    p=np.asarray(points,float);seeds=list(dict.fromkeys(seeds))
    if not np.isfinite(angle) or not 0<=angle<=89:raise ValueError('Smooth-face angle must lie in 0..89 degrees.')
    if any(type(i) is not int or not 0<=i<len(cells) for i in seeds):raise ValueError('An element seed is missing.')
    if parts is not None and len(parts)!=len(cells):raise ValueError('Part tags do not match the mesh.')
    edges=defaultdict(list);normals={}
    for index,cell in enumerate(cells):
        if len(cell) not in (3,4):continue
        q=p[list(cell)];n=np.cross(q[1]-q[0],q[2]-q[0]);length=np.linalg.norm(n)
        if length==0:continue
        normals[index]=n/length
        for a,b in zip(cell,(*cell[1:],cell[0])):edges[tuple(sorted((a,b)))].append(index)
    if by_part:
        if parts is None:raise ValueError('Part selection requires ownership tags.')
        chosen={parts[i] for i in seeds};return [i for i,part in enumerate(parts) if part in chosen]
    result=set(seeds);queue=deque(seeds);threshold=np.cos(np.deg2rad(angle))
    while queue:
        i=queue.popleft()
        if i not in normals:continue
        for a,b in zip(cells[i],(*cells[i][1:],cells[i][0])):
            for j in edges[tuple(sorted((a,b)))]:
                if j in result or (parts is not None and parts[i]!=parts[j]):continue
                if np.dot(normals[i],normals[j])<threshold-1e-12:continue
                result.add(j)
                if not one_ring:queue.append(j)
    return sorted(result)
