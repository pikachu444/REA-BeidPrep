"""Independent OP2 semantics, native-table precision and authorization review."""
from dataclasses import replace
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from caelab_prep.reconstruction.results import ResultError, ResultField
from caelab_prep.reconstruction.results.contracts import Provenance, ResultFrame, ResultTable
from caelab_prep.reconstruction.results.op2 import OP2Source


@pytest.fixture(scope="module")
def public_results():
    value = os.environ.get("BEIDPREP_PUBLIC_RESULTS")
    if not value:
        pytest.skip("Configure the pinned public result corpus.")
    return Path(value)


@pytest.fixture(scope="module")
def mixed_transient(public_results):
    root = public_results / "nastran/elements"
    return OP2Source(root / "time_elements.op2", geometry_path=root / "time_elements.bdf",
                     units={"length": "mm", "time": "ms", "mass": "kg"})


@pytest.mark.parametrize("form", ["component_magnitude", "component_phase"])
def test_complex_component_summaries_cannot_be_warped_as_physical_vectors(form):
    # Complete, deliberately simple contract data isolates the value-form gate;
    # public frequency meshes also have incomplete coverage, a separate gate.
    field = ResultField("response", "node", [[1., 2., 3.]], "mm", "displacement", "global",
                        ("x", "y", "z"), value_form=form)
    frame = ResultFrame([[0., 0., 0.]], ((0,),), np.array([1]), {"response": field},
                        Provenance("own input", "", "contract", "1"), length_unit="mm", geometry_state="reference")
    with pytest.raises(ResultError, match="DISPLACEMENT"):
        frame.coordinates("response", 1.)


def test_declared_nodal_native_table_units_distinguish_translation_and_rotation(mixed_transient):
    frame = mixed_transient.frame(0)
    assert frame.tables["displacements"].component_units == ("mm", "mm", "mm", "rad", "rad", "rad")
    assert frame.tables["spc_forces"].component_units == ("kN", "kN", "kN", "N*m", "N*m", "N*m")
    table = frame.tables["displacements"]
    scalar_rows = np.flatnonzero(table.identities[:, 1] == 2)
    assert len(scalar_rows) == 3
    assert all(table.metadata["row_unit_overrides"][int(row)] == ("unknown",)*6 for row in scalar_rows)


@pytest.mark.parametrize("kind", ["CMASS1", "CMASS2"])
def test_grid_connected_scalar_mass_does_not_discard_the_rest_of_an_op2(public_results, tmp_path, kind):
    from pyNastran.bdf.bdf import read_bdf
    from cpylog import SimpleLogger
    geometry = read_bdf(public_results / "solid_bending.bdf", xref=False, debug=False, log=SimpleLogger(level="error"))
    nodes = sorted(geometry.nodes)[:2]
    if kind == "CMASS2":
        geometry.add_cmass2(999999, .1, nodes, c1=1, c2=1)
    else:
        geometry.add_pmass(999999, .1)
        geometry.add_cmass1(999999, 999999, nodes, c1=1, c2=1)
    target = tmp_path / "grid-mass.bdf"
    geometry.write_bdf(target)
    frame = OP2Source(public_results / "solid_bending.op2", geometry_path=target).frame(0)
    assert 999999 in frame.element_ids or 999999 in frame.metadata["nonspatial_elements"]
    assert len(frame.node_ids) == 72
    assert len(frame.tables["displacements"].values) == 72


def test_nonbasic_output_coordinate_is_never_silently_relabelled_global(public_results, tmp_path):
    from pyNastran.bdf.bdf import read_bdf
    from cpylog import SimpleLogger
    geometry = read_bdf(public_results / "solid_bending.bdf", xref=False, debug=False, log=SimpleLogger(level="error"))
    geometry.add_cord2r(99, [0., 0., 0.], [0., 0., 1.], [0., 1., 0.])
    geometry.nodes[min(geometry.nodes)].cd = 99
    target = tmp_path / "output-coordinate.bdf"
    geometry.write_bdf(target)
    frame = OP2Source(public_results / "solid_bending.op2", geometry_path=target).frame(0)
    assert frame.fields["Displacement"].basis == "nastran-output-coordinate"
    with pytest.raises(ResultError, match="global displacement"):
        frame.coordinates("Displacement", 1.)


def test_full_table_and_cached_frame_revalidate_paired_include_permissions(mixed_transient, public_results, tmp_path):
    from caelab_prep.reconstruction.automation.policy import AutomationPolicy
    from caelab_prep.reconstruction.results.automation import ResultsAutomation
    frame = mixed_transient.frame(0)
    dialog = SimpleNamespace(_loading=False, frame=frame, frame_index=0)
    policy = AutomationPolicy(working=tmp_path, model=public_results)
    adapter = ResultsAutomation(SimpleNamespace(reconstruction_results_dialog=dialog), policy)
    sources = (frame.provenance, *frame.metadata["dependencies"])
    adapter._allowed = {source.path: (str(Path(source.path).relative_to(public_results)), True) for source in sources}
    assert adapter.dispatch("results.table_values", {"table": "displacements", "offset": 40, "limit": 3})["identities"] == frame.tables["displacements"].identities[40:43].tolist()
    include = next(source for source in sources if Path(source.path).name == "geom.inc")
    adapter._allowed.pop(include.path)
    with pytest.raises(ResultError, match="SCOPE"):
        adapter.dispatch("results.table_values", {"table": "displacements"})
    with pytest.raises(ResultError, match="SCOPE"):
        adapter.dispatch("results.table_list", {})


def test_native_table_model_preserves_large_ids_repeated_rows_and_raw_precision(qt_app):
    from PySide6.QtCore import Qt
    from caelab_prep.ui.reconstruction_results import NativeResultTableModel
    ids = np.array([[2**63+1, 0], [2**63+1, 1]], dtype=np.uint64)
    table = ResultTable("own rows", ids, ("element_id", "station"),
                        [[1.234567890123456, np.nan], [2.345678901234567, 4.]], ("a", "b"), ("Pa", "Pa"))
    model = NativeResultTableModel()
    model.set_table(table)
    assert model.data(model.index(0, 0)) == str(2**63+1)
    assert model.data(model.index(1, 0)) == str(2**63+1)
    assert model.data(model.index(0, 2)) == repr(1.234567890123456)
    assert model.headerData(2, Qt.Orientation.Horizontal) == "a [Pa]"
    ids[0, 0] = 0
    assert int(table.identities[0, 0]) == 2**63+1
    with pytest.raises(ValueError):
        table.values.setflags(write=True)


def test_complex_scalar_point_phase_has_degrees_even_when_physical_units_are_unknown(public_results):
    root = public_results / "nastran/elements"
    frame = OP2Source(root / "freq_elements2.op2", geometry_path=root / "freq_elements2.bdf").frame(0)
    table = frame.tables["displacements · phase_deg"]
    scalar_rows = np.flatnonzero(table.identities[:, 1] == 2)
    assert len(scalar_rows) > 0
    for row in scalar_rows:
        units = table.metadata.get("row_unit_overrides", {}).get(int(row), table.component_units)
        assert units == ("deg",)*6


@pytest.mark.parametrize("suffix", ["vtk", "vtkhdf", "vtu"])
def test_actual_vtk_global_arrays_retain_values_units_and_full_api_integer_precision(tmp_path, suffix):
    import vtk
    from vtk.util.numpy_support import numpy_to_vtk
    from caelab_prep.reconstruction.results import read_frame
    from caelab_prep.reconstruction.results.automation import ResultsAutomation
    from caelab_prep.reconstruction.automation.policy import AutomationPolicy
    points = vtk.vtkPoints()
    for xyz in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)):
        points.InsertNextPoint(*xyz)
    grid = vtk.vtkUnstructuredGrid()
    grid.SetPoints(points)
    grid.InsertNextCell(vtk.VTK_TETRA, 4, [0, 1, 2, 3])
    raw = {"energy": np.array([[123.456, 456.789]]),
           "cycle_identifier": np.array([2**63+1, 2**63+3], dtype=np.uint64),
           "TimeValue": np.array([.25])}
    for name, values in raw.items():
        array = numpy_to_vtk(values, deep=True)
        array.SetName(name)
        grid.GetFieldData().AddArray(array)
    target = tmp_path / ("global."+suffix)
    writer = {"vtk": vtk.vtkUnstructuredGridWriter, "vtkhdf": vtk.vtkHDFWriter, "vtu": vtk.vtkXMLUnstructuredGridWriter}[suffix]()
    writer.SetFileName(str(target))
    writer.SetInputData(grid)
    if suffix == "vtk":
        writer.SetFileTypeToBinary()
    assert writer.Write() == 1
    frame = read_frame(target, declarations={"energy": {"unit": "J"}})
    for name, values in raw.items():
        table = frame.tables["FieldData:"+name]
        np.testing.assert_array_equal(table.values, values.reshape(len(values), -1))
        assert table.identity_columns == ("row_index",)
        assert "not a native entity ID" in table.metadata["identity_source"]
    assert frame.time == .25
    assert frame.tables["FieldData:energy"].component_units == ("J", "J")
    dialog = SimpleNamespace(_loading=False, frame=frame, frame_index=0)
    adapter = ResultsAutomation(SimpleNamespace(reconstruction_results_dialog=dialog), AutomationPolicy(working=tmp_path))
    adapter._allowed[str(target)] = (target.name, False)
    values = adapter.dispatch("results.table_values", {"table": "FieldData:cycle_identifier"})["values"]
    assert values == [[2**63+1], [2**63+3]]
    assert all(type(row[0]) is int for row in values)
