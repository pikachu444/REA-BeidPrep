"""Independently audit saved HexMe benchmark packages with VTK, NumPy and Gmsh.

Pass product benchmark output directories containing one subdirectory per model.
Run each benchmark in a fresh folder to avoid mixing repeated attempts.
"""
import argparse
from itertools import product
import json
from pathlib import Path

import numpy as np


HEX = ((0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))
TET = ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))
PYR_TRI = ((0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4))


def exterior(blocks, width, expected):
    faces = np.concatenate([cells[:, facets].reshape(-1, width) for cells, facets in blocks])
    keys, counts = np.unique(np.sort(faces, axis=1), axis=0, return_counts=True)
    found = keys[counts == 1]
    tagged = np.unique(np.sort(expected, axis=1), axis=0)
    if counts.max(initial=0) > 2 or len(tagged) != len(expected) or not np.array_equal(found, tagged):
        raise ValueError(f'Face incidence and published boundary differ for faces of width {width}.')
    return len(found)


def pure_quality(points, hexes):
    from vtkmodules.vtkCommonDataModel import vtkHexahedron

    basis = []
    for gauss, values in ((False, (0., 1.)), (True, (.5-.5/np.sqrt(3.), .5+.5/np.sqrt(3.)))):
        for sample in product(values, repeat=3):
            derivatives = [0.] * 24
            vtkHexahedron.InterpolationDerivs(sample, derivatives)
            basis.append((gauss, np.asarray(derivatives).reshape(3, 8)))
    quality = np.full(len(hexes), np.inf)
    volume, least_det = 0., np.inf
    for start in range(0, len(hexes), 4096):
        block = points[hexes[start:start + 4096]]
        block = block - block[:, :1]
        q = quality[start:start + len(block)]
        for gauss, derivatives in basis:
            jac = derivatives @ block
            det = np.linalg.det(jac)
            q[:] = np.minimum(q, det/np.linalg.norm(jac, axis=2).prod(axis=1))
            least_det = min(least_det, float(det.min()))
            if gauss:
                volume += float(det.sum()) / 8
    if least_det <= 0 or not np.all(np.isfinite(quality)):
        raise ValueError('Nonpositive or nonfinite Hex Jacobian at a corner or Gauss sample.')
    return quality, volume, least_det


def inspect_pure(directory):
    recorded = json.loads((directory/'result.json').read_text())
    rows = {}
    for folder in sorted(directory.glob('tet-hex-*')):
        settings = json.loads((folder/'request.json').read_text())['settings']
        method = 'canonical' if settings['algorithm'].startswith('global-barycentric') else 'adaptive'
        if method in rows:
            raise ValueError(f'Multiple packages for one method in {directory}.')
        with np.load(folder/'hex.npz') as mesh:
            points, hexes = mesh['points'], mesh['hexahedra']
            count = exterior([(hexes, HEX)], 4, mesh['boundary_quads'])
            q, volume, least_det = pure_quality(points, hexes)
            delta = float(np.abs(q - mesh['quality_minimum_scaled_jacobian']).max())
            if delta > 1e-10 or not np.isclose(volume, recorded[method]['source_volume'], rtol=1e-10, atol=0):
                raise ValueError('Independent Hex8 quality or integral differs from the saved source.')
            if not np.array_equal(np.unique(hexes), np.arange(len(points))):
                raise ValueError('Unused or unexported node in pure volume connectivity.')
            rows[method] = {'hex8': len(hexes), 'points': len(points), 'exterior_quads': count,
                            'cells_below_0_1': int((q < .1).sum()), 'minimum_scaled_jacobian': float(q.min()),
                            'max_abs_deviation_from_stored_sj': delta, 'minimum_sampled_det_vtk': least_det,
                            'integrated_mesh_volume': volume, 'original_tet_volume': recorded[method]['source_volume'],
                            'cad_surface_tags': len(np.unique(mesh['cad_quad_face_ids'])),
                            'source_cad_sha256': recorded[method]['cad_sha256']}
    if len(rows) != 2:
        raise ValueError('Both canonical and adaptive conversions are required.')
    return rows


def inspect_hybrid(directory):
    import gmsh

    rows = []
    for folder in sorted([*directory.glob('hybrid-*'), *directory.glob('field-hex-*')]):
        report = json.loads((folder/'report.json').read_text())
        options = json.loads((folder/'request.json').read_text())
        gmsh.initialize(readConfigFiles=False, interruptible=False)
        try:
            gmsh.option.setNumber('General.Terminal', 0)
            gmsh.option.setNumber('General.NumThreads', 1)
            gmsh.open(str(folder/'mesh.msh'))
            nodes, xyz, _ = gmsh.model.mesh.getNodes()
            order = np.argsort(nodes)
            nodes, xyz = nodes[order], xyz.reshape(-1, 3)[order]
            if len(np.unique(nodes)) != len(nodes):
                raise ValueError('Repeated mesh node tag.')
            families, blocks = {}, {}
            for kind, name, n in ((4, 'tet4', 4), (5, 'hex8', 8), (7, 'pyramid5', 5)):
                tags, conn = gmsh.model.mesh.getElementsByType(kind)
                if not len(tags):
                    raise ValueError(f'Expected a mixed output containing {name}.')
                blocks[kind] = conn.reshape(-1, n)
                minimum = float(gmsh.model.mesh.getElementQualities(tags, 'minDetJac').min())
                volume = float(gmsh.model.mesh.getElementQualities(tags, 'volume').sum())
                if minimum <= 0 or len(tags) != report['quality'][name]['count']:
                    raise ValueError(f'Invalid {name} quality or inventory.')
                families[name] = {'count': len(tags), 'minimum_gmsh_det': minimum, 'mesh_volume': volume}
            tet, hexa, pyr = (blocks[i] for i in (4, 5, 7))
            external = {2: [], 3: []}
            surface_xyz = {}
            for _, tag in gmsh.model.getEntities(2):
                local = []
                for kind, width in ((2, 3), (3, 4)):
                    _, connect = gmsh.model.mesh.getElementsByType(kind, tag)
                    external[kind].append(connect.reshape(-1, width))
                    local.append(connect)
                identifiers = np.unique(np.concatenate(local))
                indices = np.searchsorted(nodes, identifiers)
                if not np.array_equal(nodes[indices], identifiers):
                    raise ValueError('CAD triangle references an undefined node.')
                surface_xyz[tag] = xyz[indices]
            if not np.array_equal(np.unique(np.concatenate([p.ravel() for p in blocks.values()])), nodes):
                raise ValueError('Unused or unexported node in mixed volume connectivity.')
            ntri = exterior([(tet, TET), (pyr, PYR_TRI)], 3, np.concatenate(external[2]))
            nquad = exterior([(hexa, HEX), (pyr, ((0, 1, 2, 3),))], 4, np.concatenate(external[3]))
            lower_entities = {dim: {tag for _, tag in gmsh.model.getEntities(dim)} for dim in (0, 1)}
            gmsh.clear()
            gmsh.option.setString('Geometry.OCCTargetUnit', 'MM')
            gmsh.model.occ.importShapes(str(next(folder.glob('source.*'))))
            gmsh.model.occ.synchronize()
            solids = gmsh.model.getEntities(3)
            cad_boundary = {tag for _, tag in gmsh.model.getBoundary(solids, combined=True, oriented=False)}
            if cad_boundary != set(surface_xyz):
                raise ValueError('Mesh exterior does not cover the original solid faces.')
            field_backend = report.get('field_backend')
            if field_backend:
                for dim in (0, 1):
                    if lower_entities[dim] != {tag for _, tag in gmsh.model.getEntities(dim)}:
                        raise ValueError(f'Field-aligned output changed CAD entities of dimension {dim}.')
            worst = 0.
            for tag, coordinates in surface_xyz.items():
                foot = gmsh.model.getClosestPoint(2, tag, coordinates.ravel())[0].reshape(-1, 3)
                worst = max(worst, float(np.linalg.norm(foot - coordinates, axis=1).max()))
            cad_volume = sum(gmsh.model.occ.getMass(3, tag) for _, tag in solids)
            volume = sum(data['mesh_volume'] for data in families.values())
            error = abs(volume-cad_volume)/cad_volume
            if error > options['relative_volume_tolerance'] or not np.isclose(volume, report['mesh_volume']):
                raise ValueError('Mixed volume does not agree with original CAD and reported mesh integral.')
            rows.append({'method': field_backend or 'cartesian', 'adaptive_core': options.get('adaptive_core'),
                         'families': families, 'points': len(nodes), 'original_cad_faces': len(cad_boundary),
                         'exported_cad_vertex_entities': len(lower_entities[0]),
                         'exported_cad_curve_entities': len(lower_entities[1]),
                         'exterior_triangles': ntri, 'exterior_quads': nquad,
                         'cad_face_node_max_projection_residual_mm': worst, 'cad_volume': cad_volume,
                         'mesh_volume': volume, 'relative_volume_error': error,
                         'hex_volume_fraction': families['hex8']['mesh_volume']/volume,
                         'source_cad_sha256': report['assets']['source']['sha256']})
        finally:
            gmsh.finalize()
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pure', type=Path)
    parser.add_argument('--hybrid', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--models', nargs='+', help='Process these named subdirectories.')
    args = parser.parse_args()
    results = {}
    for name, root, inspect in (('pure', args.pure, inspect_pure), ('hybrid', args.hybrid, inspect_hybrid)):
        if root:
            results[name] = {}
            for folder in sorted(path for path in root.iterdir() if path.is_dir()):
                if args.models and folder.name not in args.models:
                    continue
                results[name][folder.name] = inspect(folder)
                print(name, folder.name, flush=True)
    args.output.write_text(json.dumps(results, indent=2, allow_nan=False) + '\n')


if __name__ == '__main__':
    main()
