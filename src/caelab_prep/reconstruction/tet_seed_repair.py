"""Diagnose fixed Tet facets and propose CAD seeds at tangent trim junctions.

This changes the *discretization* of selected original CAD curves, not the CAD.
It is deliberately separate from fixed-boundary interior Tet optimization.
The upper bound is necessary, not sufficient: the new complete mesh still has
to pass the unchanged Tet and mixed-element quality and topology checks.
"""

from itertools import combinations
import math
import sys

import numpy as np


_TRIANGLE_REFERENCE_INVERSE = np.array(((1., -1. / math.sqrt(3)), (0., 2. / math.sqrt(3))))


def fixed_facet_sicn_bounds(points, triangles):
    """Maximum regular-reference Tet SICN over every possible fourth vertex.

    If a,b are the singular values of the equilateral-reference triangle map,
    the optimal fourth column is normal to the facet with height sqrt(a*b).
    The sharp upper bound is 3*a*b/(a*a+b*b+a*b). Tangential shear can only
    increase both Frobenius factors of the SICN denominator. This concerns
    these particular flat facets, not the underlying CAD or another mesh.

    SICN definition: Marot and Remacle (2020), Appendix A.4,
    https://arxiv.org/abs/2008.08508. The fixed-facet maximization above is
    derived here; it is not presented as an algorithm from that paper.
    """
    xyz = np.asarray(points, dtype=float)
    tri = np.asarray(triangles)
    if xyz.ndim != 2 or xyz.shape[1] != 3 or not np.isfinite(xyz).all():
        raise ValueError("Expected finite 3D coordinates")
    if tri.ndim != 2 or tri.shape[1] != 3 or tri.dtype.kind not in "iu":
        raise ValueError("Expected integer triangular connectivity")
    if len(tri) and (tri.min() < 0 or tri.max() >= len(xyz)):
        raise ValueError("Boundary triangle references missing nodes")
    output = np.empty(len(tri), dtype=float)
    for first in range(0, len(tri), 16384):
        p = xyz[tri[first:first + 16384]]
        delta = p[:, 1:] - p[:, :1]
        scale = np.max(np.abs(delta), axis=(1, 2))
        local = delta / np.where(scale > 0, scale, 1.)[:, None, None]
        singular = np.linalg.svd(local.transpose(0, 2, 1) @ _TRIANGLE_REFERENCE_INVERSE,
                                 compute_uv=False)
        a, b = singular.T
        denominator = a*a + b*b + a*b
        output[first:first + len(p)] = np.divide(3*a*b, denominator,
                                               out=np.zeros(len(p)), where=denominator > 0)
    return output


def diagnose_seed_boundary(arrays, minimum_sicn=.08):
    """Find limiting facets and the CAD curves that actually form their sides."""
    if not math.isfinite(minimum_sicn) or not 0 < minimum_sicn <= 1:
        raise ValueError("Expected a Tet SICN floor in (0, 1]")
    points = np.asarray(arrays["points"], dtype=float)
    triangles = np.asarray(arrays["triangles"])
    faces = np.asarray(arrays["face_ids"])
    edges = np.asarray(arrays["boundary_edges"])
    owners = np.asarray(arrays["boundary_edge_ids"])
    if faces.shape != (len(triangles),) or faces.dtype.kind not in "iu" or np.any(faces < 0):
        raise ValueError("Expected a CAD face owner for every boundary triangle")
    if edges.ndim != 2 or edges.shape[1] != 2 or edges.dtype.kind not in "iu":
        raise ValueError("Expected integer CAD boundary edges")
    if len(edges) and (edges.min() < 0 or edges.max() >= len(points)):
        raise ValueError("CAD boundary edge references missing nodes")
    if owners.shape != (len(edges),) or owners.dtype.kind not in "iu" or np.any(owners < 0):
        raise ValueError("Expected a CAD curve owner for every boundary edge")
    bounds = fixed_facet_sicn_bounds(points, triangles)
    deficient = np.flatnonzero(bounds < minimum_sicn)
    result = dict(minimum_sicn=float(minimum_sicn), deficient_facets=int(len(deficient)),
                  minimum_fixed_facet_bound=float(bounds.min()) if len(bounds) else None,
                  face_ids=np.unique(faces[deficient]).tolist(), edge_ids=[], facets=[])
    # A bounded local retry cannot silently turn a broadly inadequate surface
    # mesh into a global repartitioning policy.
    if len(deficient) > 64:
        result["reason"] = "More than 64 fixed facets require a different surface-meshing strategy"
        return result
    bad_sides = {tuple(sorted((int(row[i]), int(row[j]))))
                 for row in triangles[deficient] for i, j in combinations(range(3), 2)}
    selected = sorted({int(owner) for row, owner in zip(edges, owners)
                       if tuple(sorted(map(int, row))) in bad_sides})
    result["edge_ids"] = selected
    result["facets"] = [dict(index=int(i), face_id=int(faces[i]), nodes=triangles[i].tolist(),
                              sicn_upper_bound=float(bounds[i])) for i in deficient]
    result["reason"] = "Fixed boundary facets preclude the Tet SICN floor" if len(deficient) else "No fixed boundary obstruction"
    return result


def _endpoint(edge, vertex):
    first, last = map(float, edge.parameter_interval)
    # Some OCC trims have no finite 3D curve and expose DBL_MAX sentinels.
    # Value/Tangent can enter native code before Python can raise an error.
    if not (-sys.float_info.max < first < last < sys.float_info.max
            and math.isfinite(last-first)):
        return None
    point = np.asarray(tuple(vertex.p), dtype=float)
    start = np.asarray(tuple(edge.Value(first)), dtype=float)
    end = np.asarray(tuple(edge.Value(last)), dtype=float)
    tolerance = max(1., float(edge.mass)) * 1e-10
    at_start = np.linalg.norm(start - point) <= tolerance
    at_end = np.linalg.norm(end - point) <= tolerance
    if at_start == at_end:  # A periodic seam has two directions; do not guess.
        return None
    parameter = first if at_start else last
    derivative = edge.Tangent(parameter)
    tangent = np.array((derivative.x, derivative.y, derivative.z)) * (1 if at_start else -1)
    length = np.linalg.norm(tangent)
    if not np.isfinite(tangent).all() or length <= 0:
        return None
    return point, at_start, tangent / length


def _tangent_junctions(topology, selected, face_ids):
    shapes = topology.complete.edges
    allowed = set()
    for face_id in face_ids:
        on_face = {topology.original_edges[e] for e in topology.complete.faces[face_id].edges}
        allowed.update(combinations(sorted(on_face.intersection(selected)), 2))
    junctions = []
    for first, second in sorted(allowed):
        a, b = shapes[first], shapes[second]
        shared = set(a.vertices).intersection(b.vertices)
        for vertex in sorted(shared, key=lambda v: tuple(v.p)):
            left, right = _endpoint(a, vertex), _endpoint(b, vertex)
            if left is None or right is None:
                continue
            cosine = float(left[2] @ right[2])
            # Same outward tangent gives a zero-angle trim cusp. A smooth
            # end-to-end connection has opposite outward tangents and is not one.
            if cosine >= 1. - 1e-6:
                junctions.append(dict(edge_ids=[first, second], point=left[0].tolist(),
                                      from_start=[bool(left[1]), bool(right[1])], cosine=cosine))
    return junctions


def _curve_sample_error(edge, partitions):
    """Sampled exact-curve to linear-chord deviation; not a certified maximum."""
    first, last = map(float, edge.parameter_interval)
    cuts = np.r_[0., partitions, 1.]
    worst = 0.
    maximum_chord = 0.
    for a, b in zip(cuts[:-1], cuts[1:]):
        p = np.asarray(tuple(edge.Value(first + a*(last-first))))
        q = np.asarray(tuple(edge.Value(first + b*(last-first))))
        vector = q - p
        squared = float(vector @ vector)
        maximum_chord = max(maximum_chord, math.sqrt(squared))
        for fraction in (.25, .5, .75):
            x = np.asarray(tuple(edge.Value(first + (a + fraction*(b-a))*(last-first))))
            projection = p + (np.clip(float((x-p) @ vector) / squared, 0., 1.)*vector if squared else 0.)
            worst = max(worst, float(np.linalg.norm(x-projection)))
    return worst, maximum_chord


def plan_tangent_edge_retry(topology, arrays, size, *, minimum_sicn=.08, locked_edge_ids=()):
    """Propose bounded arc-length seeds on original tangent trim curves.

    Fine isotropic sampling at a zero-angle CAD trim can lower the attainable
    Tet quality. Search a coarser first interval within the user's maximum
    size, using the fixed-facet bound to choose the smallest tested spacing
    with a factor-two margin. This deliberately replaces the native curvature
    partition on the nominated curves and reports its sampled deviation.
    Locked user/interface curves are never changed. Callers must prove that
    arrays and topology came from the exact same CAD bytes before calling.
    """
    from .structured_surface import seed_parameters

    if not math.isfinite(size) or size <= 0:
        raise ValueError("Expected a finite positive CAD seed size")
    diagnosis = diagnose_seed_boundary(arrays, minimum_sicn)
    plan = dict(diagnosis, eligible=False, partitions={}, junctions=[],
                source_boundary_changed=False, cad_geometry_modified=False,
                parameter_backend="arc_length_quadrature", user_maximum_size=float(size),
                native_curvature_partition_preserved=True)
    if not diagnosis["deficient_facets"] or diagnosis["deficient_facets"] > 64:
        return plan
    selected = diagnosis["edge_ids"]
    if any(i >= len(topology.complete.edges) for i in selected) or any(
        i >= len(topology.complete.faces) for i in diagnosis["face_ids"]
    ):
        raise ValueError("Seed ownership is outside the source CAD")
    if not selected or len(selected) > 16:
        plan["reason"] = "The limiting facets do not identify a bounded CAD-curve retry"
        return plan
    junctions = _tangent_junctions(topology, set(selected), diagnosis["face_ids"])
    affected = sorted({i for junction in junctions for i in junction["edge_ids"]})
    if not affected:
        plan["reason"] = "No same-direction tangent CAD trim junction was identified"
        return plan
    if set(affected).intersection(map(int, locked_edge_ids)):
        plan["reason"] = "A required CAD curve has a locked user or interface partition"
        return plan
    shapes = topology.complete.edges
    lengths = {i: float(shapes[i].mass) for i in affected}
    owners = np.asarray(arrays["boundary_edge_ids"])
    counts = {i: int(np.count_nonzero(owners == i)) for i in affected}
    if any(not math.isfinite(lengths[i]) or lengths[i] <= 0 or counts[i] == 0 for i in affected):
        raise ValueError("A nominated CAD curve has no positive complete seed interval")
    lower = min(size, max(size/16, min(lengths[i]/counts[i] for i in affected)))
    best = None
    attempts = []
    for spacing in np.unique(np.minimum(size, np.geomspace(lower, size, 13))):
        intervals = {i: max(1, math.ceil(lengths[i]/spacing)) for i in affected}
        if sum(intervals.values()) > 4096:
            attempts.append(dict(spacing=float(spacing), skipped="Local curve interval budget"))
            continue
        partitions = {i: seed_parameters(shapes[i], intervals[i] + 1, backend="quadrature")
                      for i in affected}
        facets = []
        for junction in junctions:
            row = [junction["point"]]
            for edge_id, at_start in zip(junction["edge_ids"], junction["from_start"]):
                cuts = np.r_[0., partitions[edge_id], 1.]
                fraction = cuts[1] if at_start else cuts[-2]
                first, last = map(float, shapes[edge_id].parameter_interval)
                row.append(tuple(shapes[edge_id].Value(first + fraction*(last-first))))
            facets.append(row)
        bounds = fixed_facet_sicn_bounds(np.asarray(facets).reshape(-1, 3),
                                          np.arange(3*len(facets)).reshape(-1, 3))
        minimum = float(bounds.min())
        attempts.append(dict(spacing=float(spacing), predicted_min_facet_sicn=minimum))
        if best is None or minimum > best[0]:
            best = minimum, float(spacing), partitions
        if minimum >= 2*minimum_sicn:
            break
    if best is None:
        plan.update(reason="The requested local curve retry exceeds 4096 intervals", spacing_search=attempts)
        return plan
    minimum, spacing, partitions = best
    plan.update(junctions=junctions, edge_ids=affected, spacing_search=attempts,
                predicted_min_facet_sicn=minimum, requested_spacing=spacing)
    if minimum <= minimum_sicn:
        plan["reason"] = "No tested CAD interval within the requested size clears the necessary quality bound"
        return plan
    samples = {i: _curve_sample_error(shapes[i], partitions[i]) for i in affected}
    if any(chord > size*(1+1e-10) for _, chord in samples.values()):
        raise ValueError("A proposed CAD interval exceeds the user's maximum size")
    plan.update(eligible=True, reason="A tangent trim retry is available; complete mesh audit is required",
                source_boundary_changed=True, native_curvature_partition_preserved=False,
                partitions={str(i): partitions[i].tolist() for i in affected},
                original_edge_lengths={str(i): lengths[i] for i in affected},
                predicted_margin_met=minimum >= 2*minimum_sicn,
                sampled_curve_chord_error={str(i): samples[i][0] for i in affected},
                maximum_chord={str(i): samples[i][1] for i in affected})
    return plan


def apply_edge_retry_plan(topology, plan):
    """Apply a previously inspected eligible plan to the same original CAD."""
    if not plan.get("eligible"):
        raise ValueError("No eligible CAD boundary seed retry")
    updates = []
    for key, raw in plan["partitions"].items():
        edge_id = int(key)
        if edge_id < 0 or edge_id >= len(topology.complete.edges):
            raise ValueError("A retry curve is outside the source CAD")
        edge = topology.complete.edges[edge_id]
        length = plan["original_edge_lengths"][key]
        if not math.isclose(float(edge.mass), length, rel_tol=1e-12, abs_tol=1e-12):
            raise ValueError("The retry plan does not match the source CAD curve")
        values = np.asarray(raw, dtype=float)
        if values.ndim != 1 or not np.isfinite(values).all() or np.any(np.diff(np.r_[0., values, 1.]) <= 0):
            raise ValueError("Invalid retry curve partition")
        old = edge.partition
        updates.append((edge, values, [] if old is None else list(old)))
    try:
        for edge, values, _ in updates:
            edge.partition = values
        topology.rebuild()
    except Exception:
        for edge, _, old in updates:
            edge.partition = old
        topology.rebuild()
        raise
