"""Bounded product-helper execution on an explicit original medial region."""
from __future__ import annotations
import json
from pathlib import Path
import time


def inspect_group_partition(request, solid, folder, support_groups=None):
    import numpy as np
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.TopAbs import TopAbs_IN, TopAbs_ON
    from caelab_prep.reconstruction.cad.transition_patches import MedialTransitionSampler
    from caelab_prep.reconstruction.cad.fit_checkpoint import MedialPointCheckpoint
    from caelab_prep.reconstruction.cad.midsurface import _faces, _check_deadline
    from caelab_prep.reconstruction.cad.freeform import _boundary_samples, _trim_medial_surface
    from caelab_prep.reconstruction.cad.audit import surface_samples, surface_area
    from caelab_prep.reconstruction.cad.io import write_brep, read_shape

    start = time.monotonic()
    deadline = start + request['timeout'] - 3
    def check():
        _check_deadline(deadline, None)
    def save(name, value):
        (folder/name).write_text(json.dumps(value, indent=2)+'\n')
    def mark(phase, **extra):
        with (folder/'partition-phases.jsonl').open('a') as stream:
            stream.write(json.dumps(dict(phase=phase, seconds=time.monotonic()-start, **extra))+'\n')

    seed = Path(request['audit_checkpoint'])
    signature = json.loads((seed/'checkpoint.json').read_text())['fingerprint']
    if signature.get('pair_indices') != [request['face_a'], request['face_b']]:
        raise ValueError('Requested original anchor pair does not match the transition seed')
    faces = _faces(solid)
    if request.get('support_groups') and support_groups is None:
        raise ValueError('Explicit support groups must be validated before transition sampling')
    if support_groups is not None:
        ordered = [[next((i for i, face in enumerate(faces) if face.IsSame(target)), None)
                    for target in group] for group in support_groups]
        if ordered != signature['support_group_indices']:
            raise ValueError('Requested original support groups do not match the transition seed')
    source, opposite = [faces[index] for index in signature['pair_indices']]
    groups = tuple(tuple(faces[index] for index in side) for side in signature['support_group_indices'])
    extra_seeds = list(map(Path, request.get('transition_seed', [])))
    if request.get('partition_refine_from'):
        extra_seeds.append(Path(request['partition_refine_from'])/'transition-points')
    sample = MedialTransitionSampler(
        solid, source, opposite, groups, input_sha256=request['source_sha256'],
        checkpoint_directory=folder/'transition-points',
        seed_directories=(seed, *extra_seeds), check=check,
    )
    loaded = MedialPointCheckpoint(seed, sample.signature).load()
    if loaded is None:
        raise ValueError('The original fitting grid did not validate')
    s0, s1, t0, t1 = request['split_domain']
    old_v = np.asarray(request.get('transition_v_values',loaded[1]),dtype=float)
    if old_v.ndim!=1 or not np.isfinite(old_v).all() or not np.all(np.diff(old_v)>0):
        raise ValueError('Requested transition rows must be finite and ordered')
    v = np.unique(np.concatenate(([t0], old_v[(old_v > t0) & (old_v < t1)], [t1])))
    if len(v) < 4:
        raise ValueError('At least four existing source rows are required')
    side = request['transition_side']
    sides = {'left': (0,), 'right': (1,), 'both': (0, 1)}[side]
    r = np.linspace(0, 1, request['transition_r_nodes'])
    if request.get('partition_refine_from'):
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
        from OCC.Core.gp import gp_Pnt
        previous = Path(request['partition_refine_from'])
        previous_request = json.loads((previous/'request.json').read_text())
        for key in ('source_sha256', 'split_domain', 'split_face', 'transition_side'):
            if previous_request[key] != request[key]:
                raise ValueError('Refinement requires the same original transition domain and sides')
        additions_r, additions_t, feedback = set(), set(), []
        def interval(nodes, value):
            index = max(0, min(len(nodes)-2, int(np.searchsorted(nodes, value, side='right')-1)))
            return tuple(map(float, nodes[index:index+2]))
        def error(surface, u, v):
            xyz = np.asarray(surface.Value(float(u), float(v)).Coord())
            distances = [np.linalg.norm(xyz-project(xyz)) for project in sample.projectors]
            return abs(float(distances[0]-distances[1]))
        for selected_side in sides:
            with np.load(previous/f'patch-{selected_side}-nodes.npz') as nodes:
                old_r, old_t = nodes['r_values'].copy(), nodes['v_values'].copy()
            r, v = old_r, old_t
            surface = BRep_Tool.Surface(_faces(read_shape(previous/f'patch-{selected_side}-support.brep'))[0])
            measure = json.loads((previous/f'patch-{selected_side}-support-audit.json').read_text())
            for section in measure.values():
                for row in section['points']:
                    if row['error'] <= 1e-4 and row['inside']:
                        continue
                    query = GeomAPI_ProjectPointOnSurf(gp_Pnt(*row['position']), surface)
                    if query.NbPoints() == 0 or query.LowerDistance() > 1e-8:
                        raise ValueError('An observed failure did not project onto its saved support')
                    u, vv = query.LowerDistanceParameters()
                    lo_u, hi_u = interval(old_r, u)
                    lo_t, hi_t = interval(old_t, t0+(t1-t0)*vv)
                    lo_v, hi_v = (lo_t-t0)/(t1-t0), (hi_t-t0)/(t1-t0)
                    along_r = max(error(surface, u, lo_v), error(surface, u, hi_v))
                    along_v = max(error(surface, lo_u, vv), error(surface, hi_u, vv))
                    add_r, add_v = along_r > 1e-4, along_v > 1e-4
                    if not add_r and not add_v:
                        add_r = add_v = True
                    if add_r:
                        additions_r.add((lo_u+hi_u)/2)
                    if add_v:
                        additions_t.add((lo_t+hi_t)/2)
                    feedback.append(dict(side=selected_side, uv=[u, vv], error=row['error'],
                        source_t_interval=[lo_t, hi_t], r_interval=[lo_u, hi_u],
                        along_r_error=along_r, along_v_error=along_v, refine_r=add_r, refine_v=add_v))
        r = np.unique(np.concatenate((r, sorted(additions_r))))
        v = np.unique(np.concatenate((v, sorted(additions_t))))
        save('refinement-plan.json', dict(r_values=r.tolist(), v_values=v.tolist(),
             added_r=sorted(additions_r), added_v=sorted(additions_t), feedback=feedback))
    write_brep(solid, folder/'original-before.brep')
    initial_points = len(sample.cache)
    records = []

    def audit(shape, interior_count=31, fitted_surface=None):
        result = {}
        positions_by_kind = [('interior', surface_samples(shape, interior_count)),
                             ('boundary', _boundary_samples(shape, 101))]
        if fitted_surface is not None:
            gauss = (.5-.5/np.sqrt(3.), .5+.5/np.sqrt(3.))
            normalized_v = (v-t0)/(t1-t0)
            positions_by_kind.append(('local_cells', (
                fitted_surface.Value(float(a+(b-a)*p), float(c+(d-c)*q))
                for a, b in zip(r[:-1], r[1:]) for c, d in zip(normalized_v[:-1], normalized_v[1:])
                for p in gauss for q in gauss)))
        for kind, positions in positions_by_kind:
            points = []
            for position in positions:
                check()
                xyz = np.asarray(position.Coord())
                distances = [float(np.linalg.norm(xyz-project(xyz))) for project in sample.projectors]
                sample.classifier.Perform(position, 1e-7)
                points.append(dict(position=xyz.tolist(), error=abs(distances[0]-distances[1]),
                                   inside=sample.classifier.State() in (TopAbs_IN, TopAbs_ON)))
            result[kind] = dict(samples=len(points), maximum_balance_error=max((p['error'] for p in points), default=None),
                                above_tolerance=sum(p['error'] > 1e-4 for p in points),
                                outside_count=sum(not p['inside'] for p in points), points=points)
        return result

    try:
        mark('trace_enter', rows=len(v), initial_points=initial_points)
        transition = sample.trace(request['split_face'], request['split_domain'], v)
        save('transition-rows.json', dict(coordinates=transition.coordinates.tolist(), points=transition.points.tolist()))
        mark('trace_exit', new_points=sample.solved_points)
        surfaces = sample.surfaces(transition, r, sides=sides)
        mark('surfaces_ready', new_points=sample.solved_points)
        for selected_side, (surface, nodes) in zip(sides, surfaces):
            prefix = f'patch-{selected_side}'
            np.savez_compressed(folder/f'{prefix}-nodes.npz', points=nodes, v_values=v,
                                r_values=r)
            face = BRepBuilderAPI_MakeFace(surface, 1e-7).Face()
            write_brep(face, folder/f'{prefix}-support.brep')
            measure = audit(face, fitted_surface=surface)
            save(f'{prefix}-support-audit.json', measure)
            passed = all(not row['above_tolerance'] and not row['outside_count'] for row in measure.values())
            record = dict(side=selected_side, status='support_unaccepted', support_audit={
                key: {k: v for k, v in value.items() if k != 'points'} for key, value in measure.items()})
            if passed:
                trimmed = _trim_medial_surface(surface, solid)
                write_brep(trimmed, folder/f'{prefix}-trimmed.brep')
                measure = audit(trimmed)
                save(f'{prefix}-trimmed-audit.json', measure)
                valid = BRepCheck_Analyzer(trimmed).IsValid()
                passed = valid and all(not row['above_tolerance'] and not row['outside_count'] for row in measure.values())
                record.update(status='region_candidate' if passed else 'trimmed_unaccepted', valid=valid,
                              area=surface_area(trimmed), trimmed_audit={
                    key: {k: v for k, v in value.items() if k != 'points'} for key, value in measure.items()})
            records.append(record)
            save('patch-results.json', records)
            mark('patch_audit_exit', side=selected_side, accepted=passed)
        write_brep(solid, folder/'original-after.brep')
        save('worker-result.json', dict(status='regions_audited', source_domain=request['split_domain'],
             sides=sides, selected_original_face=request['split_face'], initial_points=initial_points,
             reused_points=len(sample.reused), solved_points=sample.solved_points, patches=records,
             original_brep_identical=(folder/'original-before.brep').read_bytes() == (folder/'original-after.brep').read_bytes(),
             seconds=time.monotonic()-start,
             scope='Explicit original parameter region only; no whole-source or whole-duct acceptance'))
    finally:
        sample.save()
