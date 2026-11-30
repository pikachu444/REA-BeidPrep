"""Real Netgen/OCC smoke benchmark; never claims BeidPrep parity.

Run with the isolated venv's Python. Outputs contain our synthetic CAD/mesh only.
Native Netgen Tet4 order has negative det([b-a,c-a,d-a]) in this build; the
exported neutral mesh swaps its second and third vertices to use positive order.
Both signed distributions are reported, so normalization cannot hide mixed cells.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import platform
import shutil
import time

import numpy as np
from netgen.occ import Box, OCCGeometry, Pnt, WorkPlane
import netgen.config


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def points(mesh) -> np.ndarray:
    return np.asarray([tuple(p.p) for p in mesh.Points()], dtype=float)


def cells(elements) -> np.ndarray:
    return np.asarray([[v.nr - 1 for v in e.vertices] for e in elements], dtype=int)


def components(edges):
    graph = defaultdict(set)
    for a, b in edges:
        graph[a].add(b)
        graph[b].add(a)
    unseen = set(graph)
    result = []
    while unseen:
        seed = unseen.pop()
        group = {seed}
        todo = [seed]
        while todo:
            for n in graph[todo.pop()]:
                if n in unseen:
                    unseen.remove(n)
                    group.add(n)
                    todo.append(n)
        result.append(sorted(group))
    return result, graph


def write_vtk(path, xyz, topology, cell_type):
    lines = ['# vtk DataFile Version 3.0', 'Synthetic Netgen benchmark', 'ASCII',
             'DATASET UNSTRUCTURED_GRID', f'POINTS {len(xyz)} double']
    lines.extend(' '.join(f'{v:.17g}' for v in p) for p in xyz)
    n = topology.shape[1]
    lines.append(f'CELLS {len(topology)} {len(topology) * (n + 1)}')
    lines.extend(str(n) + ' ' + ' '.join(map(str, c)) for c in topology)
    lines.append(f'CELL_TYPES {len(topology)}')
    lines.extend([str(cell_type)] * len(topology))
    path.write_text('\n'.join(lines) + '\n')


def run(output, *, label, face_threads=None, face_timeout=None, roundtrip_step=False, input_dir=None):
    output.mkdir(parents=True, exist_ok=False)
    info = {
        'scope': 'synthetic CAD->mesh benchmark; not BeidPrep equivalence',
        'label': label,
        'netgen_version': netgen.config.version,
        'netgen_module': str(__import__('netgen').__file__),
        'netgen_occt_distribution': importlib.metadata.version('netgen-occt'),
        'python': platform.python_version(),
        'platform': platform.platform(),
        'face_threads': face_threads,
        'face_timeout_seconds': face_timeout,
        'cad_input': 'fixed input STEP files' if input_dir else ('exported STEP files re-imported' if roundtrip_step else 'in-memory OCC shapes'),
        'fixtures': [],
    }
    params = {'maxh': 2.0}
    if face_threads is not None:
        params['facethreads'] = face_threads
    if face_timeout is not None:
        params['facetimeout'] = face_timeout

    plate = WorkPlane().Rectangle(40, 30).Face() - WorkPlane().MoveTo(20, 15).Circle(5).Face()
    if input_dir:
        shutil.copyfile(input_dir / 'plate_with_hole.step', output / 'plate_with_hole.step')
    else:
        plate.WriteStep(str(output / 'plate_with_hole.step'))
    start = time.perf_counter()
    plate_input = str(output / 'plate_with_hole.step') if (roundtrip_step or input_dir) else plate
    mesh = OCCGeometry(plate_input, dim=2).GenerateMesh(**params)
    elapsed = time.perf_counter() - start
    xyz, tri = points(mesh), cells(mesh.Elements2D())
    assert tri.ndim == 2 and tri.shape[1] == 3, 'Only Tri3 admitted'
    q = xyz[tri]
    area = 0.5 * np.linalg.norm(np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]), axis=1)
    edge_counts = Counter(tuple(sorted((int(c[i]), int(c[(i + 1) % 3])))) for c in tri for i in range(3))
    boundary = [e for e, count in edge_counts.items() if count == 1]
    loops, boundary_graph = components(boundary)
    expected_area = 40 * 30 - math.pi * 5**2
    checks = {
        'positive_triangle_areas': bool(np.all(area > 1e-12)),
        'planar': bool(np.max(np.abs(xyz[:, 2])) < 1e-12),
        'manifold_edges': all(n in (1, 2) for n in edge_counts.values()),
        'two_closed_boundary_loops': len(loops) == 2 and all(len(v) == 2 for v in boundary_graph.values()),
        'euler_characteristic_zero': len(xyz) - len(edge_counts) + len(tri) == 0,
        'no_node_inside_hole': bool(np.min(np.linalg.norm(xyz[:, :2] - [20, 15], axis=1)) >= 5 - 1e-8),
        'area_relative_error_below_0_5_percent': abs(float(area.sum()) / expected_area - 1) < 0.005,
    }
    mesh.Save(str(output / 'plate_with_hole.vol'))
    write_vtk(output / 'plate_with_hole.vtk', xyz, tri, 5)
    (output / 'plate_with_hole.mesh.json').write_text(json.dumps({'points': xyz.tolist(), 'triangles': tri.tolist()}))
    info['fixtures'].append({
        'name': 'plate_with_hole', 'geometry_mm': {'width': 40, 'height': 30, 'hole_radius': 5},
        'nodes': len(xyz), 'triangles': len(tri), 'minimum_area': float(area.min()),
        'total_area': float(area.sum()), 'exact_cad_area': expected_area,
        'boundary_loops': len(loops), 'boundary_edges': len(boundary),
        'seconds': elapsed, 'checks': checks,
    })

    box = Box(Pnt(0, 0, 0), Pnt(20, 10, 5))
    if input_dir:
        shutil.copyfile(input_dir / 'box.step', output / 'box.step')
    else:
        box.WriteStep(str(output / 'box.step'))
    start = time.perf_counter()
    box_input = str(output / 'box.step') if (roundtrip_step or input_dir) else box
    mesh = OCCGeometry(box_input).GenerateMesh(**params)
    elapsed = time.perf_counter() - start
    xyz, tetra = points(mesh), cells(mesh.Elements3D())
    assert tetra.ndim == 2 and tetra.shape[1] == 4, 'Only Tet4 admitted'
    q = xyz[tetra]
    native_volume = np.linalg.det(np.stack((q[:, 1]-q[:, 0], q[:, 2]-q[:, 0], q[:, 3]-q[:, 0]), axis=1)) / 6
    normalized = tetra[:, [0, 2, 1, 3]]
    q = xyz[normalized]
    volume = np.linalg.det(np.stack((q[:, 1]-q[:, 0], q[:, 2]-q[:, 0], q[:, 3]-q[:, 0]), axis=1)) / 6
    face_counts = Counter(tuple(sorted(int(c[i]) for i in ids)) for c in tetra
                          for ids in ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)))
    ext_faces = {f for f, count in face_counts.items() if count == 1}
    given_faces = {tuple(sorted(int(v.nr-1) for v in e.vertices)) for e in mesh.Elements2D()}
    checks = {
        'native_orientation_consistently_negative': bool(np.all(native_volume < -1e-12)),
        'positive_tet_volumes_after_declared_order_conversion': bool(np.all(volume > 1e-12)),
        'volume_relative_error_below_1e_10': abs(float(volume.sum()) / 1000 - 1) < 1e-10,
        'manifold_faces': all(n in (1, 2) for n in face_counts.values()),
        'surface_matches_tet_boundary': ext_faces == given_faces,
        'all_nodes_in_box': bool(np.all(xyz >= -1e-8) and np.all(xyz <= [20+1e-8, 10+1e-8, 5+1e-8])),
    }
    mesh.Save(str(output / 'box.vol'))
    write_vtk(output / 'box.vtk', xyz, normalized, 10)
    (output / 'box.mesh.json').write_text(json.dumps({'points': xyz.tolist(), 'tetrahedra': normalized.tolist(),
        'native_order_to_positive_det': [0, 2, 1, 3]}))
    info['fixtures'].append({
        'name': 'box', 'geometry_mm': [20, 10, 5], 'nodes': len(xyz), 'tetrahedra': len(tetra),
        'minimum_native_signed_volume': float(native_volume.min()),
        'maximum_native_signed_volume': float(native_volume.max()),
        'minimum_normalized_volume': float(volume.min()), 'total_volume': float(volume.sum()),
        'exact_cad_volume': 1000, 'boundary_faces': len(ext_faces), 'seconds': elapsed,
        'checks': checks,
    })
    info['all_checks_passed'] = all(all(x['checks'].values()) for x in info['fixtures'])
    info['artifacts'] = {p.name: sha(p) for p in output.iterdir() if p.is_file()}
    (output / 'results.json').write_text(json.dumps(info, indent=2))
    print(json.dumps(info, indent=2))
    if not info['all_checks_passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--label', default='unpatched PyPI baseline')
    parser.add_argument('--face-threads', type=int)
    parser.add_argument('--face-timeout', type=float)
    parser.add_argument('--roundtrip-step', action='store_true')
    parser.add_argument('--input-dir', type=Path, help='Read these fixed synthetic STEP fixtures instead of regenerating them')
    args = parser.parse_args()
    run(args.output, label=args.label, face_threads=args.face_threads,
        face_timeout=args.face_timeout, roundtrip_step=args.roundtrip_step, input_dir=args.input_dir)
