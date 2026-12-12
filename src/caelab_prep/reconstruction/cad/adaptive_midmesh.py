"""Conforming, error-adaptive triangulation of an explicitly selected medial sheet.

The point oracle supplies original-CAD normal roots; the error oracle measures
the *linear element*, not just its vertices. No spline is imposed across a
closest-face transition. Refinement splits each marked edge in both neighbours.
This is a direct midmesh, not a replacement BREP or an automatic wall selector.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np


@dataclass
class MidmeshResult:
    parameters: np.ndarray
    points: np.ndarray
    triangles: np.ndarray
    thickness: np.ndarray
    errors: np.ndarray
    converged: bool
    history: list[dict]


class AdaptiveMidmesh:
    """Adaptive P1 elements over one regular, simply connected source chart.

    ``point(u,v)`` returns (XYZ, local thickness); ``error(XYZ)`` returns an
    absolute error in model units (infinity for an out-of-solid point). The
    three edge midpoints, centroid, and three interior quarter points are
    audited. These are finite checks, not a global error bound. ``check`` may
    raise on cancellation or an external deadline.
    """

    weights = np.asarray(((1/3, 1/3, 1/3), (.5, .25, .25),
                          (.25, .5, .25), (.25, .25, .5)))

    def __init__(self, point, error, *, tolerance=1e-4, check=None):
        if not math.isfinite(tolerance) or tolerance <= 0:
            raise ValueError('A positive finite midmesh tolerance is required')
        self.point = point
        self.error = error
        self.tolerance = float(tolerance)
        self.check = check or (lambda: None)
        self.uv, self.xyz, self.thickness = [], [], []
        self.vertices = {}
        self.edge_errors = {}
        self.triangle_errors = {}
        self.restored_state = None

    def vertex(self, uv):
        key = tuple(map(float, uv))
        if key not in self.vertices:
            self.check()
            xyz, thickness = self.point(*key)
            xyz = np.asarray(xyz, dtype=float)
            if (xyz.shape != (3,) or not np.isfinite(xyz).all()
                    or not math.isfinite(thickness) or thickness <= 0):
                raise ValueError('The medial oracle returned an invalid point or thickness')
            self.vertices[key] = len(self.uv)
            self.uv.append(np.asarray(key))
            self.xyz.append(xyz)
            self.thickness.append(float(thickness))
        return self.vertices[key]

    @staticmethod
    def edges(triangle):
        a, b, c = triangle
        return tuple(tuple(sorted(edge)) for edge in ((a, b), (b, c), (c, a)))

    def _error(self, xyz):
        self.check()
        value = float(self.error(xyz))
        if math.isnan(value) or value < 0:
            raise ValueError('The error oracle returned an invalid residual')
        return value

    def audit(self, triangle):
        if triangle not in self.triangle_errors:
            points = np.array([self.xyz[i] for i in triangle])
            if np.linalg.norm(np.cross(points[1]-points[0], points[2]-points[0])) <= 1e-15:
                raise ValueError('A medial element has zero area')
            errors = []
            for edge in self.edges(triangle):
                if edge not in self.edge_errors:
                    error = self._error((self.xyz[edge[0]]+self.xyz[edge[1]])/2)
                    coordinates = np.array([self.uv[i] for i in edge])
                    if np.any(np.all(coordinates == 0., axis=0) | np.all(coordinates == 1., axis=0)):
                        for t in (.25, .5, .75):
                            uv = (1-t)*coordinates[0]+t*coordinates[1]
                            expected, _ = self.point(*uv)
                            interpolated = (1-t)*self.xyz[edge[0]]+t*self.xyz[edge[1]]
                            error = max(error, float(np.linalg.norm(expected-interpolated)))
                    self.edge_errors[edge] = error
                errors.append(self.edge_errors[edge])
            errors.extend(self._error(weight @ points) for weight in self.weights)
            self.triangle_errors[triangle] = max(errors)
        return self.triangle_errors[triangle]

    def split_parameter(self, edge, owner):
        """Choose the shared split in source coordinates, once per marked edge."""
        return (self.uv[edge[0]]+self.uv[edge[1]])/2

    def _split(self, triangle, mids):
        a, b, c = triangle
        indices = [mids.get(edge) for edge in self.edges(triangle)]
        count = sum(index is not None for index in indices)
        if count == 0:
            return [triangle]
        if count == 3:
            ab, bc, ca = indices
            return [(a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)]
        # Rotate so the first edge is the split one (one edge) or the first
        # unsplit one (two edges); both templates preserve CCW orientation.
        pivot = next(i for i, index in enumerate(indices) if (index is not None) == (count == 1))
        vertices = (a, b, c)
        a, b, c = vertices[pivot:] + vertices[:pivot]
        ab, bc, ca = indices[pivot:] + indices[:pivot]
        if count == 1:
            return [(a, ab, c), (ab, b, c)]
        # Two admissible diagonals: use the shorter physical one.
        if np.linalg.norm(self.xyz[a]-self.xyz[bc]) <= np.linalg.norm(self.xyz[b]-self.xyz[ca]):
            return [(a, b, bc), (a, bc, ca), (ca, bc, c)]
        return [(a, b, ca), (b, bc, ca), (ca, bc, c)]

    def generate(self, *, divisions=8, max_rounds=20, max_triangles=250000, progress=None,
                 u_parameters=None, v_parameters=None):
        if type(divisions) is not int or divisions < 1:
            raise ValueError('Initial divisions must be a positive integer')
        if type(max_rounds) is not int or max_rounds < 0:
            raise ValueError('The refinement budget must be nonnegative')
        if type(max_triangles) is not int or max_triangles < 2*divisions**2:
            raise ValueError('The element budget must admit the initial mesh')
        axes = []
        for supplied in (u_parameters, v_parameters):
            values = np.linspace(0., 1., divisions+1) if supplied is None else np.asarray(supplied, dtype=float)
            if (values.ndim != 1 or len(values) < 2 or not np.isfinite(values).all()
                    or values[0] != 0. or values[-1] != 1. or np.any(np.diff(values) <= 0)):
                raise ValueError('Initial chart axes must increase strictly from zero to one')
            axes.append(values)
        us, vs = axes
        if 2*(len(us)-1)*(len(vs)-1) > max_triangles:
            raise ValueError('The element budget does not admit the selected initial axes')
        if self.restored_state is None:
            ids = [[self.vertex((u, v)) for v in vs] for u in us]
            triangles = []
            for i in range(len(us)-1):
                for j in range(len(vs)-1):
                    a, b, c, d = ids[i][j], ids[i+1][j], ids[i+1][j+1], ids[i][j+1]
                    triangles.extend(((a, b, c), (a, c, d)))
            history, first_iteration = [], 0
        else:
            triangles = self.restored_state['triangles']
            first_iteration = self.restored_state['iteration']
            history = [record for record in self.restored_state['history'] if record['round'] < first_iteration]
            if len(triangles) > max_triangles or first_iteration > max_rounds:
                raise ValueError('The requested budget is smaller than the saved refinement state')
        self.history = history
        for iteration in range(first_iteration, max_rounds+1):
            # A signal between two attribute assignments must not pair a new
            # iteration number with the previous iteration's triangulation.
            self.checkpoint_state = (iteration, triangles)
            self.current_iteration, self.current_triangles = iteration, triangles
            self.check()
            errors = np.asarray([self.audit(triangle) for triangle in triangles])
            self.current_triangles, self.current_errors = triangles, errors
            bad = errors > self.tolerance
            record = dict(round=iteration, nodes=len(self.xyz), triangles=len(triangles),
                          failed=int(bad.sum()), maximum_error=float(errors.max()))
            history.append(record)
            if progress:
                progress(record)
            if not bad.any() or iteration == max_rounds:
                break
            marked = {}
            for triangle, failed in zip(triangles, bad):
                if not failed:
                    continue
                edges = self.edges(triangle)
                failing = [edge for edge in edges if self.edge_errors[edge] > self.tolerance]
                # A centre-only error is refined in all directions. Otherwise
                # split the bad edges and the longest edge to avoid slivers.
                if failing:
                    marked.update(dict.fromkeys(failing, triangle))
                    if getattr(self, 'preserve_element_shape', True):
                        longest = max(edges, key=lambda edge: np.linalg.norm(self.xyz[edge[0]]-self.xyz[edge[1]]))
                        marked[longest] = triangle
                else:
                    marked.update(dict.fromkeys(edges, triangle))
            counts = [sum(edge in marked for edge in self.edges(triangle)) for triangle in triangles]
            if sum(count+1 for count in counts) > max_triangles:
                record['stop_reason'] = 'element_budget'
                break
            mids = {edge: self.vertex(self.split_parameter(edge, marked[edge])) for edge in sorted(marked)}
            triangles = [child for triangle in triangles for child in self._split(triangle, mids)]
        return MidmeshResult(np.array(self.uv), np.array(self.xyz), np.array(triangles, dtype=np.int64),
                             np.array(self.thickness), errors, not bool(bad.any()), history)


class NativeMedialOracle:
    """Exact trimmed-face distances and original-solid containment for midmesh."""

    def __init__(self, solid, source_face, support_groups, *, point_tolerance=1e-7, check=None, cached_distances=False):
        from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
        from .normal_medial import NormalMedialSolver
        from .trimmed_grid import OriginalTrimGrid
        self.grid = OriginalTrimGrid(source_face)
        self.solver = NormalMedialSolver(solid, source_face, support_groups, point_tolerance, check)
        from .solid_classification import ConfirmedSolidClassifier
        self.solver.classifier = ConfirmedSolidClassifier(solid)
        if cached_distances:
            from .cached_face_distance import CachedFaceDistance
            self.solver.projectors = tuple(CachedFaceDistance(group) for group in self.solver.groups)
        self.classifier = ConfirmedSolidClassifier(solid)
        self.cache = {}

    def point(self, u, v):
        key = float(u), float(v)
        if key not in self.cache:
            try:
                self.cache[key] = self.solver(*self.grid(*key))
            except ValueError as exc:
                raise ValueError(f'Medial point at source chart {key}: {exc}') from exc
        return self.cache[key]

    def error(self, xyz):
        from OCC.Core.gp import gp_Pnt
        from OCC.Core.TopAbs import TopAbs_IN, TopAbs_ON
        self.classifier.Perform(gp_Pnt(*map(float, xyz)), 1e-7)
        if self.classifier.State() not in (TopAbs_IN, TopAbs_ON):
            return float('inf')
        distances = [np.linalg.norm(xyz-projector(xyz)) for projector in self.solver.projectors]
        return float(abs(distances[0]-distances[1]))

    def gradient(self, xyz):
        offsets = [xyz-projector(xyz) for projector in self.solver.projectors]
        distances = np.linalg.norm(offsets, axis=1)
        if min(distances) <= 1e-10:
            raise ValueError('A medial normal is undefined at a zero-thickness contact')
        return offsets[0]/distances[0]-offsets[1]/distances[1]
