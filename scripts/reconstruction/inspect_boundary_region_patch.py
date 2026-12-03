#!/usr/bin/env python3
"""Fit only the observed left boundary region under the explicit union metric."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def worker(args):
    sys.path.insert(0, str(ROOT/'src'))
    import faulthandler
    import numpy as np
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCC.Core.TopAbs import TopAbs_IN, TopAbs_ON
    from OCC.Core.gp import gp_Pnt
    from caelab_prep.reconstruction.cad.io import read_shape, write_brep
    from caelab_prep.reconstruction.cad.midsurface import _faces, _check_deadline
    from caelab_prep.reconstruction.cad.fit_checkpoint import _brep_digest, point_fingerprints_match
    from caelab_prep.reconstruction.cad.boundary_distance import DISTANCE_METHOD
    from caelab_prep.reconstruction.cad.transition_patches import MedialTransitionSampler
    from caelab_prep.reconstruction.cad.freeform import _tensor_surface, _trim_medial_surface, _boundary_samples
    from caelab_prep.reconstruction.cad.audit import surface_area, surface_samples, topology_summary

    started = time.monotonic()
    deadline = started + args.timeout - 3
    check = lambda: _check_deadline(deadline, None)
    fault = (args.output/'tracebacks.log').open('w')
    faulthandler.enable(file=fault, all_threads=True)
    faulthandler.dump_traceback_later(10, repeat=True, file=fault)

    def save(name, value):
        (args.output/name).write_text(json.dumps(value, indent=2)+'\n')

    def mark(phase, **extra):
        with (args.output/'phases.jsonl').open('a') as stream:
            stream.write(json.dumps(dict(phase=phase, seconds=time.monotonic()-started, **extra))+'\n')

    row_request = json.loads((args.previous/'request.json').read_text())
    source_work = Path(row_request['command'][row_request['command'].index('--previous')+1])
    source_request = json.loads((source_work/'request.json').read_text())
    signature = json.loads((args.previous/'transition-points/checkpoint.json').read_text())['fingerprint']
    if signature.get('group_distance_method') != DISTANCE_METHOD or signature['pair_indices'] != [source_request['face_a'], source_request['face_b']]:
        raise ValueError('A boundary-completed row from the requested original anchors is required')
    source = Path(source_request['source'])
    if hashlib.sha256(source.read_bytes()).hexdigest() != source_request['source_sha256']:
        raise ValueError('The original input changed')
    solid = read_shape(source)
    if _brep_digest(solid) != signature['solid_brep_sha256']:
        raise ValueError('The original CAD and row fingerprint differ')
    faces = _faces(solid)
    a, b = [faces[i] for i in signature['pair_indices']]
    groups = tuple(tuple(faces[i] for i in group) for group in signature['support_group_indices'])
    seeds = [args.previous/'transition-points'] if args.solid_classification_method == 'native' else []
    if args.seed_points:
        seeds.append(args.seed_points)
    if args.refine_from:
        seeds.append(args.refine_from/'transition-points')
    sample = MedialTransitionSampler(solid, a, b, groups, input_sha256=source_request['source_sha256'],
        distance_method=DISTANCE_METHOD, checkpoint_directory=args.output/'transition-points',
        seed_directories=seeds, check=check, solid_classification_method=args.solid_classification_method)
    initial_points = len(sample.cache)
    s = np.array([0., .00025, .0005, .001, .002, .004, .006, .008, .01, 1/96, .012, 1/64, 1/48, 1/32])
    t = np.array([0., 1/96, 1/32, 1/16, 1/8])
    domain = [float(s[0]), float(s[-1]), float(t[0]), float(t[-1])]
    save('patch-plan.json', dict(source=str(source), source_sha256=source_request['source_sha256'],
        source_domain=domain, distance_method=DISTANCE_METHOD, input_point_fingerprint=sample.signature,
        solid_classification_method=args.solid_classification_method, seed_directories=list(map(str,seeds)),
        initial_s_values=s.tolist(), initial_t_values=t.tolist(),
        scope='Only the first left boundary region of original source82; remaining left/right/whole-duct coverage is separate'))

    def error(surface, u, v):
        position = surface.Value(float(u), float(v))
        xyz = np.array(position.Coord())
        distances = [float(np.linalg.norm(xyz-project(xyz))) for project in sample.projectors]
        sample.classifier.Perform(position, 1e-7)
        return dict(uv=[float(u), float(v)], position=xyz.tolist(), error=abs(distances[0]-distances[1]),
                    inside=sample.classifier.State() in (TopAbs_IN, TopAbs_ON))

    def interval(values, value):
        index = max(0, min(len(values)-2, int(np.searchsorted(values, value, side='right')-1)))
        return map(float, values[index:index+2])

    def summarize(rows):
        return dict(samples=len(rows), maximum_balance_error=max((row['error'] for row in rows), default=0.),
            above_tolerance=sum(row['error']>1e-4 for row in rows), outside_count=sum(not row['inside'] for row in rows), points=rows)

    def audit(shape, surface, cells=True):
        result = {}
        positions = [('interior', surface_samples(shape, 21)), ('boundary', _boundary_samples(shape, 101))]
        for kind, values in positions:
            rows = []
            for position in values:
                check()
                xyz = np.asarray(position.Coord())
                distances = [float(np.linalg.norm(xyz-project(xyz))) for project in sample.projectors]
                sample.classifier.Perform(position, 1e-7)
                projection = GeomAPI_ProjectPointOnSurf(position, surface)
                uv = list(projection.LowerDistanceParameters()) if projection.NbPoints() else None
                rows.append(dict(position=xyz.tolist(), error=abs(distances[0]-distances[1]), uv=uv,
                    inside=sample.classifier.State() in (TopAbs_IN, TopAbs_ON)))
            result[kind] = summarize(rows)
        if cells:
            gauss = (.5-.5/np.sqrt(3), .5+.5/np.sqrt(3))
            rows = []
            for a0, a1 in zip(s[:-1], s[1:]):
                for b0, b1 in zip(t[:-1], t[1:]):
                    for p in gauss:
                        for q in gauss:
                            check(); rows.append(error(surface, a0+(a1-a0)*p, b0+(b1-b0)*q))
            result['local_cells'] = summarize(rows)
        return result

    def passed(measurement):
        return all(row['samples'] and not row['above_tolerance'] and not row['outside_count'] for row in measurement.values())

    try:
        if args.refine_from:
            old_plan = json.loads((args.refine_from/'patch-plan.json').read_text())
            if (old_plan['source_domain'] != domain or not
                    point_fingerprints_match(old_plan['input_point_fingerprint'], sample.signature)):
                raise ValueError('Refinement must preserve the original patch domain and point semantics')
            with np.load(args.refine_from/'nodes.npz') as saved:
                s, t = saved['s_values'].copy(), saved['t_values'].copy()
            old_surface = BRep_Tool.Surface(_faces(read_shape(args.refine_from/'support.brep'))[0])
            old_audit = json.loads((args.refine_from/'support-audit.json').read_text())
            additions_s, additions_t, feedback = set(), set(), []
            representatives = {}
            failed_positions = 0
            for kind, section in old_audit.items():
                for row in section['points']:
                    if row['error']<=1e-4 and row['inside']:
                        continue
                    failed_positions += 1
                    if row['uv'] is None:
                        raise ValueError('Saved failed position has no support parameters')
                    u, v = row['uv']; lo_u, hi_u = interval(s, u); lo_v, hi_v = interval(t, v)
                    boundary = tuple(axis for axis, value, bound in
                        (('s0',u,s[0]),('s1',u,s[-1]),('t0',v,t[0]),('t1',v,t[-1]))
                        if kind == 'boundary' and abs(value-bound) <= 1e-10)
                    key = (lo_u,hi_u,lo_v,hi_v,boundary,bool(row['inside']))
                    if key not in representatives or row['error'] > representatives[key]['error']:
                        representatives[key] = row
            axis_cache = {}
            def axis_error(u,v):
                key = float(u),float(v)
                if key not in axis_cache:
                    check();axis_cache[key]=error(old_surface,*key)
                return axis_cache[key]
            # A cell can contain many failed audit points. Its worst interior
            # and each failed boundary-side representative choose the added
            # axes; every original audit point remains in the saved raw data.
            # Acceptance still uses the full final interior/3D-edge/cell audit.
            for (lo_u,hi_u,lo_v,hi_v,boundary,_), row in representatives.items():
                u,v=row['uv']
                along_s = [axis_error(u,value) for value in (lo_v,hi_v)]
                along_t = [axis_error(value,v) for value in (lo_u,hi_u)]
                add_s = any(r['error']>1e-4 or not r['inside'] for r in along_s)
                add_t = any(r['error']>1e-4 or not r['inside'] for r in along_t)
                if not add_s and not add_t: add_s = add_t = True
                if add_s: additions_s.add((lo_u+hi_u)/2)
                if add_t: additions_t.add((lo_v+hi_v)/2)
                feedback.append(dict(uv=[u,v],refine_s=add_s,refine_t=add_t,previous_error=row['error'],
                    cell=[lo_u,hi_u,lo_v,hi_v],boundary_sides=boundary))
            if not additions_s and not additions_t:
                raise ValueError('No support errors require refinement; inspect any saved trimming failure separately')
            s = np.unique(np.concatenate((s, sorted(additions_s))))
            t = np.unique(np.concatenate((t, sorted(additions_t))))
            save('refinement-plan.json', dict(added_s=sorted(additions_s), added_t=sorted(additions_t), feedback=feedback,
                observed_failed_positions=failed_positions,representative_count=len(representatives),
                axis_probes=len(axis_cache), final_full_audit_retained=True))
        write_brep(solid, args.output/'original-before.brep')
        mark('points_enter', initial_points=initial_points, grid=[len(s),len(t)])
        def point(u,v):
            mark('point_enter',source_st=[float(u),float(v)])
            try:return sample.point(float(u),float(v))
            except ValueError as exc:
                raise ValueError(f'Original medial anchor S={u:g}, T={v:g}: {exc}') from exc
        nodes = np.array([[point(u,v) for v in t] for u in s])
        sample.save()
        np.savez_compressed(args.output/'nodes.npz', points=nodes, s_values=s, t_values=t)
        mark('fit_enter', new_points=sample.solved_points)
        surface = _tensor_surface(s, t, nodes)
        face = BRepBuilderAPI_MakeFace(surface, 1e-7).Face()
        write_brep(face, args.output/'support.brep')
        measure = audit(face, surface)
        save('support-audit.json', measure)
        record = dict(status='support_unaccepted', new_points=sample.solved_points, initial_points=initial_points,
            reused_points=len(sample.reused), source_domain=domain, grid=[len(s),len(t)],
            support_audit={key:{k:v for k,v in row.items() if k!='points'} for key,row in measure.items()},
            distance_method=DISTANCE_METHOD, scope='Local first left boundary region only; not the whole original face or duct')
        record['solid_classification_method']=args.solid_classification_method
        if args.solid_classification_method != 'native':
            record['classification_rechecks']=sample.classifier.rechecks
            record['classification_promotions']=sample.classifier.promotions
        if passed(measure):
            mark('trim_enter')
            trimmed = _trim_medial_surface(surface, solid)
            write_brep(trimmed, args.output/'trimmed.brep')
            final = audit(trimmed, surface)
            save('trimmed-audit.json', final)
            valid = BRepCheck_Analyzer(trimmed).IsValid()
            area, before_area = surface_area(trimmed), surface_area(face)
            area_preserved = abs(area-before_area) <= 1e-6*max(1.,before_area)
            accepted = valid and len(_faces(trimmed))==1 and area_preserved and passed(final)
            record.update(status='local_candidate' if accepted else 'trimmed_unaccepted', valid=valid,
                support_area=before_area, area=area, area_preserved=area_preserved, topology=topology_summary(trimmed),
                final_audit={key:{k:v for k,v in row.items() if k!='points'} for key,row in final.items()})
        write_brep(solid, args.output/'original-after.brep')
        record.update(original_brep_identical=(args.output/'original-before.brep').read_bytes()==(args.output/'original-after.brep').read_bytes(),
                      seconds=time.monotonic()-started)
        if not record['original_brep_identical']:
            raise ValueError('The original solid changed during the local patch experiment')
        save('worker-result.json', record)
    finally:
        sample.save()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--previous',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--python',type=Path)
    parser.add_argument('--worker',action='store_true')
    parser.add_argument('--timeout',type=float,default=180)
    parser.add_argument('--memory-mib',type=float,default=512)
    parser.add_argument('--refine-from',type=Path)
    parser.add_argument('--seed-points',type=Path)
    parser.add_argument('--solid-classification-method',default='native',
        choices=('native','native_out_with_oriented_support_rays'))
    args=parser.parse_args()
    if args.worker:worker(args)
    else:
        from inspect_partition_error_faces import run
        extra=['--solid-classification-method',args.solid_classification_method]
        if args.refine_from:extra.extend(('--refine-from',str(args.refine_from.resolve())))
        if args.seed_points:extra.extend(('--seed-points',str(args.seed_points.resolve())))
        run(args,worker_script=__file__,worker_arguments=extra)
