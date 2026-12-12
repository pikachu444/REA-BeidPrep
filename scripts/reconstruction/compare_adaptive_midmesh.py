"""Generate and compare a direct midmesh on an explicitly identified CAD sheet."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import resource
import time
import hashlib
import inspect
import platform
from importlib import import_module

import numpy as np


class FitBudgetReached(TimeoutError):
    """Stop fitting while leaving time to check a fully evaluated candidate."""


def compatible_mesh_input(path, current, module_sources):
    # The recorded releases used the complete CLI function, including
    # its reporting code, in their digest. Their sampling and subdivision
    # rules for the original projector have been retained.
    if current['options'].get('support_splits') or hashlib.sha256(module_sources.encode()).hexdigest() != (
            '7b2a5fb0c053238df00844e121c533f754c4db5687b15534356066824f3b9609'):
        return current
    with np.load(path, allow_pickle=False) as stored:
        old = json.loads(str(stored['fingerprint']))
    algorithm = old.get('algorithm')
    options = dict(current['options'])
    if algorithm == '479dfa8d25959cb74e20d6a1a0bcbb85c7432f8795d43b7c9427ea0d805cdef8':
        return dict(current, algorithm=algorithm)
    if current['points'].get('span_boundaries'):
        return current
    if algorithm == '85b7d184eb25c4fc48256acf09936d888a2fd3c78d120ecf4f6a87c7a7b9282b' and not options['seed_rows']:
        del options['seed_rows']
    elif algorithm != '19596f4fa69e0c13d75e1d94968001855411b1df8628394b28345392f439c3c8':
        return current
    return dict(current, algorithm=algorithm, options=options)


def run(args):
    from caelab_prep.reconstruction.cad.io import read_shape, unique_solids, write_brep
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.adaptive_midmesh import AdaptiveMidmesh, MidmeshResult, NativeMedialOracle
    started = time.monotonic()
    last_checkpoint = started
    cache_writer = None
    fitting = True
    completed = None
    stop_reason = None
    fit_error = None
    seed_rows = sorted(set(args.seed_row))
    if any(not np.isfinite(row) or not 0 < row < 1 for row in seed_rows):
        raise ValueError('Seed rows must be finite and strictly inside the unit chart')
    if args.fit_seconds is not None and not 0 < args.fit_seconds < args.timeout:
        raise ValueError('The fit budget must be positive and shorter than the overall timeout')
    if args.span_boundaries and not args.parametric_boundaries:
        raise ValueError('The span search requires original surface pcurve boundaries')
    if args.surface_guard and not args.span_boundaries:
        raise ValueError('The surface guard requires the pcurve span search')
    if args.support_splits and not (args.cubic_patches and args.parametric_boundaries):
        raise ValueError('Support splits require cubic patches and parametric boundaries')
    folder = Path(args.output)
    folder.mkdir(parents=True, exist_ok=False)
    def save(name, value):
        temporary = folder/(name+'.next')
        temporary.write_text(json.dumps(value, indent=2)+'\n')
        temporary.replace(folder/name)
    save('request.json', vars(args))
    shape = read_shape(args.source)
    solids = unique_solids(shape)
    if len(solids) != 1:
        raise ValueError('Select a source with exactly one solid')
    solid = solids[0]
    faces = _faces(solid)
    groups = tuple(tuple(faces[int(i)] for i in side.split(',')) for side in (args.group_a, args.group_b))
    def check():
        nonlocal last_checkpoint
        now = time.monotonic()
        if cache_writer is not None and now-last_checkpoint >= 60:
            cache_writer()
            last_checkpoint = now
        if now-started > args.timeout:
            raise TimeoutError('The explicit midmesh run budget was reached')
        if fitting and args.fit_seconds is not None and now-started >= args.fit_seconds:
            raise FitBudgetReached('The fitting budget expired')
    write_brep(solid, folder/'source-before.brep')
    oracle = NativeMedialOracle(solid, faces[args.face], groups, check=check, cached_distances=args.cached_distances)
    from caelab_prep.reconstruction.cad.normal_medial import NormalMedialSolver, first_distance_root
    from caelab_prep.reconstruction.cad.trimmed_grid import OriginalTrimGrid
    from caelab_prep.reconstruction.cad.solid_classification import ConfirmedSolidClassifier
    from caelab_prep.reconstruction.cad.cached_face_distance import CachedFaceDistance
    from caelab_prep.reconstruction.cad.parametric_face_distance import (
        ParametricFaceDistance, ParametricBoundaryProjector, SurfaceProjectionCandidates)
    distance_type = ParametricFaceDistance
    if args.span_boundaries:
        from caelab_prep.reconstruction.cad.span_boundary_distance import SpanBoundaryFaceDistance
        distance_type = SpanBoundaryFaceDistance
    if args.surface_guard:
        from caelab_prep.reconstruction.cad.guarded_surface_distance import GuardedSurfaceDistance
        distance_type = GuardedSurfaceDistance
    if args.parametric_boundaries:
        oracle.solver.projectors = tuple(distance_type(group) for group in groups)
    fingerprint = dict(source_sha256=hashlib.sha256(Path(args.source).read_bytes()).hexdigest(),
                       face=args.face, groups=[args.group_a, args.group_b], cached=args.cached_distances,
                       parametric_boundaries=args.parametric_boundaries,
                       algorithm=hashlib.sha256('\n'.join(inspect.getsource(cls) for cls in
                           (NativeMedialOracle, NormalMedialSolver, first_distance_root, OriginalTrimGrid,
                            ConfirmedSolidClassifier, CachedFaceDistance, ParametricFaceDistance,
                            ParametricBoundaryProjector, SurfaceProjectionCandidates)).encode()).hexdigest())
    # Include helper functions and import/runtime behavior, not only the public
    # classes. A changed normal, trim chain or ray solver invalidates old roots.
    point_modules = ('normal_medial', 'trimmed_grid', 'solid_classification',
                     'cached_face_distance', 'parametric_face_distance',
                     'midsurface', 'rays', 'face_groups', 'io')
    if args.span_boundaries:
        point_modules += ('span_boundary_distance',)
        fingerprint['span_boundaries'] = True
    if args.surface_guard:
        point_modules += ('guarded_surface_distance',)
        fingerprint['surface_guard'] = True
    fingerprint.update(schema=2,
        dependencies={name: hashlib.sha256(inspect.getsource(import_module(
            'caelab_prep.reconstruction.cad.'+name)).encode()).hexdigest() for name in point_modules},
        runtime={'python': platform.python_version(), 'pythonocc': import_module('OCC').VERSION,
                 'numpy': np.__version__, 'scipy': import_module('scipy').__version__})
    save('point-fingerprint.json', fingerprint)
    if args.resume_points:
        previous = Path(args.resume_points)
        if json.loads((previous/'point-fingerprint.json').read_text()) != fingerprint:
            raise ValueError('Saved points do not match the source and point algorithm')
        with np.load(previous/'points.npz', allow_pickle=False) as saved:
            oracle.cache.update({tuple(map(float, uv)): (xyz.copy(), float(t))
                                 for uv, xyz, t in zip(saved['uv'], saved['xyz'], saved['thickness'])})
    def save_points():
        keys = list(oracle.cache)
        np.savez_compressed(folder/'points.next.npz', uv=np.array(keys), xyz=np.array([oracle.cache[k][0] for k in keys]),
                            thickness=np.array([oracle.cache[k][1] for k in keys]))
        (folder/'points.next.npz').replace(folder/'points.npz')
    cache_writer = save_points
    if args.cached_containment:
        from caelab_prep.reconstruction.cad.interior_ball_classifier import InteriorBallClassifier
        oracle.classifier = InteriorBallClassifier(solid, oracle.classifier)
    transition = None
    point_function = oracle.point
    if args.transition_face is not None:
        from caelab_prep.reconstruction.cad.medial_transition_chart import MedialTransitionChart
        if args.divisions % 2:
            raise ValueError('A transition-aligned chart requires even initial divisions')
        transition = MedialTransitionChart(oracle, faces[args.transition_face])
        point_function = transition.point
    if args.cubic_patches:
        from caelab_prep.reconstruction.cad.adaptive_medial_patches import CubicMedialPatches, monomials
        kind, kwargs = CubicMedialPatches, {}
        if args.support_splits:
            from caelab_prep.reconstruction.cad.support_aligned_patches import SupportAlignedPatches
            kind, kwargs = SupportAlignedPatches, dict(projectors=oracle.solver.projectors)
        mesher = kind(point_function, oracle.error, tolerance=args.tolerance*.75,
                      boundary_tolerance=args.tolerance*.75, check=check, **kwargs)
    else:
        mesher = AdaptiveMidmesh(point_function, oracle.error, tolerance=args.tolerance*.75, check=check)
    from caelab_prep.reconstruction.cad.adaptive_mesh_checkpoint import AdaptiveMeshCheckpoint
    modules = ('adaptive_midmesh', 'adaptive_medial_patches', 'adaptive_mesh_checkpoint',
               'medial_transition_chart', 'medial_feature_seeds', 'interior_ball_classifier')
    if args.support_splits:
        modules += ('support_aligned_patches',)
    module_sources = ''.join(inspect.getsource(import_module(
        'caelab_prep.reconstruction.cad.'+name)) for name in modules)
    mesh_fingerprint = dict(points=fingerprint,
        options={name: getattr(args, name) for name in ('tolerance', 'divisions', 'cubic_patches',
                   'transition_face', 'feature_seeds', 'cached_containment')},
        algorithm=hashlib.sha256((inspect.getsource(run)+'\n'+module_sources).encode()).hexdigest())
    mesh_fingerprint['options']['seed_rows'] = seed_rows
    if args.support_splits:
        mesh_fingerprint['options']['support_splits'] = True
    if args.resume_mesh:
        path = Path(args.resume_mesh)/'mesh-state.npz'
        auxiliary = AdaptiveMeshCheckpoint.restore(mesher, path, compatible_mesh_input(path, mesh_fingerprint, module_sources))
        if transition is not None:
            transition.rows.update({float(t): float(s) for t, s in auxiliary['transition_rows']})
    def save_work():
        save_points()
        AdaptiveMeshCheckpoint.save(mesher, folder/'mesh-state.npz', mesh_fingerprint,
            auxiliary={'transition_rows': [] if transition is None else sorted(transition.rows.items())})
        if transition is not None:
            save('transition-rows.json', sorted(transition.rows.items()))
    cache_writer = save_work
    u_parameters = v_parameters = None
    if args.feature_seeds and not args.resume_mesh:
        from caelab_prep.reconstruction.cad.medial_feature_seeds import feature_seed_axes
        (u_parameters, v_parameters), seed_records = feature_seed_axes(oracle, point_function, args.divisions)
    if seed_rows and not args.resume_mesh:
        base = np.linspace(0., 1., args.divisions+1) if v_parameters is None else v_parameters
        v_parameters = np.union1d(base, seed_rows)
    if args.feature_seeds and not args.resume_mesh:
        save('feature-seeds.json', dict(u=u_parameters.tolist(), v=v_parameters.tolist(), transitions=seed_records))
    def progress(record):
        nonlocal completed
        value = dict(record, seconds=time.monotonic()-started)
        with (folder/'progress.jsonl').open('a') as stream:
            stream.write(json.dumps(value)+'\n')
        print(json.dumps(value), flush=True)
        if args.cubic_patches:
            selected = np.argsort(mesher.current_errors)[-12:][::-1]
            save('worst-patches.json', [dict(error=float(mesher.current_errors[i]),
                **mesher.audit_records[mesher.current_triangles[i]]) for i in selected])
        if args.fit_seconds is not None:
            # Splitting the next round can create vertices before its elements
            # have been audited. Keep arrays from the same finished round.
            completed = MidmeshResult(np.array(mesher.uv), np.array(mesher.xyz),
                np.array(mesher.current_triangles, dtype=np.int64), np.array(mesher.thickness),
                mesher.current_errors.copy(), record['failed'] == 0, [dict(r) for r in mesher.history])
        save_work()
    try:
        result = mesher.generate(divisions=args.divisions, max_rounds=args.rounds,
                                max_triangles=args.max_triangles, progress=progress,
                                u_parameters=u_parameters, v_parameters=v_parameters)
    except FitBudgetReached:
        if completed is None:
            raise
        result = completed
        stop_reason = 'fit_time_budget'
    except ValueError as exc:
        if completed is None or not str(exc).startswith('Medial point at source chart '):
            raise
        result = completed
        stop_reason = 'medial_point_failure'
        fit_error = str(exc)
    finally:
        fitting = False
        save_work()
    coefficients = mesher.coefficients(result) if args.cubic_patches else None
    np.savez_compressed(folder/'midmesh.npz', parameters=result.parameters, points=result.points,
                        triangles=result.triangles, thickness=result.thickness, errors=result.errors,
                        coefficients=np.asarray([]) if coefficients is None else coefficients)
    report = dict(converged=result.converged, tolerance=args.tolerance,
                  refinement_tolerance=args.tolerance*.75, nodes=len(result.points),
                  triangles=len(result.triangles), maximum_interpolation_error=float(result.errors.max()),
                  history=result.history, representation='cubic_C0_patches' if args.cubic_patches else 'linear_triangles',
                  distance_representation='original_surface_pcurves' if args.parametric_boundaries else 'original_native_brep')
    if stop_reason:
        report.update(stop_reason=stop_reason, last_fully_audited_round=result.history[-1]['round'])
    if fit_error:
        report['fit_error'] = fit_error
    tris = result.triangles
    uv = result.parameters[tris]
    uv_area = np.linalg.det(uv[:, 1:]-uv[:, :1])/2
    edges = np.sort(np.concatenate((tris[:, :2], tris[:, 1:], tris[:, (2, 0)])), axis=1)
    unique, counts = np.unique(edges, axis=0, return_counts=True)
    boundary = unique[counts == 1]
    boundary_uv = result.parameters[boundary]
    on_square = np.any(np.all(boundary_uv == 0., axis=1) | np.all(boundary_uv == 1., axis=1), axis=1)
    # Verify the domain is filled once, with all free edges on its perimeter.
    report.update(parameter_area=float(uv_area.sum()), reversed_parameter_triangles=int((uv_area <= 0).sum()),
                  internal_free_edges=int((~on_square).sum()), nonmanifold_edges=int((counts > 2).sum()))
    points = result.points[tris]
    vectors = points[:, (1, 2, 0)]-points
    lengths = np.linalg.norm(vectors, axis=2)
    cosine = (lengths**2+np.roll(lengths**2, 1, axis=1)-np.roll(lengths**2, -1, axis=1))/(2*lengths*np.roll(lengths, 1, axis=1))
    angles = np.degrees(np.arccos(np.clip(cosine, -1, 1)))
    report.update(minimum_angle_degrees=float(angles.min()), below_10_degree_elements=int((angles.min(axis=1)<10).sum()))
    with (folder/('patch-corners-display-only.msh' if args.cubic_patches else 'midmesh.msh')).open('w') as stream:
        stream.write('$MeshFormat\n2.2 0 8\n$EndMeshFormat\n$Nodes\n'+str(len(result.points))+'\n')
        for i, p in enumerate(result.points, 1):
            stream.write(f'{i} {p[0]:.17g} {p[1]:.17g} {p[2]:.17g}\n')
        stream.write('$EndNodes\n$Elements\n'+str(len(tris))+'\n')
        for i, tri in enumerate(tris, 1):
            stream.write(f'{i} 2 2 1 1 {tri[0]+1} {tri[1]+1} {tri[2]+1}\n')
        stream.write('$EndElements\n')
    # The validation uses the original general BRep distance implementation,
    # independently of the accelerated projector optionally used to generate.
    from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
    if args.cached_containment:
        report['containment_cache'] = dict(hits=oracle.classifier.hits, misses=oracle.classifier.misses)
    oracle.classifier = ConfirmedSolidClassifier(solid)
    validation_distance = distance_type if args.parametric_boundaries else FaceGroupProjector
    oracle.solver.projectors = tuple(validation_distance(group) for group in groups)
    legacy_projectors = tuple(FaceGroupProjector(group) for group in groups) if args.parametric_boundaries else None
    orientations = []
    for index, triangle in enumerate(tris):
        check()
        if args.cubic_patches:
            b = c = 1/3
            db = np.array((0, 1, 0, 2*b, c, 0, 3*b*b, 2*b*c, c*c, 0)) @ coefficients[index]
            dc = np.array((0, 0, 1, 0, b, 2*c, 0, b*b, 2*b*c, 3*c*c)) @ coefficients[index]
            normal = np.cross(db, dc)
            centre = monomials((1/3, 1/3, 1/3)) @ coefficients[index]
        else:
            normal = np.cross(points[index, 1]-points[index, 0], points[index, 2]-points[index, 0])
            centre = points[index].mean(axis=0)
        gradient = oracle.gradient(centre)
        denominator = np.linalg.norm(normal)*np.linalg.norm(gradient)
        orientations.append(float(np.dot(normal, gradient)/denominator) if denominator > 1e-15 else 0.)
    orientation = np.array(orientations)
    report['normal_check'] = dict(positive=int((orientation > 1e-6).sum()), negative=int((orientation < -1e-6).sum()),
                                  degenerate=int((np.abs(orientation) <= 1e-6).sum()), minimum_alignment=float(np.abs(orientation).min()))
    if args.cubic_patches:
        from OCC.Core.BRepCheck import BRepCheck_Analyzer
        native = mesher.brep(result)
        write_brep(native, folder/'medial-patches.brep')
        reopened = read_shape(folder/'medial-patches.brep')
        report['brep'] = dict(faces=len(_faces(reopened)), valid=bool(BRepCheck_Analyzer(reopened).IsValid()))
        final_edges = {edge for triangle in tris for edge in mesher.edges(tuple(triangle))}
        report['maximum_boundary_chord_error'] = max((error for edge, error in mesher.boundary_errors.items()
                                                     if edge in final_edges), default=0.)
    # Fixed, non-dyadic probes are independent of the adaptive error stencil.
    probes = []
    probe_normals = []
    lower, upper = uv.min(axis=1), uv.max(axis=1)
    baseline = None
    if args.baseline:
        from OCC.Core.BRep import BRep_Tool
        baseline = BRep_Tool.Surface(_faces(read_shape(args.baseline))[0])
    for u in np.linspace(.001, .999, args.audit_grid):
        for v in np.linspace(.001, .999, args.audit_grid):
            check()
            q = np.array(transition.chart_coordinates(float(u), float(v)) if transition is not None else (u, v))
            candidates = np.flatnonzero(np.all(q >= lower-1e-12, axis=1) & np.all(q <= upper+1e-12, axis=1))
            found = None
            for index in candidates:
                ab, ac = uv[index, 1:]-uv[index, 0]
                weights = np.linalg.solve(np.stack((ab, ac), axis=1), q-uv[index, 0])
                bary = np.array((1.-sum(weights), *weights))
                if min(bary) >= -1e-10:
                    found = index, monomials(bary) @ coefficients[index] if args.cubic_patches else bary @ points[index]
                    break
            if found is None:
                raise ValueError('An independent probe fell into a midmesh hole')
            error = oracle.error(found[1])
            index = found[0]
            if args.cubic_patches:
                from verify_medial_patches import derivatives
                normal = derivatives(bary, coefficients[index])
            else:
                normal = np.cross(points[index, 1]-points[index, 0], points[index, 2]-points[index, 0])
            gradient = oracle.gradient(found[1])
            scale = np.linalg.norm(normal)*np.linalg.norm(gradient)
            probe_normals.append(float(np.dot(normal, gradient)/scale) if scale > 1e-15 else 0.)
            previous = oracle.error(np.array(baseline.Value(float(u), float(v)).Coord())) if baseline is not None else None
            legacy_error = None
            if legacy_projectors:
                distances = [np.linalg.norm(found[1]-project(found[1])) for project in legacy_projectors]
                legacy_error = float(abs(distances[0]-distances[1]))
            probes.append(dict(uv=[float(u), float(v)], chart_uv=q.tolist(), error=error,
                               baseline_error=previous, legacy_native_error=legacy_error))
    errors = np.array([p['error'] for p in probes])
    report['independent_probes'] = dict(count=len(errors), maximum_error=float(errors.max()),
                                       failures=int((errors > args.tolerance).sum()))
    if legacy_projectors:
        legacy_errors = np.array([p['legacy_native_error'] for p in probes])
        report['legacy_native_probes'] = dict(count=len(legacy_errors), maximum_error=float(legacy_errors.max()),
                                             failures=int((legacy_errors > args.tolerance).sum()))
    normals = np.array(probe_normals)
    report['independent_normals'] = dict(positive=int((normals > 1e-6).sum()), negative=int((normals < -1e-6).sum()),
                                        degenerate=int((np.abs(normals) <= 1e-6).sum()))
    if baseline is not None:
        previous = np.array([p['baseline_error'] for p in probes])
        report['baseline_probes'] = dict(count=len(previous), maximum_error=float(previous.max()),
                                         failures=int((previous > args.tolerance).sum()))
    save('independent-probes.json', probes)
    write_brep(solid, folder/'source-after.brep')
    report.update(original_unchanged=(folder/'source-before.brep').read_bytes() == (folder/'source-after.brep').read_bytes(),
                  seconds=time.monotonic()-started, peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
                  source_face=args.face, source_face_count=len(faces),
                  scope='One complete selected source chart; no whole-solid wall coverage or BREP replacement claim')
    report['accepted_geometry'] = bool(result.converged and not report['independent_probes']['failures']
        and report['original_unchanged'] and abs(report['parameter_area']-1) < 1e-10
        and not any(report[k] for k in ('internal_free_edges', 'nonmanifold_edges', 'reversed_parameter_triangles'))
        and not report['normal_check']['degenerate']
        and not (report['normal_check']['positive'] and report['normal_check']['negative'])
        and not report['independent_normals']['degenerate']
        and not (report['independent_normals']['positive'] and report['independent_normals']['negative'])
        and (not args.cubic_patches or report['brep']['valid']))
    save('result.json', report)
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True)
    parser.add_argument('--face', type=int, required=True)
    parser.add_argument('--group-a', required=True)
    parser.add_argument('--group-b', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--baseline')
    parser.add_argument('--tolerance', type=float, default=1e-4)
    parser.add_argument('--divisions', type=int, default=8)
    parser.add_argument('--rounds', type=int, default=20)
    parser.add_argument('--max-triangles', type=int, default=250000)
    parser.add_argument('--timeout', type=float, default=1800.)
    parser.add_argument('--audit-grid', type=int, default=31)
    parser.add_argument('--cubic-patches', action='store_true')
    parser.add_argument('--support-splits', action='store_true',
                        help='Split failed cubic edges near a change of nearest wall face on either side')
    parser.add_argument('--cached-distances', action='store_true')
    parser.add_argument('--cached-containment', action='store_true')
    parser.add_argument('--parametric-boundaries', action='store_true')
    parser.add_argument('--span-boundaries', action='store_true',
                        help='Search curve continuity spans when a nonlinear pcurve returned no stationary point')
    parser.add_argument('--surface-guard', action='store_true',
                        help='Check for missing interior minima between the native surface extrema')
    parser.add_argument('--resume-points')
    parser.add_argument('--resume-mesh', help='Folder containing a compatible mesh-state.npz')
    parser.add_argument('--transition-face', type=int)
    parser.add_argument('--feature-seeds', action='store_true')
    parser.add_argument('--seed-row', action='append', type=float, default=[],
                        help='Add an interior chart t row at a measured transition (repeatable)')
    parser.add_argument('--fit-seconds', type=float,
                        help='Reserve time for BREP export and verification by ending refinement early')
    run(parser.parse_args())
