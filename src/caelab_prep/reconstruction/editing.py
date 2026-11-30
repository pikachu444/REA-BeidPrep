"""Exact geometric coordinate operations and native node creation."""
from __future__ import annotations
import numpy as np
from ..cae_core import PrepError
from ..radioss.modeling import real,integer
from .drag_geometry import unit
from .morph_gesture import SessionMorph
from .adoption import NativeIdAllocator,append_generated_cards


def _points(values):
    p=np.asarray(values,dtype=float)
    if p.ndim!=2 or p.shape[1]!=3 or not np.isfinite(p).all():
        raise ValueError("Expected finite Nx3 coordinates.")
    return p


def project_line(points,a,b):
    p=_points(points);origin=np.asarray(a,dtype=float);direction=unit(np.asarray(b)-origin)
    return origin+((p-origin)@direction)[:,None]*direction


def project_plane(points,origin,normal):
    p=_points(points);n=unit(normal)
    return p-((p-np.asarray(origin))@n)[:,None]*n


def rotate(points,origin,axis,angle_degrees):
    p=_points(points)-np.asarray(origin,dtype=float);n=unit(axis)
    angle=np.radians(float(angle_degrees))
    if not np.isfinite(angle):raise ValueError("A finite angle is required.")
    return np.asarray(origin)+p*np.cos(angle)+np.cross(n,p)*np.sin(angle)+(p@n)[:,None]*n*(1-np.cos(angle))


def reflect(points,origin,normal):
    p=_points(points)
    return 2*project_plane(p,origin,normal)-p


def scale(points,origin,factors):
    f=np.asarray(factors,dtype=float)
    if f.shape!=(3,) or not np.isfinite(f).all():raise ValueError("Three finite scale factors are required.")
    return np.asarray(origin)+( _points(points)-np.asarray(origin))*f


def circle_center(a,b,c):
    a,b,c=np.asarray([a,b,c],dtype=float)
    u,v=b-a,c-a;n=np.cross(u,v);denominator=2*float(n@n)
    if denominator<=np.finfo(float).eps*max(float(u@u)*float(v@v),np.finfo(float).tiny):
        raise ValueError("Three non-collinear points are required.")
    return a+((u@u)*np.cross(v,n)+(v@v)*np.cross(n,u))/denominator


def intermediate_nodes(a,b,count):
    if type(count) is not int or count<1:raise ValueError("A positive intermediate node count is required.")
    return np.linspace(np.asarray(a,dtype=float),np.asarray(b,dtype=float),count+2)[1:-1]


def best_fit_plane(points):
    p=_points(points)
    if len(p)<3:raise ValueError("At least three points are required.")
    centre=p.mean(axis=0);_,singular,vh=np.linalg.svd(p-centre,full_matrices=False)
    if singular[1]<=1e-12*max(singular[0],1e-12):raise ValueError("The reference points are collinear.")
    return centre,vh[-1]


def create_nodes(session,points,*,expected_revision=None):
    p=_points(points)
    if not len(p):raise ValueError("At least one node is required.")
    with session._lock:
        session._check_model_edit(expected_revision,None)
        identifiers=NativeIdAllocator(session).reserve("NODE",len(p))
        text="/NODE\n"+"".join(integer(n)+"".join(real(float(x)) for x in xyz)+"\n" for n,xyz in zip(identifiers,p))
        return {**append_generated_cards(session,[text],label="Create nodes",expected_revision=session.document.revision),"node_ids":identifiers}


class CoordinateEdit:
    """One baseline, any number of previews, one atomic commit or cancellation."""
    def __init__(self,session,node_ids):
        self.service=SessionMorph(session)
        self.gesture=self.service.begin(list(node_ids),rings=1)
        self.ids=self.gesture.seeds
        self.base=np.asarray([self.gesture.points[n] for n in self.ids],dtype=float)
        self.positions=dict(self.gesture.points)

    def preview(self,operation,**parameters):
        if operation=="translate":value=self.base+np.asarray(parameters["delta"],dtype=float)
        elif operation=="line":value=project_line(self.base,parameters["a"],parameters["b"])
        elif operation=="plane":value=project_plane(self.base,parameters["origin"],parameters["normal"])
        elif operation=="rotate":value=rotate(self.base,**parameters)
        elif operation=="reflect":value=reflect(self.base,**parameters)
        elif operation=="scale":value=scale(self.base,**parameters)
        elif operation=="absolute":value=_points(parameters["positions"])
        else:raise ValueError("Unknown coordinate operation.")
        value=_points(value)
        if value.shape!=self.base.shape:raise ValueError("The preview must contain one coordinate per selected node.")
        self.positions={n:tuple(map(float,p)) for n,p in zip(self.ids,value)}
        return self.positions

    def commit(self):return self.service.commit_positions(self.gesture,self.positions,label="Transform nodes")
    def cancel(self):self.gesture.cancel()
