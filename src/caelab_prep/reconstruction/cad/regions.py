"""Display-only review regions; disconnected surfaces are candidates for review."""
from __future__ import annotations
from pathlib import Path
from .operations import subshapes,compound,topology_report
from .preview import write_preview


def write_region_previews(source,output,regions,folder,prefix):
    from OCC.Core.TopAbs import TopAbs_FACE,TopAbs_EDGE
    from OCC.Core.BRepGProp import brepgprop
    from OCC.Core.GProp import GProp_GProps
    regions=[{**row,'kind':row.get('kind','left_out')} for row in regions];source_faces=subshapes(source,TopAbs_FACE);shapes=[]
    for index,region in enumerate(regions):
        selected=[source_faces[i] for i in region.get('source_faces',[]) if 0<=i<len(source_faces)]
        if selected:shapes.append((index,compound(selected)))
    faces=subshapes(output,TopAbs_FACE);edges=[subshapes(face,TopAbs_EDGE) for face in faces];remaining=set(range(len(faces)));components=[]
    owners={}
    for index,values in enumerate(edges):
        for edge in values:owners.setdefault(edge.HashCode(2147483647),[]).append((index,edge))
    neighbors=[set() for _ in faces]
    for values in owners.values():
        for left,a in values:
            for right,b in values:
                if left!=right and a.IsSame(b):neighbors[left].add(right)
    while remaining:
        start=remaining.pop();component={start};todo=[start]
        while todo:
            for neighbor in neighbors[todo.pop()]&remaining:remaining.remove(neighbor);component.add(neighbor);todo.append(neighbor)
        components.append(component)
    if len(components)>1:
        for component in components:
            shape=compound([faces[i] for i in sorted(component)]);mass=GProp_GProps();brepgprop.SurfaceProperties(shape,mass);p=mass.CentreOfMass()
            index=len(regions);regions.append({'kind':'not_joined','source_faces':[],'output_faces':sorted(component),'reason':'Separate component by shared-edge topology; verify the intended junctions',
                'area_mm2':mass.Mass(),'location':[p.X(),p.Y(),p.Z()],'classification_verified':False});shapes.append((index,shape))
    previews=[]
    for index,shape in shapes:
        record=write_preview(shape,Path(folder)/f'{prefix}-region-{index:04d}.npz',linear_deflection=.2)
        previews.append({'region_index':index,'preview':record,'kind':regions[index]['kind']})
    return regions,previews
