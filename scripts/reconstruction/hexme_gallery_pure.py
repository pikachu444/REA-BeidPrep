"""Build real Hex8 sections from exactly reproduced HexMe application candidates."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO/'src'))
from prepare_hexme_samples import digest, prepare

EVIDENCE = REPO/'docs/mesher-evidence/2026-12-02/independent-hexme'


def catalog():
    initial = json.loads((EVIDENCE/'thex-catalog-benchmark.json').read_text())
    final = json.loads((EVIDENCE/'thex-catalog-addendum.json').read_text())
    rows = {r['id']: r for r in initial['rows']}
    for addition in final['additional_run_records']:
        row = addition['raw_product_and_independent_vtk_record']
        rows[row['id']] = row
    published = json.loads((REPO/'docs/research/adaptive-hex/hexme-uniform-catalog.json').read_text())
    for model in published['models']:
        row = rows[model['id']]
        row.setdefault('original_sha256', model['cad']['sha256'])
        row.setdefault('official_uniform_vtk_sha256', model['official_uniform_tets']['sha256'])
    missing = {r['id']: r for r in final['remaining_original_models']}
    return rows, missing


def array_digest(array):
    return sha256(np.ascontiguousarray(array)).hexdigest()


def reused_package(name, roots, expected):
    for root in roots:
        for package in sorted((root/name).glob('tet-hex-*')):
            request = package/'request.json'
            if not request.is_file():
                continue
            config = json.loads(request.read_text())['settings']
            if config.get('algorithm') != 'interior-star-scaled-jacobian-thex-v1' or config.get('minimum_scaled_jacobian') != .1:
                continue
            try:
                report = json.loads((package/'report.json').read_text())['metrics']
                original = json.loads((package/'source-tet/report.json').read_text())
            except (FileNotFoundError, KeyError):
                continue
            cad_hash = original.get('hexme_original_cad_sha256', original.get('source_sha256'))
            if (report.get('hex8') == expected['runs']['adaptive']['hex8'] and
                    cad_hash == expected['original_sha256'] and
                    original.get('hexme_uniform_vtk_sha256') == expected['official_uniform_vtk_sha256']):
                return package
    return None


def physical_fingerprint(candidate):
    arrays = candidate.arrays
    skin = arrays['cad_quads']
    return {'hex_connectivity':array_digest(arrays['hexahedra']), 'part_owners':array_digest(arrays['part_ids']),
            'surface_tags':array_digest(arrays['cad_quad_face_ids']), 'cad_quads_digest':array_digest(skin),
            'cad_skin_coordinates':array_digest(arrays['points'][np.unique(skin)]),
            'child_sj':array_digest(arrays['quality_minimum_scaled_jacobian'])}


def record(output, data):
    temp = output.with_suffix('.pending.json')
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)+'\n')
    temp.replace(output)


def build_package(name, row, cache, packages, roots):
    from caelab_prep.application.tet_hex_conversion import convert_tet4_archive
    from caelab_prep.reconstruction.cad_mesh_archive import CadMeshArchive
    package = reused_package(name, [packages, *roots], row)
    if package is not None:
        origin = 'regenerated_from_official_uniform_tets' if package.is_relative_to(packages) else 'reused_saved_product_package'
        return package, origin
    source = cache/'upstream/original'/row['original']
    vtk = cache/'official'/(name.replace('o_', 'u_', 1)+'.vtk')
    inputs = {'cad': source, 'official_uniform_tets': vtk}
    hashes = {'cad': row['original_sha256'], 'official_uniform_tets': row['official_uniform_vtk_sha256']}
    for role, path in inputs.items():
        if digest(path) != hashes[role]:
            raise ValueError('Published input digest differs: '+str(path))
    destination = packages/name
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='tet-source-', dir=destination) as temporary:
        archive = prepare({'id': name, 'assets': {key: {'sha256': value} for key,value in hashes.items()}},
                          inputs, Path(temporary))
        result = convert_tet4_archive(CadMeshArchive.load(archive), destination, minimum_scaled_jacobian=.1,
                                     adaptive_quality=True)
        return result.folder, 'regenerated_from_official_uniform_tets'


def audit_official_tet_source(name, row, cache, meta):
    """Compare the source Tet arrays in the product with the actual published VTK cells."""
    from vtkmodules.vtkIOLegacy import vtkUnstructuredGridReader
    from vtkmodules.util.numpy_support import vtk_to_numpy
    source = cache/'upstream/original'/row['original']
    vtk = cache/'official'/(name.replace('o_', 'u_', 1)+'.vtk')
    if digest(source) != row['original_sha256'] or digest(vtk) != row['official_uniform_vtk_sha256']:
        raise ValueError('CAD or uniform Tet VTK bytes differ from the pinned authors’ files.')
    reader = vtkUnstructuredGridReader()
    reader.SetFileName(str(vtk))
    reader.Update()
    grid = reader.GetOutput()
    points = vtk_to_numpy(grid.GetPoints().GetData()).astype(np.float64, copy=False)
    types = vtk_to_numpy(grid.GetCellTypesArray())
    offsets = vtk_to_numpy(grid.GetCells().GetOffsetsArray())
    conn = vtk_to_numpy(grid.GetCells().GetConnectivityArray())
    selected = np.flatnonzero(types == 10)
    if len(selected) != meta['tet4_input'] or np.any(offsets[selected+1]-offsets[selected] != 4):
        raise ValueError('Original Tet4 inventory differs from the official VTK.')
    tets = conn[offsets[selected, None] + np.arange(4)].astype(np.int64, copy=False)
    if (array_digest(points) != meta['source_tet_coordinates_sha256'] or
            array_digest(tets) != meta['source_tet_connectivity_sha256']):
        raise ValueError('Original Tet4 coordinates or oriented connectivity differ from the official VTK.')
    meta['source_tet_arrays_verified_against_official_vtk'] = True


def reference_measures(row):
    fields = ('hex8', 'minimum_scaled_jacobian', 'below_limit', 'source_volume', 'converted_volume', 'admissible', 'seconds')
    return {method: {key: metrics[key] for key in fields} for method, metrics in row['runs'].items()}


def make_one(name, args, row, missing):
    from caelab_prep.application.tet_hex_conversion import load_tet_hex_candidate
    out = args.work/'pure'/name
    out.mkdir(parents=True, exist_ok=True)
    if missing:
        record(out/'meta.json', {'id':name,'status':'unavailable','reason':missing['reason'],
                'outcome_class':missing['outcome_class'],'source_hash':row['original_sha256'],
                'official_uniform_vtk_sha256':row.get('official_uniform_vtk_sha256')})
        return 'unavailable'
    if args.audit_existing:
        meta = json.loads((out/'meta.json').read_text())
        audit_official_tet_source(name, row, args.cache, meta)
        meta['reference_runs'] = reference_measures(row)
        record(out/'meta.json', meta)
        return 'official_tet_arrays_verified'
    expected = row['runs']['adaptive']
    packages = args.work/'pure-packages'
    package, origin = build_package(name, row, args.cache, packages, args.package_root)
    if args.prepare_only:
        return 'package_ready'
    from hexme_gallery_section import save_section
    frame_path = args.work/'input'/name/'frame.json'
    frame = json.loads(frame_path.read_text())
    candidate = load_tet_hex_candidate(package)
    arrays = candidate.arrays
    fingerprints = physical_fingerprint(candidate)
    for key, actual in fingerprints.items():
        if actual != expected[key]:
            raise ValueError('Physical array differs from the independently verified original run: '+key)
    original_sj = array_digest(arrays['baseline_minimum_scaled_jacobian'])
    if original_sj != row['runs']['canonical']['child_sj']:
        raise ValueError('Original barycentric quality differs from the independently verified run.')
    coords, cells, quality = arrays['points'], arrays['hexahedra'], arrays['quality_minimum_scaled_jacobian']
    minimum = float(quality.min())
    below = int(np.count_nonzero(quality < .1))
    if minimum != expected['minimum_scaled_jacobian'] or below != expected['below_limit'] or len(cells) != expected['hex8']:
        raise ValueError('Physical Hex8 inventory or sample quality differs from the reference.')
    source = candidate.source.mesh
    if (source.report.get('hexme_original_cad_sha256', source.report['source_sha256']) != row['original_sha256'] or
            source.report.get('hexme_uniform_vtk_sha256') != row['official_uniform_vtk_sha256']):
        raise ValueError('Saved Tet/CAD package refers to different original inputs.')
    section_path = out/'section.npz'
    temporary = out/'section.pending.npz'
    polygon_count = save_section(coords, {5: cells}, frame, temporary)
    with np.load(temporary, allow_pickle=False) as section:
        data = {key: section[key] for key in section.files}
    indices = data['cell_index']
    if not polygon_count or len(indices) != polygon_count or np.any(data['family'] != 5):
        raise ValueError('The selected plane did not intersect a physical Hex8 group.')
    if np.any(indices < 0) or np.any(indices >= len(quality)) or len(np.unique(indices)) != len(indices):
        raise ValueError('Section contains invalid or duplicated original Hex8 references.')
    data['scaled_jacobian'] = quality[indices]
    with temporary.open('wb') as stream:
        np.savez_compressed(stream, **data)
    temporary.replace(section_path)
    manifest = json.loads((package/'archive.json').read_text())
    meta = dict(id=name, status='available', source_hash=row['original_sha256'],
                official_uniform_vtk_sha256=row['official_uniform_vtk_sha256'], package_sha256=digest(package/'archive.json'),
                hex_npz_sha256=manifest['sha256']['hex.npz'], points_sha256=array_digest(coords),
                source_tet_coordinates_sha256=array_digest(source.points), source_tet_connectivity_sha256=array_digest(source.tetrahedra),
                connectivity_sha256=fingerprints['hex_connectivity'], quality_sha256=fingerprints['child_sj'],
                baseline_quality_sha256=original_sj, minimum_scaled_jacobian=minimum, below_limit=below,
                section_polygons=polygon_count, section_below_limit=int(np.count_nonzero(data['scaled_jacobian'] < .1)),
                section_quality_sha256=array_digest(data['scaled_jacobian']),
                hex8=len(cells), tet4_input=len(source.tetrahedra), nodes=len(coords), floor=.1,
                admissible=candidate.admissible, frame_sha256=digest(frame_path), section_sha256=digest(out/'section.npz'),
                preserved_hashes=fingerprints, reference_runs=reference_measures(row), provenance={'method':origin, 'algorithm':candidate.request['settings']['algorithm'],
                'verified_reference':'thex-catalog-benchmark.json + thex-catalog-addendum.json',
                'quality_samples':'minimum signed scaled Jacobian across 8 corners and 8 full-integration points per Hex8'})
    audit_official_tet_source(name, row, args.cache, meta)
    record(out/'meta.json', meta)
    return 'available'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache', type=Path)
    parser.add_argument('work', type=Path)
    parser.add_argument('--package-root', action='append', type=Path, default=[])
    parser.add_argument('--one')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--prepare-only', action='store_true')
    modes.add_argument('--audit-existing', action='store_true', help='Audit original VTK against previously generated section metadata.')
    args = parser.parse_args()
    args.cache, args.work = args.cache.resolve(), args.work.resolve()
    rows, missing = catalog()
    if args.one:
        names = [args.one]
    else:
        names = sorted(rows, key=lambda n:rows[n].get('runs',{}).get('adaptive',{}).get('hex8',0))
    for name in names:
        print(name, make_one(name,args,rows[name],missing.get(name)),flush=True)


if __name__ == '__main__':
    main()
