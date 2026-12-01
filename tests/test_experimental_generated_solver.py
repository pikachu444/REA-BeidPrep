from dataclasses import replace

import pytest

from caelab_prep.application import solver_capabilities as cap
from caelab_prep.application.mesh_candidates import MeshCell, MeshNode, MeshPart, NativeMesh
from caelab_prep.application.mesher_solver_gate import require_generated_mesh_support
from caelab_prep.cae_core import PrepError
from caelab_prep.radioss.modeling import solid_block
from test_generated_mixed_solver import _deck, _geometry
from test_solver_capabilities import selected_pair


def mixed_mesh():
    nodes, bricks, tets, _ = _geometry("mixed")
    part = MeshPart("mixed", 3, 1, "Mixed", (1, 2, 3))
    cells = (MeshCell(1, 3, 5, "Hexahedron 8", 1, bricks[0][1], part.uuid),
             MeshCell(2, 3, 7, "Pyramid 5", 1, bricks[1][1][:5], part.uuid),
             MeshCell(3, 3, 4, "Tetrahedron 4", 1, tets[0][1], part.uuid))
    return NativeMesh(nodes=tuple(MeshNode(i, p) for i, p in enumerate(nodes, 1)),
        elements=cells, parts=(part,), length_unit="mm", geometry_resource_uuid=None,
        mesh_uuid="mixed", dimension=3, inventory=(), omitted_boundary_cells=0,
        unused_node_ids=(), assets=())


def test_explicit_experimental_support_does_not_unlock_release_or_disguised_hex(selected_pair):
    selection, _ = selected_pair
    mesh = mixed_mesh()
    with pytest.raises(PrepError):
        require_generated_mesh_support(mesh, solver="opencourant", version="20261011")
    with pytest.raises(PrepError):
        require_generated_mesh_support(mesh, solver="opencourant", version="20261011", solver_selection=selection)
    assert require_generated_mesh_support(mesh, solver="opencourant", version=selection.profile_id,
        solver_selection=selection) == ("/BRICK", "/BRICK:Pyramid5", "/TETRA4")
    pyramid = mesh.elements[1]
    disguised = replace(mesh, elements=(replace(pyramid, element_type=5, element_name="Hexahedron 8",
        node_ids=(*pyramid.node_ids[:4], *(pyramid.node_ids[-1],) * 4)),))
    with pytest.raises(PrepError):
        require_generated_mesh_support(disguised, solver="opencourant", version=selection.profile_id,
            solver_selection=selection)


def test_experimental_writer_matches_measured_property_without_changing_existing_profiles():
    deck, _, _ = _deck("mixed", "extension", 17)
    before, after = deck.split("/PROP/SOLID/1\n", 1)
    _, after = after.split("/NODE\n", 1)
    native = before + solid_block(1, "Experimental", element_family="pyramid5_experimental") + "/NODE\n" + after
    assert cap.validate_pyramid_profile_decks([("mixed.rad", native.encode())])["element_count"] == 3
    for family in ("tetra4", "tetra10", "hexa8"):
        assert int(solid_block(1, "Existing", element_family=family).splitlines()[2][:10]) == 1
