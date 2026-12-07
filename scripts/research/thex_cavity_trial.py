#!/usr/bin/env python3
"""Bounded, resumable THex cavity experiments on a saved positive Tet4 seed.

The NPZ must contain points, tetrahedra and all fixed CAD triangles. Results
are independent local candidates, not an adopted full mesh. Every original
CAD mesh node and every cavity interface node remains fixed. The caller must
assemble compatible candidates and run the full serialized-mesh audit.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time

for _name in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
    os.environ[_name] = '1'

import numpy as np

from caelab_prep.reconstruction.hex_cavity_optimization import optimize_hex_cavity
from caelab_prep.reconstruction.tet_hex import subdivide_tet4
from caelab_prep.reconstruction.tet_hex_optimization import child_scores


def atomic_json(path, value):
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def atomic_npz(path, **arrays):
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('wb') as stream:
        np.savez_compressed(stream, **arrays)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(data)
    return value.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('seed', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--floor', type=float, default=.025,
                        help='Research acceptance floor; does not alter the strict 0.1 THex adoption policy')
    parser.add_argument('--halo', type=int, choices=(0, 1, 2), default=0)
    parser.add_argument('--method', choices=('auto', 'sqp', 'lbfgs'), default='auto')
    parser.add_argument('--max-patches', type=int, default=16)
    parser.add_argument('--patch-seconds', type=float, default=30.)
    parser.add_argument('--total-seconds', type=float, default=210.)
    args = parser.parse_args()
    if not (1 <= args.max_patches <= 32 and 0 < args.patch_seconds <= 60
            and 0 < args.total_seconds <= 230):
        parser.error('Expected bounded patch count and runtime settings')
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        ceiling = 3 * 1024**3
        ceiling = min(ceiling, hard) if hard != resource.RLIM_INFINITY else ceiling
        resource.setrlimit(resource.RLIMIT_AS, (ceiling, ceiling))
    except ImportError:
        pass  # The research worker must enforce its equivalent process limit.
    args.output.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    identity = {'source_sha256': digest(args.seed), 'floor': args.floor,
                'halo': args.halo, 'method': args.method,
                'script_sha256': digest(Path(__file__)),
                'kernel_sha256': digest(Path(optimize_hex_cavity.__code__.co_filename)),
                'patch_seconds': args.patch_seconds}
    report_path, active_path = args.output/'report.json', args.output/'ACTIVE.json'
    report = {'identity': identity, 'patches': []}
    if report_path.exists():
        report = json.loads(report_path.read_text())
        if report['identity'] != identity:
            raise ValueError('Checkpoint input or settings differ; choose a new output directory')

    def stage(name, **extra):
        report.update(stage=name, elapsed_seconds=time.monotonic()-started, **extra)
        atomic_json(report_path, report)
        atomic_json(active_path, {'updated_at_utc': datetime.now(timezone.utc).isoformat(),
                    'pid': None if name == 'complete' else os.getpid(), 'stage': name,
                    'command': sys.argv, 'checkpoint': str(report_path.resolve()),
                    'next_step': 'Assemble nonconflicting passing patches and audit the full serialized mesh'})
    stage('reading')
    with np.load(args.seed, allow_pickle=False) as source:
        xyz, tets, skin = (source[name] for name in ('points', 'tetrahedra', 'triangles'))
    if tets.ndim != 2 or tets.shape[1] != 4 or tets.dtype.kind not in 'iu':
        raise ValueError('Expected integer Tet4 connectivity')
    if skin.ndim != 2 or skin.shape[1] != 3 or skin.dtype.kind not in 'iu':
        raise ValueError('Expected all fixed CAD Tri3 facets')
    fixed = np.zeros(len(xyz), bool)
    fixed[skin.ravel()] = True
    bad = []
    for first in range(0, len(tets), 4096):
        values = child_scores(xyz[tets[first:first+4096]])
        if not np.isfinite(values).all() or np.any(values <= 0):
            raise ValueError('Expected a positive Tet4 seed with positive THex children')
        bad.extend((first + np.flatnonzero(values.min(axis=1) < args.floor)).tolist())
    centers = np.unique(tets[bad]) if bad else np.array([], dtype=np.int64)
    centers = centers[~fixed[centers]]
    face_keys = {tuple(sorted(map(int, row))) for row in skin}
    edge_keys = {tuple(sorted((int(row[i]), int(row[j])))) for row in skin
                 for i, j in ((0, 1), (1, 2), (2, 0))}
    done = {p['center'] for p in report['patches']}
    stage('cavities', initial_bad_tets=len(bad), candidate_centers=len(centers))
    for center in centers[:args.max_patches]:
        if int(center) in done:
            continue
        if time.monotonic()-started >= args.total_seconds:
            stage('trial_budget_reached')
            break
        parents = np.flatnonzero(np.any(tets == center, axis=1))
        for _ in range(args.halo):
            neighbors = np.unique(tets[parents])
            parents = np.flatnonzero(np.isin(tets, neighbors[~fixed[neighbors]]).any(axis=1))
        if len(parents)*4 > 8192:
            report['patches'].append({'center': int(center), 'accepted': False, 'reason': 'cavity cell budget'})
            stage('cavity_skipped')
            continue
        vertices, local = np.unique(tets[parents], return_inverse=True)
        local = local.reshape(-1, 4)
        split = subdivide_tet4(xyz[vertices], local)
        locked = list(np.flatnonzero(fixed[vertices]))
        edge_offset = len(vertices)
        face_offset = edge_offset + len(split.source_edges)
        locked.extend(edge_offset+i for i, row in enumerate(vertices[split.source_edges])
                      if tuple(sorted(map(int, row))) in edge_keys)
        locked.extend(face_offset+i for i, row in enumerate(vertices[split.source_faces])
                      if tuple(sorted(map(int, row))) in face_keys)
        def progress(value):
            stage('optimizing', active_center=int(center), optimizer=value)
        repair = optimize_hex_cavity(split.points, split.hexahedra,
                    additional_locked_nodes=locked, minimum_sj=args.floor,
                    max_seconds=min(args.patch_seconds, max(1., args.total_seconds-(time.monotonic()-started))),
                    method=args.method, progress=progress)
        artifact = args.output/f'patch-{int(center)}.npz'
        atomic_npz(artifact, points=repair.points, hexahedra=split.hexahedra,
                   source_control_ids=vertices, source_tet_ids=parents,
                   source_edges=vertices[split.source_edges], source_faces=vertices[split.source_faces],
                   boundary_quads=split.boundary_quads, original_points=split.points)
        report['patches'].append({'center': int(center), 'accepted': repair.accepted,
                                 'artifact': artifact.name, 'sha256': digest(artifact), **repair.stats})
        stage('patch_saved')
    report['all_attempted_patches_passed'] = bool(report['patches']) and all(p['accepted'] for p in report['patches'])
    attempted = {p['center'] for p in report['patches']}
    report['unattempted_centers'] = [int(c) for c in centers if int(c) not in attempted]
    report['full_mesh_accepted'] = False
    stage('complete')
    print(json.dumps({'attempted': len(report['patches']),
                      'passing': sum(p['accepted'] for p in report['patches']),
                      'full_mesh_accepted': False, 'report': str(report_path)}))


if __name__ == '__main__':
    main()
