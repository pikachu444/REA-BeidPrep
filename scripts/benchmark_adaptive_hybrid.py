"""Compare fixed and adaptive hybrid core placement through the application service.

Run with the cad and dev extras, e.g. PYTHONPATH=src python
scripts/benchmark_adaptive_hybrid.py --output /tmp/hybrid source1.step source2.step.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import threading
import time

import gmsh
import psutil

from caelab_prep.application.hybrid_hex_core import generate_hybrid_hex_core
from caelab_prep.cae_core.errors import PrepError


def diagonal(source):
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        gmsh.option.setString('Geometry.OCCTargetUnit', 'MM')
        gmsh.model.occ.importShapes(str(source))
        gmsh.model.occ.synchronize()
        box = gmsh.model.getBoundingBox(-1, -1)
        return math.dist(box[:3], box[3:])
    finally:
        gmsh.finalize()


def measure(source, output, adaptive, options):
    memory = []
    done = threading.Event()
    process = psutil.Process()
    def sample():
        while not done.is_set():
            try:
                memory.append(sum(p.memory_info().rss for p in [process, *process.children(recursive=True)]))
            except psutil.NoSuchProcess:
                pass
            done.wait(.05)
    thread = threading.Thread(target=sample)
    start = time.perf_counter()
    thread.start()
    try:
        candidate = generate_hybrid_hex_core(source, output, adaptive_core=adaptive, **options)
        report = json.loads(candidate.report_path.read_text())
        quality = candidate.quality
        result = dict(status='mixed' if 'hex8' in quality else 'all-tet',
                      elements={k: row['count'] for k, row in quality.items()},
                      hex_volume_fraction=quality.get('hex8', {}).get('volume', 0.) / candidate.mesh_volume,
                      minimum_scaled_jacobian=min(row['minimum_scaled_jacobian'] for row in quality.values()),
                      minimum_tet_sicn=quality['tet4']['minimum_sicn'], core=candidate.core_audit,
                      external_triangles=candidate.face_audit['external_triangle_faces'],
                      cad_relative_volume_error=abs(candidate.cad_volume-candidate.mesh_volume)/candidate.cad_volume,
                      source_alias_count=dict(Counter(a['dimension'] for a in report.get('source_boundary_aliases', []))),
                      tet_algorithm=report['tet_algorithm'], sdk_reopened=report['sdk_reopen_verified'])
    except PrepError as error:
        result = {'status': 'rejected', 'reason': str(error)}
    finally:
        done.set()
        thread.join()
    return dict(adaptive_core=adaptive, **result, seconds=round(time.perf_counter()-start, 3),
                sampled_process_tree_peak_MiB=round(max(memory, default=0)/2**20, 2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources', nargs='*', type=Path)
    parser.add_argument('--rigid-controls', action='store_true', help='Use fixed physical sizes on each original and rotated solid')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ.update(OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
    if not args.sources and not args.rigid_controls:
        parser.error('Supply at least one CAD file or --rigid-controls.')
    cases = [(p, None) for p in args.sources]
    if args.rigid_controls:
        source_dir = args.output / 'control-sources'
        source_dir.mkdir(exist_ok=True)
        gmsh.initialize(readConfigFiles=False, interruptible=False)
        try:
            gmsh.option.setNumber('General.Terminal', 0)
            for name, sizes in [('bar', (15., 5., 4.)), ('plate', (10., 6., .6))]:
                for rotated in (False, True):
                    gmsh.clear()
                    source = source_dir / (('oblique-' if rotated else 'axis-') + name + '.brep')
                    gmsh.model.add(source.stem)
                    tag = gmsh.model.occ.addBox(0, 0, 0, *sizes)
                    if rotated:
                        gmsh.model.occ.rotate([(3, tag)], 0, 0, 0, 1, 2, 3, .68)
                    gmsh.model.occ.synchronize()
                    gmsh.write(str(source))
                    cases.append((source, (1.25, .8)))
        finally:
            gmsh.finalize()
    for src, sizes in cases:
        source = src.resolve()
        d = diagonal(source)
        core, boundary = sizes or (d/12, d/20)
        options = dict(core_size=core, boundary_size=boundary, length_unit='mm', timeout=120.,
                       min_scaled_jacobian=.025, min_tet_sicn=.08, relative_volume_tolerance=.03,
                       allow_tet_fallback=False)
        rows = []
        result = dict(source=source.name, source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                      gmsh=gmsh.__version__, diagonal=d, options=options, runs=rows)
        for adaptive in (False, True):
            rows.append(measure(source, args.output / source.stem, adaptive, options))
            (args.output / (source.stem + '.json')).write_text(json.dumps(result, indent=2) + '\n')
            print(source.name, adaptive, rows[-1]['status'], rows[-1].get('hex_volume_fraction'),
                  rows[-1]['seconds'], flush=True)


if __name__ == '__main__':
    main()
