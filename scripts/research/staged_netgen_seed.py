#!/usr/bin/env python3
"""Bound and checkpoint the native Netgen stages of a source-bound Tet seed.

Each invocation uses one native thread, at most 3 GiB address space and 240 s.
Surface, initial volume and volume optimization are independently resumable:

  python staged_netgen_seed.py source.step surface --size 10 --phase surface
  python staged_netgen_seed.py source.step volume --size 10 --phase volume \
      --resume surface/surface.vol.gz
  python staged_netgen_seed.py source.step optimized --size 10 --phase optimize \
      --resume volume/volume.vol.gz

Native VOL checkpoints have a source/settings/byte fingerprint sidecar. The
source-bound numeric NPZ keeps the original CAD entity mapping and a completed
stage even when a later native call is interrupted. Neither a finished stage
nor a saved Tet seed is a claim of final mixed-element acceptance.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


for _name in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
    os.environ[_name] = '1'


def atomic_json(path, value):
    pending = path.with_name(path.name+'.pending')
    with pending.open('w', encoding='utf8') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    pending.replace(path)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def resume_record(path, source_hash, options):
    """Verify bytes and parameters before parsing a saved native geometry."""
    metadata = json.loads(path.with_name(path.name+'.json').read_text())
    if metadata['source_sha256'] != source_hash or metadata['native_sha256'] != digest(path):
        raise ValueError('The native checkpoint source or bytes do not match its saved record')
    expected = {key: value for key, value in options.items() if key != 'blockfill'}
    original = {key: value for key, value in metadata['options'].items() if key != 'blockfill'}
    if expected != original:
        raise ValueError('The resume settings changed')
    if type(metadata['completed_step']) is not int or metadata['completed_step'] not in (2, 3, 4, 5, 6):
        raise ValueError('The saved native meshing stage is invalid')
    retained_retry_plan(metadata)
    return metadata


def retained_retry_plan(metadata):
    """Keep a JSON sizing history without treating it as a new sizing action."""
    if metadata is None or 'seed_retry_plan' not in metadata:
        return None
    plan = metadata['seed_retry_plan']
    if not isinstance(plan, dict):
        raise ValueError('The saved seed retry plan must be a finite JSON object')
    try:
        copied = json.loads(json.dumps(plan, allow_nan=False))
    except (TypeError, ValueError) as error:
        raise ValueError('The saved seed retry plan must be a finite JSON object') from error
    binding = copied.get('source_binding', {})
    if not isinstance(binding, dict) or binding.get('cad_sha256', metadata['source_sha256']) != metadata['source_sha256']:
        raise ValueError('The saved seed retry plan refers to another original CAD')
    for key in ('maximum_size', 'user_maximum_size', 'global_maxh'):
        if key in copied and copied[key] != metadata['options']['maxh']:
            raise ValueError('The saved seed retry plan global size changed')
    if copied.get('cad_domain_selection', metadata['cad_domain_selection']) != metadata['cad_domain_selection']:
        raise ValueError('The saved seed retry plan CAD entity map changed')
    return copied


def checkpoint_metadata(native_path, *, source_hash, step, options, domain, previous=None):
    """Bind the new native bytes and carry the already-applied sizing history."""
    if previous is not None:
        if previous['source_sha256'] != source_hash:
            raise ValueError('The checkpoint history refers to another original CAD')
        old_options = {key:value for key, value in previous['options'].items() if key != 'blockfill'}
        new_options = {key:value for key, value in options.items() if key != 'blockfill'}
        if old_options != new_options:
            raise ValueError('The checkpoint history settings changed')
        if previous['cad_domain_selection'] != domain:
            raise ValueError('The checkpoint history CAD entity map changed')
    record = dict(source_sha256=source_hash, native_sha256=digest(native_path),
                  completed_step=step, options=options, cad_domain_selection=domain)
    plan = retained_retry_plan(previous)
    if plan is not None:
        record['seed_retry_plan'] = plan
        # Also reject applying a valid old history to different new settings.
        retained_retry_plan(record)
    atomic_json(native_path.with_name(native_path.name+'.json'), record)
    return record


def remaining_steps(phase, completed):
    phases = {'surface': (2, 3, 4), 'volume': (5,), 'optimize': (6,), 'all': (2, 3, 4, 5, 6)}
    steps = [step for step in phases[phase] if step > completed]
    if not steps or (steps[0] > completed+1 and not (completed == 0 and steps[0] == 2)):
        raise ValueError('The requested phase does not continue the supplied completed native stage')
    return steps


def arm_native_limits(seconds):
    """The worker remains bounded even if its supervisor disappears."""
    import resource
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    maximum = 3*1024**3
    if hard != resource.RLIM_INFINITY:
        maximum = min(maximum, hard)
    resource.setrlimit(resource.RLIMIT_AS, (maximum, maximum))
    # The default OS action terminates a long native call without waiting for
    # Python to regain the GIL. Only a pending checkpoint can be interrupted.
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.setitimer(signal.ITIMER_REAL, seconds)


def require_fresh_output(output, *, active=None, native_worker=False):
    allowed = set()
    if native_worker:
        current = active or output/'ACTIVE.json'
        allowed = {(output/'native.log').resolve(), current.resolve(),
                   current.with_name(current.name+'.pending').resolve()}
    if any(path.resolve() not in allowed for path in output.iterdir()):
        raise ValueError('Choose a new empty output directory; previous logs and checkpoints are never overwritten')


def native_worker(args):
    arm_native_limits(args.seconds)
    require_fresh_output(args.output, active=args.active, native_worker=True)
    import resource
    import numpy as np
    import netgen
    from netgen.meshing import Mesh, MeshingParameters, SetMessageImportance
    from pyngcore import SetNumThreads
    from caelab_prep.adapters.pyramid_free_netgen import _save_seed, _seed_metadata
    from caelab_prep.reconstruction.cad_mesh_pipeline import CadTopology, read_netgen_mesh
    from caelab_prep.reconstruction.cad_solid_domain import select_single_solid_domain
    from caelab_prep.reconstruction.tet_seed_repair import fixed_facet_sicn_bounds
    from caelab_prep.reconstruction.tet_topology_repair import _quality_and_volume

    started = time.monotonic()
    options = dict(maxh=args.size, grading=.3, curvaturesafety=2,
                   segmentsperedge=1, quad_dominated=False, blockfill=not args.no_blockfill)
    source_hash = digest(args.source)
    report = dict(source=str(args.source.resolve()), source_sha256=source_hash,
                  script_sha256=digest(Path(__file__)), netgen=netgen.__version__,
                  options=options, stages=[], full_mesh_accepted=False)
    path = args.output/'report.json'

    def publish(stage, **extra):
        report.update(stage=stage, elapsed_seconds=time.monotonic()-started,
                      peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024, **extra)
        atomic_json(path, report)
        print('REA stage: '+stage, flush=True)

    try:
        SetNumThreads(1)
        SetMessageImportance(4)
        metadata = resume_record(args.resume, source_hash, options) if args.resume is not None else None
        retry_plan = retained_retry_plan(metadata)
        if retry_plan is not None:
            report['seed_retry_plan'] = retry_plan
        last_step = metadata['completed_step'] if metadata is not None else 0
        steps = remaining_steps(args.phase, last_step)
        publish('reading_original_cad')
        topology = select_single_solid_domain(CadTopology(dict(path=str(args.source), dimension=3)))
        report['cad_read_seconds'] = time.monotonic()-started
        report['cad_domain_selection'] = topology.solid_domain_selection
        report['cad_volume'] = float(topology.complete.solids[0].mass)
        mesh = None
        if args.resume is not None:
            # Volume fill can deliberately change blockfill while retaining the
            # exact same surface; the global size and CAD ownership stay fixed.
            if metadata['cad_domain_selection'] != topology.solid_domain_selection:
                raise ValueError('The original CAD entity map changed')
            publish('loading_native_checkpoint', resumed_from=str(args.resume.resolve()), resumed_step=last_step)
            mesh = Mesh(dim=3)
            mesh.Load(str(args.resume))
            mesh.SetGeometry(topology.geometry)
            # Public VOL loading need not retain the sizing octree. Rebuild it
            # from the saved linear boundary before using the unchanged maxh.
            mesh.CalcLocalH(.3, 1)
            report['resume_local_size_policy'] = 'CalcLocalH from the saved mesh, grading=.3; original maxh retained'

        names = {2:'edges', 3:'surface-initial', 4:'surface', 5:'volume', 6:'optimized'}
        for step in steps:
            label = names[step]
            publish('generating_'+label, current_step=step)
            native_started = time.monotonic()
            if step == 4:
                # Native NetgenGeometry::MeshSurface conditionally optimizes
                # *inside step 3*. A later GenerateMesh(start=4,end=4) is a
                # no-op; the exposed optimizer is required for a saved stage 3.
                mesh.OptimizeMesh2d(MeshingParameters(**options))
                mesh.Compress()
            else:
                mesh = topology.geometry.GenerateMesh(mesh=mesh, perfstepsstart=last_step+1,
                                                      perfstepsend=step, **options)
            native_seconds = time.monotonic()-native_started
            native_path = args.output/(label+'.vol.gz')
            pending = args.output/(label+'.pending.vol.gz')
            publish('saving_'+label, current_native_seconds=native_seconds)
            mesh.Save(str(pending))
            pending.replace(native_path)
            metadata = checkpoint_metadata(native_path, source_hash=source_hash, step=step, options=options,
                                           domain=topology.solid_domain_selection, previous=metadata)
            arrays, uv = read_netgen_mesh(mesh, topology)
            _seed_metadata(arrays, topology, source_hash, netgen.__version__, plan=retry_plan)
            arrays['completed_native_step'] = np.asarray(step)
            arrays['surface_uv'] = np.asarray(uv)
            seed_path = args.output/(label+'.npz')
            _save_seed(seed_path, arrays)
            entry = dict(step=step, name=label, native_seconds=native_seconds,
                         checkpoint=seed_path.name, native_checkpoint=native_path.name,
                         nodes=len(arrays['points']), triangles=len(arrays['triangles']),
                         tets=len(arrays['tetrahedra']), cad_faces=len(np.unique(arrays['face_ids'])),
                         cad_curves=len(np.unique(arrays['boundary_edge_ids'])))
            if len(arrays['triangles']):
                bounds = fixed_facet_sicn_bounds(arrays['points'], arrays['triangles'])
                entry.update(fixed_facet_sicn_bound_min=float(bounds.min()),
                             fixed_facet_sicn_bound_below_008=int(np.count_nonzero(bounds < .08)))
            if len(arrays['tetrahedra']):
                quality, volume = _quality_and_volume(arrays['points'], arrays['tetrahedra'])
                entry.update(minimum_sj=float(quality[:, 0].min()), minimum_sicn=float(quality[:, 1].min()),
                             below_sj=int(np.count_nonzero(quality[:, 0] < .025)),
                             below_sicn=int(np.count_nonzero(quality[:, 1] < .08)),
                             below_union=int(np.count_nonzero(np.any(quality < [.025, .08], axis=1))),
                             volume=float(volume.sum()))
            report['stages'].append(entry)
            last_step = step
            publish('saved_'+label)
            del arrays
        publish('complete')
        return 0
    except BaseException as error:
        publish('failed', error=repr(error))
        raise


def supervise(args, command):
    """Run one isolated native worker; also stop its group on interruption."""
    import resource
    def limits():
        resource.setrlimit(resource.RLIMIT_AS, (3*1024**3, 3*1024**3))
    active = args.active or args.output/'ACTIVE.json'
    active.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    state = dict(command=command, checkpoint=str((args.output/'report.json').resolve()),
                 log=str((args.output/'native.log').resolve()), next_step='Resume the next native stage from its last source-bound VOL checkpoint',
                 limits=dict(threads=1, address_space_bytes=3*1024**3, wall_seconds=args.seconds))
    def terminate(signum, _frame):
        state['external_signal'] = signum
        raise KeyboardInterrupt
    previous_sigterm = signal.signal(signal.SIGTERM, terminate)
    try:
        with (args.output/'native.log').open('xb') as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=True, preexec_fn=limits)
            state.update(stage='running', pid=process.pid)
            try:
                while process.poll() is None:
                    elapsed = time.monotonic()-started
                    state.update(elapsed_seconds=elapsed, updated_at_utc=datetime.now(timezone.utc).isoformat())
                    atomic_json(active, state)
                    if elapsed >= args.seconds or (args.output/'STOP').exists():
                        state['stage'] = 'stopped' if (args.output/'STOP').exists() else 'timed_out'
                        break
                    time.sleep(min(2., args.seconds-elapsed))
            except KeyboardInterrupt:
                state['stage'] = 'interrupted'
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)
    state.update(returncode=process.returncode, last_pid=process.pid, pid=None,
                 elapsed_seconds=time.monotonic()-started,
                 peak_rss_mib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024)
    if state['stage'] == 'running':
        state['stage'] = ('complete' if process.returncode == 0 else
                          'worker_timed_out' if process.returncode == -signal.SIGALRM else 'failed')
    atomic_json(active, state)
    atomic_json(args.output/'run.json', state)
    print(json.dumps({key: state[key] for key in ('stage', 'returncode', 'elapsed_seconds', 'peak_rss_mib', 'checkpoint')}))
    return process.returncode if process.returncode >= 0 else 124


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--size', type=float, required=True)
    parser.add_argument('--phase', choices=('surface', 'volume', 'optimize', 'all'), default='surface')
    parser.add_argument('--resume', type=Path)
    parser.add_argument('--seconds', type=float, default=240.)
    parser.add_argument('--active', type=Path)
    parser.add_argument('--no-blockfill', action='store_true')
    parser.add_argument('--native-worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not math.isfinite(args.size) or args.size <= 0 or not 0 < args.seconds <= 240:
        parser.error('Expected a positive size and at most 240 seconds')
    args.output.mkdir(parents=True, exist_ok=True)
    if args.native_worker:
        return native_worker(args)
    try:
        require_fresh_output(args.output)
    except ValueError as error:
        parser.error(str(error))
    command = [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:], '--native-worker']
    return supervise(args, command)


if __name__ == '__main__':
    raise SystemExit(main())
