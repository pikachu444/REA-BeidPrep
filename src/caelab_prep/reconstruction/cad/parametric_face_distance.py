"""Distances to original surfaces bounded by their own parametric trim curves.

An imported edge's stored 3D curve can differ from its pcurve on a surface by
the native edge tolerance. Mixing that curve with interior surface projections
can make a computed distance jump at the edge-to-face transition. Here both
interior and boundary candidates lie on the same unchanged original surface.
"""
import numpy as np

from .cached_face_distance import CachedFaceDistance


class SurfaceProjectionCandidates:
    """Union Grad's local extrema and Tree's alternative nearest candidate."""
    def __init__(self, surface, bounds):
        from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
        from OCC.Core.Extrema import Extrema_ExtAlgo_Grad, Extrema_ExtAlgo_Tree
        self.surface, self.bounds = surface, tuple(bounds)
        self.extra = []
        self.queries = []
        for algorithm in (Extrema_ExtAlgo_Grad, Extrema_ExtAlgo_Tree):
            query = GeomAPI_ProjectPointOnSurf()
            query.Init(surface, *bounds, 1e-10, algorithm)
            self.queries.append(query)

    def Perform(self, point):
        self.extra = []
        for query in self.queries:
            query.Perform(point)
        if not any(query.NbPoints() for query in self.queries):
            self._bounded_search(point)

    def _bounded_search(self, point):
        """Search the UV rectangle explicitly when neither kernel finds a foot."""
        from scipy.optimize import minimize
        from OCC.Core.gp import gp_Pnt, gp_Vec
        u0, u1, v0, v1 = self.bounds
        lo, scale = np.array((u0, v0)), np.array((u1-u0, v1-v0))
        target = np.array(point.Coord())
        def objective(st):
            uv = lo+scale*st
            p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
            self.surface.D1(float(uv[0]), float(uv[1]), p, du, dv)
            delta = np.array(p.Coord())-target
            return float(delta @ delta), 2*scale*np.array((delta @ du.Coord(), delta @ dv.Coord()))
        for s in (0., .5, 1.):
            for t in (0., .5, 1.):
                fit = minimize(objective, (s, t), jac=True, bounds=((0., 1.), (0., 1.)),
                               method='L-BFGS-B', options=dict(ftol=1e-15, gtol=1e-11, maxiter=300, maxls=40))
                if fit.success and np.isfinite(fit.fun):
                    uv = lo+scale*fit.x
                    self.extra.append((tuple(uv), self.surface.Value(float(uv[0]), float(uv[1]))))
        if not self.extra:
            raise ValueError('Neither native nor bounded UV surface projection converged')

    def NbPoints(self):
        return sum(query.NbPoints() for query in self.queries)+len(self.extra)

    def _select(self, index):
        for query in self.queries:
            if index <= query.NbPoints():
                return query, index
            index -= query.NbPoints()
        if 1 <= index <= len(self.extra):
            return None, index-1
        raise IndexError('Surface projection candidate index out of range')

    def Point(self, index):
        query, local = self._select(index)
        return self.extra[local][1] if query is None else query.Point(local)

    def Parameters(self, index):
        query, local = self._select(index)
        return self.extra[local][0] if query is None else query.Parameters(local)


class ParametricBoundaryProjector:
    def __init__(self, edge, face):
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
        from OCC.Core.Extrema import Extrema_ExtPC
        from OCC.Core.GeomAbs import GeomAbs_Line, GeomAbs_Circle
        self.curve = BRepAdaptor_Curve(edge, face)
        self.constant = bool(BRep_Tool.Degenerated(edge))
        self.linear = self.curve.GetType() == GeomAbs_Line
        self.circle = self.curve.Circle() if self.curve.GetType() == GeomAbs_Circle else None
        if self.linear:
            self.line_start = np.array(self.curve.Value(self.curve.FirstParameter()).Coord())
            self.line_delta = np.array(self.curve.Value(self.curve.LastParameter()).Coord())-self.line_start
        self.no_interior = False
        self.query = Extrema_ExtPC()
        if not self.constant and not self.linear:
            self.query.Initialize(self.curve, self.curve.FirstParameter(), self.curve.LastParameter(), 1e-12)

    def Perform(self, point):
        self.no_interior = False
        if self.linear:
            from OCC.Core.gp import gp_Pnt
            denominator = float(self.line_delta @ self.line_delta)
            factor = float((np.array(point.Coord())-self.line_start) @ self.line_delta)/denominator if denominator else 0.
            self.line_point = gp_Pnt(*(self.line_start+np.clip(factor, 0., 1.)*self.line_delta))
            return
        if not self.constant:
            self.query.Perform(point)
            if not self.query.IsDone():
                if self.circle is not None:
                    delta = np.array(point.Coord())-self.circle.Location().Coord()
                    axis = np.array(self.circle.Axis().Direction().Coord())
                    radial = delta-float(delta @ axis)*axis
                    if np.linalg.norm(radial) <= 1e-14*max(1., self.circle.Radius(), np.linalg.norm(delta)):
                        # Every point of a circle is equally far from an
                        # axial query; an isolated stationary root need not exist.
                        self.no_interior = True
                        return
                # A bounded line whose perpendicular foot is outside the
                # interval has no interior extremum. Its two endpoints are
                # already evaluated by CachedFaceDistance.
                if self.linear:
                    self.no_interior = True
                else:
                    raise ValueError('Projection on an original parametric boundary failed')

    def NbPoints(self):
        if self.linear:
            return 1
        return 0 if self.constant or self.no_interior else self.query.NbExt()

    def NearestPoint(self):
        if self.linear:
            return self.line_point
        index = min(range(1, self.query.NbExt()+1), key=self.query.SquareDistance)
        return self.query.Point(index).Value()


class ParametricFaceDistance(CachedFaceDistance):
    """Keep original pcurve bounds, holes and surface coordinates unchanged.

    This is an explicit distance representation; it is not a claim that a
    tolerance-inconsistent imported edge's separate 3D curve is identical.
    """
    native_boundary_fallback = False

    def __init__(self, faces):
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.BRepTools import breptools
        from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
        from OCC.Core.Bnd import Bnd_Box
        from OCC.Core.BndLib import BndLib_AddSurface
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_EDGE
        from OCC.Core.TopoDS import topods
        self.faces = tuple(faces)
        self.records = []
        self.last = 0
        self.margin = 1e-9
        self.fallback = None
        for face in self.faces:
            surface = BRep_Tool.Surface(face)
            query = SurfaceProjectionCandidates(surface, breptools.UVBounds(face))
            # Bound the original surface over the whole trim UV rectangle,
            # not just the potentially inconsistent imported 3D edge curves.
            box = Bnd_Box()
            BndLib_AddSurface.Add(BRepAdaptor_Surface(face, True), 1e-9, box)
            bounds = box.Get()
            edges = []
            explorer = TopExp_Explorer(face, TopAbs_EDGE)
            while explorer.More():
                edge = topods.Edge(explorer.Current())
                explorer.Next()
                projector = ParametricBoundaryProjector(edge, face)
                curve = projector.curve
                edges.append((projector, curve.Value(curve.FirstParameter()),
                              curve.Value(curve.LastParameter()), bounds))
            self.records.append((face, query, edges, bounds))
        if not self.records:
            raise ValueError('At least one original face is required')
