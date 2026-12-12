"""Compare archived canonical and adaptive THex on the entire pinned HexMe uniform catalog.

Requires a checkout of upstream and downloaded official uniform .vtk files in CACHE.
Record one small JSON per original. Full temporary converted meshes are discarded
only after re-opening and checking their boundary, quality and volume.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from prepare_hexme_samples import MANIFEST, digest, fetch_asset, prepare


def run_one(source, vtk, work, independent):
    from caelab_prep.application.tet_hex_conversion import convert_tet4_archive, load_tet_hex_candidate
    from caelab_prep.reconstruction.cad_mesh_archive import CadMeshArchive
    import numpy as np
    from audit_hexme_outputs import inspect_pure

    def arithmetic_hash(a):
        return sha256(np.ascontiguousarray(a)).hexdigest()

    sample = {'id': source.stem, 'assets': {'cad': {'sha256': digest(source)},
                                            'official_uniform_tets': {'sha256': digest(vtk)}}}
    package = prepare(sample, {'cad': source.resolve(), 'official_uniform_tets': vtk.resolve()}, work)
    archive = CadMeshArchive.load(package)
    rows = {}
    converted = work/'converted'
    converted.mkdir()
    for name in ('canonical', 'adaptive'):
        start = monotonic()
        candidate = convert_tet4_archive(archive, converted, minimum_scaled_jacobian=.1, adaptive_quality=(name=='adaptive'))
        folder = candidate.folder
        del candidate
        recovered = load_tet_hex_candidate(folder)
        a, metrics = recovered.arrays, recovered.report['metrics']
        rows[name] = {key: metrics[key] for key in ('source_tetrahedra','hex8','source_nodes','nodes','cad_faces',
                      'cad_quads','minimum_scaled_jacobian','below_limit','source_volume','converted_volume','boundary_quads')}
        rows[name].update(cad_sha256=sample['assets']['cad']['sha256'], admissible=recovered.admissible,
                          seconds=round(monotonic()-start, 4), hex_connectivity=arithmetic_hash(a['hexahedra']),
                          part_owners=arithmetic_hash(a['part_ids']), surface_tags=arithmetic_hash(a['cad_quad_face_ids']),
                          cad_quads_digest=arithmetic_hash(a['cad_quads']), cad_skin_coordinates=arithmetic_hash(a['points'][np.unique(a['cad_quads'])]),
                          child_sj=arithmetic_hash(a['quality_minimum_scaled_jacobian']))
        if name == 'adaptive':
            from caelab_prep.reconstruction.hex_cavity_optimization import fixed_corner_sj_bounds
            fixed = np.zeros(len(a['points']), bool)
            fixed[a['cad_quads']] = True
            poor = np.flatnonzero(a['quality_minimum_scaled_jacobian'] < .1)
            rows[name]['fixed_cad_corner_below_limit'] = sum(
                int(np.count_nonzero(fixed_corner_sj_bounds(
                    a['points'], a['hexahedra'][poor[i:i+4096]], fixed) < .1 - 1e-13))
                for i in range(0, len(poor), 4096))
            if rows['canonical']['child_sj'] != arithmetic_hash(a['baseline_minimum_scaled_jacobian']):
                raise ValueError('Adaptive baseline differs from an independent canonical product conversion.')
        del recovered, a
    for key in ('hex_connectivity', 'part_owners', 'surface_tags', 'cad_quads_digest', 'cad_skin_coordinates'):
        if rows['canonical'][key] != rows['adaptive'][key]:
            raise ValueError('Conversion changed the original boundary or topology: '+key)
    if rows['adaptive']['below_limit'] > rows['canonical']['below_limit']:
        raise ValueError('More elements fall below the requested quality floor after adaptation.')
    audit = None
    if independent:
        (converted/'result.json').write_text(json.dumps(rows))
        audit = inspect_pure(converted)
    return dict(runs=rows, external_vtk_audit=audit, official_uniform_vtk_sha256=sample['assets']['official_uniform_tets']['sha256'],
                coordinate_unit_policy='mm for STEP, original GEO/BREP numerical units declared mm',
                input_point_curve_surface_max_residual=archive.mesh.report['hexme_point_curve_surface_max_projection_residual_mm'])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('cache', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--jobs', type=int, default=2)
    p.add_argument('--max-vtk-mib', type=float, default=32)
    p.add_argument('--models', nargs='+')
    p.add_argument('--independent', action='store_true')
    p.add_argument('--fetch', action='store_true', help='Fetch every pinned upstream VTK under the selected size cap.')
    p.add_argument('--one', type=Path, help=argparse.SUPPRESS)
    args=p.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    originals=args.cache/'upstream/original'
    if args.one:
        source=args.one
        vpath=args.cache/'official'/(source.stem.replace('o_','u_',1)+'.vtk')
        result=dict(id=source.stem, original=source.name,original_sha256=digest(source),
                    official_vtk_url='https://hexme.algohex.eu/catalog/meshes/'+vpath.name)
        start=monotonic()
        try:
            with TemporaryDirectory(prefix='.thex-',dir=args.output) as folder:
                result.update(run_one(source,vpath,Path(folder),args.independent))
            result['status']='verified'
        except Exception as error:
            result.update(status='input_or_conversion_rejected',reason=type(error).__name__+': '+str(error))
        result['total_seconds']=round(monotonic()-start,4)
        result['vtk_bytes']=vpath.stat().st_size
        (args.output/(source.stem+'.json')).write_text(json.dumps(result,allow_nan=False)+'\n')
        print(source.stem,result['status'],result.get('reason',''),flush=True)
        return
    upstream=args.cache/'upstream'
    ref=subprocess.check_output(['git','-C',str(upstream),'rev-parse','HEAD'],text=True).strip()
    if ref != json.loads(MANIFEST.read_text())['upstream_commit']:
        p.error('Use the authors’ pinned checkout.')
    if subprocess.check_output(['git','-C',str(upstream),'status','--porcelain','--','original'],text=True).strip():
        p.error('The upstream CAD directory has been modified.')
    catalog = {r['id']: r for r in json.loads(MANIFEST.with_name('hexme-uniform-catalog.json').read_text())['models']}
    jobs=[]
    for source in originals.glob('*'):
        if args.models and source.stem not in args.models: continue
        metadata = catalog[source.stem]
        asset = metadata['official_uniform_tets']
        if asset['bytes'] > args.max_vtk_mib * 2**20:
            continue
        vtk=args.cache/'official'/(source.stem.replace('o_','u_',1)+'.vtk')
        if args.fetch or vtk.exists():
            vtk = fetch_asset(args.cache, 'official_uniform_tets', asset)
        if digest(source) != metadata['cad']['sha256']:
            raise ValueError('Original CAD bytes differ from the pinned sample: '+source.name)
        if vtk.exists() and vtk.stat().st_size <= args.max_vtk_mib * 2**20 and not (args.output/(source.stem+'.json')).exists():
            jobs.append((vtk.stat().st_size,source))
    def work(pair):
        _,source=pair
        cmd=[sys.executable,str(Path(__file__).resolve()),str(args.cache),str(args.output),'--one',str(source)]
        if args.independent: cmd.append('--independent')
        return subprocess.call(cmd,env=dict(os.environ, OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1'))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results=list(pool.map(work,sorted(jobs)))
    if any(results):
        raise SystemExit('One or more case processes exited before writing their result.')


if __name__=='__main__':
    main()
