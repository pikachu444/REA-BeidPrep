"""Stable cursor constraints and averaged incident-face normals."""
import numpy as np


def unit(value):
    v=np.asarray(value,dtype=float)
    norm=float(np.linalg.norm(v))
    if v.shape!=(3,) or not np.isfinite(norm) or norm<=1e-12:
        raise ValueError("A finite nonzero direction is required.")
    return v/norm


def node_normals(points,elements):
    accumulated={}
    cells=elements.values() if isinstance(elements,dict) else elements
    for cell in cells:
        nodes=tuple(dict.fromkeys(cell))
        if len(nodes) not in (3,4) or any(n not in points for n in nodes):continue
        a,b,c=(np.asarray(points[n],dtype=float) for n in nodes[:3])
        normal=np.cross(b-a,c-a);magnitude=np.linalg.norm(normal)
        if magnitude<=1e-12:continue
        normal/=magnitude
        for node in nodes:
            accumulated[node]=accumulated.get(node,np.zeros(3))+normal
    return {n:v/np.linalg.norm(v) for n,v in accumulated.items() if np.linalg.norm(v)>1e-12}


def selection_plane(points,elements,seeds,view_normal):
    selected=set(seeds)
    neighbours=[cell for cell in elements if selected.intersection(cell)]
    normals=node_normals(points,neighbours)
    combined=sum((normals.get(n,np.zeros(3)) for n in seeds),np.zeros(3))
    if np.linalg.norm(combined)<1e-9:
        return unit(view_normal),True
    return unit(combined),False


def ray_plane(start,end,origin,normal,*,minimum_component=.1):
    direction=unit(np.asarray(end)-np.asarray(start));normal=unit(normal)
    denominator=float(np.dot(direction,normal))
    if abs(denominator)<minimum_component:
        return None
    distance=float(np.dot(np.asarray(origin)-np.asarray(start),normal))/denominator
    return np.asarray(start,dtype=float)+distance*direction


def ray_axis_parameter(start,end,origin,axis,*,minimum_component=.1):
    direction=unit(np.asarray(end)-np.asarray(start));axis=unit(axis)
    cosine=float(np.dot(axis,direction));denominator=1-cosine*cosine
    if denominator<minimum_component**2:return None
    offset=np.asarray(start)-np.asarray(origin)
    return float((np.dot(axis,offset)-cosine*np.dot(direction,offset))/denominator)
