#!/usr/bin/env python3
"""Compare two saved interpolants at identical original coordinates; solve no points."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]


def worker(previous, output):
    sys.path.insert(0, str(ROOT / 'src'))
    import numpy as np
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.TopAbs import TopAbs_IN, TopAbs_ON
    from OCC.Core.gp import gp_Pnt
    from caelab_prep.reconstruction.cad.io import read_shape
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.fit_checkpoint import MedialPointCheckpoint, _brep_digest
    from caelab_prep.reconstruction.cad.transition_patches import MedialTransitionSampler

    request = json.loads((previous / 'request.json').read_text())
    if request['transition_side'] != 'left' or request['split_domain'] != [0., 1., 0., 1.]:
        raise ValueError('This comparison requires the saved whole-square left partition')
    checkpoint = Path(request['audit_checkpoint'])
    signature = json.loads((checkpoint / 'checkpoint.json').read_text())['fingerprint']
    if signature['pair_indices'] != [request['face_a'], request['face_b']]:
        raise ValueError('Requested original anchors and saved point anchors differ')
    source = Path(request['source'])
    if hashlib.sha256(source.read_bytes()).hexdigest() != request['source_sha256']:
        raise ValueError('Original input bytes no longer match the request')
    solid = read_shape(source)
    faces = _faces(solid)
    a, b = [faces[i] for i in signature['pair_indices']]
    groups = tuple(tuple(faces[i] for i in group) for group in signature['support_group_indices'])
    sample = MedialTransitionSampler(solid, a, b, groups, input_sha256=request['source_sha256'])
    loaded = MedialPointCheckpoint(checkpoint, sample.signature).load()
    if loaded is None:
        raise ValueError('Original dense points do not match the current canonical point contract')
    u, v, cache = loaded
    paths = [previous / 'patch-0-support.brep', checkpoint.parent / f'grid-{len(u)}-fitted-support.brep']
    hashes = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    left, dense = [BRep_Tool.Surface(_faces(read_shape(path))[0]) for path in paths]
    rows = np.asarray(json.loads((previous / 'transition-rows.json').read_text())['coordinates'])
    seam_at_t = {float(t): float(s) for s, t in rows}
    with np.load(previous / 'patch-0-nodes.npz') as data:
        r_values = data['r_values'].copy()
    wanted = (0., 1/96, 1/32, 1/8, 1/3, 5/8, 3/4, 15/16, 1.)
    selected_t = sorted(set(float(v[np.argmin(abs(v-t))]) for t in wanted))

    def measure(point):
        xyz = np.asarray(point.Coord())
        distances = [float(np.linalg.norm(xyz-project(xyz))) for project in sample.projectors]
        sample.classifier.Perform(point, 1e-7)
        return dict(position=xyz.tolist(), distances=distances,
                    error=abs(distances[0]-distances[1]), inside=sample.classifier.State() in (TopAbs_IN, TopAbs_ON))

    observations = []
    for t in selected_t:
        if t not in seam_at_t:
            raise ValueError('Comparison must use an exact already solved transition row')
        seam = seam_at_t[t]
        # Existing dense nodes and their interval midpoints in the first three
        # coarse partition cells. The same original S/T is used on both surfaces.
        selected_u = u[u <= seam*r_values[3]]
        coordinates = sorted(set(map(float, selected_u)) | set(map(float, (selected_u[:-1]+selected_u[1:])/2)))
        for s in coordinates:
            record = dict(source_st=[s, t], left_rt=[s/seam, t],
                          left=measure(left.Value(s/seam, t)), dense=measure(dense.Value(s, t)))
            if (s, t) in cache:
                xyz = cache[s, t][0]
                record['saved_root'] = measure(gp_Pnt(*map(float, xyz)))
                record['left_root_gap'] = float(np.linalg.norm(np.asarray(record['left']['position'])-xyz))
            observations.append(record)
    if sample.solved_points:
        raise ValueError('This read-only comparison must not solve new points')
    if _brep_digest(solid) != signature['solid_brep_sha256']:
        raise ValueError('The original CAD changed during inspection')
    if any(hashlib.sha256(Path(path).read_bytes()).hexdigest() != digest for path, digest in hashes.items()):
        raise ValueError('A saved interpolant changed during inspection')
    summary = dict(
        original_brep_identical=True, saved_brep_sha256=hashes,
        new_points=0, native_fits=0, source_t_rows=selected_t,
        samples=len(observations), original_point_count=len(cache),
        scope='Identical original source S/T on existing dense and coarse-left B-splines at exact saved transition rows; bounded first three coarse R cells only',
        maxima={name: max(row[name]['error'] for row in observations) for name in ('left', 'dense')},
        maxima_at_saved_nodes={name: max(row[name]['error'] for row in observations if 'saved_root' in row) for name in ('left','dense','saved_root')},
        observations=observations,
    )
    (output / 'observations.json').write_text(json.dumps(summary, indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--previous', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--python', type=Path)
    parser.add_argument('--worker', action='store_true')
    arguments = parser.parse_args()
    if arguments.worker:
        worker(arguments.previous, arguments.output)
    else:
        from inspect_partition_error_faces import run
        run(arguments, worker_script=__file__)
