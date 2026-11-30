"""Triangulate a closed STEP/BREP shape for particle containment."""
from pathlib import Path
import numpy as np
from .geometry import positive,surface_check,fill_closed


def load_cad_surface(path,deflection):
    positive(deflection,'Tessellation deflection')
    # OCP and pythonocc expose the same Open CASCADE topology; load only on use.
    try:
        from OCP.STEPControl import STEPControl_Reader
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopAbs import TopAbs_FACE,TopAbs_REVERSED
        from OCP.TopoDS import TopoDS,TopoDS_Shape
        from OCP.BRep import BRep_Tool,BRep_Builder
        from OCP.BRepTools import BRepTools
        from OCP.TopLoc import TopLoc_Location
        cast=TopoDS.Face_s;triangulate=BRep_Tool.Triangulation_s;read=BRepTools.Read_s
    except ImportError:
        from OCC.Core.STEPControl import STEPControl_Reader
        from OCC.Core.IFSelect import IFSelect_RetDone
        from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_FACE,TopAbs_REVERSED
        from OCC.Core.TopoDS import topods,TopoDS_Shape
        from OCC.Core.BRep import BRep_Tool,BRep_Builder
        from OCC.Core.BRepTools import breptools
        from OCC.Core.TopLoc import TopLoc_Location
        cast=topods.Face;triangulate=BRep_Tool.Triangulation;read=breptools.Read
    path=Path(path)
    if path.suffix.lower() in ('.step','.stp'):
        reader=STEPControl_Reader()
        if reader.ReadFile(str(path))!=IFSelect_RetDone:raise ValueError('STEP read failed')
        reader.TransferRoots();shape=reader.OneShape()
    elif path.suffix.lower() in ('.brep','.brp'):
        shape=TopoDS_Shape()
        if not read(shape,str(path),BRep_Builder()):raise ValueError('BREP read failed')
    else:raise ValueError('Select a STEP or BREP file')
    mesh=BRepMesh_IncrementalMesh(shape,float(deflection),False,.25,True);mesh.Perform()
    if not mesh.IsDone():raise ValueError('CAD tessellation failed')
    explorer=TopExp_Explorer(shape,TopAbs_FACE);faces=[]
    while explorer.More():
        face=cast(explorer.Current());location=TopLoc_Location();tri=triangulate(face,location)
        if tri is None:raise ValueError('CAD face has no tessellation')
        transform=location.Transformation()
        xyz=np.array([[p.X(),p.Y(),p.Z()] for i in range(1,tri.NbNodes()+1) for p in [tri.Node(i).Transformed(transform)]])
        ids=np.array([tri.Triangle(i).Get() for i in range(1,tri.NbTriangles()+1)],dtype=int)-1
        if face.Orientation()==TopAbs_REVERSED:ids=ids[:,[0,2,1]]
        faces.extend(xyz[ids]);explorer.Next()
    result=np.asarray(faces,float).reshape(-1,3,3);check=surface_check(result)
    if not check.closed:raise ValueError('CAD tessellation is not closed: '+check.message)
    return result


def fill_cad(path,spacing,packing='cubic',fraction=1.,direction=(0,0,1),deflection=None):
    surface=load_cad_surface(path,spacing/5 if deflection is None else deflection)
    return fill_closed(surface,spacing,packing,fraction,direction)
