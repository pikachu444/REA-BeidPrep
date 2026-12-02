"""Maximize the minimum Tet/Pyramid quality of a fixed-boundary transition star."""
from __future__ import annotations

import numpy as np


class _StarMetrics:
    """Dimensionless corner scaled Jacobians and regular-reference Tet SICNs."""

    def __init__(self, vertices, cells, reference_inverse):
        bases, normals = [], []
        for family, rows in cells.items():
            if family not in (4, 7):
                raise ValueError('A full-cell star must contain only Tet4 and Pyramid5.')
            corners = vertices[np.asarray(rows)[:, :-1]]
            forward = np.roll(corners, -1, axis=1)-corners
            backward = np.roll(corners, 1, axis=1)-corners
            forward /= np.linalg.norm(forward, axis=2, keepdims=True)
            backward /= np.linalg.norm(backward, axis=2, keepdims=True)
            bases.extend(corners.reshape(-1, 3))
            normals.extend(np.cross(forward, backward).reshape(-1, 3))
        self.bases, self.normals = np.asarray(bases), np.asarray(normals)
        self.tets = vertices[np.asarray(cells.get(4, ()), dtype=int).reshape(-1, 4)[:, :3]]
        self.raw_normal = np.cross(self.tets[:, 1]-self.tets[:, 0], self.tets[:, 2]-self.tets[:, 0])
        # The regular-reference inverse is upper triangular, so only column
        # three of the mapped Tet Jacobian changes with the common apex.
        edges = np.empty((len(self.tets), 3, 3))
        edges[:, :, :2] = (self.tets[:, 1:]-self.tets[:, :1]).transpose(0, 2, 1)
        edges[:, :, 2] = -self.tets[:, 0]
        self.a, self.b, self.c0 = (edges @ reference_inverse).transpose(2, 0, 1)
        self.c_scale = reference_inverse[2, 2]
        self.normal = np.cross(self.a, self.b)
        self.fixed_norm = (self.a**2+self.b**2).sum(axis=1)
        self.normal2 = (self.normal**2).sum(axis=1)

    def evaluate(self, x):
        # For a base corner the two fixed unit edge directions have cross
        # product n. The exact scaled Jacobian is n dot unit(apex-base).
        distance = x-self.bases
        length = np.maximum(np.linalg.norm(distance, axis=1), 1e-14)
        direction = distance/length[:, None]
        sj = np.einsum('ij,ij->i', self.normals, direction)
        gradient = (self.normals-sj[:, None]*direction)/length[:, None]
        # The tetrahedral apex corner has all three edge directions moving.
        rays = x-self.tets
        radii2 = np.maximum((rays*rays).sum(axis=2), 1e-28)
        product = np.sqrt(radii2.prod(axis=1))
        apex = np.einsum('ij,ij->i', self.raw_normal, rays[:, 0])/product
        apex_gradient = self.raw_normal/product[:, None] - apex[:, None]*(rays/radii2[:, :, None]).sum(axis=1)
        c = self.c0+self.c_scale*x
        norm2 = self.fixed_norm+(c*c).sum(axis=1)
        cof2 = self.normal2+(np.cross(self.b,c)**2+np.cross(c,self.a)**2).sum(axis=1)
        denominator = np.sqrt(norm2*cof2)
        sicn = 3*np.einsum('ij,ij->i', self.normal,c)/denominator
        cof_gradient = self.fixed_norm[:, None]*c-(self.b*c).sum(axis=1)[:, None]*self.b-(self.a*c).sum(axis=1)[:, None]*self.a
        sicn_gradient = self.c_scale*(3*self.normal/denominator[:, None] -
                         sicn[:, None]*(c/norm2[:, None]+cof_gradient/cof2[:, None]))
        return np.r_[sj, apex, sicn], np.vstack((gradient, apex_gradient, sicn_gradient))


def quality_star_apex(nodes, cells, minimum_sj, minimum_tet_sicn, reference_inverse):
    """Find a feasible apex by bounded max-min optimization; return None on exhaustion.

    Both the complete boundary and its actual native triangulation are fixed.
    The experiment tests cells for which all three standard partitions failed.
    Returned points must also pass the product's physical-coordinate checks.
    """
    from scipy.optimize import minimize
    points = np.asarray(nodes[:8], dtype=float)
    origin = np.asarray(nodes[8], dtype=float)
    width = np.ptp(points, axis=0).max()
    if not np.isfinite(width) or width <= 0:
        return None
    normalized = (points-origin)/width
    metric = _StarMetrics(normalized, cells, reference_inverse)
    if np.min(np.linalg.norm(metric.normals, axis=1)) <= minimum_sj:
        return None  # The two fixed base edges already bound the scaled Jacobian.
    count = len(metric.bases)+len(metric.tets)
    floors = np.r_[np.full(count, minimum_sj), np.full(len(metric.tets), minimum_tet_sicn)]
    scales = np.where(floors > 0, floors, 1.)
    lower, upper = normalized.min(axis=0), normalized.max(axis=0)
    bound = list(zip(lower, upper))+[(None, None)]
    best_value, best_position = -np.inf, None
    cached_position = cached_value = cached_derivative = None

    def evaluate(z):
        nonlocal best_value, best_position, cached_position, cached_value, cached_derivative
        if cached_position is None or not np.array_equal(z[:3], cached_position):
            value, derivative = metric.evaluate(z[:3])
            cached_position = z[:3].copy()
            cached_value = (value-floors)/scales
            cached_derivative = np.column_stack((derivative/scales[:, None], -np.ones(len(value))))
            margin = np.min(cached_value)
            if margin > best_value:
                best_value, best_position = margin, cached_position.copy()
        return cached_value-z[3], cached_derivative

    constraints = {'type': 'ineq', 'fun': lambda z: evaluate(z)[0], 'jac': lambda z: evaluate(z)[1]}
    objective_gradient = np.array([0., 0., 0., -1.])
    # Interior clearance and vertex centroid are two geometry-derived starts.
    for start in (np.zeros(3), normalized.mean(axis=0)):
        initial = np.r_[start, np.min((metric.evaluate(start)[0]-floors)/scales)]
        result = minimize(lambda z: -z[3], initial, jac=lambda z: objective_gradient,
                          bounds=bound, constraints=constraints, method='SLSQP',
                          options={'maxiter': 45, 'ftol': 1e-9})
        evaluate(result.x)
        if best_value > 0:
            return origin+width*best_position
    return None


def replay(star_file, minimum_sj=.025, minimum_tet_sicn=.08):
    import json
    from pathlib import Path
    from caelab_prep.adapters.field_hex_transition import _TET_REFERENCE_INVERSE, _meets_corner_floors
    summaries = {}
    for name, group in json.loads(Path(star_file).read_text()).items():
        results = []
        for star in group['stars']:
            nodes = np.asarray(star['nodes'])
            cells = {int(family): rows for family, rows in star['cells'].items()}
            origin = nodes[8]
            width = np.ptp(nodes[:8], axis=0).max()
            metric = _StarMetrics((nodes[:8]-origin)/width, cells, _TET_REFERENCE_INVERSE)
            assert not _meets_corner_floors(nodes, cells, minimum_sj, minimum_tet_sicn)
            before, derivative = metric.evaluate(np.zeros(3))
            count = len(metric.tets)
            h = 1e-7
            differences = np.column_stack([(metric.evaluate(direction*h)[0]-metric.evaluate(-direction*h)[0])/(2*h)
                                           for direction in np.eye(3)])
            result = quality_star_apex(nodes, cells, minimum_sj, minimum_tet_sicn, _TET_REFERENCE_INVERSE)
            entry = dict(before_sj=float(before[:-count].min()), before_tet_sicn=float(before[-count:].min()),
                         maximum_derivative_error=float(np.max(abs(derivative-differences))), accepted=result is not None)
            if result is not None:
                after, _ = metric.evaluate((result-origin)/width)
                nodes[8] = result
                assert _meets_corner_floors(nodes, cells, minimum_sj, minimum_tet_sicn)
                entry.update(after_sj=float(after[:-count].min()), after_tet_sicn=float(after[-count:].min()))
            results.append(entry)
        summaries[name] = results
    return summaries


def full_cad(cad_path, size):
    """Run the isolated experiment with the production Gmsh geometry, MSH and reopen checks."""
    import os
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from unittest.mock import patch
    from caelab_prep.adapters import field_hex_transition as transition, field_hex_worker as worker
    from caelab_prep.adapters.msh_worker import read_msh
    from caelab_prep.application.field_hex import verify_field_export
    source = Path(cad_path).resolve()
    standard = transition._partition
    attempts = []

    def evaluate_partition(points, splits, scale):
        nodes, cells = standard(points, splits, scale)
        if scale == 0 and not transition._meets_corner_floors(nodes, cells, .025, .08):
            apex = quality_star_apex(nodes, cells, .025, .08, transition._TET_REFERENCE_INVERSE)
            if apex is not None:
                nodes[8] = apex
                if transition._meets_corner_floors(nodes, cells, .025, .08):
                    attempts[-1]['local_rescues'] += 1
        return nodes, cells

    conform = worker.conform_cells

    def inspect_native(coordinates, cells, new_node, **quality):
        import gmsh
        from caelab_prep.adapters.gmsh_quality import _corner_jacobians, FAMILIES
        mesh = gmsh.model.mesh
        for family, name in ((4, 'tet'), (3, 'cad_quad')):
            tags, flat = mesh.getElementsByType(family)
            if not len(tags):
                continue
            nodes = np.asarray([coordinates[n] for n in flat]).reshape(-1, 4, 3)
            sj = _corner_jacobians(nodes, FAMILIES[family][1])
            sicn = np.asarray(mesh.getElementQualities(tags, 'minSICN'))
            sdk_sj = np.asarray(mesh.getElementQualities(tags, 'minSJ'))
            determinant = np.asarray(mesh.getElementQualities(tags, 'minDetJac'))
            attempts[-1]['original_'+name] = dict(count=len(sj), min_sj=float(sj.min()), min_sicn=float(sicn.min()),
                  nonpositive=int(np.count_nonzero((sj <= 0)|(sicn <= 0)|(sdk_sj <= 0)|(determinant <= 0))))
        return conform(coordinates, cells, new_node, **quality)

    build = worker._build

    def measure_attempt(gmsh, source, folder, settings, size):
        attempts.append({'size': size, 'local_rescues': 0})
        return build(gmsh, source, folder, settings, size)

    original_directory = Path.cwd()
    with TemporaryDirectory(prefix='field-star-study-') as temporary:
        folder = Path(temporary)
        try:
            os.chdir(folder)
            with (patch.object(transition, '_partition', evaluate_partition), patch.object(worker, '_build', measure_attempt),
                  patch.object(worker, 'conform_cells', inspect_native)):
                report = worker.run(source, folder, {'mesh_size':size, 'min_scaled_jacobian':.025,
                                    'min_tet_sicn':.08, 'relative_volume_tolerance':.03})
            verify_field_export(read_msh(folder/'mesh.msh'), report)
            return dict(accepted=True, attempts=attempts, sdk_reopened=report['sdk_reopen_verified'],
                        quality=report['quality'], cad_volume=report['cad_volume'], mesh_volume=report['mesh_volume'])
        except (ValueError, RuntimeError) as error:
            return dict(accepted=False, attempts=attempts, reason=str(error))
        finally:
            os.chdir(original_directory)


if __name__ == '__main__':
    import argparse
    import json
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'src'))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stars', nargs='?', type=Path)
    parser.add_argument('--cad', type=Path)
    parser.add_argument('--size', type=float)
    args = parser.parse_args()
    if args.cad and args.size and not args.stars:
        result = full_cad(args.cad, args.size)
    elif args.stars and not args.cad:
        result = replay(args.stars)
    else:
        parser.error('Supply the saved stars JSON or --cad and --size.')
    print(json.dumps(result, indent=2, allow_nan=False))
