"""Compare two complete application conversions of an existing Tet/CAD package.

Run with a Python environment containing numpy and psutil. Each measured run
includes a fresh conversion worker and the independent saved-package reader.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[2]


def digest(mesh_array):
    import numpy as np
    return hashlib.sha256(np.ascontiguousarray(mesh_array)).hexdigest()


def cad_corner_limits(arrays, floor):
    """Count weak Hex with a geometry-only bound from two fixed CAD edge directions."""
    import numpy as np
    q = arrays['quality_minimum_scaled_jacobian']
    cells = arrays['hexahedra'][q < floor]
    points = arrays['points']
    fixed = np.zeros(len(points), bool)
    fixed[arrays['cad_quads'].ravel()] = True
    incident = ((1,3,4),(0,2,5),(1,3,6),(0,2,7),(0,5,7),(1,4,6),(2,5,7),(3,4,6))
    ceiling = np.ones(len(cells))
    for vertex, adjacent in enumerate(incident):
        origin = cells[:, vertex]
        neighbours = cells[:, adjacent]
        edges = points[neighbours]-points[origin, None]
        edges /= np.linalg.norm(edges, axis=2)[:, :, None]
        for a, b in ((0,1), (1,2), (2,0)):
            locked = fixed[origin] & fixed[neighbours[:, a]] & fixed[neighbours[:, b]]
            upper = np.linalg.norm(np.cross(edges[:, a], edges[:, b]), axis=1)
            ceiling[locked] = np.minimum(ceiling[locked], upper[locked])
        locked = fixed[origin] & fixed[neighbours].all(axis=1)
        ceiling[locked] = np.minimum(ceiling[locked], np.abs(np.linalg.det(edges[locked])))
    return {'below_limit_with_fixed_cad_upper_bound': int(np.count_nonzero(ceiling < floor)),
            'smallest_fixed_cad_upper_bound': float(ceiling.min()) if np.any(ceiling < 1.) else None}


def measure(args):
    import numpy as np
    from caelab_prep.application.tet_hex_conversion import convert_tet4_archive, load_tet_hex_candidate
    from caelab_prep.reconstruction.cad_mesh_archive import CadMeshArchive
    source = CadMeshArchive.load(args.source)
    start = time.perf_counter()
    candidate = convert_tet4_archive(source, args.output, minimum_scaled_jacobian=args.floor,
                                     adaptive_quality=args.method == 'adaptive')
    conversion_time = time.perf_counter()-start
    folder = candidate.folder
    del candidate
    start = time.perf_counter()
    reopened = load_tet_hex_candidate(folder)
    reopen_time = time.perf_counter()-start
    arrays = reopened.arrays
    q = arrays['quality_minimum_scaled_jacobian']
    result = dict(reopened.report['metrics'])
    result.update(algorithm=reopened.request['settings']['algorithm'], cad_sha256=source.mesh.report['source_sha256'],
                  tet_points_sha256=digest(source.mesh.points), tet_connectivity_sha256=digest(source.mesh.tetrahedra),
                  hex_connectivity_sha256=digest(arrays['hexahedra']), cad_quads_sha256=digest(arrays['cad_quads']),
                  cad_quad_coordinates_sha256=digest(arrays['points'][np.unique(arrays['cad_quads'])]),
                  cad_owners_sha256=digest(arrays['cad_quad_face_ids']), hex_owners_sha256=digest(arrays['part_ids']),
                  child_scores_sha256=digest(q), quantiles=dict(zip(('p1','p5','p50'), np.percentile(q, (1,5,50)).tolist())),
                  conversion_seconds=conversion_time,reopen_seconds=reopen_time,admissible=reopened.admissible)
    result.update(cad_corner_limits(arrays, args.floor))
    if 'baseline_minimum_scaled_jacobian' in arrays:
        result['original_child_scores_sha256'] = digest(arrays['baseline_minimum_scaled_jacobian'])
    print(json.dumps(result, allow_nan=False))


def run(args, method):
    import psutil
    command = [sys.executable, str(Path(__file__).resolve()), str(args.source), str(args.output),
               '--floor', str(args.floor), '--method', method]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(ROOT/'src'), os.environ.get('PYTHONPATH', ''))),
               OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1')
    worker = subprocess.Popen(command, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    parent = psutil.Process(worker.pid)
    peak = 0
    while worker.poll() is None:
        rss = 0
        for task in [parent, *parent.children(recursive=True)]:
            try:
                rss += task.memory_info().rss
            except psutil.NoSuchProcess:
                pass
        peak = max(peak, rss)
        time.sleep(.05)
    stdout, stderr = worker.communicate()
    if worker.returncode:
        raise RuntimeError(stderr[-4000:])
    result = json.loads(stdout)
    result['peak_tree_rss_mib'] = peak/2**20
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--floor', type=float, default=.1)
    parser.add_argument('--method', choices=('canonical','adaptive'), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.method:
        measure(args)
        return
    args.output.mkdir(exist_ok=True, parents=True)
    runs = {method: run(args, method) for method in ('canonical','adaptive')}
    initial, improved = runs['canonical'], runs['adaptive']
    for key in ('cad_sha256','tet_points_sha256','tet_connectivity_sha256','hex_connectivity_sha256','cad_quads_sha256',
                'cad_quad_coordinates_sha256','cad_owners_sha256','hex_owners_sha256'):
        if initial[key] != improved[key]:
            raise ValueError('Preservation check failed: '+key)
    if initial['child_scores_sha256'] != improved['original_child_scores_sha256']:
        raise ValueError('Recorded adaptive baseline differs from the separate canonical conversion.')
    if improved['below_limit'] > initial['below_limit'] or improved['minimum_scaled_jacobian'] < initial['minimum_scaled_jacobian']:
        raise ValueError('The adaptive conversion regressed.')
    print(json.dumps(runs, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
