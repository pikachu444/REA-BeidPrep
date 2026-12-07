"""Independent surface and basis checks for the native solid wedge encoding."""
import itertools

import numpy as np
import pytest

from caelab_prep.radioss.solid_wedge import (
    native_solid_wedge_nodes, solid_wedge_nodes_from_native,
)


def test_native_mapping_preserves_all_five_oriented_physical_faces():
    physical = (11, 19, 23, 37, 41, 53)
    native = native_solid_wedge_nodes(physical)
    # Independent outward BRICK face convention, with collapsed zero edges
    # removed. A fully collapsed face has no physical surface contribution.
    brick_faces = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                   (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))
    faces = []
    for face in brick_faces:
        row = []
        for index in face:
            if not row or row[-1] != native[index]:
                row.append(native[index])
        if row[-1] == row[0]:
            row.pop()
        if len(row) >= 3:
            faces.append(tuple(row))
    expected = ((11, 23, 19), (37, 41, 53), (11, 19, 41, 37),
                (19, 23, 53, 41), (23, 11, 37, 53))
    assert faces == list(expected)
    assert solid_wedge_nodes_from_native(native) == physical
    assert len(physical) == len(set(physical)) == 6


def test_collapsed_q1_basis_is_the_six_node_solid_wedge_basis():
    corners = np.array(((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),
                        (-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)))
    connection = np.array(native_solid_wedge_nodes(tuple(range(6))))
    for r, s, t in itertools.product((-.8, .15, .91), repeat=3):
        q1 = np.prod(1 + corners * (r, s, t), axis=1) / 8
        # Independent collapsed-cube -> triangular-prism coordinate map.
        x, y, z = (1+r)*(1-s)/4, (1+s)/2, (1+t)/2
        expected = ((1-x-y)*(1-z), x*(1-z), y*(1-z),
                    (1-x-y)*z, x*z, y*z)
        observed = [q1[connection == node].sum() for node in range(6)]
        np.testing.assert_allclose(observed, expected, rtol=2e-14, atol=1e-15)


@pytest.mark.parametrize("connection", [(1,2,3,4,5), (1,2,3,4,5,5), tuple(range(8))])
def test_generic_encoder_refuses_wrong_width_and_repeated_physical_nodes(connection):
    with pytest.raises(ValueError):
        native_solid_wedge_nodes(connection)


@pytest.mark.parametrize("connection", [tuple(range(8)), (1,2,3,4,5,5,5,5),
                                        (1,2,2,3,4,5,5,6), (1,2,3,3,4,5,1,1)])
def test_decoder_does_not_relabel_hex_pyramid_or_other_degenerate_patterns(connection):
    with pytest.raises(ValueError):
        solid_wedge_nodes_from_native(connection)
