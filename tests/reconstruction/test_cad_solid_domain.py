"""An explicit 3-D domain preserves all solid shells and source-entity identity."""
from hashlib import sha256
import json

import numpy as np
import pytest

occ = pytest.importorskip("netgen.occ")

from caelab_prep.reconstruction.cad_mesh_pipeline import CadTopology
from caelab_prep.reconstruction.cad_solid_domain import select_single_solid_domain, validate_seed_domain
from caelab_prep.adapters.pyramid_free_netgen import _seed_metadata


def _source(tmp_path, shape):
    path = tmp_path / "original.brep"
    shape.WriteBrep(str(path))
    return path, CadTopology({"path": str(path), "dimension": 3})


def test_single_solid_excludes_only_independent_context_and_keeps_exact_source(tmp_path):
    box = occ.Box(occ.Pnt(0, 0, 0), occ.Pnt(2, 3, 4))
    context = occ.WorkPlane().Rectangle(2, 3).Face()
    path, original = _source(tmp_path, occ.Compound([context, box]))
    before = path.read_bytes()
    selected = select_single_solid_domain(original)
    info = selected.solid_domain_selection
    assert original.face_count == 7 and selected.face_count == 6
    assert selected.solid_count == 1 and selected.complete.solids[0] == original.complete.solids[0]
    assert selected.complete.solids[0].mass == pytest.approx(24.)
    assert info["inventory"]["faces"] == {"source": 7, "solid_domain": 6}
    assert len(info["excluded_lower_dimensional_entities"]["faces"]) == 1
    assert info["all_original_solid_faces_retained"] and not info["cad_geometry_modified"]
    for kind, indices in info["domain_to_source"].items():
        source_shapes, domain_shapes = list(getattr(original.complete, kind)), list(getattr(selected.complete, kind))
        assert all(source_shapes[index] == shape for index, shape in zip(indices, domain_shapes))
    arrays = _seed_metadata({}, selected, sha256(before).hexdigest(), "test")
    assert len(arrays["cad_face_areas"]) == 6
    assert str(arrays["source_sha256"]) == sha256(before).hexdigest()
    assert "cad_domain_selection" in arrays
    assert path.read_bytes() == before and original.face_count == 7


def test_inner_cavity_shell_is_part_of_the_same_original_solid(tmp_path):
    outer = occ.Box(occ.Pnt(0, 0, 0), occ.Pnt(4, 4, 4))
    inner = occ.Box(occ.Pnt(1, 1, 1), occ.Pnt(3, 3, 3))
    path, original = _source(tmp_path, occ.Compound([outer-inner, occ.WorkPlane().Rectangle(1, 1).Face()]))
    selected = select_single_solid_domain(original)
    assert original.face_count == 13 and selected.face_count == 12
    assert len(selected.complete.shape.shells) == 2
    assert selected.complete.solids[0].mass == pytest.approx(56.)
    assert all(owners == ["solid:0"] for owners in selected.cad_face_bodies)
    assert set(selected.face_map) == set(range(12))
    assert len(selected.solid_domain_selection["excluded_lower_dimensional_entities"]["faces"]) == 1


def test_multiple_bodies_are_rejected_without_selecting_or_losing_one(tmp_path):
    first = occ.Box(occ.Pnt(0, 0, 0), occ.Pnt(1, 1, 1))
    second = occ.Box(occ.Pnt(3, 0, 0), occ.Pnt(4, 1, 1))
    path, original = _source(tmp_path, occ.Compound([first, second]))
    before = path.read_bytes()
    with pytest.raises(ValueError, match="exactly one"):
        select_single_solid_domain(original)
    assert path.read_bytes() == before and original.solid_count == 2 and original.face_count == 12


def test_repair_seed_ids_must_match_the_same_selected_domain(tmp_path):
    solid = occ.Box(occ.Pnt(0, 0, 0), occ.Pnt(2, 3, 4))
    context = occ.WorkPlane().Rectangle(2, 3).Face()
    _, original = _source(tmp_path, occ.Compound([context, solid]))
    selected = select_single_solid_domain(original)
    arrays = _seed_metadata({}, selected, 'a'*64, 'test')
    validate_seed_domain(selected, arrays)
    changed = json.loads(str(arrays['cad_domain_selection']))
    changed['domain_to_source']['faces'][:2] = changed['domain_to_source']['faces'][1::-1]
    with pytest.raises(ValueError, match='different original CAD domain'):
        validate_seed_domain(selected, {**arrays, 'cad_domain_selection': np.asarray(json.dumps(changed))})
    with pytest.raises(ValueError, match='legacy CAD mapping'):
        validate_seed_domain(selected, {k:v for k,v in arrays.items() if k != 'cad_domain_selection'})


def test_legacy_seed_mapping_is_compatible_only_with_an_unchanged_source_index_space(tmp_path):
    _, original = _source(tmp_path, occ.Box(occ.Pnt(0, 0, 0), occ.Pnt(2, 3, 4)))
    selected = select_single_solid_domain(original)
    validate_seed_domain(selected, {})
    selected.solid_domain_selection['domain_to_source']['faces'][:2] = [1, 0]
    with pytest.raises(ValueError, match='legacy CAD mapping'):
        validate_seed_domain(selected, {})
