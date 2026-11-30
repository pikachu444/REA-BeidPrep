"""Explicit CAD-body/part mapping, inner-wire discovery and local rim matching."""
from __future__ import annotations
from dataclasses import dataclass,asdict
from pathlib import Path
import hashlib,json
import numpy as np
from ..sph.units import LENGTH
from .geometry import Hole,fit_loop,classify_diameter

@dataclass(frozen=True)
class BodyMapping:
    body_id:str
    shape_path:str
    shape_sha256:str
    native_part_id:int
    length_unit:str='mm'
    face_ids:tuple|None=None
    @classmethod
    def create(cls,path,part_id,*,body_id=None,length_unit='mm',face_ids=None):
        path=Path(path).resolve()
        if length_unit not in LENGTH:raise ValueError('Unknown CAD coordinate unit')
        if isinstance(part_id,bool) or not str(part_id).isdigit() or int(part_id)<=0:raise ValueError('A positive integer native part ID is required')
        if face_ids is not None and any(type(i) is not int or i<0 for i in face_ids):raise ValueError('CAD face indices must be nonnegative integers')
        return cls(body_id or path.stem,str(path),hashlib.sha256(path.read_bytes()).hexdigest(),int(part_id),length_unit,tuple(face_ids) if face_ids is not None else None)
    def validate(self):
        if not isinstance(self.body_id,str) or not self.body_id:raise ValueError('A CAD body ID is required')
        if type(self.native_part_id) is not int or self.native_part_id<1:raise ValueError('A positive integer native part ID is required')
        if self.face_ids is not None and any(type(i) is not int or i<0 for i in self.face_ids):raise ValueError('CAD face indices must be nonnegative integers')
        if hashlib.sha256(Path(self.shape_path).read_bytes()).hexdigest()!=self.shape_sha256:raise ValueError(f'CAD source changed: {self.body_id}')
        if self.length_unit not in LENGTH:raise ValueError('Unknown CAD coordinate unit')


def save_mappings(path,mappings):
    from ..sph.export import _atomic_text
    return _atomic_text(path,json.dumps({'version':1,'bodies':[asdict(m) for m in mappings]},indent=2)+'\n')


def load_mappings(path):
    data=json.loads(Path(path).read_text())
    if data.get('version')!=1:raise ValueError('Unsupported CAD mapping version')
    result=[BodyMapping(**row) for row in data['bodies']]
    for mapping in result:mapping.validate()
    return result


def _backend():
    try:
        from OCP.STEPControl import STEPControl_Reader
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.BRep import BRep_Builder
        from OCP.TopoDS import TopoDS,TopoDS_Shape
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopAbs import TopAbs_FACE,TopAbs_WIRE,TopAbs_REVERSED
        from OCP.BRepTools import BRepTools,BRepTools_WireExplorer
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        return locals()|{'face':TopoDS.Face_s,'wire':TopoDS.Wire_s,'read':BRepTools.Read_s,'outer':BRepTools.OuterWire_s,'area':BRepGProp.SurfaceProperties_s}
    except ImportError:
        from OCC.Core.STEPControl import STEPControl_Reader
        from OCC.Core.IFSelect import IFSelect_RetDone
        from OCC.Core.BRep import BRep_Builder
        from OCC.Core.TopoDS import topods,TopoDS_Shape
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_FACE,TopAbs_WIRE,TopAbs_REVERSED
        from OCC.Core.BRepTools import breptools,BRepTools_WireExplorer
        from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
        from OCC.Core.BRepGProp import brepgprop
        from OCC.Core.GProp import GProp_GProps
        return locals()|{'face':topods.Face,'wire':topods.Wire,'read':breptools.Read,'outer':breptools.OuterWire,'area':brepgprop.SurfaceProperties}


def _shape(path,b):
    if Path(path).suffix.lower() in ('.step','.stp'):
        reader=b['STEPControl_Reader']()
        if reader.ReadFile(path)!=b['IFSelect_RetDone']:raise ValueError('STEP transfer failed')
        reader.TransferRoots();return reader.OneShape()
    shape=b['TopoDS_Shape']()
    if not b['read'](shape,path,b['BRep_Builder']()):raise ValueError('BREP read failed')
    return shape


def _wire_points(wire,face,b):
    explorer=b['BRepTools_WireExplorer'](wire,face);points=[]
    while explorer.More():
        edge=explorer.Current();curve=b['BRepAdaptor_Curve'](edge)
        parameters=np.linspace(curve.FirstParameter(),curve.LastParameter(),65)
        if edge.Orientation()==b['TopAbs_REVERSED']:parameters=parameters[::-1]
        for t in parameters[:-1]:
            p=curve.Value(float(t));points.append((p.X(),p.Y(),p.Z()))
        explorer.Next()
    p=np.asarray(points,float)
    if len(p)<3:return p
    keep=np.linalg.norm(p-np.roll(p,1,axis=0),axis=1)>1e-10
    return p[keep]


def rim_nodes(points,node_ids,wire_points,tolerance):
    if tolerance<=0:raise ValueError('Rim tolerance must be positive')
    xyz=np.asarray(points,float);wire=np.asarray(wire_points,float);segments=np.roll(wire,-1,axis=0)-wire
    length2=np.sum(segments*segments,axis=1)
    if not len(wire) or np.any(length2<=0):raise ValueError('Degenerate CAD rim')
    selected=[]
    for offset in range(0,len(xyz),512):
        q=xyz[offset:offset+512,None,:]-wire
        t=np.clip(np.einsum('ijk,jk->ij',q,segments)/length2,0,1)
        distance=np.sqrt(np.sum((q-t[:,:,None]*segments)**2,axis=2)).min(axis=1)
        selected.extend(int(node_ids[offset+j]) for j in np.flatnonzero(distance<=tolerance))
    return tuple(selected)


def discover_cad_holes(mappings,view,*,model_length_unit='mm',rim_tolerance_mm=.1,diameter_range=(2.,30.),circularity=.3,max_area_ratio=15.,check_cancelled=None):
    b=_backend();coordinates=dict(zip(view['node_ids'],view['points']));part_nodes={}
    for cell in view['cells']:
        if len(cell['nodes'])>=3:part_nodes.setdefault(cell.get('part_id'),set()).update(cell['nodes'])
    model_scale=LENGTH[model_length_unit]*1000;holes=[]
    for mapping in mappings:
        mapping.validate();scale=LENGTH[mapping.length_unit]*1000;shape=_shape(mapping.shape_path,b)
        ids=sorted(part_nodes.get(mapping.native_part_id,()));points=np.asarray([coordinates[n] for n in ids],float).reshape(-1,3)*model_scale
        explorer=b['TopExp_Explorer'](shape,b['TopAbs_FACE']);index=0
        while explorer.More():
            if check_cancelled:check_cancelled()
            face=b['face'](explorer.Current());selected=mapping.face_ids is None or index in mapping.face_ids
            if selected:
                props=b['GProp_GProps']();b['area'](face,props);area=float(props.Mass())*scale**2
                outer=b['outer'](face);wires=b['TopExp_Explorer'](face,b['TopAbs_WIRE'])
                while wires.More():
                    wire=b['wire'](wires.Current());wires.Next()
                    if wire.IsSame(outer):continue
                    p=_wire_points(wire,face,b)*scale
                    try:center,axis,inner,radius,hole_area=fit_loop(p)
                    except ValueError:continue
                    if not diameter_range[0]<=2*inner<=diameter_range[1] or inner/radius<circularity or area/max(hole_area,1e-30)>max_area_ratio:continue
                    matched=rim_nodes(points,ids,p,rim_tolerance_mm) if ids else ()
                    holes.append(Hole(mapping.body_id,index,tuple(center),tuple(axis),inner,radius,classify_diameter(2*inner),len(matched)>=3,matched,mapping.native_part_id))
            index+=1;explorer.Next()
    return holes
