#!/usr/bin/env python3
"""Run one instrumented product CAD Tet job, retaining pre/post native arrays.

The product API, owned worker, options and acceptance path are unchanged. The
only worker instrumentation saves the pre-optimization array and verifies localH
object identity. Every attempt uses a new output folder, including failures.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write(path, data):
    Path(path).write_text(json.dumps(data, indent=2) + '\n', encoding='utf8')


def _worker(folder):
    import numpy as np
    from caelab_prep.reconstruction import cad_meshing, cad_volume_quality
    out = Path(os.environ['REA_VOLUME_QUALITY_PROBE_OUTPUT'])
    original = cad_volume_quality.improve_volume_mesh
    record = dict(pid=os.getpid(), started=time.time())

    def measured(native, topology, reference, uv_rows, parameters):
        local = native.GetLocalH(1)
        record.update(generation_finished=time.time(), parameters=parameters)
        _write(out / 'worker-phases.json', record)
        np.savez_compressed(out / 'pre-optimization.npz', **reference)
        result = original(native, topology, reference, uv_rows, parameters)
        record.update(optimization_finished=time.time(), original_localH_object_retained=native.GetLocalH(1) is local)
        _write(out / 'worker-phases.json', record)
        assert record['original_localH_object_retained']
        return result

    cad_volume_quality.improve_volume_mesh = measured
    try:
        cad_meshing._worker(folder)
    finally:
        for name in ('request.json', 'report.json', 'failure.json'):
            if (folder / name).is_file(): shutil.copy2(folder / name, out / ('worker-' + name))
        record['ended'] = time.time()
        _write(out / 'worker-phases.json', record)


def _run(args):
    from caelab_prep.reconstruction import worker_paths
    from caelab_prep.reconstruction.cad_meshing import mesh_cad
    original = worker_paths.worker_script
    worker_paths.worker_script = lambda name: Path(__file__).resolve() if name == 'caelab_prep.reconstruction.cad_meshing' else original(name)
    started = time.monotonic()
    try:
        mesh = mesh_cad(args.source, size=args.size, dimension=3, grading=.3,
                        segments_per_edge=1., curvature_safety=2., threads=1,
                        structured=False, timeout=args.api_timeout, output=args.output / 'package')
        _write(args.output / 'api-result.json', dict(success=True, seconds=time.monotonic()-started,
            nodes=len(mesh.points), tetrahedra=len(mesh.tetrahedra), report=mesh.report))
    except BaseException as exc:
        _write(args.output / 'api-result.json', dict(success=False, seconds=time.monotonic()-started,
            error_type=type(exc).__name__, error=str(exc), traceback=traceback.format_exc()))
        raise


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--worker':
        _worker(Path(sys.argv[2]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--size', type=float, default=4.)
    parser.add_argument('--api-timeout', type=float, default=400.)
    parser.add_argument('--whole-timeout', type=float, default=420.)
    parser.add_argument('--rss-gib', type=float, default=2.5)
    parser.add_argument('--child', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.source, args.output = args.source.resolve(), args.output.resolve()
    if args.child:
        _run(args)
        return
    import psutil
    args.output.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1',
               REA_VOLUME_QUALITY_PROBE_OUTPUT=str(args.output))
    source_hash = _digest(args.source)
    product = {str(path.relative_to(ROOT)): _digest(path) for path in (
        ROOT / 'src/caelab_prep/reconstruction/cad_meshing.py',
        ROOT / 'src/caelab_prep/reconstruction/cad_volume_quality.py',
        ROOT / 'src/caelab_prep/reconstruction/cad_feature_sizing.py', Path(__file__).resolve())}
    context = dict(source=str(args.source), source_sha256=source_hash, product_hashes=product,
        commit=subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip(),
        api_timeout=args.api_timeout, whole_timeout=args.whole_timeout, tree_rss_limit=int(args.rss_gib*1024**3),
        thread_request=1, native_nthreads=1, sampling_seconds=.02)
    _write(args.output / 'measurement-context.json', context)
    started, peak = time.monotonic(), 0
    observed, stopped = {}, None
    with (args.output / 'process.log').open('w') as log:
        process = subprocess.Popen([sys.executable, __file__, *sys.argv[1:], '--child'],
                                   env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        root = psutil.Process(process.pid)
        while process.poll() is None:
            try: children = [root, *root.children(recursive=True)]
            except psutil.NoSuchProcess: children = []
            rss = 0
            for child in children:
                try:
                    rss += child.memory_info().rss
                    threads = child.threads()
                    entry = observed.setdefault(str(child.pid), dict(max_threads=0, thread_cpu_seconds={}))
                    entry['max_threads'] = max(entry['max_threads'], len(threads))
                    for thread in threads:
                        entry['thread_cpu_seconds'][str(thread.id)] = max(entry['thread_cpu_seconds'].get(str(thread.id), 0.), thread.user_time+thread.system_time)
                except psutil.NoSuchProcess: pass
            peak = max(peak, rss)
            if rss > context['tree_rss_limit'] or time.monotonic()-started > args.whole_timeout:
                stopped = 'rss' if rss > context['tree_rss_limit'] else 'timeout'
                for child in reversed(children):
                    try: child.kill()
                    except psutil.NoSuchProcess: pass
                break
            time.sleep(.02)
        process.wait()
    result = dict(returncode=process.returncode, stopped=stopped, seconds=time.monotonic()-started,
        peak_tree_rss_bytes=peak, source_unchanged=_digest(args.source)==source_hash,
        product_unchanged=all(_digest(ROOT/path)==value for path,value in product.items()),
        observed_process_threads=observed)
    _write(args.output / 'result.json', result)
    print(json.dumps(result, indent=2))
    if process.returncode or stopped: raise SystemExit(1)


if __name__ == '__main__': main()
