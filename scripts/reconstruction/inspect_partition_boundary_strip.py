#!/usr/bin/env python3
"""Replace only a failed final parameter strip, retaining the full old domain."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def worker(args):
    import faulthandler
    import signal
    fault = (args.output/'tracebacks.log').open('w')
    faulthandler.enable(file=fault, all_threads=True)
    faulthandler.register(signal.SIGUSR1, file=fault, all_threads=True)
    faulthandler.dump_traceback_later(10, repeat=True, file=fault)
    sys.path.insert(0, str(ROOT/'src'))
    import numpy as np
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Sewing
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCC.Core.TopAbs import TopAbs_EDGE, TopAbs_IN, TopAbs_ON, TopAbs_FACE
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopoDS import topods
    from OCC.Core.TopTools import TopTools_ListOfShape
    from OCC.Core.gp import gp_Pnt, gp_Vec
    from caelab_prep.reconstruction.cad.io import read_shape, write_brep
    from caelab_prep.reconstruction.cad.midsurface import _faces, _check_deadline
    from caelab_prep.reconstruction.cad.transition_patches import MedialTransitionSampler
    from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
    from caelab_prep.reconstruction.cad.freeform import _boundary_samples, _tensor_surface
    from caelab_prep.reconstruction.cad.audit import surface_samples, surface_area, topology_summary

    previous, folder = args.previous, args.output
    started = time.monotonic()
    deadline = started + args.timeout - 3
    def check():
        _check_deadline(deadline, None)
    def save(name, value):
        (folder/name).write_text(json.dumps(value, indent=2)+'\n')
    def mark(phase, **extra):
        with (folder/'phases.jsonl').open('a') as stream:
            stream.write(json.dumps(dict(phase=phase, seconds=time.monotonic()-started, **extra))+'\n')

    request = json.loads((previous/'request.json').read_text())
    fingerprint = json.loads((previous/'transition-points/checkpoint.json').read_text())['fingerprint']
    if request['transition_side'] != 'right' or request['split_domain'] != [0., 1., 0., 1.]:
        raise ValueError('This bounded strip continuation requires the explicit whole-square right patch')
    if fingerprint['pair_indices'] != [request['face_a'], request['face_b']]:
        raise ValueError('Saved request and point anchors do not agree')
    solid = read_shape(request['source'])
    faces = _faces(solid)
    source, opposite = [faces[index] for index in fingerprint['pair_indices']]
    groups = tuple(tuple(faces[index] for index in side) for side in fingerprint['support_group_indices'])
    seeds = [previous/'transition-points']
    if args.resume_strip_points:
        seeds.append(args.resume_strip_points)
    sample = MedialTransitionSampler(solid, source, opposite, groups,
        input_sha256=request['source_sha256'], checkpoint_directory=folder/'transition-points',
        seed_directories=seeds, check=check)
    initial_points = len(sample.cache)
    old_face = _faces(read_shape(previous/'patch-1-support.brep'))[0]
    old_surface = BRep_Tool.Surface(old_face)
    with np.load(previous/'patch-1-nodes.npz') as data:
        r, old_v = data['r_values'].copy(), data['v_values'].copy()
    cut = float(old_v[-2])
    audit_previous = json.loads((previous/'patch-1-support-audit.json').read_text())
    failures = [row for section in audit_previous.values() for row in section['points'] if row['error'] > 1e-4 or not row['inside']]
    if not failures:
        raise ValueError('The saved candidate has no failed observations requiring a new strip')
    for row in failures:
        query = GeomAPI_ProjectPointOnSurf(gp_Pnt(*row['position']), old_surface)
        if not query.NbPoints() or query.LowerDistance() > 1e-8 or query.LowerDistanceParameters()[1] < cut:
            raise ValueError('Known errors exist outside the final parameter strip; retain them as unresolved')
    write_brep(solid, folder/'original-before.brep')

    def errors(positions):
        values = []
        for point in positions:
            check()
            xyz = np.asarray(point.Coord())
            distances = [float(np.linalg.norm(xyz-project(xyz))) for project in sample.projectors]
            sample.classifier.Perform(point, 1e-7)
            values.append(dict(position=xyz.tolist(), error=abs(distances[0]-distances[1]),
                               inside=sample.classifier.State() in (TopAbs_IN, TopAbs_ON)))
        return dict(samples=len(values), maximum_balance_error=max((v['error'] for v in values), default=0.),
                    above_tolerance=sum(v['error'] > 1e-4 for v in values), outside_count=sum(not v['inside'] for v in values), points=values)

    def cells(surface, first, second):
        gauss = (.5-.5/np.sqrt(3.), .5+.5/np.sqrt(3.))
        return (surface.Value(float(a+(b-a)*p), float(c+(d-c)*q))
                for a, b in zip(first[:-1], first[1:]) for c, d in zip(second[:-1], second[1:])
                for p in gauss for q in gauss)

    def audit(shape, extra=()):
        return dict(interior=errors(surface_samples(shape, 31)), boundary=errors(_boundary_samples(shape, 101)),
                    **{name: errors(positions) for name, positions in extra})

    def passed(measurement):
        return all(not value['above_tolerance'] and not value['outside_count'] for value in measurement.values())

    def trim(face):
        arguments, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
        arguments.Append(face)
        tools.Append(solid)
        operation = BRepAlgoAPI_Common()
        operation.SetArguments(arguments)
        operation.SetTools(tools)
        operation.SetNonDestructive(True)
        operation.SetUseOBB(True)
        operation.SetRunParallel(False)
        operation.Build()
        if not operation.IsDone() or operation.Shape().IsNull():
            raise ValueError('The preserved-domain face could not be trimmed to the original solid')
        return operation.Shape()

    try:
        mark('strip_trace_enter', cut=cut, initial_points=initial_points)
        strip_v = np.linspace(cut, 1., 4)
        transition = sample.trace(request['split_face'], (0., 1., cut, 1.), strip_v)
        save('strip-transition.json', dict(coordinates=transition.coordinates.tolist(), points=transition.points.tolist()))
        strip_surface, nodes = sample.surfaces(transition, r, sides=(1,))[0]
        if args.clamp_strip_tangent:
            lower = []
            for u in r:
                point, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
                old_surface.D1(float(u), cut, point, du, dv)
                lower.append(np.asarray(dv.Coord())*(1-cut))
            epsilon = (1-cut)/100
            derivative_transition = sample.trace(request['split_face'], (0., 1., cut, 1.),
                                                np.array([cut, 1-2*epsilon, 1-epsilon, 1.]))
            _, derivative_nodes = sample.surfaces(derivative_transition, r, sides=(1,))[0]
            upper = (3*derivative_nodes[:, -1]-4*derivative_nodes[:, -2]+derivative_nodes[:, -3])/(2*epsilon)*(1-cut)
            np.savez_compressed(folder/'strip-tangent-constraints.npz', lower=lower, upper=upper,
                                epsilon=epsilon, derivative_nodes=derivative_nodes)
            strip_surface = _tensor_surface(r, np.linspace(0., 1., 4), nodes,
                                            v_derivatives=(np.asarray(lower), upper))
        np.savez_compressed(folder/'strip-nodes.npz', r_values=r, v_values=strip_v, points=nodes)
        strip_face = BRepBuilderAPI_MakeFace(strip_surface, 1e-7).Face()
        write_brep(strip_face, folder/'strip-support.brep')
        mark('strip_support_ready', new_points=sample.solved_points)
        measure = audit(strip_face, [('local_cells', cells(strip_surface, r, np.linspace(0., 1., 4)))])
        save('strip-support-audit.json', measure)
        if not passed(measure):
            save('worker-result.json', dict(status='strip_support_unaccepted', cut=cut,
                initial_points=initial_points, new_points=sample.solved_points,
                scope='The original full region remains unaccepted; no part was replaced'))
            return
        retained_face = BRepBuilderAPI_MakeFace(old_surface, 0., 1., 0., cut, 1e-7).Face()
        retained, strip = trim(retained_face), trim(strip_face)
        write_brep(retained, folder/'retained-interior.brep')
        write_brep(strip, folder/'strip-trimmed.brep')
        if len(_faces(retained)) != 1 or len(_faces(strip)) != 1:
            raise ValueError('Trimming changed the expected two-region coverage')
        interface_gap = max(old_surface.Value(float(u), cut).Distance(strip_surface.Value(float(u), 0.)) for u in np.linspace(0, 1, 201))
        if interface_gap > 1e-6:
            raise ValueError('The retained interior and new strip do not share the same boundary')
        sewing = BRepBuilderAPI_Sewing(1e-6)
        sewing.Add(retained)
        sewing.Add(strip)
        sewing.Perform()
        shape = sewing.SewedShape()
        write_brep(shape, folder/'whole-right-region.brep')
        mark('whole_region_joined', new_points=sample.solved_points)
        output_faces = _faces(shape)
        if len(output_faces) != 2:
            raise ValueError('The joined right region does not preserve its two faces')
        retained_output = max(output_faces, key=surface_area)
        other_output = next(face for face in output_faces if not face.IsSame(retained_output))
        retained_surface, new_surface = BRep_Tool.Surface(retained_output), BRep_Tool.Surface(other_output)
        original_difference = max(old_surface.Value(float(u), float(v)).Distance(retained_surface.Value(float(u), float(v)))
                                  for u in np.linspace(0, 1, 9) for v in np.linspace(0, cut, 9))
        if original_difference > 1e-10:
            raise ValueError('The retained large interior surface changed during joining')
        edge_items = []
        for face in output_faces:
            explorer = TopExp_Explorer(face, TopAbs_EDGE)
            while explorer.More():
                edge = topods.Edge(explorer.Current())
                explorer.Next()
                item = next((entry for entry in edge_items if entry[0].IsSame(edge)), None)
                if item is None:
                    edge_items.append([edge, [(face, edge.Orientation())]])
                elif not any(owner.IsSame(face) for owner, _ in item[1]):
                    item[1].append((face, edge.Orientation()))
        gaps, shared_count, wrong_direction = [], 0, 0
        for edge, owners in edge_items:
            if len(owners) != 2:
                continue
            shared_count += 1
            wrong_direction += owners[0][1] == owners[1][1]
            if not BRep_Tool.SameParameter(edge) or not BRep_Tool.SameRange(edge):
                raise ValueError('The joined shared curve has inconsistent native parameter ranges')
            curve = BRepAdaptor_Curve(edge)
            for parameter in np.linspace(curve.FirstParameter(), curve.LastParameter(), 201):
                xyz = curve.Value(float(parameter))
                positions = []
                for owner, _ in owners:
                    pc, a, b = BRep_Tool.CurveOnSurface(edge, owner)
                    if pc is None or parameter < a-1e-12 or parameter > b+1e-12:
                        raise ValueError('The shared edge does not have a matching owner pcurve')
                    positions.append(BRep_Tool.Surface(owner).Value(*pc.Value(float(parameter)).Coord()))
                gaps.extend([xyz.Distance(point) for point in positions]+[positions[0].Distance(positions[1])])
        angles = []
        for u in np.linspace(0, 1, 41):
            normals = []
            for surface, v in ((retained_surface, cut), (new_surface, 0.)):
                point, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
                surface.D1(float(u), v, point, du, dv)
                vector = np.cross(du.Coord(), dv.Coord())
                normals.append(vector/np.linalg.norm(vector))
            angles.append(float(np.degrees(np.arccos(np.clip(np.dot(*normals), -1, 1)))))
        final_audit = audit(shape, [('retained_cells', cells(retained_surface, r, old_v[:-1])),
                                     ('strip_cells', cells(new_surface, r, np.linspace(0, 1, 4)))])
        save('whole-region-audit.json', final_audit)
        write_brep(solid, folder/'original-after.brep')
        topology = topology_summary(shape)
        valid = BRepCheck_Analyzer(shape).IsValid()
        accepted = (valid and passed(final_audit) and shared_count == 1 and wrong_direction == 0
                    and max(gaps, default=float('inf')) <= 1e-6 and max(angles) < 90.
                    and topology['components_by_shared_edges'] == 1 and topology['edge_counts']['branch_interface'] == 0)
        if args.clamp_strip_tangent:
            accepted = accepted and max(angles) <= 1e-4
        save('worker-result.json', dict(status='right_region_candidate' if accepted else 'right_region_unaccepted',
            source_domain=[0., 1., 0., 1.], side='right', selected_original_face=request['split_face'],
            original_parameter_cut=cut, retained_support_maximum_difference=original_difference,
            underlying_boundary_gap=interface_gap, shared_edge_count=shared_count,
            same_direction_shared_edges=wrong_direction, maximum_3d_pcurve_gap=max(gaps, default=None),
            maximum_interface_normal_angle_degrees=max(angles), topology=topology, valid=valid,
            retained_boundary_tangent_constrained=args.clamp_strip_tangent,
            area=surface_area(shape), final_audit={key:{k:v for k,v in value.items() if k!='points'} for key,value in final_audit.items()},
            initial_points=initial_points, reused_points=len(sample.reused), new_points=sample.solved_points,
            original_brep_identical=(folder/'original-before.brep').read_bytes()==(folder/'original-after.brep').read_bytes(),
            seconds=time.monotonic()-started,
            scope='Whole right-side region of source82, not its left-side regions or the whole duct'))
    finally:
        sample.save()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--previous', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--python', type=Path)
    parser.add_argument('--worker', action='store_true')
    parser.add_argument('--timeout', type=float, default=180)
    parser.add_argument('--memory-mib', type=float, default=2560)
    parser.add_argument('--clamp-strip-tangent', action='store_true')
    parser.add_argument('--resume-strip-points', type=Path)
    arguments = parser.parse_args()
    if arguments.worker:
        worker(arguments)
    else:
        from inspect_partition_error_faces import run
        run(arguments, Path(__file__))
