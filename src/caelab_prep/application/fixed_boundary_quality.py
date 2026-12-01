"""Necessary Tet quality bounds for this route's fixed triangular annulus.

These are not a quality certificate or a CAD remeshing impossibility test.
Every saved boundary triangle in the Netgen hybrid route must remain a face
of a Tet4. The cleared Hex/Pyramid core lies strictly inside that boundary.

For a fixed triangle, any unit-edge corner determinant is at most the sine
of that triangle corner. For SICN = 3/(||S||_F ||S^-1||_F), with S mapping a
regular reference tetrahedron to the actual one, let a,b be the singular
values of the two fixed basal columns. Minimizing over the free apex gives
max(SICN) = 3/(a/b+b/a+1). This follows by rotating S to upper triangular
form: its apex tangential components vanish at the optimum and h*h=a*b.
See Marot/Remacle, "Quality tetrahedral mesh generation with HXT", A.4,
https://arxiv.org/abs/2008.08508 for the SICN definition used by Gmsh.
"""
from __future__ import annotations

import math

import numpy as np

from ..cae_core.errors import PrepError
from ..reconstruction.meshing_process import check_cancelled


def fixed_triangle_tet_bounds(points, triangles, *, cancel=None):
    """Return maximum possible unit-edge corner SJ and SICN per input row."""
    check_cancelled(cancel)
    xyz, cells = np.asarray(points, dtype=float), np.asarray(triangles)
    if (xyz.ndim != 2 or xyz.shape[1] != 3 or not np.isfinite(xyz).all()
            or cells.ndim != 2 or cells.shape[1] != 3 or not len(cells)
            or cells.dtype.kind not in "iu" or cells.min() < 0 or cells.max() >= len(xyz)):
        raise PrepError("invalid_boundary", "Expected finite points and nonempty triangular boundary connectivity.")
    corner, sicn = np.empty(len(cells)), np.empty(len(cells))
    for begin in range(0, len(cells), 16384):
        check_cancelled(cancel)
        end = min(begin + 16384, len(cells))
        p = xyz[cells[begin:end]]
        u, v = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
        scale = np.maximum(np.max(np.abs(u), axis=1), np.max(np.abs(v), axis=1))
        if not np.isfinite(scale).all() or np.any(scale <= 0):
            raise PrepError("invalid_boundary", "The fixed boundary contains an unresolved or degenerate triangle.")
        u, v = u / scale[:, None], v / scale[:, None]
        lengths = np.stack([np.linalg.norm(u, axis=1), np.linalg.norm(v, axis=1),
                            np.linalg.norm(v - u, axis=1)], axis=1)
        area = np.linalg.norm(np.cross(u, v), axis=1)
        if np.any(area <= 0) or np.any(lengths <= 0):
            raise PrepError("invalid_boundary", "The fixed boundary contains an unresolved or degenerate triangle.")
        products = lengths * lengths[:, [1, 2, 0]]
        corner[begin:end] = np.min(area[:, None] / products, axis=1)
        # a*b and a*a+b*b without an SVD. The two reference base columns are
        # u and (2*v-u)/sqrt(3), after a harmless common scale.
        basal_area = 2 * area / math.sqrt(3)
        basal_norm = np.einsum("ij,ij->i", u, u) + np.einsum("ij,ij->i", 2*v-u, 2*v-u) / 3
        sicn[begin:end] = 3 * basal_area / (basal_norm + basal_area)
    check_cancelled(cancel)
    return corner, sicn


def require_fixed_boundary_quality(mesh, *, minimum_scaled_jacobian, minimum_tet_sicn, cancel=None):
    """Reject only a provably insufficient fixed facet, before core work.

    Original zero-based triangle rows and CAD face IDs are retained, including
    shared CAD faces. Passing this test still requires every full mesh audit.
    """
    floors = (minimum_scaled_jacobian, minimum_tet_sicn)
    if any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in floors):
        raise PrepError("invalid_hybrid_request", "Tet quality floors must be finite values between zero and one.")
    face_ids = np.asarray(mesh.face_ids)
    if (len(mesh.quads) or face_ids.shape != (len(mesh.triangles),) or face_ids.dtype.kind not in "iu"
            or np.any(face_ids < 0)):
        raise PrepError("invalid_boundary", "Hybrid reuse requires the complete triangular CAD boundary and its original face IDs.")
    corner, sicn = fixed_triangle_tet_bounds(mesh.points, mesh.triangles, cancel=cancel)
    # A conservative one-sided numerical margin avoids rejecting borderline
    # facets on roundoff. The actual mesh must still meet the unmodified floors.
    margin = 1024 * np.finfo(float).eps
    bad_corner = corner + margin < minimum_scaled_jacobian
    bad_sicn = sicn + margin < minimum_tet_sicn
    bad = np.flatnonzero(bad_corner | bad_sicn)
    summary = {
        "scope": "necessary conditions for Tet faces on the unchanged saved triangular boundary; not a mesh quality certificate",
        "triangle_count": len(corner), "cad_face_count": len(np.unique(face_ids)), "index_base": 0,
        "requested_minimum_scaled_jacobian": minimum_scaled_jacobian,
        "requested_minimum_tet_sicn": minimum_tet_sicn,
        "minimum_corner_sj_upper_bound": float(corner.min()), "minimum_sicn_upper_bound": float(sicn.min()),
        "one_sided_roundoff_margin": margin,
        "insufficient_corner_sj_triangles": int(np.count_nonzero(bad_corner)),
        "insufficient_sicn_triangles": int(np.count_nonzero(bad_sicn)),
        "insufficient_triangles": len(bad), "insufficient_cad_face_ids": np.unique(face_ids[bad]).tolist(),
        "boundary_changed": False,
        "examples": [{"triangle_index": int(i), "cad_face_id": int(face_ids[i]),
                      "node_ids": mesh.triangles[i].tolist(), "corner_sj_upper_bound": float(corner[i]),
                      "sicn_upper_bound": float(sicn[i])} for i in bad[:100]],
    }
    if len(bad):
        first = summary["examples"][0]
        raise PrepError("fixed_boundary_quality",
            f"The unchanged boundary cannot meet the requested Tet quality: {len(bad)} triangle(s), "
            f"including triangle {first['triangle_index']} on CAD face {first['cad_face_id']} (zero-based IDs). "
            f"That triangle permits at most corner SJ {first['corner_sj_upper_bound']:.8g} and "
            f"SICN {first['sicn_upper_bound']:.8g}; requested floors are {minimum_scaled_jacobian:g} "
            f"and {minimum_tet_sicn:g}. Improve and separately validate a new boundary before retrying. "
            "The saved boundary and CAD have not been modified.", summary)
    return summary
