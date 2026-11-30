"""CAD file boundary for the independent midsurface worker."""
from __future__ import annotations

from pathlib import Path


def read_shape(path):
    path=Path(path)
    suffix=path.suffix.lower()
    if not path.is_file():raise FileNotFoundError(path)
    if suffix in {'.step','.stp'}:
        from OCC.Core.STEPControl import STEPControl_Reader
        from OCC.Core.IFSelect import IFSelect_RetDone
        reader=STEPControl_Reader()
        if reader.ReadFile(str(path))!=IFSelect_RetDone:raise ValueError('STEP reader rejected input')
        if reader.TransferRoots()==0:raise ValueError('STEP input has no transferable roots')
        shape=reader.OneShape()
    elif suffix in {'.iges','.igs'}:
        from OCC.Core.IGESControl import IGESControl_Reader
        from OCC.Core.IFSelect import IFSelect_RetDone
        reader=IGESControl_Reader()
        if reader.ReadFile(str(path))!=IFSelect_RetDone:raise ValueError('IGES reader rejected input')
        if reader.TransferRoots()==0:raise ValueError('IGES input has no transferable roots')
        shape=reader.OneShape()
    elif suffix in {'.brep','.brp'}:
        from OCC.Core.BRep import BRep_Builder
        from OCC.Core.BRepTools import breptools
        from OCC.Core.TopoDS import TopoDS_Shape
        shape=TopoDS_Shape()
        if not breptools.Read(shape,str(path),BRep_Builder()):raise ValueError('BREP reader rejected input')
    else:raise ValueError('supported CAD input formats: STEP, IGES, BREP')
    if shape.IsNull():raise ValueError('CAD reader returned an empty shape')
    return shape


def unique_solids(shape):
    from OCC.Core.TopAbs import TopAbs_SOLID
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    result=[];iterator=TopExp_Explorer(shape,TopAbs_SOLID)
    while iterator.More():
        solid=topods.Solid(iterator.Current())
        if not any(solid.IsSame(old) for old in result):result.append(solid)
        iterator.Next()
    return result


def write_brep(shape,path):
    from OCC.Core.BRepTools import breptools
    target=Path(path);target.parent.mkdir(parents=True,exist_ok=True)
    temporary=target.with_suffix(target.suffix+'.pending')
    try:
        if not breptools.Write(shape,str(temporary)):raise OSError('BREP writer failed')
        temporary.replace(target)
    finally:
        if temporary.exists():temporary.unlink()
