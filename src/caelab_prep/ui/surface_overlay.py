"""Render explicit contact segments without highlighting their parent volumes."""


def show_surface_segments(viewport, segments):
    vtk = viewport.vtk
    points = vtk.vtkPoints()
    points.SetDataTypeToDouble()
    grid = vtk.vtkUnstructuredGrid()
    point_indices = {}
    for segment in segments:
        if len(segment) not in (2, 3, 4) or any(
            n not in viewport._node_index for n in segment
        ):
            continue
        ids = vtk.vtkIdList()
        for node in segment:
            if node not in point_indices:
                point_indices[node] = points.InsertNextPoint(
                    viewport._grid.GetPoint(viewport._node_index[node])
                )
            ids.InsertNextId(point_indices[node])
        grid.InsertNextCell(
            {2: vtk.VTK_LINE, 3: vtk.VTK_TRIANGLE, 4: vtk.VTK_QUAD}[len(segment)], ids
        )
    grid.SetPoints(points)
    mapper = vtk.vtkDataSetMapper()
    mapper.SetInputData(grid)
    mapper.ScalarVisibilityOff()
    mapper.SetResolveCoincidentTopologyToPolygonOffset()
    mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(-2, -2)
    mapper.SetRelativeCoincidentTopologyLineOffsetParameters(-2, -2)
    prop = viewport._highlight.GetProperty()
    prop.SetRepresentationToSurface()
    prop.SetColor(0.95, 0.52, 0.12)
    prop.SetOpacity(0.55)
    prop.EdgeVisibilityOn()
    prop.SetEdgeColor(1.0, 0.55, 0.1)
    prop.SetLineWidth(3.0)
    viewport._highlight.SetMapper(mapper)
    viewport._highlight.SetVisibility(grid.GetNumberOfCells() > 0)
    viewport.render()
