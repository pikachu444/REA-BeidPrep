import json
from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.drag_geometry import node_normals,selection_plane,ray_plane,ray_axis_parameter


@pytest.mark.parametrize("case",json.loads((Path(__file__).parent/'fixtures/drag-geometry-oracle.json').read_text())['normal_cases'])
def test_averaged_normals_against_original_bytecode(case):
    p={int(k):v for k,v in case['points'].items()};e={int(k):v for k,v in case['elements'].items()}
    actual=node_normals(p,e);expected={int(k):v for k,v in case['normals'].items()}
    assert actual.keys()==expected.keys()
    for n in actual:np.testing.assert_allclose(actual[n],expected[n],rtol=1e-14,atol=1e-14)


def test_ray_constraint_edge_on_rejection_and_exact_intersections():
    np.testing.assert_allclose(ray_plane((1,2,5),(1,2,-5),(0,0,0),(0,0,1)),(1,2,0))
    assert ray_plane((1,2,5),(1,2,-5),(0,0,0),(1,0,.01)) is None
    assert ray_axis_parameter((1,2,5),(1,2,-5),(0,0,0),(0,0,1)) is None
    assert ray_axis_parameter((3,2,5),(3,2,-5),(0,0,0),(1,0,0))==3


def test_cancelled_normals_use_explicit_view_plane():
    n,fallback=selection_plane({1:(0,0,0),2:(1,0,0),3:(0,1,0)},[(1,2,3),(3,2,1)],[1],(1,0,0))
    assert fallback
    np.testing.assert_array_equal(n,(1,0,0))
