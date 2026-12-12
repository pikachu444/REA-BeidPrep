"""Recover a missing interior surface minimum between native extrema."""
from .parametric_face_distance import SurfaceProjectionCandidates
from .span_boundary_distance import SpanBoundaryFaceDistance


class GuardedSurfaceCandidates(SurfaceProjectionCandidates):
    """Augment native Grad/Tree candidates without changing any trim test."""

    def __init__(self, surface, bounds):
        from OCC.Core.Extrema import Extrema_GenLocateExtPS
        from OCC.Core.GeomAdaptor import GeomAdaptor_Surface
        super().__init__(surface, bounds)
        self.adaptor = GeomAdaptor_Surface(surface, *bounds)
        self.locator = Extrema_GenLocateExtPS(self.adaptor, 1e-11, 1e-11)

    def Perform(self, point):
        super().Perform(point)
        count = self.NbPoints()
        if count < 2 or self.extra:
            return
        nearest = min(range(1, count+1), key=lambda i: point.SquareDistance(self.Point(i)))
        u, v = self.Parameters(nearest)
        best = point.SquareDistance(self.Point(nearest))
        seed = None
        # A strictly closer point on a segment in UV disproves the native
        # minimum. This finite test is not a certificate of global optimality.
        for i in range(1, count+1):
            if i == nearest:
                continue
            a, b = self.Parameters(i)
            for t in (1/3, .5, 2/3):
                uv = ((1-t)*u+t*a, (1-t)*v+t*b)
                sample = self.surface.Value(*uv)
                value = point.SquareDistance(sample)
                if value < best-1e-12*max(1., best):
                    best, seed = value, uv
        if seed is None:
            return
        self.locator.Perform(point, *seed)
        if self.locator.IsDone() and self.locator.SquareDistance() <= best:
            contact = self.locator.Point()
            self.extra.append((contact.Parameter(), contact.Value()))
        else:
            self._bounded_search(point)


class GuardedSurfaceDistance(SpanBoundaryFaceDistance):
    def __init__(self, faces):
        super().__init__(faces)
        self.records = [(face, GuardedSurfaceCandidates(query.surface, query.bounds), edges, bounds)
                        for face, query, edges, bounds in self.records]
