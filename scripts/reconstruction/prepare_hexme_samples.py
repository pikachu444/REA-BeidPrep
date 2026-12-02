"""Fetch byte-pinned HexMe STEP and uniform Tet4 assets and prepare REA input archives.

The default fetch uses Python's standard library. ``--prepare-archives`` additionally
requires the project package, VTK, Gmsh and NumPy. The archived tetrahedra and their
CAD region tags come directly from the authors' official VTK, without remeshing.
"""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen


MANIFEST = Path(__file__).resolve().parents[2] / 'docs/research/adaptive-hex/hexme-samples.json'
SUBDIR = {'cad': 'upstream/original', 'cad_metadata': 'upstream/meta',
          'uniform_settings': 'upstream/meta', 'official_uniform_tets': 'official'}


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def fetch_asset(cache, kind, asset):
    path = cache / SUBDIR[kind] / asset['name']
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            stage = Path(temporary.name)
        try:
            with urlopen(asset['url'], timeout=90) as response, stage.open('wb') as out:
                for block in iter(lambda: response.read(1024 * 1024), b''):
                    out.write(block)
            if stage.stat().st_size != asset['bytes'] or digest(stage) != asset['sha256']:
                raise ValueError(f'Upstream bytes differ from the pinned sample: {asset["url"]}')
            stage.replace(path)
        finally:
            stage.unlink(missing_ok=True)
    if path.stat().st_size != asset['bytes'] or digest(path) != asset['sha256']:
        raise ValueError(f'Cached asset differs from the pinned sample: {path}')
    return path.resolve()


def prepare(sample, paths, cache):
    import gmsh
    import numpy as np
    from vtkmodules.util.numpy_support import vtk_to_numpy
    from vtkmodules.vtkIOLegacy import vtkUnstructuredGridReader

    from caelab_prep.reconstruction.cad_mesh_archive import CadMeshArchive
    from caelab_prep.reconstruction.cad_meshing import CadMesh

    destination = cache / 'cad-archives' / sample['id']
    if destination.exists():
        existing = CadMeshArchive.load(destination)
        if (existing.mesh.report.get('hexme_original_cad_sha256', existing.mesh.report['source_sha256']) != sample['assets']['cad']['sha256'] or
                existing.mesh.report['hexme_uniform_vtk_sha256'] != sample['assets']['official_uniform_tets']['sha256']):
            raise ValueError(f'Existing archive has different inputs: {destination}')
        return destination

    reader = vtkUnstructuredGridReader()
    reader.SetFileName(str(paths['official_uniform_tets']))
    reader.Update()
    grid = reader.GetOutput()
    points = vtk_to_numpy(grid.GetPoints().GetData()).astype(np.float64, copy=False)
    types = vtk_to_numpy(grid.GetCellTypesArray())
    physical = vtk_to_numpy(grid.GetCellData().GetArray('CellEntityIds'))
    offsets = vtk_to_numpy(grid.GetCells().GetOffsetsArray())
    conn = vtk_to_numpy(grid.GetCells().GetConnectivityArray())
    kinds = (1, 3, 5, 10)  # VTK_VERTEX, LINE, TRIANGLE and TETRA
    if set(np.unique(types)) != set(kinds):
        raise ValueError('Expected the four HexMe entity dimensions in the published mesh.')
    cad_tags, dense_ids, cells = [], [], []
    for width, kind in enumerate(kinds, 1):
        selected = np.flatnonzero(types == kind)
        if np.any(offsets[selected + 1] - offsets[selected] != width):
            raise ValueError('Unexpected cell size in the published mesh.')
        tags, inverse = np.unique(physical[selected], return_inverse=True)
        cad_tags.append(tags.tolist())
        dense_ids.append(inverse)
        cells.append(conn[offsets[selected, None] + np.arange(width)])

    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        gmsh.option.setNumber('General.NumThreads', 1)
        gmsh.option.setString('Geometry.OCCTargetUnit', 'MM')
        source = paths['cad']
        if source.suffix.lower() == '.geo':
            # Keep the original GEO entity numbers for the published VTK. BREP
            # maintains the exact constructed OCC geometry for the product reader.
            gmsh.open(str(source.resolve()))
        else:
            gmsh.model.occ.importShapes(str(source))
        gmsh.model.occ.synchronize()
        if source.suffix.lower() == '.geo':
            source = (cache/'from-geo'/(source.stem + '.brep')).resolve()
            source.parent.mkdir(parents=True, exist_ok=True)
            gmsh.write(str(source))
        collapsed_edges = []
        box = gmsh.model.getBoundingBox(-1, -1)
        edge_roundoff = 64*np.finfo(float).eps*np.linalg.norm(np.subtract(box[3:], box[:3]))
        edge_resolution = max(edge_roundoff, gmsh.option.getNumber('Geometry.Tolerance'))
        for dimension, tags in enumerate(cad_tags):
            original = sorted(tag for _, tag in gmsh.model.getEntities(dimension))
            if tags == original:
                continue
            absent = sorted(set(original)-set(tags))
            if dimension != 1 or set(tags)-set(original) or any(
                    len(set(gmsh.model.getAdjacencies(1, tag)[1])) != 1 or
                    gmsh.model.occ.getMass(1, tag) > edge_resolution for tag in absent):
                raise ValueError(f'CAD and VTK disagree on dimension {dimension} entity tags.')
            # A spherical pole can have a zero-length topological edge. Keep
            # its original identity, without inventing a line element for it.
            collapsed_edges = absent
            cad_tags[1] = original
            dense_ids[1] = np.searchsorted(original, physical[types == 3])
        face_tags, solid_tags = cad_tags[2:]
        owners = [[f'solid:{solid_tags.index(int(tag))}' for tag in gmsh.model.getAdjacencies(2, face)[0]]
                  for face in face_tags]
        bodies = {f'solid:{i}': {'face_ids': [j for j, group in enumerate(owners) if f'solid:{i}' in group]}
                  for i in range(len(solid_tags))}
        residuals = []
        for dimension in range(3):
            worst = 0.
            for index, tag in enumerate(cad_tags[dimension]):
                coordinates = points[np.unique(cells[dimension][dense_ids[dimension] == index])]
                if not len(coordinates):
                    continue
                if dimension == 0:
                    projected = gmsh.model.getValue(0, tag, [])
                else:
                    projected = gmsh.model.getClosestPoint(dimension, tag, coordinates.ravel())[0].reshape(-1, 3)
                worst = max(worst, float(np.linalg.norm(coordinates - projected, axis=1).max()))
            residuals.append(worst)
        areas = [gmsh.model.occ.getMass(2, tag) for tag in face_tags]
        volumes = [gmsh.model.occ.getMass(3, tag) for tag in solid_tags]
    finally:
        gmsh.finalize()
    vertex_tags = {str(tag): cells[0][dense_ids[0] == i].ravel().tolist() for i, tag in enumerate(cad_tags[0])}
    report = {'dimension': 3, 'display_only': False, 'coordinate_unit': 'mm',
              'source_path': str(source), 'source_sha256': digest(source),
              'hexme_original_cad_sha256': sample['assets']['cad']['sha256'],
              'hexme_original_collapsed_edges_without_line_cells': collapsed_edges,
              'hexme_unmeshed_edge_resolution': edge_resolution,
              'hexme_uniform_vtk_sha256': sample['assets']['official_uniform_tets']['sha256'],
              'hexme_id': sample['id'], 'hexme_upstream_gmsh_entity_tags_by_dimension': cad_tags,
              'hexme_upstream_vertex_nodes': vertex_tags,
              'hexme_point_curve_surface_max_projection_residual_mm': residuals,
              'face_count': len(face_tags), 'edge_count': len(cad_tags[1]), 'solid_count': len(solid_tags),
              'selected_face_ids': list(range(len(face_tags))), 'cad_bodies': bodies, 'cad_face_bodies': owners,
              'cad_face_areas': areas, 'cad_body_volumes': volumes}
    mesh = CadMesh(points, cells[2], dense_ids[2], cells[3], dense_ids[3], cells[1], report,
                   boundary_edge_ids=dense_ids[1])
    destination.parent.mkdir(parents=True, exist_ok=True)
    CadMeshArchive(mesh).save(destination.parent).rename(destination)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cache', type=Path)
    parser.add_argument('--split', choices=('development', 'held-out'))
    parser.add_argument('--prepare-archives', action='store_true')
    args = parser.parse_args()
    for sample in json.loads(MANIFEST.read_text())['samples']:
        if args.split and sample['split'] != args.split:
            continue
        paths = {kind: fetch_asset(args.cache, kind, asset) for kind, asset in sample['assets'].items()}
        print(prepare(sample, paths, args.cache) if args.prepare_archives else paths['official_uniform_tets'], flush=True)


if __name__ == '__main__':
    main()
