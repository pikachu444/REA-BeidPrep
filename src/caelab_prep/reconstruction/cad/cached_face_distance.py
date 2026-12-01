"""Reusable native projections on actual trimmed faces, with exact edge minima.

OCCT's surface projector can be initialized once for many points. A surface
projection alone is insufficient: all original trim edges and their endpoints
also compete for the minimum, and projected UVs are classified against holes.
"""
from __future__ import annotations

import numpy as np


class CachedFaceDistance:
    native_boundary_fallback = True

    def __init__(self, faces):
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.BRepTools import breptools
        from OCC.Core.BRepBndLib import brepbndlib
        from OCC.Core.Bnd import Bnd_Box
        from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf, GeomAPI_ProjectPointOnCurve
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_EDGE
        from OCC.Core.TopoDS import topods
        self.faces = tuple(faces)
        self.records = []
        self.last = 0
        from .face_groups import FaceGroupProjector
        self.native = FaceGroupProjector(self.faces)
        self.margin = 1e-7
        for face in self.faces:
            surface = BRep_Tool.Surface(face)
            query = GeomAPI_ProjectPointOnSurf()
            query.Init(surface, *breptools.UVBounds(face), 1e-9)
            edges = []
            explorer = TopExp_Explorer(face, TopAbs_EDGE)
            while explorer.More():
                edge = topods.Edge(explorer.Current())
                explorer.Next()
                self.margin = max(self.margin, BRep_Tool.Tolerance(edge), BRep_Tool.Tolerance(face))
                curve, first, last = BRep_Tool.Curve(edge)
                if curve is None:
                    # Degenerate/unsupported edge representations need the
                    # general native fallback, not omission from the boundary.
                    from .face_groups import FaceGroupProjector
                    self.fallback = FaceGroupProjector(self.faces)
                    return
                projector = GeomAPI_ProjectPointOnCurve()
                projector.Init(curve, first, last)
                box = Bnd_Box()
                brepbndlib.Add(edge, box, False)
                edges.append((projector, curve.Value(first), curve.Value(last), box.Get()))
            box = Bnd_Box()
            brepbndlib.Add(face, box, False)
            self.records.append((face, query, edges, box.Get()))
        if not self.records:
            raise ValueError('At least one original face is required')
        self.fallback = None

    @staticmethod
    def lower_bound(point, bounds):
        return sum(max(low-value, 0., value-high)**2
                   for value, low, high in zip(point, bounds[:3], bounds[3:]))

    def __call__(self, xyz):
        from OCC.Core.gp import gp_Pnt, gp_Pnt2d
        from OCC.Core.BRepClass import BRepClass_FaceClassifier
        from OCC.Core.TopAbs import TopAbs_IN, TopAbs_ON
        if self.fallback is not None:
            return self.fallback(xyz)
        xyz = np.asarray(xyz, dtype=float)
        if xyz.shape != (3,) or not np.isfinite(xyz).all():
            raise ValueError('A finite XYZ point is required')
        point = gp_Pnt(*map(float, xyz))
        nearest, best = None, float('inf')
        boundary_best = float('inf')
        unresolved_bounds = []
        bounds = [self.lower_bound(xyz, record[3]) for record in self.records]
        order = [self.last]+[i for i in np.argsort(bounds) if i != self.last]
        for index in order:
            if bounds[index] > best:
                continue
            face, query, edges, _ = self.records[index]
            query.Perform(point)
            if query.NbPoints() == 0:
                unresolved_bounds.append(bounds[index])
            for i in range(1, query.NbPoints()+1):
                candidate = query.Point(i)
                distance = point.SquareDistance(candidate)
                if distance >= best:
                    continue
                u, v = query.Parameters(i)
                if BRepClass_FaceClassifier(face, gp_Pnt2d(u, v), 1e-9).State() in (TopAbs_IN, TopAbs_ON):
                    nearest, best, self.last = candidate, distance, index
            for curve, first, last, box in edges:
                if self.lower_bound(xyz, box) > (np.sqrt(best)+self.margin)**2:
                    continue
                for candidate in (first, last):
                    distance = point.SquareDistance(candidate)
                    boundary_best = min(boundary_best, distance)
                    if distance < best:
                        nearest, best, self.last = candidate, distance, index
                curve.Perform(point)
                if curve.NbPoints():
                    candidate = curve.NearestPoint()
                    distance = point.SquareDistance(candidate)
                    boundary_best = min(boundary_best, distance)
                    if distance < best:
                        nearest, best, self.last = candidate, distance, index
        if nearest is None:
            raise ValueError('The original face group has no valid projection')
        if not self.native_boundary_fallback and any(lower < best for lower in unresolved_bounds):
            raise ValueError('Unresolved surface projection could improve the boundary distance')
        # Imported trims may disagree with the 3D edge by their stored native
        # tolerance. Preserve BRepExtrema's boundary treatment in that band.
        if self.native_boundary_fallback and (np.sqrt(boundary_best)-np.sqrt(best) <= self.margin
                or any(lower <= best for lower in unresolved_bounds)):
            return self.native(xyz)
        return np.asarray(nearest.Coord())
