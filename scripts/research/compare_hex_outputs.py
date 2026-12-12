"""Compare a published Hex8 mesh with another run or THex on its Medit Tet input.

This is a geometric screen, not solver admission. Input/output coordinates
must already be in the same units. A zero sampled inversion count is not a
proof of injectivity. No external algorithm is linked into the application.
"""
import argparse
import json
from pathlib import Path
from time import monotonic

import gmsh
import numpy as np

from caelab_prep.adapters.gmsh_quality import FAMILIES, _corner_jacobians
from caelab_prep.adapters.pyramid_free_provenance import digest
from caelab_prep.reconstruction.hex_cavity_optimization import polish_thex_cavities
from caelab_prep.reconstruction.tet_hex import _quality, subdivide_tet4
from caelab_prep.reconstruction.tet_hex_optimization import (
    improve_cell_centers, improve_control_points, jacobian_lower_bounds,
)
from caelab_prep.reconstruction.tet_hex_relaxation import relax_shared_nodes


def read(path, family):
    gmsh.clear()
    gmsh.open(str(path))
    mesh = gmsh.model.mesh
    if set(mesh.getElementTypes(3)) != {family}:
        raise ValueError('Expected exactly one specified volume family')
    ids, xyz, _ = mesh.getNodes()
    order = np.argsort(ids)
    ids = ids[order]
    points = xyz.reshape(-1, 3)[order]

    def block(kind, width):
        flat = mesh.getElementsByType(kind)[1]
        rows = np.searchsorted(ids, flat)
        if np.any(rows >= len(ids)) or not np.array_equal(ids[rows], flat):
            raise ValueError('Missing mesh node')
        return rows.reshape(-1, width)

    return points, block(family, 8 if family == 5 else 4), block(2, 3)


def screen(points, cells):
    sj = np.concatenate([_corner_jacobians(points[cells[i:i+4096]], FAMILIES[5][1])
                         for i in range(0, len(cells), 4096)])
    bounds = np.concatenate([jacobian_lower_bounds(points[cells[i:i+4096]])
                             for i in range(0, len(cells), 4096)])
    if not np.isfinite(sj).all() or not np.isfinite(bounds).all():
        raise ValueError('Nonfinite Hex metrics')
    result = dict(nodes=len(points), hex8=len(cells), min_sj=float(sj.min()),
                  p01_sj=float(np.quantile(sj, .01)), median_sj=float(np.median(sj)),
                  below_01=int((sj < .1).sum()), nonpositive_corners_cells=int((sj <= 0.).sum()),
                  uncertified_bernstein=int((bounds <= 0.).sum()))
    try:
        q = _quality(points, cells, None)
    except ValueError as exc:
        result['sample_failure'] = str(exc)
    else:
        result.update(volume=float(q.volume.sum()), min_gauss_det=float(q.gauss_minimum_determinant.min()))
    return result


def section_plot(path, meshes):
    """Intersect linear Hex edges with one plane through the weakest old cell."""
    from matplotlib.collections import PolyCollection
    from matplotlib.figure import Figure
    from matplotlib.colors import BoundaryNorm, ListedColormap

    points, cells = meshes[1][1:]
    axes = np.argsort(-np.ptp(points, axis=0))
    depth = axes[-1]
    scores = [_corner_jacobians(p[h], FAMILIES[5][1]) for _, p, h in meshes]
    center = points[cells[scores[1].argmin()]].mean(axis=0)
    plane = center[depth]
    colors = ListedColormap(['#c42736', '#f5a844', '#ffe29d', '#89cfc5', '#3294ae', '#245277'])
    norm = BoundaryNorm([-1, .1, .2, .35, .5, .75, 1.01], colors.N)
    fig = Figure(figsize=(12, 6.6), layout='constrained')
    panels = fig.subplots(2, len(meshes), squeeze=False)
    fig.suptitle(f"Hex8   /   {'XYZ'[depth]} = {plane:.6g}     ·     Minimum corner SJ per cell")
    edges = np.array([[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]])
    span = np.ptp(points[:, axes[:2]], axis=0)
    radius = 2.5 * np.linalg.norm(np.ptp(points[cells[scores[1].argmin()]], axis=0))
    for col, ((name, xyz, hexes), score) in enumerate(zip(meshes, scores)):
        heights = xyz[:, depth][hexes]
        rows = np.flatnonzero((heights.min(axis=1) <= plane) & (heights.max(axis=1) > plane))
        polys, values = [], []
        for row in rows:
            a, b = xyz[hexes[row]][edges].transpose(1, 0, 2)
            hit = (a[:, depth] > plane) != (b[:, depth] > plane)
            start, delta = a[hit], b[hit] - a[hit]
            cross = start + ((plane-start[:, depth])/delta[:, depth])[:, None] * delta
            uv = np.unique(cross[:, axes[:2]], axis=0)
            if len(uv) < 3:
                continue
            x, y = (uv - uv.mean(axis=0)).T
            polys.append(uv[np.argsort(np.arctan2(y, x))])
            values.append(score[row])
        for j, panel in enumerate(panels[:, col]):
            artist = PolyCollection(polys, array=np.array(values), cmap=colors, norm=norm,
                                    edgecolors='#172f48', linewidths=.15 if j == 0 else .5)
            panel.add_collection(artist)
            panel.set_aspect('equal')
            panel.axis('off')
            if j == 0:
                panel.set_title(f'{name}\n{len(hexes):,} cells   ·   {sum(score < .1):,} below 0.1', fontsize=11)
                for k, setter in enumerate((panel.set_xlim, panel.set_ylim)):
                    lo = points[:, axes[k]].min()
                    setter(lo-.03*span[k], lo+1.03*span[k])
            else:
                x, y = center[axes[:2]]
                panel.set_xlim(x-1.4*radius, x+1.4*radius)
                panel.set_ylim(y-radius, y+radius)
    fig.colorbar(artist, ax=panels.ravel().tolist(), orientation='horizontal',
                 ticks=[.1, .2, .35, .5, .75], shrink=.6, pad=.02, aspect=45)
    with path.open('xb') as stream:
        fig.savefig(stream, format='png', dpi=150)


def compare(author, *, domain=None, replay=None, section=None):
    points, cells, _ = read(author, 5)
    report = dict(author_sha256=digest(author), author=screen(points, cells))
    if replay is not None:
        xyz, hexes, _ = read(replay, 5)
        report.update(replay_sha256=digest(replay), replay=screen(xyz, hexes))
        if np.array_equal(cells, hexes) and points.shape == xyz.shape:
            report['same_index_max_displacement'] = float(np.linalg.norm(points - xyz, axis=1).max())
    if domain is not None:
        xyz, tets, triangles = read(domain, 4)
        start = monotonic()
        result = subdivide_tet4(xyz, tets, boundary_triangles=triangles)
        report.update(domain_sha256=digest(domain), tet4=len(tets),
                      thex_seconds=monotonic() - start,
                      thex=screen(result.points, result.hexahedra))
        volume = float(result.source_tetrahedron_volumes.sum())
        report['tet_volume'] = volume
        start = monotonic()
        controls, _ = improve_control_points(xyz, tets, triangles, .1)
        improved = subdivide_tet4(controls, tets, boundary_triangles=triangles)
        coords, quality, _ = improve_cell_centers(controls, tets, improved, .1)
        eligible = np.zeros(len(coords), bool)
        eligible[len(controls):-len(tets)] = True
        eligible[improved.boundary_quads] = False
        coords, quality, _ = relax_shared_nodes(coords, improved.hexahedra, quality, eligible, .1)
        report['optimized_seconds'] = monotonic() - start
        report['optimized'] = screen(coords, improved.hexahedra)
        if not np.array_equal(coords[improved.boundary_quads], result.points[result.boundary_quads]):
            raise ValueError('Adaptive conversion moved an exterior node')
        start = monotonic()
        final, measured = polish_thex_cavities(coords, improved.hexahedra, quality, eligible, .1)
        report['polish_seconds'] = monotonic() - start
        report['polished'] = screen(final, improved.hexahedra)
        for label, q in [('optimized', quality), ('polished', measured)]:
            score = q.minimum_scaled_jacobian
            report[label]['min_corner_gauss_sj'] = float(score.min())
            report[label]['below_corner_gauss_01'] = int((score < .1).sum())
        if not np.array_equal(final[~eligible], coords[~eligible]):
            raise ValueError('Joint repair moved a locked node')
        if section:
            section_plot(section, [('MarchingHex', points, cells), ('THex initial', result.points, result.hexahedra),
                                   ('THex adaptive + cavities', final, improved.hexahedra)])
        for name in ('author', 'thex', 'optimized', 'polished'):
            if 'volume' in report[name]:
                report[name]['relative_volume_error'] = abs(report[name]['volume'] / volume - 1.)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('author', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--domain', type=Path)
    parser.add_argument('--replay', type=Path)
    parser.add_argument('--section', type=Path)
    args = parser.parse_args()
    if args.section and not args.domain:
        parser.error('--section requires --domain')
    gmsh.initialize(['', '-nt', '1'], readConfigFiles=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        report = compare(args.author, domain=args.domain, replay=args.replay, section=args.section)
        with args.output.open('x', encoding='utf8') as out:
            print(json.dumps(report, allow_nan=False, indent=2), file=out)
    finally:
        gmsh.finalize()


if __name__ == '__main__':
    main()
