import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.results.section import Section,rendered_cell_mask
from caelab_prep.reconstruction.results import ResultError
CASES=json.loads(Path(__file__).with_name('fixtures').joinpath('section-original.json').read_text())['fixtures']
@pytest.mark.parametrize('case',CASES)
def test_unchanged_original_fixed_world_section(case):
    section=Section(tuple(case['normal']),case['position'],case['thickness'],case['flip'])
    actual=section.planes();assert len(actual)==len(case['planes'])
    for (origin,normal),expected in zip(actual,case['planes']):
        np.testing.assert_allclose(origin,expected['origin'],atol=1e-15,rtol=0);np.testing.assert_allclose(normal,expected['normal'],atol=1e-15,rtol=0)
    np.testing.assert_equal(section.keeps(case['points']),case['keep'])

def test_section_tracks_crossing_cells_not_centroids_and_preserves_native_arrays():
    vtk=pytest.importorskip('vtk');from vtk.util.numpy_support import numpy_to_vtk
    grid=vtk.vtkUnstructuredGrid();points=vtk.vtkPoints();points.SetData(numpy_to_vtk(np.array([[0.,0,0],[1,0,0],[0,1,0],[0,0,1]])));grid.SetPoints(points)
    ids=vtk.vtkIdList()
    for i in range(4):ids.InsertNextId(i)
    grid.InsertNextCell(vtk.VTK_TETRA,ids);rows=numpy_to_vtk(np.array([0],np.int64));rows.SetName('__replica_cell_row');grid.GetCellData().AddArray(rows)
    # Centroid z=.25 is outside; a visible part still survives z>=.8.
    section=Section((0,0,1),.8,flip=True);np.testing.assert_equal(rendered_cell_mask(grid,section.vtk_planes(),1),[True])
    assert grid.GetNumberOfCells()==1 and grid.GetNumberOfPoints()==4
    np.testing.assert_equal(section.keeps([[0,0,.7],[0,0,.8],[0,0,.9]]),[False,True,True])
    assert not rendered_cell_mask(grid,Section((0,0,1),2,flip=True).vtk_planes(),1).any()
    with pytest.raises(ResultError):Section((0,0,0),0).planes()

@pytest.mark.parametrize('scale',[1e200,1e-200])
def test_finite_extreme_normal_is_same_direction(scale):
    actual=Section((0,0,scale),.5)
    np.testing.assert_equal(actual.keeps([[0,0,0],[0,0,.5],[0,0,1]]),[True,True,False])
    np.testing.assert_equal(actual.planes()[0][1],[0,0,-1])


def test_finite_position_and_width_cannot_produce_nonfinite_plane_origin():
    with pytest.raises(ResultError,match='PRECISION'):Section((0,0,1),1.7e308,1.7e308).planes()
