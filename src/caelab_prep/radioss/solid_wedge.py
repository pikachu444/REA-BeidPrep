"""Explicit solid Wedge6 encoding at the Radioss BRICK input boundary.

The solver-neutral cell remains Gmsh type 6 with six distinct references.
PENTA6 is a thick shell and is never used for this solid mapping. Encoding
does not authorize a solver: admission also requires the measured binary
profile, material/formulation checks, and the original mesh quality checks.
"""
from __future__ import annotations


def native_solid_wedge_nodes(node_ids):
    """Collapse two opposite parallel BRICK edges onto a Gmsh Wedge6.

    Gmsh lower triangle (a,b,c) and upper triangle (d,e,f) become
    BRICK(a,b,c,c,d,e,f,f). The five oriented physical faces are unchanged.
    """
    if len(node_ids) != 6 or len(set(node_ids)) != 6:
        raise ValueError("Solid Wedge6 requires six distinct node references")
    a, b, c, d, e, f = node_ids
    return a, b, c, c, d, e, f, f


def solid_wedge_nodes_from_native(node_ids):
    """Decode only the explicit canonical encoding used by this writer."""
    if len(node_ids) != 8 or node_ids[2] != node_ids[3] or node_ids[6] != node_ids[7]:
        raise ValueError("Not an explicit solid Wedge6 BRICK encoding")
    physical = tuple(node_ids[index] for index in (0, 1, 2, 4, 5, 6))
    if len(set(physical)) != 6:
        raise ValueError("Solid Wedge6 requires six distinct physical nodes")
    return physical
