"""Replay CAD fidelity, request/budget guards and repeated published hybrid selections.

Supply a directory prepared by prepare_hexme_samples.py, and a fresh output folder.
The held-out source supplied here is the perforated limit-cycle extrusion.
"""
import argparse
import json
from math import dist
from pathlib import Path
from threading import Event
from time import monotonic

import gmsh

from caelab_prep.application.adaptive_hybrid_selection import generate_adaptive_hybrid_hex
from caelab_prep.application.generated_mesh_adoption import read_generated_solid_candidate
from caelab_prep.cae_core.errors import PrepError


def make_control(target, name):
    gmsh.initialize(readConfigFiles=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        gmsh.model.occ.addBox(0, 0, 0, 2, 1, .5)
        if name == 'unrelated':
            gmsh.model.occ.addPoint(6, 3, 8)
        elif name == 'multisolid':
            gmsh.model.occ.addBox(8, 0, 0, 2, 1, .5)
        gmsh.model.occ.synchronize()
        gmsh.write(str(target))
    finally:
        gmsh.finalize()


def diagonal(source):
    gmsh.initialize(readConfigFiles=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        gmsh.option.setString('Geometry.OCCTargetUnit', 'MM')
        gmsh.model.occ.importShapes(str(source))
        gmsh.model.occ.synchronize()
        box = gmsh.model.getBoundingBox(-1, -1)
        return dist(box[:3], box[3:])
    finally:
        gmsh.finalize()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--repeats', type=int, default=3)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    geometries = {name: args.output/(name+'.brep') for name in ('unrelated', 'multisolid', 'box')}
    for name, path in geometries.items():
        make_control(path, name)
    real = args.cache/'upstream/original/n11o_limit_cycle.stp'
    d = diagonal(real)
    cancelled = Event()
    cancelled.set()
    box = geometries['box']
    cases = [
        ('orphan', geometries['unrelated'], {}, 'invalid_cad_ownership'),
        ('multi-solid', geometries['multisolid'], {}, 'single_solid_required'),
        ('timeout', box, {'timeout': .016}, ('mesh_timeout', 'hybrid_methods_exhausted')),
        ('cancel', box, {'cancel_event': cancelled}, 'cancelled'),
        ('strict-floors', box, {'min_scaled_jacobian': .99, 'timeout': 8.}, 'hybrid_methods_exhausted'),
        ('margin-no-tet', box, {'safety_margin': 10.}, 'hybrid_methods_exhausted'),
        ('margin-allow-tet', box, {'safety_margin': 10., 'allow_tet_fallback': True}, 'all_tet')]
    cases.extend((f'limit-cycle-{i+1}', real, {'core_size': d/12, 'boundary_size': d/20}, 'mixed')
                 for i in range(args.repeats))
    results = []
    for name, source, changes, expected in cases:
        options = dict(length_unit='mm', core_size=.15, boundary_size=.12, safety_margin=0.,
                       min_scaled_jacobian=.025, min_tet_sicn=.08, relative_volume_tolerance=.03,
                       allow_tet_fallback=False, timeout=120.)
        options.update(changes)
        started = monotonic()
        try:
            result = generate_adaptive_hybrid_hex(source, args.output/name, **options)
            recovered = read_generated_solid_candidate(result.report_path)
            actual = 'mixed' if recovered.quality.get('hex8') else 'all_tet'
            details = json.loads(result.report_path.read_text())['core_audit']['method_selection']
        except PrepError as error:
            actual, details = error.code, {'reason': str(error), 'details': error.details}
        matches = actual in expected if isinstance(expected, tuple) else actual == expected
        results.append(dict(name=name, actual=actual, expected=expected, seconds=round(monotonic()-started, 3),
                            controls_satisfied=matches, details=details))
        (args.output/'checks.json').write_text(json.dumps(results, indent=2, allow_nan=False) + '\n')
        print(name, actual, flush=True)
        if not matches:
            raise ValueError(f'{name}: expected {expected}, received {actual}')


if __name__ == '__main__':
    main()
