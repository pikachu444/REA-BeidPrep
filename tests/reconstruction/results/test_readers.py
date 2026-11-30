import os
from pathlib import Path
import numpy as np
import pytest

from caelab_prep.reconstruction.results import ResultError, ResultField, read_vtu, read_animation, read_history, derived_tensor, rotate_tensor


def vtk_file(path, *, raw=False, ids=True):
    vtk = pytest.importorskip("vtk")
    from vtk.util.numpy_support import numpy_to_vtk
    points = vtk.vtkPoints()
    for p in [(0,0,0),(1,0,0),(0,1,0),(0,0,1)]: points.InsertNextPoint(*p)
    grid = vtk.vtkUnstructuredGrid()
    grid.SetPoints(points)
    tetra = vtk.vtkTetra()
    for i in range(4): tetra.GetPointIds().SetId(i,i)
    grid.InsertNextCell(tetra.GetCellType(),tetra.GetPointIds())
    def add(attrs,name,data):
        a=numpy_to_vtk(np.asarray(data),deep=True);a.SetName(name);attrs.AddArray(a)
    if ids:
        add(grid.GetPointData(),"NativeNodeId",np.array([10,30,50,70],dtype=np.int64))
        add(grid.GetCellData(),"NativeElementId",np.array([25],dtype=np.int64))
    add(grid.GetPointData(),"U",np.array([[.1,0,0]]*4))
    add(grid.GetCellData(),"stress",np.array([[100.,0,0,0,0,0]]))
    for i,name in enumerate(("xx","yy","zz","xy","yz","zx")):grid.GetCellData().GetArray("stress").SetComponentName(i,name)
    writer=vtk.vtkXMLUnstructuredGridWriter();writer.SetFileName(str(path));writer.SetInputData(grid)
    if raw: writer.SetDataModeToAppended();writer.EncodeAppendedDataOff()
    else: writer.SetDataModeToAscii()
    assert writer.Write() == 1


@pytest.mark.parametrize("raw",[False,True])
def test_vtu_preserves_identity_association_and_display_deformation(tmp_path,raw):
    p=tmp_path/"x.vtu";vtk_file(p,raw=raw)
    f=read_vtu(p,units={"length":"mm"},declarations={"U":{"quantity":"displacement","basis":"global","unit":"mm"}},geometry_state="reference")
    np.testing.assert_equal(f.node_ids,[10,30,50,70]);np.testing.assert_equal(f.element_ids,[25])
    assert f.fields["stress"].association == "element"
    assert f.fields["stress"].components == ("xx","yy","zz","xy","yz","zx")
    np.testing.assert_allclose(f.coordinates("U",2),f.points+np.array([.2,0,0]))
    np.testing.assert_allclose(f.points[0],[0,0,0])
    assert len(f.provenance.sha256) == 64


def test_absent_ids_are_absent_not_invented_and_unknown_units_block_warp(tmp_path):
    p=tmp_path/"x.vtu";vtk_file(p,ids=False)
    f=read_vtu(p)
    assert f.node_ids is None and f.element_ids is None
    with pytest.raises(ResultError):f.coordinates("U",1)


def test_signed_native_ids_remain_opaque_identifiers_without_absolute_value(tmp_path):
    p=tmp_path/"signed.vtu";vtk_file(p)
    text=p.read_text().replace("10 30 50 70","-10 30 50 70")
    assert text!=p.read_text()
    p.write_text(text)
    f=read_vtu(p)
    np.testing.assert_equal(f.node_ids,[-10,30,50,70])


def test_partial_tensor_components_stay_queryable_and_plane_stress_is_explicit():
    f=ResultField("S","element",[[10,0,np.nan,0,np.nan,np.nan]],components=("xx","yy","zz","xy","yz","zx"))
    assert f.scalar("xx")[0] == 10
    assert np.isnan(derived_tensor(f).values[0,0])
    assert derived_tensor(f,plane_stress=True).values[0,0] == 10


def test_principal_von_mises_and_rotation_invariants():
    f=ResultField("S","element",[[100,0,0,0,0,0]],unit="MPa",components=("xx","yy","zz","xy","yz","zx"))
    assert derived_tensor(f).values[0,0] == 100
    np.testing.assert_equal(derived_tensor(f,"principal").values,[[100,0,0]])
    r=np.array([[0,1,0],[-1,0,0],[0,0,1]])
    rotated=rotate_tensor(f,r,target_basis="user")
    np.testing.assert_equal(rotated.values,[[0,100,0,0,0,0]])
    np.testing.assert_equal(derived_tensor(rotated).values,derived_tensor(f).values)
    with pytest.raises(ResultError):rotate_tensor(f,np.ones((3,3)),target_basis="bad")


def test_nine_component_tensor_applies_shear_and_plane_stress_options():
    labels=("xx","xy","xz","yx","yy","yz","zx","zy","zz")
    f=ResultField("strain","element",[[0.,2,0,2,0,0,0,0,5]],components=labels)
    from caelab_prep.reconstruction.results import tensor_matrix
    expected=np.array([[[0.,1,0],[1,0,0],[0,0,0]]])
    np.testing.assert_equal(tensor_matrix(f,engineering_shear=True,plane_stress=True),expected)
    assert derived_tensor(f,engineering_shear=True,plane_stress=True).scalar()[0]==pytest.approx(np.sqrt(3))


def public_dir():
    root=os.environ.get("BEIDPREP_PUBLIC_RESULTS")
    if not root:pytest.skip("Set BEIDPREP_PUBLIC_RESULTS to the acquired, hash-recorded public result corpus")
    return Path(root)


def test_public_raw_appended_can_and_quadratic_aero_bracket():
    root=public_dir()
    can=read_vtu(root/"pyvista_can.vtu")
    assert (len(can.points),len(can.cells)) == (6724,4800)
    assert can.node_id_source == "GlobalNodeId" and "EQPS" in can.fields
    bracket=read_vtu(root/"pyvista_aero_bracket.vtu")
    assert (len(bracket.points),len(bracket.cells)) == (187037,117292)
    assert np.unique(bracket.cell_types).tolist() == [24]
    assert bracket.node_ids is None
    assert bracket.fields["displacement"].values.shape == (187037,3)


def test_public_actual_solver_time_history_matches_official_converter_all_400_values():
    root=public_dir();pytest.importorskip("meshioplusplus")
    h=read_history(root/"columnT01")
    curves={c.name:c for c in h.curves}
    global_order="internal_energy kinetic_energy x_momentum y_momentum z_momentum mass time_step rotation_energy external_work spring_energy contact_energy hourglass_energy elastic_contact_energy frictional_contact_energy damping_contact_energy plastic_work added_mass percentage_added_mass inlet_mass outlet_mass inlet_energy outlet_energy".split()
    names=["radioss_th:global:"+n for n in global_order]+["radioss_th:part:1:"+n for n in ["IE","KE","MASS"]]
    names += [f"radioss_th:brick:2:{i}:{n}" for i in (1,2) for n in ("SX","SY","SZ")]
    names += [f"radioss_th:node:1:{i}:{n}" for i in (1,9,12) for n in ("DX","DY","DZ","VX","VY","VZ")]
    actual=np.column_stack([h.curves[0].time]+[curves[n].values for n in names])
    expected=np.loadtxt(root/"columnT01_th_to_csv.csv",delimiter=",")
    assert actual.shape == (8,50)
    np.testing.assert_allclose(actual,expected,rtol=5.1e-7,atol=0)
    assert len(read_history(root/"columnT01",requested={names[0]}).curves) == 1
    with pytest.raises(ResultError,match="CHANNEL"):read_history(root/"columnT01",requested={"absent"})


def test_public_actual_animation_preserves_ids_and_undeformed_geometry():
    root=public_dir();pytest.importorskip("meshioplusplus")
    first=read_animation(root/"columnA001",units={"length":"mm","time":"ms","stress":"GPa"})
    second=read_animation(root/"columnA002",units={"length":"mm","time":"ms","stress":"GPa"})
    assert (len(first.points),len(first.cells)) == (12,2)
    np.testing.assert_equal(first.node_ids,second.node_ids)
    np.testing.assert_allclose(second.coordinates("Displacement",0),first.points,atol=2e-7)
    np.testing.assert_allclose(derived_tensor(second.fields["Stress"]).scalar(),second.fields["Von Mises"].scalar(),rtol=2e-6)
