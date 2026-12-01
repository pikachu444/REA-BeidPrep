"""Interior Tet improvement retains fixed shells and the original gates."""
from itertools import chain

import numpy as np
import pytest

from caelab_prep.adapters import hybrid_hex_core_worker as core
from caelab_prep.adapters.gmsh_quality import inspect_mesh_quality
from caelab_prep.cae_core.errors import PrepError


NODES = {1: (0.,0.,0.), 2: (1.,0.,0.), 3: (0.,1.,0.), 4: (0.,0.,1.)}
SKIN = [(1,3,2), (1,2,4), (2,3,4), (3,1,4)]
REQUEST = dict(min_scaled_jacobian=.025, min_tet_sicn=.08)


@pytest.fixture
def gmsh():
    sdk = pytest.importorskip("gmsh")
    sdk.initialize(readConfigFiles=False, interruptible=False)
    sdk.option.setNumber("General.Terminal", 0)
    sdk.option.setNumber("General.NumThreads", 1)
    sdk.option.setNumber("Mesh.Renumber", 0)
    yield sdk
    sdk.finalize()


def test_real_optimizer_improves_interior_star_and_retains_fixed_boundary(gmsh):
    gmsh.model.add("poor-interior-star")
    surface = gmsh.model.addDiscreteEntity(2, 1)
    core._add_nodes(gmsh.model, 2, surface, list(NODES), NODES)
    gmsh.model.mesh.addElementsByType(surface, 2, [], list(chain.from_iterable(SKIN)))
    loop = gmsh.model.geo.addSurfaceLoop([surface])
    volume = gmsh.model.geo.addVolume([loop]); gmsh.model.geo.synchronize()
    center = (.001, .001, .001)
    gmsh.model.mesh.addNodes(3, volume, [5], center)
    xyz = NODES | {5: center}
    tets = []
    for row in SKIN:
        tet = list(row) + [5]
        p = np.array([xyz[i] for i in tet])
        if np.linalg.det(p[1:]-p[0]) < 0:
            tet[0], tet[1] = tet[1], tet[0]
        tets.extend(tet)
    gmsh.model.mesh.addElementsByType(volume, 4, [], tets)
    before = inspect_mesh_quality(gmsh)["by_type"]["tet4"]
    assert before["min_scaled_jacobian"] < REQUEST["min_scaled_jacobian"]
    improved = core._improve_tet_annulus(gmsh, REQUEST)
    assert improved["applied"] and improved["method"] == "Netgen"
    assert improved["iterations"] == 1 and improved["discrete_entities"]
    nodes = core._coordinates(gmsh.model)
    assert {i: nodes[i] for i in NODES} == NODES
    assert core._connectivity(gmsh.model, 2, surface, 2, 3) == SKIN
    after = inspect_mesh_quality(gmsh)["by_type"]["tet4"]
    assert after["min_scaled_jacobian"] >= REQUEST["min_scaled_jacobian"]
    assert after["min_sicn"] >= REQUEST["min_tet_sicn"]
    assert after["measure"] == pytest.approx(1/6, rel=1e-12)
    assert not after["invalid_element_ids"]
    # Passing the requested floors does not perturb an already valid mesh.
    assert not core._improve_tet_annulus(gmsh, REQUEST)["applied"]


def test_post_optimizer_fixed_node_check_still_rejects_moved_boundary(gmsh, monkeypatch):
    def damaged(sdk, request):
        sdk.model.mesh.setNode(1, [.00001, 0., 0.], [])
        return {"applied": True}
    monkeypatch.setattr(core, "_improve_tet_annulus", damaged)
    with pytest.raises(PrepError, match="moved original nodes"):
        core._tet_fill(gmsh, NODES, [SKIN], 1, REQUEST)
    assert gmsh.model.getCurrent() != "annulus-1"


def test_optimizer_error_is_rejected_without_leaving_active_annulus(gmsh, monkeypatch):
    def failed(*args, **kwargs):
        raise RuntimeError("injected optimizer failure")
    monkeypatch.setattr(gmsh.model.mesh, "optimize", failed)
    # No Tet can meet this corner floor, so this forces an optimizer attempt.
    with pytest.raises(PrepError, match="optimization failed: injected"):
        core._tet_fill(gmsh, NODES, [SKIN], 1, dict(min_scaled_jacobian=.99, min_tet_sicn=.99))
    assert gmsh.model.getCurrent() != "annulus-1"
