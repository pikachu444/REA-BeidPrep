"""Actual SDK reopen, portable source identity, geometry and native admission."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
from threading import Event

import numpy as np
import pytest

from caelab_prep.application.pyramid_free import load_pyramid_free_candidate, package_assets
from caelab_prep.application.generated_mesh_adoption import GeneratedSolidAdmission
from caelab_prep.cae_core.errors import PrepError


@pytest.fixture(scope="module")
def mixed_package(tmp_path_factory):
    gmsh = pytest.importorskip("gmsh")
    from caelab_prep.adapters.pyramid_free_mesh import refine_tetrahedral_model, audit_reopened_model
    from caelab_prep.adapters.pyramid_free_provenance import bind_gmsh_seed
    root = tmp_path_factory.mktemp("real-pyramid-free")
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.option.setNumber("Mesh.Binary", 1)
        gmsh.option.setNumber("Mesh.MshFileVersion", 4.1)
        gmsh.option.setNumber("Mesh.SaveAll", 1)
        gmsh.model.occ.addBox(0, 0, 0, 2, 3, 4)
        gmsh.model.occ.synchronize()
        gmsh.write(str(root / "source.brep"))
        shutil.copyfile(root / "source.brep", root / "original-input.brep")
        gmsh.option.setNumber("Mesh.MeshSizeMax", 1)
        gmsh.option.setNumber("Mesh.MeshSizeMin", 1)
        gmsh.model.mesh.generate(3)
        gmsh.write(str(root / "seed.msh"))
        bind_gmsh_seed(root / "seed.msh", root / "source.brep")
        counts = {tag: len(gmsh.model.mesh.getElementsByType(2, tag)[0]) for _, tag in gmsh.model.getEntities(2)}
        info, skin = refine_tetrahedral_model(gmsh.model)
        gmsh.write(str(root / "mesh.msh"))
        gmsh.clear()
        gmsh.open(str(root / "mesh.msh"))
        report = audit_reopened_model(gmsh.model, cad_volume=24., source_face_counts=counts,
            expected_skin=skin, expected_curves=info["oriented_curves"])
        assert report["accepted"]
        report.update(method="ordered-simplex-thirding", source_cad="source.brep", seed_checkpoint="seed.msh",
            source_original_path=str(root / "original-input.brep"), original_input_paths=[str(root / "original-input.brep")],
            sha256=sha256((root / "source.brep").read_bytes()).hexdigest(),
            seed_checkpoint_sha256=sha256((root / "seed.msh").read_bytes()).hexdigest(),
            mesh_sha256=sha256((root / "mesh.msh").read_bytes()).hexdigest())
        (root / "report.json").write_text(json.dumps(report))
    finally:
        gmsh.finalize()
    return root


def test_real_package_keeps_all_families_and_survives_relocation(mixed_package, tmp_path):
    candidate = load_pyramid_free_candidate(mixed_package)
    assert candidate.admissible and candidate.audit["cad_faces"] == 6
    assert all(not array.flags.writeable for array in candidate.arrays.values())
    assert all(len(candidate.arrays[name]) > 0 for name in ("tetrahedra", "hexahedra", "wedges"))
    native = candidate.to_native_mesh()
    admission = GeneratedSolidAdmission.read(native, solver_adoption=False)
    assert admission.minimum_scaled_jacobian == .025
    assert str(mixed_package / "original-input.brep") in admission.original_input_paths
    admission.validate_coordinates({n.id: n.xyz for n in native.nodes})
    saved = candidate.save(tmp_path)
    relocated = tmp_path / "renamed"
    saved.rename(relocated)
    restored = load_pyramid_free_candidate(relocated / "report.json")
    assert restored.mesh_uuid == candidate.mesh_uuid
    assert restored.to_native_mesh().elements == native.elements
    assert {cell.element_type for cell in native.elements} == {4, 5, 6}
    assert sum(q["volume"] for q in restored.audit["quality"].values()) == pytest.approx(24)


def test_native_values_must_match_every_saved_element(mixed_package):
    native = load_pyramid_free_candidate(mixed_package).to_native_mesh()
    first = native.elements[0]
    changed = replace(first, node_ids=tuple(reversed(first.node_ids)))
    with pytest.raises(PrepError, match="connectivity"):
        GeneratedSolidAdmission.read(replace(native, elements=(changed, *native.elements[1:])), solver_adoption=False)


def test_changed_boundary_is_rejected_even_with_updated_report_hash(mixed_package, tmp_path):
    gmsh = pytest.importorskip("gmsh")
    package = tmp_path / "changed"
    shutil.copytree(mixed_package, package)
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.Binary", 1)
        gmsh.option.setNumber("Mesh.SaveAll", 1)
        gmsh.open(str(package / "mesh.msh"))
        node = int(gmsh.model.mesh.getElementsByType(2)[1][0])
        xyz, params, _, _ = gmsh.model.mesh.getNode(node)
        gmsh.model.mesh.setNode(node, xyz + .0001, params)
        gmsh.write(str(package / "mesh.msh"))
    finally:
        gmsh.finalize()
    report = json.loads((package / "report.json").read_text())
    report["mesh_sha256"] = sha256((package / "mesh.msh").read_bytes()).hexdigest()
    (package / "report.json").write_text(json.dumps(report))
    with pytest.raises(PrepError, match="boundary"):
        load_pyramid_free_candidate(package)


def test_same_volume_translated_cad_cannot_replace_the_seed_source(mixed_package, tmp_path):
    gmsh = pytest.importorskip("gmsh")
    package = tmp_path / "wrong-cad"
    shutil.copytree(mixed_package, package)
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addBox(20, 30, 40, 2, 3, 4)
        gmsh.model.occ.synchronize()
        gmsh.write(str(package / "source.brep"))
    finally:
        gmsh.finalize()
    report = json.loads((package / "report.json").read_text())
    report["sha256"] = sha256((package / "source.brep").read_bytes()).hexdigest()
    (package / "report.json").write_text(json.dumps(report))
    with pytest.raises(PrepError, match="different original CAD"):
        load_pyramid_free_candidate(package)


def test_cancelled_open_leaves_saved_package_unchanged(mixed_package):
    before = package_assets(mixed_package)[2]
    cancel = Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        load_pyramid_free_candidate(mixed_package, cancel=cancel)
    assert package_assets(mixed_package)[2] == before


def test_adoption_cancellation_reaches_nested_inspections_and_resets(mixed_package):
    from caelab_prep.application.tet_hex_conversion import cancellation_scope
    from caelab_prep.reconstruction.meshing_process import current_cancellation
    candidate = load_pyramid_free_candidate(mixed_package)
    native = candidate.to_native_mesh()
    cancel = Event()
    cancel.set()
    with cancellation_scope(cancel):
        with pytest.raises(InterruptedError):
            candidate.to_native_mesh()
        with pytest.raises(InterruptedError):
            GeneratedSolidAdmission.read(native, solver_adoption=False)
    assert current_cancellation() is None
    assert candidate.to_native_mesh() == native


def test_saved_asset_names_cannot_escape_package(mixed_package, tmp_path):
    package = tmp_path / "invalid"
    shutil.copytree(mixed_package, package)
    report = json.loads((package / "report.json").read_text())
    report["seed_checkpoint"] = "../seed.msh"
    (package / "report.json").write_text(json.dumps(report))
    with pytest.raises(PrepError, match="together"):
        load_pyramid_free_candidate(package)
