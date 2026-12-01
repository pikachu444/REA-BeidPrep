"""Face presence must not turn an unfinished kernel front into a valid mesh."""
from types import SimpleNamespace

import numpy as np
import pytest

from caelab_prep.reconstruction.cad_mesh_pipeline import CadSurfaceConverter


def converter(face_edges, edge_keys):
    topology = SimpleNamespace(
        chosen=list(range(len(face_edges))),
        complete=SimpleNamespace(faces=[SimpleNamespace(edges=e) for e in face_edges]),
        original_edges={e: i for i, e in enumerate(edge_keys)},
    )
    return CadSurfaceConverter(topology, SimpleNamespace())


def arrays(triangles, tags, boundaries, boundary_tags, quads=(), quad_tags=()):
    return {
        "triangles": np.asarray(triangles, np.int64).reshape(-1, 3),
        "face_ids": np.asarray(tags, np.int64),
        "quads": np.asarray(quads, np.int64).reshape(-1, 4),
        "quad_face_ids": np.asarray(quad_tags, np.int64),
        "boundary_edges": np.asarray(boundaries, np.int64).reshape(-1, 2),
        "boundary_edge_ids": np.asarray(boundary_tags, np.int64),
    }


def test_real_open_boundary_is_valid_but_an_unfinished_front_is_rejected():
    check = converter([[0, 1, 2, 3]], [0, 1, 2, 3])
    edges = [[0, 1], [1, 2], [2, 3], [3, 0]]
    complete = arrays([[0, 1, 2], [0, 2, 3]], [0, 0], edges, range(4))
    check._validate_face_boundaries(complete, "kernel generation")
    partial = arrays([[0, 1, 2]], [0], edges, range(4))
    snapshot = {k: v.copy() for k, v in partial.items()}
    with pytest.raises(ValueError, match="face 0: 1 open interior edges.*2 CAD boundary mismatches"):
        check._validate_face_boundaries(partial, "kernel generation")
    for key, before in snapshot.items():
        np.testing.assert_array_equal(partial[key], before)


def test_internal_nonmanifold_cannot_hide_behind_valid_outer_cad_edges():
    check = converter([[0, 1, 2, 3]], [0, 1, 2, 3])
    values = arrays([[0, 1, 2], [0, 2, 3], [0, 1, 2]], [0, 0, 0],
                    [[0, 1], [1, 2], [2, 3], [3, 0]], range(4))
    with pytest.raises(ValueError, match="1 nonmanifold edges"):
        check._validate_face_boundaries(values, "surface conversion")


def test_closed_single_face_and_periodic_seam_need_no_false_global_closure_rule():
    check = converter([[0, 0]], [0])
    # Topological closed surface with a seam used on both sides of the same CAD
    # face: the seam segment is present twice, not a free outer shell boundary.
    values = arrays([[0, 2, 1], [0, 1, 3], [1, 2, 3], [2, 0, 3]], [0] * 4,
                    [[0, 1], [1, 0]], [0, 0])
    check._validate_face_boundaries(values, "kernel generation")


def test_quad_merge_may_remove_an_internal_periodic_seam_but_not_open_it():
    check = converter([[0, 1, 2, 3, 4, 4]], list(range(5)))
    values = arrays([], [], [[0, 1], [1, 2], [2, 3], [3, 0], [0, 2]],
                    list(range(5)), [[0, 1, 2, 3]], [0])
    check._validate_face_boundaries(values, "surface conversion")
    torn = arrays([[0, 1, 2]], [0], values["boundary_edges"], values["boundary_edge_ids"])
    with pytest.raises(ValueError, match="1 open interior edges"):
        check._validate_face_boundaries(torn, "surface conversion")


def test_three_cad_faces_can_share_an_edge_without_each_face_being_nonmanifold():
    keys = list(range(7))
    check = converter([[0, 1, 2], [0, 3, 4], [0, 5, 6]], keys)
    values = arrays([[0, 1, 2], [1, 0, 3], [0, 1, 4]], [0, 1, 2],
                    [[0, 1], [1, 2], [2, 0], [0, 3], [3, 1], [1, 4], [4, 0]], keys)
    check._validate_face_boundaries(values, "kernel generation")


def test_quad_conversion_must_retain_every_cad_segment():
    check = converter([[0, 1, 2, 3]], [0, 1, 2, 3])
    complete = arrays([], [], [[0, 1], [1, 2], [2, 3], [3, 0]], range(4), [[0, 1, 2, 3]], [0])
    check._validate_face_boundaries(complete, "surface conversion")
    complete["quads"] = np.asarray([[0, 1, 2, 4]])
    with pytest.raises(ValueError, match="2 open interior edges.*2 CAD boundary mismatches"):
        check._validate_face_boundaries(complete, "surface conversion")


@pytest.mark.parametrize("family, cell", [("triangles", [0, 1, 2]), ("quads", [0, 1, 2, 3])])
def test_an_entire_duplicated_face_cannot_pass_as_a_closed_mesh(family, cell):
    count = len(cell)
    check = converter([list(range(count))], list(range(count)))
    edges = [[cell[i], cell[(i + 1) % count]] for i in range(count)]
    values = arrays([], [], edges, range(count))
    values[family] = np.asarray([cell, cell], np.int64)
    values["face_ids" if family == "triangles" else "quad_face_ids"] = np.array([0, 0])
    with pytest.raises(ValueError, match=f"{count} CAD boundary mismatches"):
        check._validate_face_boundaries(values, "surface conversion")
