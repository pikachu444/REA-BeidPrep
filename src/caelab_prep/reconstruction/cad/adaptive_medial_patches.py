"""C0-connected cubic medial patches with local triangular refinement.

Each patch interpolates ten original-CAD roots. Adjacent patches share all four
edge interpolation points, hence the entire cubic edge. No derivative is forced
across a closest-face transition. The tensor-product Bezier representation uses
a collapsed edge to represent the triangular parameter domain exactly.
"""
from __future__ import annotations

import numpy as np

from .adaptive_midmesh import AdaptiveMidmesh


def monomials(bary):
    b, c = np.asarray(bary)[..., 1], np.asarray(bary)[..., 2]
    return np.stack((np.ones_like(b), b, c, b*b, b*c, c*c,
                     b*b*b, b*b*c, b*c*c, c*c*c), axis=-1)


NODES = np.array(((1, 0, 0), (0, 1, 0), (0, 0, 1),
                  (2/3, 1/3, 0), (1/3, 2/3, 0), (0, 2/3, 1/3),
                  (0, 1/3, 2/3), (1/3, 0, 2/3), (2/3, 0, 1/3), (1/3, 1/3, 1/3)))
INVERSE = np.linalg.inv(monomials(NODES))


class CubicMedialPatches(AdaptiveMidmesh):
    # These are CAD approximation patches, not FE elements. Permit narrow
    # patches at a detected edge-to-face layer instead of refining the long
    # direction solely to improve a display triangle's aspect ratio.
    preserve_element_shape = False
    # Interior probes independent of the ten interpolation points, including
    # near-edge probes that find ripples missed by the centroid alone.
    weights = np.asarray([(i/7, j/7, (7-i-j)/7) for i in range(1, 7) for j in range(1, 7-i)])

    def __init__(self, *args, boundary_tolerance=1e-4, **kwargs):
        super().__init__(*args, **kwargs)
        if not np.isfinite(boundary_tolerance) or boundary_tolerance <= 0:
            raise ValueError('A positive boundary tolerance is required')
        self.boundary_tolerance = float(boundary_tolerance)
        self.patches = {}
        self.root_cache = {}
        self.boundary_errors = {}
        self.audit_records = {}

    def root(self, uv):
        key = tuple(map(float, uv))
        if key not in self.root_cache:
            self.check()
            point, _ = self.point(*key)
            self.root_cache[key] = np.asarray(point, dtype=float)
        return self.root_cache[key]

    def patch(self, triangle):
        if triangle not in self.patches:
            uv = np.asarray([self.uv[i] for i in triangle])
            samples = np.array([self.root(np.clip(weight @ uv, 0., 1.)) for weight in NODES])
            self.patches[triangle] = INVERSE @ samples
        return self.patches[triangle]

    def audit(self, triangle):
        if triangle in self.triangle_errors:
            return self.triangle_errors[triangle]
        coefficients = self.patch(triangle)
        uv = np.asarray([self.uv[i] for i in triangle])
        errors = []
        for local, edge in enumerate(self.edges(triangle)):
            if edge not in self.edge_errors:
                weights = []
                for t in (.125, .25, .5, .75, .875):
                    weight = np.zeros(3)
                    weight[local], weight[(local+1) % 3] = 1-t, t
                    weights.append(weight)
                values = monomials(weights) @ coefficients
                residual = max(self._error(point) for point in values)
                end_uv = np.array([self.uv[i] for i in edge])
                boundary = np.any(np.all(end_uv == 0., axis=0) | np.all(end_uv == 1., axis=0))
                if boundary:
                    chord = max(np.linalg.norm(point-self.root(np.clip(weight @ uv, 0., 1.)))
                                for point, weight in zip(values, weights))
                    self.boundary_errors[edge] = float(chord)
                    residual = max(residual, chord*self.tolerance/self.boundary_tolerance)
                self.edge_errors[edge] = residual
            errors.append(self.edge_errors[edge])
        interior = [self._error(point) for point in monomials(self.weights) @ coefficients]
        errors.extend(interior)
        worst = int(np.argmax(interior))
        self.audit_records[triangle] = dict(
            parameters=uv.tolist(), maximum_interior_error=float(interior[worst]),
            interior_worst_parameter=(self.weights[worst] @ uv).tolist(),
            edge_errors=[float(self.edge_errors[edge]) for edge in self.edges(triangle)],
            boundary_chord_errors=[self.boundary_errors.get(edge) for edge in self.edges(triangle)])
        self.triangle_errors[triangle] = max(errors)
        return self.triangle_errors[triangle]

    def coefficients(self, result):
        return np.asarray([self.patch(tuple(triangle)) for triangle in result.triangles])

    def brep(self, result, tolerance=1e-7):
        from OCC.Core.Geom import Geom_BezierSurface
        from OCC.Core.TColgp import TColgp_Array2OfPnt
        from OCC.Core.gp import gp_Pnt
        from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Sewing
        r = np.linspace(0., 1., 4)
        bernstein = np.array([(1-r)**3, 3*r*(1-r)**2, 3*r*r*(1-r), r**3]).T
        inverse = np.linalg.inv(bernstein)
        uv = np.array([[(1-x, x*(1-y), x*y) for y in r] for x in r])
        basis = monomials(uv)
        sewing = BRepBuilderAPI_Sewing(tolerance)
        for coefficients in self.coefficients(result):
            self.check()
            values = basis @ coefficients
            poles = np.einsum('ia,abk,jb->ijk', inverse, values, inverse)
            # Keep the collapsed Bezier edge exactly one point, including
            # floating-point roundoff from the two basis transformations.
            poles[0, :, :] = values[0, 0]
            array = TColgp_Array2OfPnt(1, 4, 1, 4)
            for i in range(4):
                for j in range(4):
                    array.SetValue(i+1, j+1, gp_Pnt(*map(float, poles[i, j])))
            maker = BRepBuilderAPI_MakeFace(Geom_BezierSurface(array), tolerance)
            if not maker.IsDone():
                raise ValueError('A cubic medial patch could not be represented as a native face')
            sewing.Add(maker.Face())
        sewing.Perform()
        return sewing.SewedShape()
