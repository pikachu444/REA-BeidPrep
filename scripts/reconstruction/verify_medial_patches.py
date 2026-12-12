"""Audit saved cubic BREP connectivity, shape, orientation and CAD residuals."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time
from collections import Counter

import numpy as np


# Independent of both the cubic fit nodes and the refinement stencil.
PROBES = np.asarray(((1, 4, 6), (6, 1, 4), (4, 6, 1),
                     (2, 3, 6), (6, 2, 3), (3, 6, 2)))/11.


def derivatives(bary, coefficients):
    b, c = bary[1:]
    db = np.array((0, 1, 0, 2*b, c, 0, 3*b*b, 2*b*c, c*c, 0)) @ coefficients
    dc = np.array((0, 0, 1, 0, b, 2*c, 0, b*b, 2*b*c, 3*c*c)) @ coefficients
    return np.cross(db, dc)


def verify(folder):
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.TopAbs import TopAbs_EDGE, TopAbs_REVERSED
    from OCC.Core.gp import gp_Pnt, gp_Vec
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    from caelab_prep.reconstruction.cad.io import read_shape, unique_solids
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.adaptive_midmesh import NativeMedialOracle
    from caelab_prep.reconstruction.cad.adaptive_medial_patches import monomials, CubicMedialPatches
    from scipy.spatial import cKDTree
    started = time.monotonic()
    args = json.loads((folder/'request.json').read_text())
    saved = np.load(folder/'midmesh.npz', allow_pickle=False)
    triangles, parameters, coefficients = saved['triangles'], saved['parameters'], saved['coefficients']
    source = unique_solids(read_shape(args['source']))[0]
    faces = _faces(source)
    groups = tuple(tuple(faces[int(i)] for i in side.split(',')) for side in (args['group_a'], args['group_b']))
    oracle = NativeMedialOracle(source, faces[args['face']], groups)
    if args.get('parametric_boundaries'):
        from caelab_prep.reconstruction.cad.parametric_face_distance import ParametricFaceDistance
        distance_type = ParametricFaceDistance
        if args.get('span_boundaries'):
            from caelab_prep.reconstruction.cad.span_boundary_distance import SpanBoundaryFaceDistance
            distance_type = SpanBoundaryFaceDistance
        if args.get('surface_guard'):
            from caelab_prep.reconstruction.cad.guarded_surface_distance import GuardedSurfaceDistance
            distance_type = GuardedSurfaceDistance
        oracle.solver.projectors = tuple(distance_type(group) for group in groups)
    native = read_shape(folder/'medial-patches.brep')
    actual_faces = _faces(native)
    surfaces = [BRep_Tool.Surface(face) for face in actual_faces]
    edges, owners, orientations, buckets = [], [], [], {}
    for index, face in enumerate(actual_faces):
        iterator = TopExp_Explorer(face, TopAbs_EDGE)
        while iterator.More():
            edge = topods.Edge(iterator.Current())
            iterator.Next()
            if BRep_Tool.Degenerated(edge):
                continue
            # OCCT 8 exposes the shape hash via __hash__ only. IsSame below
            # still distinguishes collisions and ignores edge orientation.
            key = edge.HashCode(2147483647) if hasattr(edge, 'HashCode') else hash(edge)
            position = next((i for i in buckets.get(key, ()) if edges[i].IsSame(edge)), None)
            if position is None:
                position = len(edges)
                buckets.setdefault(key, []).append(position)
                edges.append(edge)
                owners.append(set())
                orientations.append([])
            owners[position].add(index)
            orientations[position].append(int(edge.Orientation()))
    parents = list(range(len(actual_faces)))
    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    for attached in owners:
        for i in attached:
            parents[root(i)] = root(next(iter(attached)))
    expected = np.sort(np.concatenate((triangles[:, :2], triangles[:, 1:], triangles[:, (2, 0)])), axis=1)
    _, counts = np.unique(expected, axis=0, return_counts=True)
    topology = dict(faces=len(actual_faces), expected_faces=len(triangles),
                    components=len({root(i) for i in range(len(parents))}),
                    free_edges=sum(len(owner) == 1 for owner in owners), expected_free_edges=int((counts == 1).sum()),
                    shared_edges=sum(len(owner) == 2 for owner in owners), expected_shared_edges=int((counts == 2).sum()),
                    nonmanifold_edges=sum(len(owner) > 2 for owner in owners),
                    same_direction_interfaces=sum(len(owner) == 2 and len(set(direction)) != 2
                                                  for owner, direction in zip(owners, orientations)))
    report = dict(topology=topology, brep_valid=bool(BRepCheck_Analyzer(native).IsValid()),
                  distance_representation='original_surface_pcurves' if args.get('parametric_boundaries') else 'original_native_brep')
    # Match whole saved surfaces one-to-one by their parametric centroids.
    # Sewing preserves the underlying Bezier parameterization. Evaluating
    # saved surfaces directly is stronger than checking only a polynomial
    # centroid's distance to an arbitrary face of the resulting compound.
    expected_centres = monomials((1/3, 1/3, 1/3)) @ coefficients
    saved_centres = np.array([surface.Value(2/3, .5).Coord() for surface in surfaces])
    distances, matched = cKDTree(saved_centres).query(expected_centres)
    if (len(surfaces) != len(coefficients) or len(set(matched)) != len(surfaces)
            or np.max(distances) > 1e-7):
        report.update(passed=False, mapping_error='Saved faces do not match patches one-to-one',
                      maximum_centroid_mismatch=float(np.max(distances)))
        (folder/'saved-brep-verification.json').write_text(json.dumps(report, indent=2)+'\n')
        print(json.dumps(report, indent=2), flush=True)
        return
    face_to_patch = {int(face): patch for patch, face in enumerate(matched)}
    actual_pairs = Counter(tuple(sorted(face_to_patch[i] for i in owner)) for owner in owners if len(owner) == 2)
    expected_owners = {}
    for index, triangle in enumerate(triangles):
        for edge in CubicMedialPatches.edges(tuple(triangle)):
            expected_owners.setdefault(edge, []).append(index)
    expected_pairs = Counter(tuple(sorted(owner)) for owner in expected_owners.values() if len(owner) == 2)
    topology['mismatched_adjacencies'] = sum((actual_pairs-expected_pairs).values())+sum((expected_pairs-actual_pairs).values())
    max_distance, max_residual, failures, positives, negatives, degenerate, total = 0., 0., 0, 0, 0, 0, 0
    centres = []
    # A different degree-11 barycentric stencil avoids interpolation nodes
    # and refinement probes. Every final patch participates.
    weights = PROBES
    for index, coefficient in enumerate(coefficients):
        expected_positions = monomials(weights) @ coefficient
        surface = surfaces[matched[index]]
        positions = np.array([surface.Value(bary[1]+bary[2], bary[2]/(bary[1]+bary[2])).Coord()
                              for bary in weights])
        max_distance = max(max_distance, float(np.max(np.linalg.norm(positions-expected_positions, axis=1))))
        local_errors = []
        for bary, xyz in zip(weights, positions):
            residual = oracle.error(xyz)
            point, tangent_r, tangent_s = gp_Pnt(), gp_Vec(), gp_Vec()
            surface.D1(float(bary[1]+bary[2]), float(bary[2]/(bary[1]+bary[2])), point, tangent_r, tangent_s)
            normal = np.cross(tangent_r.Coord(), tangent_s.Coord())
            if actual_faces[matched[index]].Orientation() == TopAbs_REVERSED:
                normal = -normal
            gradient = oracle.gradient(xyz)
            scale = np.linalg.norm(normal)*np.linalg.norm(gradient)
            dot = np.dot(normal, gradient)/scale if scale > 1e-15 else 0.
            positives += dot > 1e-6
            negatives += dot < -1e-6
            degenerate += abs(dot) <= 1e-6
            max_residual = max(max_residual, residual)
            failures += residual > args['tolerance']
            total += 1
            local_errors.append(float(residual))
        centres.append(dict(patch=index, maximum_residual=max(local_errors)))
        if (index+1) % 100 == 0:
            print(json.dumps(dict(patches=index+1, total=len(coefficients), maximum_residual=max_residual,
                                  failures=int(failures), seconds=time.monotonic()-started)), flush=True)
    report.update(samples=total, maximum_residual=float(max_residual), failures=int(failures),
                  positive_normals=int(positives), negative_normals=int(negatives), degenerate_normals=int(degenerate),
                  maximum_saved_brep_distance=max_distance, seconds=time.monotonic()-started)
    report['passed'] = bool(report['brep_valid'] and not failures and not degenerate and not (positives and negatives)
        and max_distance <= 1e-7 and topology['faces'] == topology['expected_faces']
        and topology['components'] == 1 and topology['free_edges'] == topology['expected_free_edges']
        and topology['shared_edges'] == topology['expected_shared_edges']
        and not topology['nonmanifold_edges'] and not topology['same_direction_interfaces']
        and not topology['mismatched_adjacencies'])
    (folder/'saved-brep-verification.json').write_text(json.dumps(report, indent=2)+'\n')
    (folder/'independent-patch-errors.json').write_text(json.dumps(centres)+'\n')
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    verify(parser.parse_args().folder)
