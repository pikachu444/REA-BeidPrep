import os
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.results import read_frame,read_vtu,ResultError


@pytest.mark.parametrize("kind",["ascii","binary","vtkhdf"])
def test_full_public_can_dataset_legacy_and_hdf_all_numeric_arrays(tmp_path,kind):
    import vtk
    root=os.environ.get("BEIDPREP_PUBLIC_RESULTS")
    if not root:pytest.skip("Pinned public VTK dataset not configured")
    source=Path(root)/"pyvista_can.vtu";expected=read_vtu(source)
    reader=vtk.vtkXMLUnstructuredGridReader();reader.SetFileName(str(source));reader.Update()
    if kind=="vtkhdf":writer=vtk.vtkHDFWriter();output=tmp_path/"can.vtkhdf"
    else:
        writer=vtk.vtkUnstructuredGridWriter();output=tmp_path/"can.vtk"
        writer.SetPrecision(17)
        if kind=="binary":writer.SetFileTypeToBinary()
        else:
            writer.SetFileTypeToASCII()
            # The upstream legacy writer fixes Float32 ASCII to six digits.
            # Promote unchanged numeric values to Float64 to test lossless import.
            from vtk.util.numpy_support import vtk_to_numpy,numpy_to_vtk
            grid=reader.GetOutput();grid.GetPoints().SetData(numpy_to_vtk(vtk_to_numpy(grid.GetPoints().GetData()).astype(np.float64),deep=True))
            for data in (grid.GetPointData(),grid.GetCellData()):
                for index in range(data.GetNumberOfArrays()):
                    array=data.GetArray(index)
                    if array is not None and vtk_to_numpy(array).dtype.kind=="f":
                        promoted=numpy_to_vtk(vtk_to_numpy(array).astype(np.float64),deep=True);promoted.SetName(array.GetName())
                        for component in range(array.GetNumberOfComponents()):
                            if array.GetComponentName(component):promoted.SetComponentName(component,array.GetComponentName(component))
                        data.AddArray(promoted)
    writer.SetFileName(str(output));writer.SetInputData(reader.GetOutput());assert writer.Write()==1
    actual=read_frame(output)
    assert len(actual.points)==6724 and len(actual.cells)==4800
    np.testing.assert_allclose(actual.points,expected.points,rtol=2e-6,atol=1e-7)
    assert actual.cells==expected.cells;np.testing.assert_array_equal(actual.cell_types,expected.cell_types)
    assert set(actual.fields)==set(expected.fields)
    for key in expected.fields:np.testing.assert_allclose(actual.fields[key].values,expected.fields[key].values,rtol=2e-6,atol=1e-7,equal_nan=True)
    np.testing.assert_array_equal(actual.node_ids,expected.node_ids);np.testing.assert_array_equal(actual.element_ids,expected.element_ids)


def test_vtkhdf_preserves_large_unsigned_native_ids_and_rejects_external_storage(tmp_path):
    import vtk,h5py
    from vtk.util.numpy_support import numpy_to_vtk
    points=vtk.vtkPoints()
    for xyz in ((0,0,0),(1,0,0),(0,1,0),(0,0,1)):points.InsertNextPoint(*xyz)
    grid=vtk.vtkUnstructuredGrid();grid.SetPoints(points);grid.InsertNextCell(vtk.VTK_TETRA,4,[0,1,2,3])
    identifiers=np.array([2**63+1,2**63+3,2**63+5,2**63+7],dtype=np.uint64)
    array=numpy_to_vtk(identifiers,deep=True);array.SetName("NativeNodeId");grid.GetPointData().AddArray(array)
    eid=numpy_to_vtk(np.array([-7],dtype=np.int64),deep=True);eid.SetName("NativeElementId");grid.GetCellData().AddArray(eid)
    target=tmp_path/"ids.vtkhdf";writer=vtk.vtkHDFWriter();writer.SetFileName(str(target));writer.SetInputData(grid);assert writer.Write()==1
    frame=read_frame(target);np.testing.assert_array_equal(frame.node_ids,identifiers);assert frame.element_ids.tolist()==[-7]
    external=tmp_path/"external.h5"
    with h5py.File(external,"w") as file:file.create_dataset("data",data=[1])
    with h5py.File(target,"a") as file:file["external"]=h5py.ExternalLink(str(external),"data")
    with pytest.raises(ResultError,match="HDF_DEPENDENCY"):read_frame(target)
