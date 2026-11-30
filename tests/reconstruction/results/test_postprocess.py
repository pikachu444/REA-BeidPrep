"""Original numeric observations plus independently constructed topology cases."""
from dataclasses import replace
from pathlib import Path
import json
import numpy as np
import pytest
from caelab_prep.reconstruction.results import ResultFrame,ResultField,Provenance,ResultError
from caelab_prep.reconstruction.results.postprocess import shell_fiber,threshold_cells,nodal_average,envelope

FIXTURES=json.loads(Path(__file__).with_name('fixtures').joinpath('postprocess-original.json').read_text())['fixtures']

def frame(cells=((0,1,2),(1,2,3)), points=None):
    points=np.array([[0,0,0],[1,0,0],[1,1,0],[0,1,0]]) if points is None else points
    return ResultFrame(points,cells,np.full(len(cells),5),{},Provenance('independent','fixture','test','1'))

@pytest.mark.parametrize('case',FIXTURES)
def test_original_unchanged_numeric_observations(case):
    values=np.asarray(case['values'],float)
    if case['operation']=='shell_fiber':actual=shell_fiber(values,case['mode'])
    elif case['operation']=='threshold':actual=threshold_cells(frame(),values,{'cell':'element','point':'node'}[case['association']],case['lo'],case['hi'],outside=case['invert'])
    else:
        f=frame(((0,1,2),(1,2,3),(0,2,3)))
        fields=[ResultField('test','element',row,unit='MPa') for row in values]
        actual=envelope([f]*len(fields),fields,absolute=case['absolute']).values[:,0]
        assert actual.dtype==np.dtype(case['dtype'])
    np.testing.assert_allclose(actual,np.asarray(case['output'],dtype=bool if case['operation']=='threshold' else float),rtol=0,atol=0,equal_nan=True)


def test_nodal_average_cross_part_weights_and_missing_preservation():
    f=replace(frame(points=np.r_[frame().points,[[10,10,10]]]),part_ids=np.array([1,2]))
    original=ResultField('stress','element',[[2,8],[10,4]],unit='MPa',components=('x','y'))
    result=nodal_average(f,original)
    np.testing.assert_equal(result.values,[[2,8],[6,6],[6,6],[10,4],[np.nan,np.nan]])
    np.testing.assert_equal(result.coverage,[True,True,True,True,False]);assert result.unit=='MPa'
    np.testing.assert_equal(original.values,[[2,8],[10,4]])
    missing=nodal_average(f,replace(original,coverage=[True,False]))
    np.testing.assert_equal(missing.values,[[2,8],[np.nan,np.nan],[np.nan,np.nan],[np.nan,np.nan],[np.nan,np.nan]])


def test_nodal_average_matches_actual_vtk_cell_to_point_filter():
    vtk=pytest.importorskip('vtk');from vtk.util.numpy_support import numpy_to_vtk,vtk_to_numpy
    f=frame();grid=vtk.vtkUnstructuredGrid();points=vtk.vtkPoints();points.SetData(numpy_to_vtk(f.points.astype(float)));grid.SetPoints(points)
    for cell in f.cells:
        ids=vtk.vtkIdList()
        for node in cell:ids.InsertNextId(node)
        grid.InsertNextCell(vtk.VTK_TRIANGLE,ids)
    values=ResultField('stress','element',[-5.,20.]);array=numpy_to_vtk(values.values[:,0]);array.SetName('test');grid.GetCellData().AddArray(array)
    transform=vtk.vtkCellDataToPointData();transform.SetInputData(grid);transform.Update()
    np.testing.assert_equal(nodal_average(f,values).values[:,0],vtk_to_numpy(transform.GetOutput().GetPointData().GetArray('test')))


def test_envelope_refuses_geometry_identity_and_units_mismatch_and_missing_does_not_become_zero():
    f=frame();a=ResultField('stress','element',[-2.,-4.],unit='MPa');b=replace(a,values=[1,np.nan])
    out=envelope([f,f],[a,b],absolute=True);np.testing.assert_equal(out.values[:,0],[2,np.nan])
    for other,field in [(replace(f,points=f.points+1),a),(replace(f,node_ids=np.arange(4)),a),(f,replace(a,unit='Pa'))]:
        with pytest.raises(ResultError):envelope([f,other],[a,field])
    with pytest.raises(ResultError):envelope([],[])
    with pytest.raises(ResultError):threshold_cells(f,[1,2],'element',3,2)
