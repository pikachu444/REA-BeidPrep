"""Retain replays of the published 63-model HexMe hybrid benchmark for rendering.

PYTHONPATH=src python scripts/reconstruction/hexme_gallery_hybrid.py \
  /path/to/hex-me-if-you-can /path/to/gallery-work/hybrid --jobs 4
"""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import chdir
import hashlib
import json
import math
import multiprocessing
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic


ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / 'docs/mesher-evidence/2026-12-02/adaptive-portfolio/hexme63-default.json'


def digest(path):
    with path.open('rb') as data:
        return hashlib.file_digest(data, 'sha256').hexdigest()


def write_json(path, data):
    swap = path.with_suffix('.part')
    swap.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')
    swap.replace(path)


def replay(source, row, output, revision, replay_id):
    import gmsh
    from caelab_prep.application.adaptive_hybrid_selection import generate_adaptive_hybrid_hex
    from caelab_prep.cae_core.errors import PrepError
    from caelab_prep.adapters.gmsh_backend import GmshBackendError

    case = output / row['model']
    case.mkdir(exist_ok=True)
    meta = dict(model_id=row['model'], original=source.name, source_sha256=row['sha256'],
                status='interrupted', provenance='gallery_replay', product_commit=replay_id,
                source_commit=revision, gmsh=gmsh.__version__, baseline=row, mesh_path=None,
                mesh_sha256=None, measurements={}, reason=None)
    previous_file = case / 'meta.json'
    if previous_file.is_file():
        previous = json.loads(previous_file.read_text(encoding='utf-8'))
        meta['previous_replays'] = [*previous.get('previous_replays', []),
            {k: previous.get(k) for k in ('status', 'product_commit', 'source_sha256', 'measurements', 'reason', 'mesh_sha256')}]
    start = monotonic()
    with TemporaryDirectory(prefix='.replay-', dir=case) as folder, chdir(folder):
        work = Path(folder)
        try:
            if digest(source) != row['sha256']:
                raise ValueError('Pinned original file checksum changed')
            gmsh.initialize(readConfigFiles=False, interruptible=False)
            try:
                gmsh.option.setNumber('General.Terminal', 0)
                gmsh.option.setString('Geometry.OCCTargetUnit', 'MM')
                cad = source
                if source.suffix.lower() == '.geo':
                    gmsh.open(str(source))
                    gmsh.model.occ.synchronize()
                    cad = work / (source.stem + '.brep')
                    gmsh.write(str(cad))
                else:
                    gmsh.model.occ.importShapes(str(source))
                    gmsh.model.occ.synchronize()
                bounds = gmsh.model.getBoundingBox(-1, -1)
                diagonal = math.dist(bounds[:3], bounds[3:])
            finally:
                gmsh.finalize()
            options = dict(core_size=diagonal/12, boundary_size=diagonal/20, length_unit='mm',
                           min_scaled_jacobian=.025, min_tet_sicn=.08, relative_volume_tolerance=.03,
                           timeout=120., allow_tet_fallback=False)
            if not all(math.isclose(options[k], row[k], rel_tol=1e-10, abs_tol=1e-12)
                       for k in ('core_size', 'boundary_size') if k in row):
                raise ValueError('Imported original does not match the published physical sizes')
            meta.update(options=options, service_input_sha256=digest(cad))
            result = generate_adaptive_hybrid_hex(cad, work, **options)
            report = json.loads(result.report_path.read_text(encoding='utf-8'))
            quality = result.quality
            counts = {family: int(stats['count']) for family, stats in quality.items()}
            if (not counts.get('hex8') or not counts.get('pyramid5') or not counts.get('tet4')
                    or result.fallback_reason is not None or not report.get('sdk_reopen_verified')):
                raise ValueError('The selected mesh lacks the expected audited mixed elements')
            mesh_hash = digest(result.mesh_path)
            if mesh_hash != report['assets']['msh']['sha256'] or meta['service_input_sha256'] != report['assets']['source']['sha256']:
                raise ValueError('Replayed MSH or captured CAD hash differs from the service report')
            sel = result.core_audit['method_selection']
            meta['measurements'] = dict(method=sel['selected'], elements=counts,
                hex_fraction=quality['hex8']['volume']/result.mesh_volume,
                scaled_jacobian_min=min(stats['minimum_scaled_jacobian'] for stats in quality.values()),
                tet_sicn_min=quality['tet4']['minimum_sicn'], cad_volume_error=abs(result.mesh_volume/result.cad_volume - 1.),
                node_count=len(result.native.nodes), cad_volume=result.cad_volume, mesh_volume=result.mesh_volume,
                sdk_reopened=True, attempts=sel['attempts'])
            # Keep the entire candidate as a portable source + report + mesh asset set.
            for artifact in result.mesh_path.parent.iterdir():
                shutil.move(str(artifact), str(case / artifact.name))
            meta.update(status='mixed', mesh_path='mesh.msh', mesh_sha256=mesh_hash,
                        report_path='report.json', report_sha256=digest(case/'report.json'))
        except (PrepError, GmshBackendError) as error:
            meta.update(status='rejected', reason=str(error), rejection_code=error.code)
            meta['measurements']['attempts'] = getattr(error, 'details', {}).get('attempts', [])
        except Exception as error:
            meta.update(status='interrupted', reason=f'{type(error).__name__}: {error}')
    meta['measurements']['seconds'] = round(monotonic()-start, 3)
    write_json(case/'meta.json', meta)
    return meta['model_id'], meta['status'], meta['measurements']['seconds']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--models', nargs='+', help='Replay a subset by original model ID')
    parser.add_argument('--retry-rejected', action='store_true', help='Repeat rejected cases, preserving their previous measurements')
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    inputs, output = args.checkout.resolve(), args.output.resolve()
    output.mkdir(exist_ok=True, parents=True)
    original = json.loads(BASELINE.read_text(encoding='utf-8'))
    code = ROOT / 'src/caelab_prep'
    for filename, expected in original['product_file_sha256'].items():
        if digest(code / filename) != expected:
            parser.error('Product code differs from the published 63-case run: ' + filename)
    import gmsh
    if gmsh.__version__ != original['gmsh']:
        parser.error('Install Gmsh ' + original['gmsh'] + ' to reproduce the published run')
    revision = subprocess.check_output(['git','-C',str(inputs),'rev-parse','HEAD'],text=True).strip()
    if revision != original['workflow_revision']:
        parser.error('The source revision must match the published benchmark')
    cases = {row['model']: row for row in original['cases']}
    if args.models and set(args.models) - cases.keys():
        parser.error('A requested model is absent from the original benchmark')
    product = subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip()
    sources = {name: inputs/'original'/row['original'] for name, row in cases.items()}
    for name, source in sources.items():
        if digest(source) != cases[name]['sha256']:
            parser.error('The original source checksum differs for '+name)
    os.environ.update(OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
    priority = sorted(args.models or cases, key=lambda n: -cases[n]['seconds'])
    with ProcessPoolExecutor(args.jobs, mp_context=multiprocessing.get_context('spawn')) as pool:
        pending = []
        for name in priority:
            meta_file = output/name/'meta.json'
            if meta_file.is_file():
                previous = json.loads(meta_file.read_text(encoding='utf-8'))
                if previous.get('product_commit') == product and previous.get('source_sha256') == cases[name]['sha256']:
                    if previous['status'] == 'rejected' and not args.retry_rejected:
                        continue
                    if previous['status'] == 'mixed':
                        mesh = meta_file.parent / previous['mesh_path']
                        if mesh.is_file() and digest(mesh) == previous['mesh_sha256']:
                            continue
            pending.append(pool.submit(replay, sources[name], cases[name], output, revision, product))
        for job in as_completed(pending):
            print(*job.result(), flush=True)


if __name__ == '__main__':
    main()
