"""Actual saved Hybrid topology with explicit profile; fake binaries test binding."""
from collections import Counter
import os
from pathlib import Path

import pytest

from caelab_prep.application import PrepSession
from caelab_prep.application.generated_mesh_adoption import read_generated_solid_candidate
from caelab_prep.application.solver_capabilities import requirements_in_bytes
from caelab_prep.cae_core import PrepError
from test_generated_solid_adoption import mixed_candidate, _native
from test_solver_capabilities import selected_pair


@pytest.fixture(scope="module")
def experimental_candidate(tmp_path_factory):
    saved = os.environ.get("CAELAB_PYRAMID_CANDIDATE")
    if saved:
        return read_generated_solid_candidate(saved)
    pytest.importorskip("gmsh")
    return mixed_candidate.__wrapped__(tmp_path_factory)


def new_session():
    session = PrepSession()
    session.new_document("Experimental Hybrid", {"mass": "Mg", "length": "mm", "time": "s"})
    material = session.create_material("Steel", 7.8e-9, 210000, .3, native_id=41)["card_id"]
    return session, material


def test_actual_mixed_adoption_retains_shape_undo_project_requirements_and_export(experimental_candidate,selected_pair,tmp_path):
    candidate = experimental_candidate
    selected, _ = selected_pair
    session, material = new_session()
    baseline = session.describe()["revision"]
    with pytest.raises(PrepError):
        session.create_solid_property("No choice", element_family="pyramid5_experimental")
    assert session.describe()["revision"] == baseline
    prop = session.create_solid_property("Experimental", element_family="pyramid5_experimental", solver_selection=selected)["card_id"]
    before = session.describe()["revision"]
    with pytest.raises(PrepError,match="Pyramid5.*physical-output"):
        session.adopt_mesh_candidate(candidate.native,material_id=material,property_id=prop)
    assert session.describe()["revision"] == before
    adopted = session.adopt_mesh_candidate(candidate.native, material_id=material, property_id=prop, solver_selection=selected)
    expected = Counter({"tetra": 0, "hexahedron": 0, "pyramid": 0})
    for cell in candidate.native.elements:
        expected[{4:"tetra",5:"hexahedron",7:"pyramid"}[cell.element_type]] += 1
    assert Counter(cell["type"] for cell in session.mesh_view()["cells"]) == expected
    assert len(session.mesh_view()["cells"]) == len(candidate.native.elements)
    session.undo(); assert session.describe()["element_count"] == 0
    session.redo(); assert session.describe()["element_count"] == len(candidate.native.elements)
    group = session.create_node_group("Whole mixed solid", tuple(adopted["node_id_map"].values()))["card_id"]
    session.create_initial_velocity("Translation", group, (1.,0.,0.))
    project=tmp_path/"mixed.caeprep"; session.save_project(project)
    reopened=PrepSession(); reopened.open_project(project)
    assert Counter(cell["type"] for cell in reopened.mesh_view()["cells"]) == expected
    target=tmp_path/"native"/"mixed_0000.rad"
    with pytest.raises(PrepError,match="명시적으로"):
        reopened.export_solver_inputs(target,1e-6,1e-7)
    assert not target.exists()
    result=reopened.export_solver_inputs(target,1e-6,1e-7,solver_selection=selected)
    assert result["solver_requirement"] == adopted["solver_requirement"]
    assert requirements_in_bytes(target.read_bytes())
    nodes,cells,parts=_native(target.read_bytes())
    assert len(cells)==len(candidate.native.elements) and len(nodes)==len(candidate.native.nodes)
    for cell in candidate.native.elements:
        conn=tuple(adopted["node_id_map"][node] for node in cell.node_ids)
        if cell.element_type==7:conn=(*conn[:4],*(conn[-1],)*4)
        assert cells[adopted["element_id_map"][cell.id]][1] == conn
    original_prop=reopened.create_solid_property("Unsupported in experiment")["card_id"]
    with pytest.raises(PrepError,match="Isolid17"):
        reopened.export_solver_inputs(tmp_path/"changed"/"mixed_0000.rad",1e-6,1e-7,solver_selection=selected)
    assert not (tmp_path/"changed").exists()
    reopened.delete_card(original_prop)
    Path(selected.engine_executable).write_text("different build")
    with pytest.raises(PrepError,match="바이너리 쌍"):
        reopened.export_rad(tmp_path/"changed-binary.rad",solver_selection=selected)


def test_explicit_ui_creates_formulation_and_adopts_saved_mixed_candidate(experimental_candidate,selected_pair,tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.mesh_workflow import MeshCandidateDialog, SolverExportDialog
    from test_mesh_workflow_ui import choose, pump_until
    app=QApplication.instance() or QApplication([])
    selected,_=selected_pair
    session,material=new_session()
    dialog=MeshCandidateDialog(session,enable_viewport=False)
    dialog.show();dialog.present_candidate(experimental_candidate)
    assert not dialog.adopt_button.isEnabled()
    dialog.solver_selection.set_selection(selected)
    dialog.experimental_property_button.click()
    assert dialog.section.currentData(),dialog.error.text()
    choose(dialog.material,material)
    assert dialog.adopt_button.isEnabled()
    assert dialog.adopt();pump_until(dialog)
    assert dialog.result is not None,dialog.error.text()
    dialog.close();app.processEvents()
    project=tmp_path/"ui.caeprep";session.save_project(project)
    reopened=PrepSession();reopened.open_project(project)
    export=SolverExportDialog(reopened)
    export.path.setText(str(tmp_path/"ui-native"/"mixed_0000.rad"))
    export.end.setText("1e-6");export.interval.setText("1e-7")
    assert not export.apply()
    export.solver_selection.set_selection(selected)
    assert export.apply(),export.error.text()
    assert export.result["solver_selection"]==selected.to_dict()


def test_experimental_property_button_cannot_refresh_a_stale_document_epoch(experimental_candidate,selected_pair,tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.mesh_workflow import MeshCandidateDialog
    app=QApplication.instance() or QApplication([])
    selected,_=selected_pair
    session,_=new_session()
    path=tmp_path/"same-document.caeprep";session.save_project(path)
    dialog=MeshCandidateDialog(session,enable_viewport=False)
    dialog.present_candidate(experimental_candidate)
    dialog.solver_selection.set_selection(selected)
    session.open_project(path)
    before=session.describe()["revision"]
    dialog.experimental_property_button.click()
    assert "reopened" in dialog.error.text()
    assert session.describe()["revision"]==before
    assert not any(c["keyword"].startswith("/PROP/") for c in session.list_cards())
    dialog.close();app.processEvents()


def test_pyramid_marker_needs_model_requirement_and_inherits_parent_include_context(selected_pair,tmp_path):
    from caelab_prep.application.solver_capabilities import requirement_comment, requirement_for_selection
    from caelab_prep.radioss import DeckResource
    from test_generated_mixed_solver import _deck
    selected,_=selected_pair
    text,_,_=_deck("pyramid","extension",17)
    text=text.replace("/BRICK/1\n", "/BRICK/1\n# REA Pyramid5 element 1\n")
    plain=DeckResource(text.encode(),name="unverified.rad").mesh_projection()
    assert plain["cells"][0]["type"]=="hexahedron"
    assert len(plain["cells"][0]["nodes"])==8
    assert any(d["code"]=="unverified_pyramid_mapping" for d in plain["diagnostics"])
    confirmed=DeckResource(text.encode(),name="confirmed.rad").mesh_projection(experimental_pyramid_mapping=True)
    assert confirmed["part_element_kinds"]=={1:{"pyramid"}}
    requirement=requirement_comment(requirement_for_selection(selected))
    body=tmp_path/"body.inc";body.write_text(text)
    parent=tmp_path/"parent.rad";parent.write_text("#RADIOSS STARTER\n"+requirement+"\n#include body.inc\n/END\n")
    session=PrepSession();session.open_rad(parent)
    view=session.mesh_view()
    assert [c["type"] for c in view["cells"]]==["pyramid"]
    assert not any(d["code"]=="unverified_pyramid_mapping" for d in view["diagnostics"])
    parent.write_text("#RADIOSS STARTER\n#include body.inc\n/END\n")
    session.open_rad(parent)
    assert [c["type"] for c in session.mesh_view()["cells"]]==["hexahedron"]
    assert any(d["code"]=="unverified_pyramid_mapping" for d in session.mesh_view()["diagnostics"])
    # Source preservation remains available; this is explicitly unverified raw.
    output=tmp_path/"preserved"/"raw.rad";session.export_rad(output)
    assert b"# REA Pyramid5 element 1" in (output.parent/"body.inc").read_bytes()


@pytest.mark.parametrize("keep_valid", [False, True], ids=["all_bad", "pyramid_and_bad_brick"])
@pytest.mark.parametrize("bad_kind", ["missing_nodes", "invalid_pyramid_apex", "empty_block"])
def test_invalid_brick_keeps_property_guard_without_polluting_valid_pyramid(selected_pair, tmp_path, keep_valid, bad_kind):
    from caelab_prep.application.contracts import SetProperties
    from caelab_prep.application.rad_provider import RadProvider
    from caelab_prep.application.solver_capabilities import requirement_comment, requirement_for_selection
    from caelab_prep.radioss import DeckResource
    from test_generated_mixed_solver import _deck, _integers
    from test_rad_provider import node
    selected, _ = selected_pair
    text, _, _ = _deck("pyramid", "extension", 17)
    before, body = text.split("/BRICK/1\n", 1)
    valid, after = body.split("\n", 1)
    bad = (_integers(2) if bad_kind == "missing_nodes" else
           "/BRICK/1\n# no element rows\n   \n" if bad_kind == "empty_block" else
           _integers(2, 1, 2, 3, 4, 5, 1, 5, 5))
    comments = "# REA Pyramid5 element 1\n" + ("# REA Pyramid5 element 2\n" if bad_kind == "invalid_pyramid_apex" else "")
    text = before + "/BRICK/1\n" + comments + (valid + "\n" if keep_valid else "") + bad + after
    text = text.replace("#RADIOSS STARTER\n", "#RADIOSS STARTER\n" + requirement_comment(requirement_for_selection(selected)) + "\n", 1)
    raw = text.encode()
    resource = DeckResource(raw, name="mixed.rad")
    projection = resource.mesh_projection(experimental_pyramid_mapping=True)
    assert projection["part_element_kinds"] == {1: ({"pyramid", "hexahedron"} if keep_valid else {"hexahedron"})}
    assert [c["type"] for c in projection["cells"] if not c.get("parse_error")] == (["pyramid"] if keep_valid else [])
    assert any(d["code"] == "element_display_parse" for d in projection["diagnostics"]) is (bad_kind != "empty_block")
    assert resource.render() == raw
    source = tmp_path / "mixed_0000.rad"; source.write_bytes(raw)
    session = PrepSession(); session.open_rad(source)
    provider = RadProvider(session); part = node(provider, "/PART/1").ref
    shell = session.create_shell_property("Incompatible shell", 1.)["card_id"]
    prop = next(item.ref for item in provider.tree_nodes() if item.ref.object_id == shell)
    revision = session.document.revision
    snapshot = {r.id: r.render() for r in session.document.resources.values() if isinstance(r, DeckResource)}
    for edit in (lambda: session.assign_part(part.object_id, property_id=shell),
                 lambda: provider.submit(SetProperties(part, {"property": prop}, revision))):
        with pytest.raises(PrepError) as error:
            edit()
        assert error.value.code == "incompatible_property"
        assert session.document.revision == revision
        assert snapshot == {r.id: r.render() for r in session.document.resources.values() if isinstance(r, DeckResource)}
    assert source.read_bytes() == raw
