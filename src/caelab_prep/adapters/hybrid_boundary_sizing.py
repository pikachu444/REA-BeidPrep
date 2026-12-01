"""Local numerical size floors at collapsed OCC pole boundaries."""

import math


def collapsed_pole(gmsh, curve):
    """Return evidence of collapsed support, not an inference from 'Unknown'.

    In Gmsh 4.15.2, occ.getBoundingBox uses BRepBndLib::Add. A vertex
    box is its point enlarged by the native subshape tolerance. Bound
    the curve's entire support by its arc length from one evaluated point.
    This avoids counting the curve box's own additional tolerance twice.
    No geometry is modified, removed or relabelled here.
    """
    model = gmsh.model
    ends = model.getBoundary([(1, curve)], combined=False, oriented=False)
    if len(ends) != 2 or ends[0] != ends[1] or ends[0][0] != 0:
        return None
    vertex = int(ends[0][1])
    point = list(map(float, model.getValue(0, vertex, [])))
    bounds = list(model.occ.getBoundingBox(0, vertex))
    curve_bounds = list(model.occ.getBoundingBox(1, curve))
    margins = [point[i] - bounds[i] for i in range(3)] + [bounds[i+3] - point[i] for i in range(3)]
    if not all(math.isfinite(v) and v > 0 for v in margins):
        return None
    tolerance = max(margins)
    length = model.occ.getMass(1, curve)
    if not math.isfinite(length) or length < 0 or length > tolerance:
        return None
    if model.getType(1, curve) != "Unknown" and length != 0:
        return None
    roundoff = 8 * max(math.ulp(v) for v in (*point, *bounds, *curve_bounds))
    parameter = model.getParametrizationBounds(1, curve)[0]
    support = list(map(float, model.getValue(1, curve, parameter)))
    if len(support) != 3 or not all(math.isfinite(v) for v in support):
        return None
    if any(support[i] - length < bounds[i] - roundoff or
           support[i] + length > bounds[i+3] + roundoff for i in range(3)):
        return None
    return {"curve": int(curve), "vertex": vertex, "point": point,
            "vertex_bbox": bounds, "curve_bbox": curve_bounds,
            "curve_length": length, "support_point": support,
            "support_radius_bound": length, "minimum_size": tolerance}


def pole_size_policy(gmsh):
    """Restrict floors to each pole and its incident curves and faces."""
    poles, floors = [], {}
    for _, curve in gmsh.model.getEntities(1):
        if gmsh.model.getType(1, curve) != "Unknown":
            continue
        evidence = collapsed_pole(gmsh, curve)
        if evidence is None:
            continue
        poles.append(evidence)
        vertex, minimum = evidence["vertex"], evidence["minimum_size"]
        entities = {(0, vertex)}
        for edge in gmsh.model.getAdjacencies(0, vertex)[0]:
            entities.add((1, int(edge)))
            entities.update((2, int(face)) for face in gmsh.model.getAdjacencies(1, int(edge))[0])
        for entity in entities:
            floors[entity] = max(minimum, floors.get(entity, 0.))
    return {"policy": "occ-pole-vertex-tolerance-v1",
            "basis": "OCC vertex point bounding-box tolerance; local incident entities only",
            "poles": poles,
            "entities": [{"dimension": dim, "tag": tag, "minimum_size": minimum}
                         for (dim, tag), minimum in sorted(floors.items())]}


def install_pole_size_policy(gmsh, policy):
    floors = {(row["dimension"], row["tag"]): row["minimum_size"] for row in policy["entities"]}
    gmsh.model.mesh.setSizeCallback(lambda dim, tag, x, y, z, size: max(size, floors.get((dim, tag), 0.)))
