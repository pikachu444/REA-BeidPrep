"""The native field backend must close the exact HXT diagonal and retain CAD classifications."""

import json

import pytest

from caelab_prep.adapters.field_hex_transition import audit_solid, conform_cells, trihedron_splits
from caelab_prep.adapters.hybrid_hex_core_geometry import CELL_FACES
from caelab_prep.adapters.msh_worker import read_msh
from caelab_prep.application.field_hex import generate_field_hex_candidate, verify_field_export
from caelab_prep.application.generated_mesh_adoption import GeneratedSolidAdmission, read_generated_solid_candidate
from caelab_prep.cae_core.errors import PrepError
from test_hybrid_hex_core import _write_brep


def test_two_tet_neighbors_retain_actual_diagonal_and_hex_core():
    points = dict(enumerate(((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
                             (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1), (.5, .5, 2))))
    def add(xyz):
        tag = len(points)
        points[tag] = tuple(xyz)
        return tag
    host = tuple(range(8))
    tets = [(4, 5, 7, 8), (5, 6, 7, 8)]
    def faces(cell, family):
        return [tuple(cell[i] for i in idx) for idx in CELL_FACES[family]]
    skin = [face for face in faces(host, 5) if set(face) != {4, 5, 6, 7}]
    for cell in tets:
        skin.extend(face for face in faces(cell, 4) if 8 in face and set(face) != {5, 7, 8})
    cells, stats = conform_cells(points, {4: tets, 5: [host], 140: [(4, 5, 6, 7)]}, add)
    assert stats["trihedron_interfaces"] == 1
    assert set(cells) == {4, 5, 7} and cells[4][:2] == tets
    assert audit_solid(cells, skin)[0]["exterior_faces"] == len(skin)
    # A rotated 140 selects the other diagonal: these actual fine neighbors must reject it.
    changed, _ = conform_cells(points, {4: tets, 5: [host], 140: [(5, 6, 7, 4)]}, add)
    with pytest.raises(ValueError, match="CAD facets differ"):
        audit_solid(changed, skin)
    with pytest.raises(ValueError, match="Duplicate"):
        trihedron_splits([(4, 5, 6, 7), (5, 6, 7, 4)])


@pytest.mark.parametrize("geometry", ["free-point", "free-curve"])
def test_unowned_cad_never_publishes_field_candidate(tmp_path, geometry):
    source = _write_brep(tmp_path / "free.brep", geometry)
    with pytest.raises(PrepError, match="unowned faces, curves or points") as error:
        generate_field_hex_candidate(source, tmp_path / "assets", 1.5)
    assert error.value.code == "invalid_cad_ownership"
    assert not list((tmp_path / "assets").iterdir())


def test_public_field_candidate_reopens_all_cad_and_volume_records(tmp_path, monkeypatch):
    pytest.importorskip("scipy")
    source = _write_brep(tmp_path / "solid.brep", "box")
    monkeypatch.chdir(tmp_path)
    candidate = generate_field_hex_candidate(source, tmp_path / "assets", 1.8)
    assert read_generated_solid_candidate(candidate.report_path).native == candidate.native
    assert not (tmp_path / "new_points.pos").exists()
    assert {f.name for f in candidate.mesh_path.parent.iterdir()} == {"source.brep", "mesh.msh", "request.json", "report.json"}
    assert set(candidate.quality) == {"hex8", "tet4", "pyramid5"}
    assert 0 < candidate.core_audit["hex_volume_fraction"] < 1
    assert candidate.core_audit["trihedron_interfaces"] > 0
    report = json.loads(candidate.report_path.read_text(encoding="utf8"))
    raw = read_msh(candidate.mesh_path)
    assert {b["element_type"] for b in raw["blocks"]} == {15, 1, 2, 3, 4, 5, 7}
    assert candidate.native.omitted_boundary_cells == sum(len(b["ids"]) for b in raw["blocks"] if b["dimension"] < 3)
    assert GeneratedSolidAdmission.read(candidate.native, solver_adoption=False).volumes == {report["solid"]: candidate.mesh_volume}
    with pytest.raises(PrepError, match="Pyramid5"):
        GeneratedSolidAdmission.read(candidate.native)
    quad = next(b for b in raw["blocks"] if b["element_type"] == 3)
    quad["connectivity"][0].reverse()
    with pytest.raises(ValueError, match="oriented connectivity"):
        verify_field_export(raw, report)
