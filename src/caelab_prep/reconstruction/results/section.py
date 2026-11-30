"""Fixed world-space half-space/slab sections of the displayed geometry."""
from dataclasses import dataclass
import numpy as np
from .contracts import ResultError, frozen_array
from .numeric import normalized_direction


@dataclass(frozen=True)
class Section:
    normal:tuple[float,float,float]
    position:float
    thickness:float|None=None
    flip:bool=False

    def planes(self):
        normal=np.asarray(self.normal,float)
        if normal.shape!=(3,):raise ResultError("SECTION","a finite nonzero section normal is required")
        normal=normalized_direction(normal)
        if normal is None:raise ResultError("SECTION","a finite nonzero section normal is required")
        if not np.isfinite(self.position):raise ResultError("SECTION","finite plane position required")
        if self.thickness is None:return ((normal*self.position,normal if self.flip else -normal),)
        if not np.isfinite(self.thickness) or self.thickness<0:raise ResultError("SECTION","slab thickness must be finite and nonnegative")
        # A slab is the intersection of inward half spaces. As in the original
        # section contract, Flip does not invert a slab into a nonconvex set.
        lower=self.position-self.thickness/2;upper=self.position+self.thickness/2
        if not np.isfinite([lower,upper]).all():raise ResultError("PRECISION","slab plane positions exceed the representable numeric range")
        planes=((normal*lower,normal),(normal*upper,-normal))
        if any(not np.isfinite(origin).all() for origin,_ in planes):raise ResultError("PRECISION","slab plane origin exceeds the representable numeric range")
        return planes

    def keeps(self,points):
        points=np.asarray(points,float)
        if points.ndim!=2 or points.shape[1]!=3:raise ResultError("SHAPE","Nx3 display coordinates required")
        keep=np.isfinite(points).all(axis=1)
        for origin,normal in self.planes():keep&=(points-origin)@normal>=0
        return frozen_array(keep)

    def vtk_planes(self):
        import vtk
        planes=[]
        for origin,normal in self.planes():
            plane=vtk.vtkPlane();plane.SetOrigin(origin);plane.SetNormal(normal);planes.append(plane)
        return planes


def rendered_cell_mask(grid,planes,count):
    """Track original cells with geometry surviving the VTK world clip.

    Cell-centroid tests cannot answer this: a section can pass through a cell
    whose centroid is outside. The supplied grid carries original cell rows.
    """
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy
    output=grid
    for plane in planes:
        clip=vtk.vtkClipDataSet();clip.SetInputData(output);clip.SetClipFunction(plane);clip.SetValue(0);clip.Update();output=clip.GetOutput()
    mask=np.zeros(count,bool);rows=output.GetCellData().GetArray('__replica_cell_row')
    if rows is not None and output.GetNumberOfCells():mask[vtk_to_numpy(rows).astype(np.int64)]=True
    return frozen_array(mask)
