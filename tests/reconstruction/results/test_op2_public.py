import os
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.results import ResultError
from caelab_prep.reconstruction.results.op2 import OP2Source,_geometry_sources


@pytest.fixture
def public():
    value=os.environ.get("BEIDPREP_PUBLIC_RESULTS")
    if not value:pytest.skip("Pinned public OP2 corpus not configured")
    return Path(value)


def test_complete_public_solid_geometry_ids_displacements_and_corner_stresses(public):
    from pyNastran.op2.op2_geom import read_op2_geom
    from cpylog import SimpleLogger
    path=public/"solid_bending.op2";original=read_op2_geom(path,debug=False,log=SimpleLogger(level="error"))
    source=OP2Source(path,geometry_path=public/"solid_bending.bdf",units={"length":"mm","time":"ms","mass":"kg"});f=source.frame(0)
    assert len(source)==1 and len(f.points)==72 and len(f.cells)==186 and not source.unmapped
    assert f.time is None and f.metadata["op2"]["step_kind"]=="static"
    np.testing.assert_array_equal(f.node_ids,sorted(original.nodes));np.testing.assert_array_equal(f.element_ids,sorted(original.elements))
    np.testing.assert_array_equal(f.fields["Displacement"].values,original.displacements[1].data[0,:,:3])
    np.testing.assert_array_equal(f.fields["SPC reaction"].values,original.spc_forces[1].data[0,:,:3])
    stress=original.op2_results.stress.ctetra_stress[1];centroid=stress.element_node[:,1]==0
    np.testing.assert_array_equal(f.fields["stress.ctetra_stress · centroid tensor"].values,stress.data[0,centroid,:6])
    for ordinal in range(1,5):
        np.testing.assert_array_equal(f.fields[f"stress.ctetra_stress · row {ordinal+1}"].values,stress.data[0,ordinal::5,:])
        np.testing.assert_array_equal(f.metadata["field_native_points"][f"stress.ctetra_stress · row {ordinal+1}"],stress.element_node[ordinal::5,1])
    before=f.points.copy();np.testing.assert_allclose(f.coordinates("Displacement",2),before+2*f.fields["Displacement"].values);np.testing.assert_array_equal(f.points,before)
    assert len(f.metadata["dependencies"])==1 and f.part_ids.tolist()==[1]*186
    assert f.fields["stress.ctetra_stress · centroid · von_mises"].unit=="GPa"


def test_public_beam_modes_remain_ten_distinct_nonphysical_time_frames(public):
    folder=public/"nastran/beam_modes"
    if not folder.exists():pytest.skip("Additional pinned public corpus not configured")
    source=OP2Source(folder/"beam_modes_m1.op2",geometry_path=folder/"beam_modes.dat")
    assert len(source)==10
    first,last=source.frame(0),source.frame(9)
    assert all(d["step_kind"]=="mode" and d["time"] is None for d in source.descriptors)
    assert first.time is None and last.time is None
    assert not np.array_equal(first.fields["Eigenvector"].values,last.fields["Eigenvector"].values)
    assert len(first.points)==12 and len(first.cells)==11 and not source.unmapped
    assert (first.cell_types==1).sum()==1  # native CONM2 is retained as a point cell


def test_public_shell_fiber_distance_and_stress_units_are_not_conflated(public):
    folder=public/"nastran/plate"
    if not folder.exists():pytest.skip("Additional pinned public corpus not configured")
    f=OP2Source(folder/"plate.op2",geometry_path=folder/"plate.bdf",units={"length":"mm","stress":"MPa"}).frame(0)
    distance=[v for k,v in f.fields.items() if k.endswith(" · fiber_distance")]
    angles=[v for k,v in f.fields.items() if k.endswith(" · angle")]
    stress=[v for k,v in f.fields.items() if k.endswith(" · oxx")]
    assert distance and angles and stress
    assert all(v.unit=="mm" for v in distance) and all(v.unit=="deg" for v in angles) and all(v.unit=="MPa" for v in stress)


def test_geometry_include_guard_runs_before_external_content_read(tmp_path):
    from cpylog import SimpleLogger
    allowed=tmp_path/"allowed";allowed.mkdir();source=allowed/"main.bdf";outside=tmp_path/"private.bdf"
    source.write_text("INCLUDE '../private.bdf'\n");outside.write_bytes(b"private data")
    seen=[]
    def guard(path):
        seen.append(path)
        if not path.is_relative_to(allowed):raise ResultError("SCOPE","outside selected input folder")
    with pytest.raises(ResultError,match="SCOPE"):_geometry_sources(source,SimpleLogger(level="error"),guard)
    assert seen==[source,outside]


@pytest.mark.parametrize("name,steps",[("time_elements",11),("modes_elements",3)])
def test_full_mixed_public_results_preserve_scalar_dofs_layers_contributions_and_totals(public,name,steps):
    from pyNastran.bdf.bdf import read_bdf
    from cpylog import SimpleLogger
    from caelab_prep.reconstruction.results.op2 import _native_rows
    folder=public/"nastran/elements"
    if not folder.exists():pytest.skip("Additional pinned public corpus not configured")
    source=OP2Source(folder/(name+".op2"),geometry_path=folder/(name+".bdf"))
    geometry=read_bdf(folder/(name+".bdf"),xref=True,debug=False,log=SimpleLogger(level="error"))
    assert len(source)==steps and not source.unmapped
    for step in range(steps):
        f=source.frame(step)
        assert set(f.node_ids)==set(geometry.nodes)
        assert set(f.element_ids)|set(f.metadata["nonspatial_elements"])==set(geometry.elements)|set(geometry.masses)
        assert set(f.metadata["scalar_point_ids"])=={100,101,102}
        assert set(f.metadata["display_topology_notes"])=={60,61}
        for table in f.tables.values():
            matches=[case for table_name,table_key,case,_ in source.tables if table_name==table.metadata["native_table"] and str(table_key)==table.metadata["native_case_key"]]
            assert len(matches)==1
            native=matches[0]
            np.testing.assert_array_equal(table.values,native.data[step])
            np.testing.assert_array_equal(table.identities,_native_rows(native,step)[0])
        assert len(f.tables)==len(source.tables)
        nodal=f.tables["displacements" if name=="time_elements" else "eigenvectors"]
        assert set(nodal.identities[:,0])-set(f.node_ids)<=set(f.metadata["scalar_point_ids"])
        assert "grid_point_forces" in f.tables and f.tables["grid_point_forces"].metadata["row_labels"]
        assert any("total" in table.metadata.get("row_kinds",()) for table in f.tables.values())
        if name=="modes_elements":assert any(table.identity_columns==("element_id","layer_id") for table in f.tables.values())
    with pytest.raises(ValueError):f.tables["grid_point_forces"].values.setflags(write=True)


def test_component_magnitude_and_phase_cannot_be_used_as_tensor_components():
    from caelab_prep.reconstruction.results import ResultField,derived_tensor
    for representation in ("component_magnitude","component_phase"):
        field=ResultField("complex stress","element",[[1,2,3,4,5,6]],components=("xx","yy","zz","xy","yz","zx"),value_form=representation)
        with pytest.raises(ResultError,match="physical tensor"):derived_tensor(field)


@pytest.mark.parametrize("stem,geometry,count,indices",[
    ("elements/freq_elements2","elements/freq_elements2.bdf",5,range(5)),
    ("freq_sine/good_sine","freq_sine/good_sine.dat",303,(0,100,101,201,202,302))])
def test_full_public_frequency_complex_components_native_cases_and_partial_coverage(public,stem,geometry,count,indices):
    root=public/"nastran"
    if not (root/(stem+".op2")).exists():pytest.skip("Pinned frequency corpus not configured")
    source=OP2Source(root/(stem+".op2"),geometry_path=root/geometry)
    assert len(source)==count and not source.unmapped
    assert all(d["time"] is None and d["step_kind"]=="frequency" for d in source.descriptors)
    for index in indices:
        frame=source.frame(index);step=frame.metadata["op2"]["step_index"]
        for table in frame.tables.values():
            case=next(case for name,key,case,_ in source.tables if name==table.metadata["native_table"] and str(key)==table.metadata["native_case_key"])
            raw=case.data[step];form=table.metadata["value_form"]
            expected={"real":raw.real,"imaginary":raw.imag,"component_magnitude":abs(raw),"component_phase":np.angle(raw,deg=True)}[form]
            np.testing.assert_array_equal(table.values,expected)
        real=frame.fields["Displacement · real"];imaginary=frame.fields["Displacement · imaginary"]
        assert real.value_form=="real" and imaginary.value_form=="imaginary"
        assert frame.fields["Displacement · phase_deg"].unit=="deg"
        if stem.startswith("freq_sine"):
            assert real.coverage.sum()==3 and len(real.values)==9
    if count==303:assert {d["subcase"] for d in source.descriptors}=={101,102,103}
