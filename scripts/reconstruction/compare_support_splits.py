"""Refit a connected subset of an archived cubic chart on the original STEP.

Only the archived parameter triangles are used. A local pass does not test
coverage or acceptance of the whole source sheet.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

if __package__:
    from .verify_medial_patches import PROBES, verify
else:
    from verify_medial_patches import PROBES, verify


def fixed_probes(folder, seeds, oracle, tolerance):
    """Check every original chart probe even when a split moves the local stencil."""
    from caelab_prep.reconstruction.cad.adaptive_medial_patches import monomials
    with np.load(folder/'midmesh.npz', allow_pickle=False) as saved:
        triangles = saved['parameters'][saved['triangles']]
        coefficients = saved['coefficients']
    errors = []
    for target in (PROBES @ seeds).reshape(-1, 2):
        for uv, patch in zip(triangles, coefficients):
            b, c = np.linalg.solve((uv[1:]-uv[0]).T, target-uv[0])
            bary = (1-b-c, b, c)
            if min(bary) >= -1e-10:
                errors.append(oracle.error(monomials(bary) @ patch))
                break
        else:
            raise ValueError('A fixed parent probe is outside the refined patches')
    record = dict(count=len(errors), failures=sum(e > tolerance for e in errors),
                  maximum_residual=max(errors), errors=errors)
    (folder/'fixed-probes.json').write_text(json.dumps(record, indent=2)+'\n')


def compare(source, archive, indices, output, *, surface_guard=False, parent_only=False):
    from caelab_prep.reconstruction.cad.adaptive_medial_patches import CubicMedialPatches
    from caelab_prep.reconstruction.cad.adaptive_midmesh import NativeMedialOracle
    from caelab_prep.reconstruction.cad.io import read_shape, unique_solids, write_brep
    from caelab_prep.reconstruction.cad.medial_transition_chart import MedialTransitionChart
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.span_boundary_distance import SpanBoundaryFaceDistance
    from caelab_prep.reconstruction.cad.support_aligned_patches import SupportAlignedPatches

    request = json.loads((archive/'request.json').read_text())
    fingerprint = json.loads((archive/'point-fingerprint.json').read_text())
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if (digest != fingerprint['source_sha256'] or request['face'] != fingerprint['face']
            or [request['group_a'], request['group_b']] != fingerprint['groups']):
        raise ValueError('The original source and selected walls must match the recorded chart')
    with np.load(archive/'midmesh.npz', allow_pickle=False) as mesh:
        triangles = mesh['triangles']
        if not indices or len(set(indices)) != len(indices) or min(indices) < 0 or max(indices) >= len(triangles):
            raise ValueError('Supply distinct zero-based patch indices in the archive')
        seeds = mesh['parameters'][triangles[list(indices)]]
    solid, = unique_solids(read_shape(str(source)))
    faces = _faces(solid)
    groups = tuple(tuple(faces[int(i)] for i in request[key].split(',')) for key in ('group_a', 'group_b'))
    oracle = NativeMedialOracle(solid, faces[request['face']], groups, cached_distances=True)
    distance_type = SpanBoundaryFaceDistance
    if surface_guard:
        from caelab_prep.reconstruction.cad.guarded_surface_distance import GuardedSurfaceDistance
        distance_type = GuardedSurfaceDistance
    oracle.solver.projectors = tuple(distance_type(group) for group in groups)
    point = oracle.point
    if request.get('transition_face') is not None:
        point = MedialTransitionChart(oracle, faces[request['transition_face']]).point
    tolerance = .75*request['tolerance']
    output.mkdir(parents=True, exist_ok=False)
    for name, rounds in (('parent', 0), ('aligned', 1), ('midpoint', 1)):
        folder = output/name
        folder.mkdir()
        options = dict(tolerance=tolerance, boundary_tolerance=tolerance)
        if name == 'aligned':
            model = SupportAlignedPatches(point, oracle.error, projectors=oracle.solver.projectors, **options)
        else:
            model = CubicMedialPatches(point, oracle.error, **options)
        local = [tuple(model.vertex(uv) for uv in tri) for tri in seeds]
        model.restored_state = dict(triangles=local, iteration=0, history=[])
        result = model.generate(divisions=1, max_rounds=rounds)
        settings = dict(source=str(source.resolve()), source_sha256=digest, face=request['face'],
                        group_a=request['group_a'], group_b=request['group_b'], tolerance=request['tolerance'],
                        transition_face=request.get('transition_face'), parametric_boundaries=True,
                        span_boundaries=True, surface_guard=surface_guard, support_splits=name == 'aligned',
                        patches=indices, rounds=rounds)
        (folder/'request.json').write_text(json.dumps(settings, indent=2)+'\n')
        (folder/'history.json').write_text(json.dumps(result.history, indent=2)+'\n')
        np.savez_compressed(folder/'midmesh.npz', parameters=result.parameters, points=result.points,
                            thickness=result.thickness, triangles=result.triangles, errors=result.errors,
                            coefficients=model.coefficients(result))
        write_brep(model.brep(result), folder/'medial-patches.brep')
        print(name, result.history, flush=True)
        verify(folder)
        fixed_probes(folder, seeds, oracle, request['tolerance'])
        if parent_only:
            break


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--patches', type=int, nargs='+', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--surface-guard', action='store_true')
    parser.add_argument('--parent-only', action='store_true')
    args = parser.parse_args()
    compare(args.source, args.archive, args.patches, args.output,
            surface_guard=args.surface_guard, parent_only=args.parent_only)
