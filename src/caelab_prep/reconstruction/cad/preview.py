"""Native OCCT display tessellation. These triangles are not an analysis mesh."""
from __future__ import annotations

from pathlib import Path
import numpy as np


def write_preview(shape,path,face_properties=None,relative_deflection=.001,angular_deflection=.25,*,linear_deflection=None,thickness_field=None):
    from .midsurface import _faces
    from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.TopLoc import TopLoc_Location
    from OCC.Core.TopAbs import TopAbs_REVERSED
    from OCC.Core.Bnd import Bnd_Box
    from OCC.Core.BRepBndLib import brepbndlib
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Copy
    import math
    original_faces=_faces(shape)
    shape=BRepBuilderAPI_Copy(shape,True,False).Shape()
    box=Bnd_Box();brepbndlib.Add(shape,box)
    if box.IsVoid():raise ValueError("Empty CAD geometry has no display bounds")
    bounds=box.Get()
    diagonal=float(np.linalg.norm(np.array(bounds[3:])-np.array(bounds[:3])))
    deflection=max(diagonal*relative_deflection,1e-6) if linear_deflection is None else float(linear_deflection)
    if not math.isfinite(deflection) or deflection<=0:raise ValueError("Display deflection must be positive")
    if not math.isfinite(angular_deflection) or angular_deflection<=0:raise ValueError("Angular deflection must be positive")
    mesher=BRepMesh_IncrementalMesh(shape,deflection,False,angular_deflection,False)
    if not mesher.IsDone():raise RuntimeError('OCCT display tessellation failed')
    positions=[];triangles=[];face_ids=[];thickness=[];missing=[]
    for i,face in enumerate(_faces(shape)):
        location=TopLoc_Location();triangulation=BRep_Tool.Triangulation(face,location)
        if triangulation is None or triangulation.NbNodes()==0:
            missing.append(i);continue
        transform=location.Transformation();offset=len(positions)
        for j in range(1,triangulation.NbNodes()+1):
            p=triangulation.Node(j).Transformed(transform);positions.append((p.X(),p.Y(),p.Z()))
        value=float('nan')
        if face_properties is not None:
            matching=next((item for item in face_properties if item.get('index')==i),None) if face_properties and isinstance(face_properties[0],dict) else next((item for item in face_properties if item.shape.IsSame(original_faces[i])),None)
            if matching is not None:value=float(matching['thickness'] if isinstance(matching,dict) else matching.thickness)
        for j in range(1,triangulation.NbTriangles()+1):
            a,b,c=triangulation.Triangle(j).Get()
            if face.Orientation()==TopAbs_REVERSED:b,c=c,b
            triangles.append((offset+a-1,offset+b-1,offset+c-1));face_ids.append(i);thickness.append(value)
    if not triangles:raise ValueError('shape has no display triangles')
    variable_faces={record['face_id'] for record in (thickness_field or {}).get('faces',[])}
    if thickness_field and thickness_field.get('state')!='current':variable_faces=set(range(len(original_faces)))
    uncovered_thickness=0
    if variable_faces:
        from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
        from OCC.Core.BRepTools import breptools
        from OCC.Core.gp import gp_Pnt
        from .thickness import interpolate_field_uv
        coordinates=np.asarray(positions);cells=np.asarray(triangles);tags=np.asarray(face_ids)
        for face_id in variable_faces:
            selected=np.flatnonzero(tags==face_id)
            for index in selected:thickness[index]=float('nan')
            if thickness_field.get('state')!='current':uncovered_thickness+=len(selected);continue
            face=original_faces[face_id];support=BRep_Tool.Surface(face);bounds=breptools.UVBounds(face)
            uv=[];valid_indices=[]
            for index in selected:
                query=GeomAPI_ProjectPointOnSurf(gp_Pnt(*np.mean(coordinates[cells[index]],axis=0)),support,*bounds,1e-9)
                if not query.NbPoints():uncovered_thickness+=1;continue
                uv.append(query.LowerDistanceParameters());valid_indices.append(index)
            if uv:
                values=interpolate_field_uv(thickness_field,face_id,uv)
                for index,value in zip(valid_indices,values):thickness[index]=float(value)
                uncovered_thickness+=int(np.count_nonzero(~np.isfinite(values)))
    from .operations import subshapes
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopoDS import topods
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.GCPnts import GCPnts_QuasiUniformDeflection
    edge_positions=[];edge_segments=[];edge_ids=[];missing_edges=[]
    for edge_index,raw_edge in enumerate(subshapes(shape,TopAbs_EDGE)):
        edge=topods.Edge(raw_edge)
        if BRep_Tool.Degenerated(edge):continue
        try:
            curve=BRepAdaptor_Curve(edge);sample=GCPnts_QuasiUniformDeflection(curve,deflection)
            if not sample.IsDone() or sample.NbPoints()<2:raise ValueError('Edge discretization failed')
            offset=len(edge_positions)
            for index in range(1,sample.NbPoints()+1):edge_positions.append(sample.Value(index).Coord())
            for index in range(sample.NbPoints()-1):edge_segments.append((offset+index,offset+index+1));edge_ids.append(edge_index)
        except Exception:missing_edges.append(edge_index)
    target=Path(path);target.parent.mkdir(parents=True,exist_ok=True);temporary=target.with_suffix(target.suffix+'.pending')
    try:
        with temporary.open('wb') as stream:
            np.savez_compressed(stream,positions=np.asarray(positions,dtype=np.float64),triangles=np.asarray(triangles,dtype=np.int64),
                                face_ids=np.asarray(face_ids,dtype=np.int32),thickness=np.asarray(thickness,dtype=np.float64),
                                edge_positions=np.asarray(edge_positions,dtype=np.float64).reshape(-1,3),edge_segments=np.asarray(edge_segments,dtype=np.int64).reshape(-1,2),edge_ids=np.asarray(edge_ids,dtype=np.int32),
                                display_only=np.asarray(True),linear_deflection=np.asarray(deflection),angular_deflection=np.asarray(angular_deflection))
        temporary.replace(target)
    finally:
        if temporary.exists():temporary.unlink()
    return {'file':target.name,'format':'npz','display_only':True,'purpose':'CAD visualization; not an analysis mesh',
            'vertex_count':len(positions),'triangle_count':len(triangles),'missing_face_ids':missing,'edge_segment_count':len(edge_segments),'missing_edge_ids':missing_edges,
            'linear_deflection':deflection,'angular_deflection':angular_deflection,
            'spatial_thickness_faces':sorted(variable_faces),'uncovered_thickness_triangles':uncovered_thickness,
            'arrays':{'positions':'N x 3 float64, original model coordinates','triangles':'M x 3 int64, zero-based indices, oriented face normals',
                      'edge_positions':'E x 3 float64, native CAD curve display samples','edge_segments':'L x 2 int64','edge_ids':'L int32, exact source topology edge index',
                      'face_ids':'M int32, zero-based source face index','thickness':'M float64, NaN when no property is assigned'}}
