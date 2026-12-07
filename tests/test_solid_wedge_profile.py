"""Profile/adoption contracts use fake binaries; native physics has separate tests."""
from dataclasses import replace
import hashlib
from pathlib import Path
import sys

import pytest

from caelab_prep.application import PrepSession
from caelab_prep.application import solver_capabilities as cap
from caelab_prep.application.mesh_candidates import MeshCell, MeshNode, MeshPart, NativeMesh
from caelab_prep.application.mesher_solver_gate import require_generated_mesh_support
from caelab_prep.cae_core import PrepError
from caelab_prep.radioss.deck import DeckResource
from caelab_prep.radioss.modeling import solid_block
from caelab_prep.reconstruction.adoption import adopt_generated_mesh, write_generated_rad
from caelab_prep.reconstruction.runner import RunRequest, RunService
from caelab_prep.reconstruction.runner._snapshot import snapshot_radioss_input
from test_generated_solid_wedge_solver import _deck, _geometry, _integers
from test_generated_mixed_solver import _deck as _pyramid_deck


@pytest.fixture
def wedge_selection(tmp_path, monkeypatch):
    starter, engine = tmp_path / "starter", tmp_path / "engine"
    starter.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nPath('case_0000.out').write_text('0 ERROR(S)\\nNORMAL TERMINATION\\n')\nPath('case_0000_0001.rst').write_bytes(b'initial restart')\n")
    engine.write_text(f"#!{sys.executable}\nfrom pathlib import Path\nimport sys\np=Path(sys.argv[sys.argv.index('-i')+1]);p.with_suffix('.out').write_text('0 ERROR(S)\\nNORMAL TERMINATION\\n');p.with_name(p.stem+'_0001.rst').write_bytes(b'engine restart')\n")
    for path in (starter, engine):
        path.chmod(0o755)
    monkeypatch.setattr(cap, "_WEDGE_STARTER_SHA256", hashlib.sha256(starter.read_bytes()).hexdigest())
    monkeypatch.setattr(cap, "_WEDGE_ENGINE_SHA256", hashlib.sha256(engine.read_bytes()).hexdigest())
    return cap.select_solver_profile(cap.EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID, starter, engine)


def _mesh():
    nodes, _, _, _ = _geometry("wedge")
    part = MeshPart("part", 3, 1, "Physical wedge", (1,))
    cell = MeshCell(1, 3, 6, "Prism 6", 1, (1,2,3,4,5,6), part.uuid)
    return NativeMesh(tuple(MeshNode(i, p) for i, p in enumerate(nodes, 1)), (cell,), (part,),
                      "mm", None, "wedge", 3, (), 0, (), ())


def test_gate_requires_measured_wedge_pair_and_physical_six_node_cell(wedge_selection, monkeypatch):
    mesh = _mesh()
    with pytest.raises(PrepError, match="Prism 6"):
        require_generated_mesh_support(mesh, solver="opencourant", version="20261011")
    assert require_generated_mesh_support(mesh, solver="opencourant", version=wedge_selection.profile_id,
                                          solver_selection=wedge_selection) == ("/BRICK:SolidWedge6",)
    disguised = replace(mesh, elements=(replace(mesh.elements[0], element_type=5,
                         element_name="Hexahedron 8", node_ids=(1,2,3,3,4,5,6,6)),))
    with pytest.raises(PrepError, match="Hexahedron 8"):
        require_generated_mesh_support(disguised, solver="opencourant", version=wedge_selection.profile_id,
                                       solver_selection=wedge_selection)
    pyramid = replace(mesh, elements=(replace(mesh.elements[0], element_type=7,
                       element_name="Pyramid 5", node_ids=(1,2,3,4,5)),))
    with pytest.raises(PrepError, match="Pyramid 5"):
        require_generated_mesh_support(pyramid, solver="opencourant", version=wedge_selection.profile_id,
                                       solver_selection=wedge_selection)
    # Both profiles can identify this test pair only because these fixtures
    # explicitly replace their binary hashes. Their element contracts stay apart.
    monkeypatch.setattr(cap, "_STARTER_SHA256", wedge_selection.starter_sha256)
    monkeypatch.setattr(cap, "_ENGINE_SHA256", wedge_selection.engine_sha256)
    old = cap.select_solver_profile(cap.EXPERIMENTAL_PYRAMID_PROFILE_ID,
                                   wedge_selection.starter_executable, wedge_selection.engine_executable)
    with pytest.raises(PrepError, match="Prism 6"):
        require_generated_mesh_support(mesh, solver="opencourant", version=old.profile_id, solver_selection=old)


def test_pair_and_single_process_thread_are_reverified(wedge_selection):
    requirement = cap.requirement_for_selection(wedge_selection)
    assert requirement["profile_id"] == cap.EXPERIMENTAL_SOLID_WEDGE_PROFILE_ID
    assert "starter_executable" not in requirement
    for arguments in ({"threads": 2}, {"processes": 2}):
        with pytest.raises(PrepError):
            cap.verify_solver_selection(wedge_selection, **arguments)
    with pytest.raises(PrepError):
        cap.select_solver_profile(wedge_selection.profile_id, wedge_selection.engine_executable,
                                  wedge_selection.starter_executable)
    Path(wedge_selection.engine_executable).write_text("changed binary")
    with pytest.raises(PrepError, match="바이너리 쌍"):
        cap.verify_solver_selection(wedge_selection)


@pytest.mark.parametrize("change", ("material", "formulation", "strain", "contact", "thermal", "mass_scaling",
                                    "thick_shell", "pyramid", "wrong_collapse"))
def test_profile_refuses_unmeasured_physical_options(wedge_selection, change):
    deck, _, _ = _deck("wedge", "extension", 17)
    engine = "/RUN/case/1\n1e-5\n"
    if change == "material":
        deck = deck.replace("/MAT/LAW1/1", "/MAT/LAW2/1")
    elif change in {"formulation", "strain"}:
        after = (1,4,0,0,0,0,1000,1) if change == "formulation" else (17,2,0,0,0,0,1000,1)
        deck = deck.replace(_integers(17,4,0,0,0,0,1000,1).rstrip(), _integers(*after).rstrip())
    elif change == "contact":
        deck += "/INTER/TYPE7/1\nContact\n"
    elif change == "thermal":
        deck += "/HEAT/MAT/1\nThermal\n"
    elif change == "mass_scaling":
        engine += "/DT/NODA/CST\n.9 1e-6\n"
    elif change == "thick_shell":
        deck = deck.replace("/BRICK/1", "/PENTA6/1")
    elif change == "pyramid":
        deck = _pyramid_deck("pyramid", "extension", 17)[0]
    else:
        deck = deck.replace(_integers(1,1,2,3,3,4,5,6,6), _integers(1,1,2,2,3,4,5,5,6))
    with pytest.raises(PrepError):
        cap.validate_solver_profile_decks([("case_0000.rad", deck.encode()), ("case_0001.rad", engine.encode())],
                                          cap.requirement_for_selection(wedge_selection))


def test_wedge_ignores_unused_properties_but_old_pyramid_contract_remains_strict(wedge_selection):
    unused = solid_block(99, "Unused Isolid1", element_family="hexa8")
    deck = _deck("wedge", "extension", 17)[0] + unused
    report = cap.validate_solver_profile_decks([("case.rad", deck.encode())],
                                               cap.requirement_for_selection(wedge_selection))
    assert report["property_count"] == report["part_count"] == 1
    referenced = deck.replace(_integers(1,1,0), _integers(99,1,0), 1)
    with pytest.raises(PrepError, match="Isolid17"):
        cap.validate_solver_profile_decks([("case.rad", referenced.encode())],
                                          cap.requirement_for_selection(wedge_selection))
    with pytest.raises(PrepError, match="Isolid17"):
        cap.validate_pyramid_profile_decks([("old.rad", (_pyramid_deck("pyramid", "extension", 17)[0] + unused).encode())])


def test_low_level_adoption_roundtrip_is_atomic_and_preserves_six_physical_nodes(wedge_selection, tmp_path):
    session = PrepSession()
    session.new_document("Wedge", {"mass": "Mg", "length": "mm", "time": "s"})
    material = session.create_material("Steel", 7.8e-9, 210000., .3)["card_id"]
    unused = session.create_solid_property("Unused Isolid1", element_family="hexa8")["card_id"]
    prop = session.create_solid_property("Measured solid wedge", element_family="solid_wedge6_experimental",
                                         solver_selection=wedge_selection)["card_id"]
    xyz = _geometry("wedge")[0]
    blocks = {"wedge": [[0,1,2,3,4,5]]}
    before = session.document.tokens()
    for choice, property_id in ((None, prop), (wedge_selection, unused)):
        with pytest.raises(PrepError):
            adopt_generated_mesh(session, xyz, blocks, length_unit="mm", material_id=material,
                                 property_id=property_id, solver_selection=choice)
        assert session.document.tokens() == before
    adopt_generated_mesh(session, xyz, blocks, length_unit="mm", material_id=material,
                         property_id=prop, solver_selection=wedge_selection)
    cell, = session.mesh_view()["cells"]
    assert cell["type"] == "wedge" and list(cell["nodes"]) == [1,2,3,4,5,6] and cell["formulation"] == "BRICK"
    after = session.document.tokens()
    session.undo(); assert session.document.tokens() == before
    session.redo(); assert session.document.tokens() == after
    project = tmp_path / "wedge.caeprep"
    session.save_project(project)
    restored = PrepSession(); restored.open_project(project)
    assert restored.mesh_view()["cells"][0]["type"] == "wedge"
    exported = tmp_path / "export" / "case_0000.rad"
    with pytest.raises(PrepError):
        restored.export_rad(exported)
    assert not exported.exists()
    restored.export_rad(exported, solver_selection=wedge_selection)
    text = exported.read_text()
    assert "/PENTA6" not in text and _integers(1,1,2,3,3,4,5,6,6).rstrip() in text
    again = PrepSession(); again.open_rad(exported)
    assert list(again.mesh_view()["cells"][0]["nodes"]) == [1,2,3,4,5,6]


def test_include_requires_profile_and_retains_parent_requirement(wedge_selection, tmp_path):
    path = tmp_path / "mesh.inc"
    path.write_text("preserve existing target")
    xyz = _geometry("wedge")[0]
    with pytest.raises(PrepError, match="PENTA6"):
        write_generated_rad(path, xyz, {"wedge": [[0,1,2,3,4,5]]}, material_id=1, property_id=1)
    assert path.read_text() == "preserve existing target"
    write_generated_rad(path, xyz, {"wedge": [[0,1,2,3,4,5]]}, material_id=1, property_id=1,
                        solver_selection=wedge_selection)
    assert cap.requirements_in_bytes(path.read_bytes()) == [cap.requirement_for_selection(wedge_selection)]
    assert "/PENTA6" not in path.read_text()


def test_native_projection_requires_matching_profile_and_explicit_marker(wedge_selection, tmp_path):
    original = _deck("wedge", "extension", 17)[0]
    marker = "# REA solid Wedge6 element 1\n"
    marked = original.replace("/BRICK/1\n", "/BRICK/1\n" + marker)
    for text, enabled, expected in ((original, True, "hexahedron"), (marked, False, "hexahedron"),
                                    (marked, True, "wedge")):
        projection = DeckResource(text.encode(), name="part.rad").mesh_projection(experimental_solid_wedge_mapping=enabled)
        assert projection["cells"][0]["type"] == expected
        assert len(projection["cells"][0]["nodes"]) == (6 if expected == "wedge" else 8)
    old_requirement = cap._profile_requirement(cap.EXPERIMENTAL_PYRAMID_PROFILE_ID)
    text = marked.replace("#RADIOSS STARTER\n", "#RADIOSS STARTER\n" + cap.requirement_comment(old_requirement) + "\n", 1)
    path = tmp_path / "wrong_profile.rad"; path.write_text(text)
    session = PrepSession(); session.open_rad(path)
    assert session.mesh_view()["cells"][0]["type"] == "hexahedron"


def test_wedge_runner_snapshot_and_restart_remain_bound_to_profile(wedge_selection, tmp_path):
    source = tmp_path / "source"; source.mkdir()
    requirement = cap.requirement_for_selection(wedge_selection)
    deck = _deck("wedge", "extension", 17)[0]
    deck = deck.replace("#RADIOSS STARTER\n", "#RADIOSS STARTER\n" + cap.requirement_comment(requirement) + "\n", 1)
    (source / "case_0000.rad").write_text(deck)
    for number in (1,2):
        (source / f"case_{number:04d}.rad").write_text(f"/RUN/case/{number}\n{number}e-5\n/TFILE/4\n1e-6\n")
    target = tmp_path / "no_profile"; target.mkdir()
    with pytest.raises(ValueError, match="명시적으로"):
        snapshot_radioss_input(source / "case_0000.rad", target)
    service = RunService(tmp_path / "runs")
    request = RunRequest(str(source / "case_0000.rad"), wedge_selection.starter_executable,
                         wedge_selection.engine_executable, solver_selection=wedge_selection, timeout=5)
    try:
        service.start(request); first = service.wait(6)
        assert first["state"] == "completed", first
        assert first["snapshot"]["physics_validation"]["profile_id"] == wedge_selection.profile_id
        resume = replace(request, starter=str(source / "case_0002.rad"), restart_from=first["workdir"])
        service.start(resume); second = service.wait(6)
        assert second["state"] == "completed", second
        assert second["solver_requirement"] == requirement
        service.start(replace(resume, solver_selection=None)); missing = service.wait(6)
        assert missing["state"] == "failed" and "같은 실험" in missing["error"]
    finally:
        assert service.close()
