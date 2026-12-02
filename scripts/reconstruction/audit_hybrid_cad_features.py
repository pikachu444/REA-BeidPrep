"""Audit the CAD geometry of a saved single-solid Cartesian candidate independently.

Run with the original Gmsh SDK version recorded by the product and SciPy/NumPy.
This reads the saved MSH, regenerates curve elements from the CAD, and measures
both point projections and straight-facet approximation. It does not remesh
the volume or import any product code.

Example:
    python audit_hybrid_cad_features.py path/to/hybrid-package output.json \
        --cad path/to/original.step --compare-curvature 24

The reference surface comparison regenerates only the 2D mesh. Exact trimmed
OCCT distances are evaluated at the four largest support residuals per face
and sample kind. These are sampled distances, not a continuous Hausdorff bound.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

import gmsh
import numpy as np
from scipy.spatial import cKDTree


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def statistics(distances):
    values = np.asarray(distances)
    return {
        "count": int(values.size),
        "median": float(np.median(values)),
        "p99": float(np.percentile(values, 99)),
        "maximum": float(np.max(values)),
    }


def data_by_node():
    tags, xyz, _ = gmsh.model.mesh.getNodes()
    order = np.argsort(tags)
    return tags[order], xyz.reshape(-1, 3)[order]


def indices(sorted_tags, element_tags):
    result = np.searchsorted(sorted_tags, element_tags)
    if np.any(result == len(sorted_tags)) or not np.array_equal(sorted_tags[result], element_tags):
        raise ValueError("An element has a node absent from the saved model")
    return result


def read_skin(face_tags):
    tags, xyz = data_by_node()
    triangles = {}
    for tag in sorted(face_tags):
        families = gmsh.model.mesh.getElementTypes(2, tag)
        if list(families) != [2]:
            raise ValueError(f"Expected a linear triangle surface on CAD face {tag}")
        _, flat = gmsh.model.mesh.getElementsByType(2, tag)
        triangles[tag] = indices(tags, flat.reshape(-1, 3))
    return tags, xyz, triangles


def unique_edges(triangles):
    all_edges = np.concatenate([triangles[:, (a, b)] for a, b in ((0, 1), (1, 2), (2, 0))])
    return np.unique(np.sort(all_edges, axis=1), axis=0)


def actual_trim_distance(point, face):
    vertex = gmsh.model.occ.addPoint(*point)
    try:
        values = gmsh.model.occ.getDistance(0, vertex, 2, face)
        return float(values[0]), list(values[4:7])
    finally:
        gmsh.model.occ.remove([(0, vertex)])


def surface_error(face_triangles, xyz):
    kinds = ("surface_nodes", "centroids", "edge_midpoints")
    errors = {kind: [] for kind in kinds}
    support_peaks = {}
    trimmed_peaks = {}
    for face, tri in face_triangles.items():
        points_by_kind = (
            xyz[np.unique(tri)],
            xyz[tri].mean(axis=1),
            xyz[unique_edges(tri)].mean(axis=1),
        )
        for kind, points in zip(kinds, points_by_kind):
            feet, _ = gmsh.model.getClosestPoint(2, face, points.ravel())
            feet = feet.reshape(-1, 3)
            if feet.shape != points.shape or not np.isfinite(feet).all():
                raise ValueError(f"Projection failed on CAD face {face}")
            distance = np.linalg.norm(feet - points, axis=1)
            errors[kind].append(distance)
            peak = float(np.max(distance))
            if kind not in support_peaks or peak > support_peaks[kind][0]:
                support_peaks[kind] = peak, face
            # Recheck extrema with the OCC distance to the bounded shape, which
            # can differ from a projection onto the untrimmed support surface.
            for index in np.argsort(distance)[-4:]:
                exact, closest = actual_trim_distance(points[index], face)
                if kind not in trimmed_peaks or exact > trimmed_peaks[kind]["distance"]:
                    trimmed_peaks[kind] = dict(
                        distance=exact, support_distance=float(distance[index]), cad_face=face,
                        cad_type=gmsh.model.getType(2, face), mesh_coordinate=points[index].tolist(),
                        cad_coordinate=closest,
                    )
    return {
        "support": {
            k: dict(**statistics(np.concatenate(v)), worst_face=support_peaks[k][1])
            for k, v in errors.items()
        },
        "trimmed_peak_sample": trimmed_peaks,
    }


def configure_surface(size, curvature):
    for name, value in {
        "Mesh.MeshSizeMax": size, "Mesh.MeshSizeFromCurvature": curvature,
        "Mesh.Algorithm": 6, "Mesh.ElementOrder": 1, "Mesh.Renumber": 0, "Mesh.SaveAll": 1,
    }.items():
        gmsh.option.setNumber(name, value)


def boundary(owners, dim):
    result = set()
    for owner in owners:
        result.update(tag for _, tag in gmsh.model.getBoundary(
            [(dim, owner)], combined=False, oriented=False))
    return result


def check_features(faces, curves, vertices, triangles, points, tolerance):
    surface_indices = np.unique(np.concatenate(list(triangles.values())))
    tree = cKDTree(points[surface_indices])
    edge_owners = defaultdict(set)
    for tag, rows in triangles.items():
        for edge in unique_edges(rows):
            edge_owners[tuple(edge)].add(tag)
    vertex_positions = np.asarray([gmsh.model.getValue(0, tag, []) for tag in sorted(vertices)])
    distances, matched = tree.query(vertex_positions)
    vertex_summary = dict(**statistics(distances), distinct_node_matches=int(len(np.unique(matched))),
                          within_tolerance=int(np.count_nonzero(distances <= tolerance)))

    gmsh.model.mesh.generate(1)
    curve_tags, curve_points = data_by_node()
    segments = matched_edges = matched_faces = 0
    missing = []
    endpoints = []
    chord_errors = []
    empty_curves = []
    for tag in sorted(curves):
        _, flat = gmsh.model.mesh.getElementsByType(1, tag)
        if not len(flat):
            empty_curves.append(tag)
            continue
        lines = indices(curve_tags, flat.reshape(-1, 2))
        vertices_1d = curve_points[lines]
        distances, target = tree.query(vertices_1d.reshape(-1, 3))
        matches = surface_indices[target].reshape(-1, 2)
        endpoints.extend(distances)
        adjacent = set(map(int, gmsh.model.getAdjacencies(1, tag)[0])) & faces
        for line, error in zip(matches, distances.reshape(-1, 2)):
            key = tuple(sorted(line))
            segments += 1
            if max(error) > tolerance or key not in edge_owners:
                if len(missing) < 8:
                    missing.append(dict(cad_curve=tag, endpoint_distance=float(max(error))))
                continue
            matched_edges += 1
            if adjacent == edge_owners[key]:
                matched_faces += 1
        mids = vertices_1d.mean(axis=1)
        projected, _ = gmsh.model.getClosestPoint(1, tag, mids.ravel())
        chord_errors.extend(np.linalg.norm(projected.reshape(-1, 3) - mids, axis=1))
    return vertex_summary, {
        "nonempty_curves": len(curves) - len(empty_curves), "empty_curves": empty_curves,
        "segments": segments, "matching_mesh_edges": matched_edges,
        "matching_adjacent_faces": matched_faces, "endpoint_matching_tolerance": tolerance,
        "endpoint_distance": statistics(endpoints) if endpoints else None,
        "chord_midpoint_error": statistics(chord_errors) if chord_errors else None,
        "first_missing_segments": missing,
    }


def core_clearance(solid, faces, hex_points):
    bounds = {tag: np.reshape(gmsh.model.getBoundingBox(2, tag), (2, 3)) for tag in faces}
    centers = hex_points.mean(axis=1)
    radii = np.max(np.linalg.norm(hex_points - centers[:, None], axis=2), axis=1)
    nearest = []
    inside = 0
    for point in centers:
        inside += int(gmsh.model.isInside(3, solid, point))
        candidates = []
        for tag, (low, high) in bounds.items():
            vector = np.maximum(np.maximum(low - point, point - high), 0.)
            candidates.append((float(np.linalg.norm(vector)), tag))
        distance = float("inf")
        for lower, tag in sorted(candidates):
            if lower > distance:
                break
            current, _ = actual_trim_distance(point, tag)
            distance = min(distance, current)
        nearest.append(distance)
    return {
        "inside_centers": inside, "cells": len(hex_points),
        "minimum_distance_to_trimmed_CAD": float(min(nearest)),
        "maximum_cube_radius": float(max(radii)),
        "minimum_clearance_beyond_cube_radius": float(np.min(np.asarray(nearest) - radii)),
    }


def audit(package, cad, compare_curvature, tolerance):
    report = json.loads((package / "report.json").read_text(encoding="utf-8"))
    assets = report["assets"]
    source = cad or (package / assets["source"]["name"])
    mesh_file = package / assets["msh"]["name"]
    request_path = package / assets["request"]["name"]
    for path, kind in [(source, "source"), (mesh_file, "msh"), (request_path, "request")]:
        if digest(path) != assets[kind]["sha256"]:
            raise ValueError(f"Input disagrees with the saved package ({kind})")
    request = json.loads(request_path.read_text(encoding="utf-8"))
    size = request["boundary_size"]
    generated_curvature = report["core_audit"].get("cad_surface_sampling", {}).get(
        "curvature_nodes_per_turn", 12 if request.get("thin_wall_retry") else 24)

    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        if gmsh.__version__ != report["backend_version"]:
            raise ValueError(f"Use the Gmsh version that built the package: {report['backend_version']}")
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.open(str(mesh_file.resolve()))
        dims = [len(gmsh.model.getEntities(d)) for d in range(4)]
        saved_faces = {tag for _, tag in gmsh.model.getEntities(2)}
        tags, xyz, triangles = read_skin(saved_faces)
        _, flat = gmsh.model.mesh.getElementsByType(5)
        if not len(flat) or dims[3] != 1:
            raise ValueError("Expected a saved single-solid mesh with Hex8 cells")
        hexahedra = xyz[indices(tags, flat.reshape(-1, 8))]
        gmsh.clear()
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        gmsh.model.add("input-CAD")
        gmsh.model.occ.importShapes(str(source.resolve()), highestDimOnly=False)
        gmsh.model.occ.synchronize()
        volumes = gmsh.model.getEntities(3)
        if len(volumes) != 1:
            raise ValueError("A single input CAD solid is required")
        solid = volumes[0][1]
        faces = boundary([solid], 3)
        if faces != saved_faces:
            raise ValueError("Saved MSH face owner tags differ from the original CAD solid")
        curves = boundary(faces, 2)
        vertices = boundary(curves, 1)
        configure_surface(size, generated_curvature)
        vertex_report, curve_report = check_features(faces, curves, vertices, triangles, xyz, tolerance)
        result = {
            "CAD_sha256": assets["source"]["sha256"], "mesh_sha256": assets["msh"]["sha256"],
            "Gmsh": gmsh.__version__, "length_unit": request["length_unit"],
            "exported_dim_entity_counts": dims,
            "original_solid_entities": [len(vertices), len(curves), len(faces), 1],
            "curve_sampling_nodes_per_turn": generated_curvature,
            "vertices": vertex_report, "curves": curve_report,
            "saved_surface": surface_error(triangles, xyz),
            "hex_core": core_clearance(solid, faces, hexahedra),
        }
        if compare_curvature is not None:
            gmsh.model.mesh.clear()
            configure_surface(size, compare_curvature)
            gmsh.model.mesh.generate(2)
            _, other_points, other_faces = read_skin(faces)
            result["reference_surface"] = {
                "curvature_nodes_per_turn": compare_curvature,
                **surface_error(other_faces, other_points),
            }
        return result
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="Directory containing report.json and mesh.msh")
    parser.add_argument("output", type=Path)
    parser.add_argument("--cad", type=Path, help="Original STEP/BREP with the packaged source checksum")
    parser.add_argument("--compare-curvature", type=int, help="Rebuild a separate reference surface with this nodes-per-turn setting")
    parser.add_argument("--vertex-tolerance", type=float, default=1e-6, help="Coordinate-unit tolerance for matching 1D nodes to the saved skin")
    args = parser.parse_args()
    result = audit(args.package, args.cad, args.compare_curvature, args.vertex_tolerance)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
