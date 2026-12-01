#!/usr/bin/env python3
"""Inspect saved failed patch samples against original finite CAD faces."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def worker(previous, output, maximum_failures=32):
    sys.path.insert(0, str(ROOT/'src'))
    import numpy as np
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCC.Core.gp import gp_Pnt
    from OCC.Core.TopAbs import TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX
    from caelab_prep.reconstruction.cad.io import read_shape
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
    from caelab_prep.reconstruction.cad.fit_checkpoint import _brep_digest
    request = json.loads((previous/'request.json').read_text())
    if request['transition_side'] not in ('left','right') or request['split_domain'] != [0.,1.,0.,1.]:
        raise ValueError('This saved-support inspection requires one side of the original whole parameter square')
    side = 0 if request['transition_side']=='left' else 1
    manifest = json.loads((previous/'transition-points/checkpoint.json').read_text())
    fingerprint = manifest['fingerprint']
    solid = read_shape(request['source'])
    if _brep_digest(solid) != fingerprint['solid_brep_sha256']:
        raise ValueError('The original solid no longer matches the saved patch points')
    faces = _faces(solid)
    groups = fingerprint['support_group_indices']
    projections = {i: FaceGroupProjector((faces[i],)) for group in groups for i in group}
    support = BRep_Tool.Surface(_faces(read_shape(previous/f'patch-{side}-support.brep'))[0])
    with np.load(previous/f'patch-{side}-nodes.npz') as saved:
        nodes, u, v = saved['points'].copy(), saved['r_values'].copy(), saved['v_values'].copy()
    audit = json.loads((previous/f'patch-{side}-support-audit.json').read_text())
    def classify(position):
        xyz = np.asarray(position)
        distances = {i: float(np.linalg.norm(xyz-project(xyz))) for i, project in projections.items()}
        labels, minima, supports = [], [], []
        names = {TopAbs_FACE: 'face', TopAbs_EDGE: 'edge', TopAbs_VERTEX: 'vertex'}
        for group in groups:
            minimum = min(distances[i] for i in group)
            minima.append(minimum)
            labels.append([i for i in group if distances[i]-minimum <= 1e-8])
            supports.append([dict(face_index=i,
                support_type=names.get(projections[i].query.SupportOnShape2(1).ShapeType(), 'other'),
                nearest_point=list(projections[i].query.PointOnShape2(1).Coord())) for i in labels[-1]])
        return dict(nearest_original_faces=labels, group_distances=minima,
                    nearest_supports=supports, balance_error=abs(minima[0]-minima[1]))
    result, failed_count, cell_worst = [], 0, {}
    for kind, section in audit.items():
        for row in section['points']:
            if row['error'] <= 1e-4:
                continue
            failed_count += 1
            query = GeomAPI_ProjectPointOnSurf(gp_Pnt(*row['position']), support)
            if not query.NbPoints() or query.LowerDistance() > 1e-8:
                raise ValueError('A saved failed point did not lie on the saved support')
            a, b = query.LowerDistanceParameters()
            i = max(0, min(len(u)-2, int(np.searchsorted(u, a, side='right')-1)))
            j = max(0, min(len(v)-2, int(np.searchsorted(v, b, side='right')-1)))
            existing = cell_worst.get((i,j))
            if existing is None or row['error'] > existing[0]['error']:
                cell_worst[i,j] = row, kind, a, b
    selected = sorted(cell_worst, key=lambda key: cell_worst[key][0]['error'], reverse=True)[:min(8,maximum_failures)]
    remaining = sorted((key for key in cell_worst if key not in selected), key=lambda key:(key[1],key[0]))
    count = min(maximum_failures-len(selected),len(remaining))
    if count:
        selected.extend(remaining[int(i)] for i in np.linspace(0,len(remaining)-1,count))
    for i,j in selected:
            row,kind,a,b=cell_worst[i,j]
            corners = [dict(uv=[float(u[x]), float(v[y])], position=nodes[x, y].tolist(), **classify(nodes[x, y]))
                       for x, y in ((i, j), (i+1, j), (i, j+1), (i+1, j+1))]
            result.append(dict(kind=kind, support_uv=[a, b], position=row['position'],
                               saved_error=row['error'], **classify(row['position']), corners=corners))
    if _brep_digest(solid) != fingerprint['solid_brep_sha256']:
        raise ValueError('The original solid changed during inspection')
    (output/'observations.json').write_text(json.dumps(dict(
        original_brep_identical=True, failed_samples=result,
        available_failed_samples=failed_count,failed_cells=len(cell_worst),inspected_cells=len(selected),side=side,
        selection='Worst cell representatives plus a spread across remaining parameter rows; bounded selected inspection',
        scope='Saved failed positions and neighboring completed nodes only; no fitting or point solving'), indent=2)+'\n')


def run(args, worker_script=None, worker_arguments=()):
    import psutil
    import shutil
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    worker_script = Path(worker_script or __file__).resolve()
    shutil.copy2(worker_script, output/worker_script.name)
    env = dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', PYTHONNOUSERSITE='1')
    for key in ('PYTHONPATH', 'PYTHONHOME', 'PYTHONUSERBASE'):
        env.pop(key, None)
    timeout, memory_mib = getattr(args, 'timeout', 30), getattr(args, 'memory_mib', 512)
    command = [str(args.python), str(worker_script), '--previous', str(args.previous.resolve()), '--output', str(output), '--worker']
    command.extend(map(str, worker_arguments))
    if hasattr(args, 'timeout'):
        command.extend(['--timeout', str(timeout), '--memory-mib', str(memory_mib)])
    if getattr(args, 'clamp_strip_tangent', False):
        command.append('--clamp-strip-tangent')
    if getattr(args, 'resume_strip_points', None):
        command.extend(['--resume-strip-points', str(args.resume_strip_points.resolve())])
    if hasattr(args,'maximum_failures'):
        command.extend(['--maximum-failures',str(args.maximum_failures)])
    (output/'request.json').write_text(json.dumps(dict(command=command, timeout=timeout, memory_mib=memory_mib,
        env={key:env[key] for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','PYTHONNOUSERSITE')},
        code_head=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()), indent=2)+'\n')
    shutil.copytree(ROOT/'src/caelab_prep/reconstruction/cad', output/'product-snapshot',
                    ignore=shutil.ignore_patterns('__pycache__'))
    started = time.monotonic()
    peak, reason = 0, None
    with (output/'worker.log').open('w') as stream:
        process = subprocess.Popen(command, env=env, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
        parent = psutil.Process(process.pid)
        try:
            while process.poll() is None:
                try:
                    family = [parent, *parent.children(recursive=True)]
                except psutil.Error:
                    family = [parent]
                rss = 0
                for child in family:
                    try:
                        rss += child.memory_info().rss
                    except psutil.Error:
                        pass
                peak = max(peak, rss)
                if rss > memory_mib*1024**2:
                    reason = 'resource_limit'
                elif time.monotonic()-started > timeout:
                    reason = 'timeout'
                if reason:
                    os.killpg(process.pid, signal.SIGKILL)
                    break
                time.sleep(.02)
            process.wait()
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
    result = dict(status=reason or ('completed' if process.returncode == 0 else 'failed'),
                  returncode=process.returncode, seconds=time.monotonic()-started, peak_tree_rss_bytes=peak)
    (output/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--previous', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--python', type=Path)
    parser.add_argument('--worker', action='store_true')
    parser.add_argument('--maximum-failures',type=int,default=32)
    arguments = parser.parse_args()
    if arguments.maximum_failures < 1:
        parser.error('--maximum-failures must be positive')
    worker(arguments.previous, arguments.output, arguments.maximum_failures) if arguments.worker else run(arguments)
