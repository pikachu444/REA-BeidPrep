"""Check CAD ownership, units, air gaps and partial overlaps in the Netgen application path.

Run under the project's Netgen Python with PYTHONPATH=src. The output directory
holds reproducible BREP fixtures and the resulting measurements.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from netgen.occ import Axis, Box, Compound, Dir, OCCGeometry, Pnt

from caelab_prep.reconstruction.cad_meshing import mesh_cad


def checked_run(folder, name, shape, *, unit='mm', scale=1., bottom=None, separated=False):
    path = folder / (name + '.brep')
    shape.WriteBrep(str(path))
    geometry = OCCGeometry(str(path))
    # Refer to the face/edge indices of the exact file handed to mesh_cad.
    eligible = [i for i in range(len(geometry.faces)) if i != bottom]
    face = max(eligible, key=lambda i: geometry.faces[i].mass)
    edge = max(range(len(geometry.edges)), key=lambda i: geometry.edges[i].mass)
    options = dict(size=1.6*scale, dimension=3, threads=1, brep_unit=unit, timeout=120,
                   face_sizes={face: .22*scale}, edge_seeds={edge: {'n_nodes': 15, 'bias': 1.}})
    records = []
    for layers in (0, 3):
        m = mesh_cad(path, wall_layers=layers, **options)
        limits = m.report.get('wall_sizing')
        used, edge_nodes = np.unique(m.face_ids), np.unique(m.boundary_edges[m.boundary_edge_ids == edge])
        if not np.array_equal(used, np.arange(len(geometry.faces))) or len(edge_nodes) != 15:
            raise ValueError(f'{name}: CAD face coverage or explicit edge partition changed.')
        if m.report['coordinate_unit'] != unit or m.report['face_sizes'] != {str(face): .22*scale}:
            raise ValueError(f'{name}: original units or face size changed.')
        if limits and str(face) in limits['face_limits'] and limits['face_limits'][str(face)] > .22*scale + 1e-9:
            raise ValueError(f'{name}: adaptive face limit exceeds the explicit size.')
        xyz = m.points[m.tetrahedra]
        volumes = np.linalg.det(xyz[:, 1:] - xyz[:, :1])/6
        if volumes.min() <= 0:
            raise ValueError(f'{name}: negative signed volume.')
        if separated and np.any((xyz[:, :, 2].min(axis=1) < 1.05) & (xyz[:, :, 2].max(axis=1) > 1.05)):
            raise ValueError(f'{name}: a cell crosses the air gap.')
        if limits and not np.isclose(limits['minimum_sampled_thickness']/scale, 1, atol=5e-6):
            raise ValueError(f'{name}: expected a one-unit wall thickness.')
        if bottom is not None and limits:
            if str(bottom) in limits['face_limits']:
                raise ValueError(f'{name}: partially overlapped wall was treated as uniform.')
        records.append({'requested_layers': layers, 'nodes': len(m.points), 'tet4': len(m.tetrahedra),
                        'solid_count': len(np.unique(m.body_ids)), 'covered_original_faces': used.tolist(),
                        'face_owners': m.report['cad_face_bodies'], 'coordinate_unit': m.report['coordinate_unit'],
                        'explicit_edge': edge, 'explicit_edge_nodes': len(edge_nodes), 'explicit_face': face,
                        'explicit_face_size': .22*scale, 'minimum_tet_volume': float(volumes.min()),
                        'mesh_volume': float(volumes.sum()), 'wall': limits})
    if records[0]['face_owners'] != records[1]['face_owners']:
        raise ValueError(f'{name}: original face owners changed.')
    return {'name': name, 'runs': records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    origin = Pnt(0, 0, 0)
    plate = Box(origin, Pnt(6, 4, 1))
    far_plate = Box(Pnt(1e7, 1e7, 1e7), Pnt(1e7 + 6, 1e7 + 4, 1e7 + 1))
    second = Box(Pnt(0, 0, 1.1), Pnt(6, 4, 2.1))
    step = Box(origin, Pnt(8, 4, 1)) + Box(Pnt(0, 0, 1), Pnt(4, 4, 3))
    # The uninterrupted lower face sees both the thin and the thick wall.
    step_path = args.output / 'stepped-wall.brep'
    step.WriteBrep(str(step_path))
    g = OCCGeometry(str(step_path))
    bottom = next(i for i, f in enumerate(g.faces) if abs(f.center[2]) < 1e-8)
    rows = []
    for name, shape, options in (
        ('two-plates-gap', Compound([plate, second]), {'separated': True}),
        ('quarter-turn-inch', plate.Rotate(Axis(origin, Dir(1, 0, 0)), 90), {'unit': 'in'}),
        ('physical-equivalent-mm', plate.Scale(origin, 25.4), {'scale': 25.4}),
        ('stepped-wall', step, {'bottom': bottom}),
        ('origin-mm', plate, {}),
        ('far-origin-10km-mm', far_plate, {}),
    ):
        rows.append(checked_run(args.output, name, shape, **options))
        (args.output / 'checked.json').write_text(json.dumps(rows, indent=2) + '\n')
        print(name, [r['tet4'] for r in rows[-1]['runs']], flush=True)
    origin_run, far_run = [r['runs'][1] for r in rows[-2:]]
    for key in ('point_limits', 'opposing_hits', 'minimum_sampled_thickness', 'face_limits'):
        if origin_run['wall'][key] != far_run['wall'][key]:
            raise ValueError(f'Changing the world origin changed the wall size field: {key}')


if __name__ == '__main__':
    main()
