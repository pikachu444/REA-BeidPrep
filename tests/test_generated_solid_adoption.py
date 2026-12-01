"""Real generated solids cross GUI-independent admission and native persistence."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from caelab_prep.adapters.gmsh_backend import GmshBackend
from caelab_prep.application import PrepSession
from caelab_prep.application.generated_mesh_adoption import read_generated_solid_candidate
from caelab_prep.application.hybrid_assembly import generate_hybrid_assembly
from caelab_prep.application.hybrid_hex_core import generate_hybrid_hex_core
from caelab_prep.application.revolved_mesh import build_revolved_sweep_candidate
from caelab_prep.cae_core.errors import PrepError
from test_mesh_adoption import _session, _state
from test_mesher_complex_3d_benchmarks import _write_fixture


def _assembly_source(path):
    gmsh = pytest.importorskip("gmsh")
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("two perforated plates")
        occ = gmsh.model.occ
        for z in (0., 1.):
            plate = occ.addBox(0, 0, z, 10, 8, 1)
            hole = occ.addCylinder(5, 4, z - .1, 0, 0, 1.2, 1.5)
            occ.cut([(3, plate)], [(3, hole)])
        occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    return path


@pytest.fixture(scope="module", params=["revolved", "tet_fallback", "assembly_fallback", "independent_fallback"])
def generated_solid(request, tmp_path_factory):
    pytest.importorskip("gmsh")
    folder = tmp_path_factory.mktemp(request.param)
    if request.param == "revolved":
        source, _ = _write_fixture("housing", folder)
        raw = GmshBackend(timeout=90).generate(source, folder / "assets", 3., dimension=3,
            structured_blocks=True, block_partition="revolved", quality_diagnostics=True,
            expected_coordinate_length_unit="mm")
        candidate = build_revolved_sweep_candidate(raw)
        assert {cell.element_type for cell in candidate.native.elements} == {5}
        saved = candidate.metadata_path
    else:
        if request.param == "tet_fallback":
            source, _ = _write_fixture("bracket", folder)
            generator, size = generate_hybrid_hex_core, 3.
        else:
            source = _assembly_source(folder / "plates.brep")
            generator, size = generate_hybrid_assembly, 1.4
        options = {"interface_policy": "independent"} if request.param == "independent_fallback" else {}
        candidate = generator(source, folder / "assets", length_unit="mm", core_size=100.,
                              boundary_size=size, allow_tet_fallback=True, **options)
        assert {cell.element_type for cell in candidate.native.elements} == {4}
        saved = candidate.report_path
    return source, saved, candidate


def _native(raw):
    """Independent fixed-width oracle for all records emitted in this test."""
    nodes, cells, parts = {}, {}, {}
    keyword, rows = "", []
    def consume():
        if keyword == "/NODE":
            for row in rows:
                identifier = int(row[:10])
                assert identifier not in nodes
                nodes[identifier] = tuple(float(row[i:i+20]) for i in (10, 30, 50))
        elif keyword.startswith(("/BRICK/", "/TETRA4/")):
            stop = 90 if keyword.startswith("/BRICK/") else 50
            for row in rows:
                identifier = int(row[:10])
                assert identifier not in cells
                cells[identifier] = (int(keyword.split("/")[2]),
                                    tuple(int(row[i:i+10]) for i in range(10, stop, 10)))
        elif keyword.startswith("/PART/"):
            parts[int(keyword.split("/")[2])] = (int(rows[1][:10]), int(rows[1][10:20]))
    for line in raw.decode("latin1").splitlines():
        if line.startswith("/"):
            consume(); keyword, rows = line, []
        elif line.strip() and not line.lstrip().startswith("#"):
            rows.append(line)
    consume()
    return nodes, cells, parts


def test_recover_adopt_once_undo_redo_reopen_new_process_and_export(generated_solid, tmp_path):
    source, saved, candidate = generated_solid
    recovered = read_generated_solid_candidate(saved)
    assert recovered == candidate
    native = recovered.to_native_mesh()
    original = {str(source): source.read_bytes(), **{a.path: Path(a.path).read_bytes() for a in native.assets}}
    session, material, prop = _session(native)
    before = _state(session)
    result = session.adopt_mesh_candidate(native, material_id=material, property_id=prop,
        expected_document_id=session.document.id, expected_revision=before[0],
        expected_document_epoch=session.describe()["document_epoch"])
    assert session.describe()["revision"] == before[0] + 1
    assert session.describe()["element_count"] == len(native.elements)
    after = _state(session)[1]
    session.undo(); assert _state(session)[1] == before[1]
    session.redo(); assert _state(session)[1] == after
    for path in original:
        with pytest.raises(PrepError) as error:
            session.export_rad(path)
        assert error.value.code == "source_overwrite"
    second = session.adopt_mesh_candidate(native, material_id=material, property_id=prop)
    assert set(second["node_id_map"].values()).isdisjoint(result["node_id_map"].values())
    assert set(second["element_id_map"].values()).isdisjoint(result["element_id_map"].values())
    session.undo(); assert _state(session)[1] == after
    project = tmp_path / "generated.caeprep"
    session.save_project(project)
    relocated = tmp_path / "relocated" / project.name
    relocated.parent.mkdir(); shutil.copy2(project, relocated)
    output = tmp_path / "new-process" / "generated_0000.rad"
    process = subprocess.run([sys.executable, "-m", "caelab_prep", "export", str(relocated),
                              "--output", str(output)], capture_output=True, text=True, timeout=30)
    assert process.returncode == 0, process.stdout + process.stderr
    nodes, cells, parts = _native(output.read_bytes())
    assert len(nodes) == len(native.nodes) and len(cells) == len(native.elements)
    assert set(parts.values()) == {(207, 41)}
    part_map = {old: int(next(c["keyword"] for c in session.list_cards() if c["id"] == new).split("/")[2])
                for old, new in result["part_id_map"].items()}
    for node in native.nodes:
        assert nodes[result["node_id_map"][node.id]] == pytest.approx(node.xyz, rel=1e-12, abs=1e-12)
    for cell in native.elements:
        assert cells[result["element_id_map"][cell.id]] == (
            part_map[cell.part_uuid], tuple(result["node_id_map"][n] for n in cell.node_ids))
    reopened = PrepSession(); reopened.open_project(relocated)
    assert reopened.describe()["element_count"] == len(native.elements)
    with pytest.raises(PrepError) as error:
        reopened.export_rad(source)
    assert error.value.code == "source_overwrite"
    assert all(Path(path).read_bytes() == content for path, content in original.items())


@pytest.mark.parametrize("generated_solid", ["independent_fallback"], indirect=True)
def test_independent_assembly_preserves_coincident_nodes_and_part_ownership(generated_solid):
    _, saved, candidate = generated_solid
    recovered = read_generated_solid_candidate(saved)
    assert recovered.report["preparation"]["interface_policy"] == "independent"
    mapping = recovered.report["preparation"]["source_volume_map"]
    assert len(mapping) == len(recovered.native.parts) == 2
    assert len({row["source_backend_tag"] for row in mapping}) == 2
    assert {row["backend_tag"] for row in mapping} == {int(tag) for tag in recovered.report["parts"]}
    nodes = {node.id: node.xyz for node in recovered.native.nodes}
    part_nodes = [{node for cell in recovered.native.elements if cell.part_uuid == part.uuid
                   for node in cell.node_ids} for part in recovered.native.parts]
    assert part_nodes[0].isdisjoint(part_nodes[1])
    coincident = {nodes[node] for node in part_nodes[0]} & {nodes[node] for node in part_nodes[1]}
    assert coincident, "The touching plates must exercise equal coordinates with separate node IDs."
    for used in part_nodes:
        assert len(used) == len({nodes[node] for node in used})
    session, material, prop = _session(recovered.native)
    adopted = session.adopt_mesh_candidate(recovered.native, material_id=material, property_id=prop)
    assert len(adopted["part_id_map"]) == 2
    assert len(set(adopted["node_id_map"].values())) == len(nodes)


@pytest.mark.parametrize("generated_solid", ["independent_fallback"], indirect=True)
@pytest.mark.parametrize("policy", ["conformal", "unknown", None])
def test_saved_assembly_cannot_change_its_interface_policy(generated_solid, policy, tmp_path):
    _, saved, _ = generated_solid
    folder = tmp_path / "altered-report"
    shutil.copytree(saved.parent, folder)
    path = folder / saved.name
    report = json.loads(path.read_text())
    report["preparation"]["interface_policy"] = policy
    path.write_text(json.dumps(report))
    with pytest.raises(PrepError, match="interface policies"):
        read_generated_solid_candidate(path)


@pytest.mark.parametrize("generated_solid", ["independent_fallback"], indirect=True)
@pytest.mark.parametrize("change,message", [
    ("operation", "topology was changed"),
    ("swapped_sources", "original CAD face ownership"),
    ("source_faces", "original CAD face ownership"),
    ("source_volume", "exact CAD volume"),
])
def test_saved_independent_assembly_rechecks_original_body_preservation(
        generated_solid, change, message, tmp_path):
    _, saved, _ = generated_solid
    folder = tmp_path / "altered-source-record"
    shutil.copytree(saved.parent, folder)
    path = folder / saved.name
    report = json.loads(path.read_text())
    preparation = report["preparation"]
    first, second = preparation["source_volume_map"]
    if change == "operation":
        preparation["operation"] = "occ.fragment"
    elif change == "swapped_sources":
        first["source_backend_tag"], second["source_backend_tag"] = (
            second["source_backend_tag"], first["source_backend_tag"])
    elif change == "source_faces":
        first["source_face_tags"] = []
    else:
        first["source_volume"] = 12345.
    path.write_text(json.dumps(report))
    with pytest.raises(PrepError, match=message):
        read_generated_solid_candidate(path)


@pytest.mark.parametrize("generated_solid", ["assembly_fallback"], indirect=True)
def test_legacy_assembly_without_policy_remains_conformal(generated_solid, tmp_path):
    _, saved, candidate = generated_solid
    folder = tmp_path / "legacy-conformal"
    shutil.copytree(saved.parent, folder)
    request_path = folder / "request.json"
    request = json.loads(request_path.read_text())
    request.pop("interface_policy")
    request_path.write_text(json.dumps(request))
    report_path = folder / saved.name
    report = json.loads(report_path.read_text())
    report["preparation"].pop("interface_policy")
    report["assets"]["request"]["sha256"] = sha256(request_path.read_bytes()).hexdigest()
    report_path.write_text(json.dumps(report))
    recovered = read_generated_solid_candidate(report_path)
    assert recovered.native.nodes == candidate.native.nodes
    assert recovered.native.elements == candidate.native.elements
    assert recovered.native.parts == candidate.native.parts


def test_forged_geometry_ownership_and_coordinate_loss_are_atomic(generated_solid, monkeypatch):
    from caelab_prep.application import session as implementation
    _, _, candidate = generated_solid
    native = candidate.native
    session, material, prop = _session(native)
    before = _state(session)
    node, cell, part = native.nodes[0], native.elements[0], native.parts[0]
    for forged in (
        replace(native, nodes=(replace(node, xyz=(node.xyz[0] + .01, *node.xyz[1:])), *native.nodes[1:])),
        replace(native, elements=native.elements[:-1]),
        replace(native, elements=(replace(cell, node_ids=tuple(reversed(cell.node_ids))), *native.elements[1:])),
        replace(native, parts=(replace(part, element_ids=part.element_ids[:-1]), *native.parts[1:])),
        replace(native, length_unit="m"),
    ):
        with pytest.raises(PrepError):
            session.adopt_mesh_candidate(forged, material_id=material, property_id=prop)
        assert _state(session) == before
    monkeypatch.setattr(implementation, "real", lambda value: f"{value:20.0f}")
    with pytest.raises(PrepError) as error:
        session.adopt_mesh_candidate(native, material_id=material, property_id=prop)
    assert error.value.code == "native_precision" and _state(session) == before


def test_mutated_asset_unit_and_wrong_property_leave_no_command(generated_solid):
    _, _, candidate = generated_solid
    native = candidate.native
    session, material, prop = _session(native)
    shell = session.create_shell_property("Wrong shell", .1)["card_id"]
    before = _state(session)
    with pytest.raises(PrepError) as error:
        session.adopt_mesh_candidate(native, material_id=material, property_id=shell)
    assert error.value.code == "incompatible_property" and _state(session) == before
    asset = Path(next(a.path for a in native.assets if a.kind == "msh"))
    data = asset.read_bytes()
    try:
        asset.write_bytes(data + b"\n# changed since preview\n")
        with pytest.raises(PrepError) as error:
            session.adopt_mesh_candidate(native, material_id=material, property_id=prop)
        assert error.value.code == "candidate_changed" and _state(session) == before
    finally:
        asset.write_bytes(data)
    session, material, prop = _session(native, "m")
    before = _state(session)
    with pytest.raises(PrepError) as error:
        session.adopt_mesh_candidate(native, material_id=material, property_id=prop)
    assert error.value.code == "unit_mismatch" and _state(session) == before


@pytest.mark.parametrize("generated_solid", ["revolved"], indirect=True)
@pytest.mark.parametrize("formulation", [0, 17])
def test_revolved_requires_explicit_verified_hex_formulation(generated_solid, formulation, tmp_path):
    _, _, candidate = generated_solid
    session, material, prop = _session(candidate.native)
    text = session.card_text(prop)
    lines = text.splitlines(keepends=True)
    lines[2] = f"{formulation:10d}" + lines[2][10:]
    deck = tmp_path / "unsupported-formulation.rad"
    session.export_rad(deck)
    deck.write_bytes(deck.read_bytes().replace(text.encode("latin1"), "".join(lines).encode("latin1")))
    session.open_rad(deck)
    material = next(card["id"] for card in session.list_cards() if card["keyword"] == "/MAT/LAW1/41")
    prop = next(card["id"] for card in session.list_cards() if card["keyword"] == "/PROP/SOLID/207")
    before = _state(session)
    with pytest.raises(PrepError, match="Isolid=1") as error:
        session.adopt_mesh_candidate(candidate.native, material_id=material, property_id=prop)
    assert error.value.code == "incompatible_property" and _state(session) == before


@pytest.mark.parametrize("generated_solid", ["tet_fallback"], indirect=True)
def test_legacy_hybrid_requires_hash_verified_original_source_link(generated_solid, tmp_path):
    source, report, _ = generated_solid
    legacy = tmp_path / "legacy"
    shutil.copytree(report.parent, legacy)
    path = legacy / "report.json"
    raw = json.loads(path.read_text())
    del raw["source_original_path"]
    path.write_text(json.dumps(raw))
    report_bytes = path.read_bytes()
    candidate = read_generated_solid_candidate(path)
    session, material, prop = _session(candidate.native)
    before = _state(session)
    with pytest.raises(PrepError) as error:
        session.adopt_mesh_candidate(candidate.native, material_id=material, property_id=prop)
    assert error.value.code == "original_source_required" and _state(session) == before
    wrong = tmp_path / "unrelated.step"
    wrong.write_bytes(b"wrong source")
    with pytest.raises(PrepError, match="does not match the saved source snapshot"):
        read_generated_solid_candidate(path, source_path=wrong)
    linked = read_generated_solid_candidate(path, source_path=source)
    session.adopt_mesh_candidate(linked.native, material_id=material, property_id=prop)
    with pytest.raises(PrepError) as error:
        session.export_rad(source)
    assert error.value.code == "source_overwrite"
    assert path.read_bytes() == report_bytes


def test_relocated_candidate_bundle_recovers_without_old_paths(generated_solid, tmp_path):
    source, metadata, candidate = generated_solid
    original = candidate.native
    destination = tmp_path / "recovered-bundle"
    shutil.copytree(metadata.parent, destination)
    stored_metadata = metadata.read_bytes()
    unavailable = metadata.parent.with_name(metadata.parent.name + "-unavailable")
    metadata.parent.rename(unavailable)
    try:
        assert not metadata.exists()
        recovered = read_generated_solid_candidate(destination / metadata.name)
        assert replace(recovered.native, assets=original.assets) == original
        assert all(Path(a.path).parent == destination for a in recovered.native.assets)
        assert (destination / metadata.name).read_bytes() == stored_metadata
        session, material, prop = _session(recovered.native)
        session.adopt_mesh_candidate(recovered.native, material_id=material, property_id=prop)
        with pytest.raises(PrepError) as error:
            session.export_rad(source)
        assert error.value.code == "source_overwrite"
        captured = Path(next(a.path for a in recovered.native.assets if a.kind == "source"))
        captured.write_bytes(b"changed captured CAD")
        with pytest.raises(PrepError):
            read_generated_solid_candidate(destination / metadata.name)
    finally:
        unavailable.rename(metadata.parent)


@pytest.fixture(scope="module")
def mixed_candidate(tmp_path_factory):
    from test_hybrid_hex_core import _write_brep
    folder = tmp_path_factory.mktemp("mixed-solid-refusal")
    source = _write_brep(folder / "box.brep", "solid")
    candidate = generate_hybrid_hex_core(source, folder / "assets", length_unit="mm",
                                         core_size=2., boundary_size=2.)
    assert {cell.element_type for cell in candidate.native.elements} == {4, 5, 7}
    return candidate


def test_mixed_pyramid_is_recoverable_but_never_silently_dropped(mixed_candidate):
    candidate = read_generated_solid_candidate(mixed_candidate.report_path)
    assert candidate == mixed_candidate
    session, material, prop = _session(candidate.native)
    before = _state(session)
    with pytest.raises(PrepError, match="Pyramid5.*physical-output") as error:
        session.adopt_mesh_candidate(candidate.native, material_id=material, property_id=prop)
    assert error.value.code == "solver_element_unsupported" and _state(session) == before
