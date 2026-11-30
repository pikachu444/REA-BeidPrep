"""Clip medial cylinders against physical material, preserving actual openings."""
from __future__ import annotations


def has_nonrectangular_trims(face):
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools,BRepTools_WireExplorer
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopAbs import TopAbs_WIRE
    from OCC.Core.TopoDS import topods
    from OCC.Core.Geom2dAdaptor import Geom2dAdaptor_Curve
    from OCC.Core.GeomAbs import GeomAbs_Line
    wires=[];explorer=TopExp_Explorer(face,TopAbs_WIRE)
    while explorer.More():wires.append(topods.Wire(explorer.Current()));explorer.Next()
    if len(wires)!=1:return True
    count=0;edges=BRepTools_WireExplorer(wires[0],face)
    while edges.More():
        edge=topods.Edge(edges.Current());edges.Next();count+=1
        curve,first,last=BRep_Tool.CurveOnSurface(edge,face)
        if curve is None or Geom2dAdaptor_Curve(curve).GetType()!=GeomAbs_Line:return True
        p=curve.Value(first);q=curve.Value(last)
        if abs(p.X()-q.X())>1e-9 and abs(p.Y()-q.Y())>1e-9:return True
    return count!=4



def clip_cylinder_to_solid(face,solid):
    """Retain only the exact part of a medial cylinder inside the source solid.

    Projecting one skin's trim loops would also project the notches where an
    attached rib occupies material, incorrectly disconnecting that rib. Boolean
    intersection distinguishes such attachments from actual through openings.
    """
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from .midsurface import _faces
    if solid is None:raise ValueError('Trimmed cylindrical construction requires the source solid')
    operation=BRepAlgoAPI_Common(face,solid);operation.SetRunParallel(False);operation.Build()
    if not operation.IsDone():raise ValueError('Cylindrical medial face could not be trimmed against source material')
    shape=operation.Shape()
    if shape.IsNull():raise ValueError('Cylindrical trim intersection returned no shape')
    if not BRepCheck_Analyzer(shape).IsValid():raise ValueError('Cylindrical trim intersection produced invalid topology')
    return _faces(shape)
