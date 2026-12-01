"""Audit saved cubic BREP connectivity, shape, orientation and CAD residuals."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import numpy as np


def derivatives(bary, coefficients):
    b, c = bary[1:]
    db = np.array((0, 1, 0, 2*b, c, 0, 3*b*b, 2*b*c, c*c, 0)) @ coefficients
    dc = np.array((0, 0, 1, 0, b, 2*c, 0, b*b, 2*b*c, 3*c*c)) @ coefficients
    return np.cross(db, dc)


def verify(folder):
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    from caelab_prep.reconstruction.cad.io import read_shape, unique_solids
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.adaptive_midmesh import NativeMedialOracle
    from caelab_prep.reconstruction.cad.adaptive_medial_patches import monomials, CubicMedialPatches
    from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
    started = time.monotonic()
    args = json.loads((folder/'request.json').read_text())
    saved = np.load(folder/'midmesh.npz', allow_pickle=False)
    triangles, parameters, coefficients = saved['triangles'], saved['parameters'], saved['coefficients']
    source = unique_solids(read_shape(args['source']))[0]
    faces = _faces(source)
    groups = tuple(tuple(faces[int(i)] for i in side.split(',')) for side in (args['group_a'], args['group_b']))
    oracle = NativeMedialOracle(source, faces[args['face']], groups)
    native = read_shape(folder/'medial-patches.brep')
    actual_faces = _faces(native)
    target = FaceGroupProjector(actual_faces)
    edges, owners, orientations, buckets = [], [], [], {}
    for index, face in enumerate(actual_faces):
        iterator = TopExp_Explorer(face, TopAbs_EDGE)
        while iterator.More():
            edge = topods.Edge(iterator.Current())
            iterator.Next()
            if BRep_Tool.Degenerated(edge):
                continue
            key = edge.HashCode(2147483647)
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
    report = dict(topology=topology, brep_valid=bool(BRepCheck_Analyzer(native).IsValid()))
    max_distance, max_residual, failures, positives, negatives, degenerate, total = 0., 0., 0, 0, 0, 0, 0
    centres = []
    # A different degree-11 barycentric stencil avoids interpolation nodes
    # and refinement probes. Every final patch participates.
    weights = np.asarray(((1/11, 4/11, 6/11), (6/11, 1/11, 4/11),
                          (4/11, 6/11, 1/11), (2/11, 3/11, 6/11),
                          (6/11, 2/11, 3/11), (3/11, 6/11, 2/11)))
    for index, coefficient in enumerate(coefficients):
        positions = monomials(weights) @ coefficient
        local_errors = []
        for bary, xyz in zip(weights, positions):
            residual = oracle.error(xyz)
            normal, gradient = derivatives(bary, coefficient), oracle.gradient(xyz)
            scale = np.linalg.norm(normal)*np.linalg.norm(gradient)
            dot = np.dot(normal, gradient)/scale if scale > 1e-15 else 0.
            positives += dot > 1e-6
            negatives += dot < -1e-6
            degenerate += abs(dot) <= 1e-6
            max_residual = max(max_residual, residual)
            failures += residual > args['tolerance']
            total += 1
            local_errors.append(float(residual))
        centre = monomials((1/3, 1/3, 1/3)) @ coefficient
        max_distance = max(max_distance, float(np.linalg.norm(centre-target(centre))))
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
        and not topology['nonmanifold_edges'] and not topology['same_direction_interfaces'])
    (folder/'saved-brep-verification.json').write_text(json.dumps(report, indent=2)+'\n')
    (folder/'independent-patch-errors.json').write_text(json.dumps(centres)+'\n')
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    verify(parser.parse_args().folder)
