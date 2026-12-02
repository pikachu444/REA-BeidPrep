"""Reuse interior clearance balls without changing original CAD tolerances."""
from itertools import product
import math

import numpy as np


class InteriorBallClassifier:
    """A ball around an interior point cannot exit without crossing a skin.

    A new ball uses half the measured clearance to *all* original faces,
    reduced by four times the largest stored vertex/edge/face tolerance. Only native
    IN points are cached. ON/OUT/unknown results retain the original query.
    This wrapper does not replace the fallback's treatment of CAD ambiguity.
    The original solid must remain unchanged for this wrapper's lifetime.
    """

    def __init__(self, solid, fallback):
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.Bnd import Bnd_Box
        from OCC.Core.BRepBndLib import brepbndlib
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_EDGE, TopAbs_VERTEX
        from OCC.Core.TopoDS import topods
        from .midsurface import _faces
        from .face_groups import FaceGroupProjector
        self.fallback = fallback
        faces = _faces(solid)
        self.skin = FaceGroupProjector(faces)
        margin = max(BRep_Tool.Tolerance(face) for face in faces)
        edges = TopExp_Explorer(solid, TopAbs_EDGE)
        while edges.More():
            margin = max(margin, BRep_Tool.Tolerance(topods.Edge(edges.Current())))
            edges.Next()
        vertices = TopExp_Explorer(solid, TopAbs_VERTEX)
        while vertices.More():
            margin = max(margin, BRep_Tool.Tolerance(topods.Vertex(vertices.Current())))
            vertices.Next()
        self.margin = 4*max(margin, 1e-7)
        box = Bnd_Box()
        brepbndlib.Add(solid, box)
        bounds = box.Get()
        self.cell_size = float(np.linalg.norm(np.array(bounds[3:])-bounds[:3]))/128
        if not math.isfinite(self.cell_size) or self.cell_size <= 0:
            raise ValueError('Interior clearance requires a bounded original solid')
        self.balls = {}
        self.hits = self.misses = 0
        self.offsets = tuple(product((-1, 0, 1), repeat=3))

    def Perform(self, point, tolerance):
        from OCC.Core.TopAbs import TopAbs_IN
        xyz = np.asarray(point.Coord())
        cell = tuple(np.floor(xyz/self.cell_size).astype(int))
        for offset in self.offsets:
            key = tuple(a+b for a, b in zip(cell, offset))
            for centre, radius in self.balls.get(key, ()):
                delta = xyz-centre
                if radius > tolerance and float(delta @ delta) < radius*radius:
                    self.state = TopAbs_IN
                    self.hits += 1
                    return
        self.fallback.Perform(point, tolerance)
        self.state = self.fallback.State()
        self.misses += 1
        if self.state == TopAbs_IN:
            clearance = float(np.linalg.norm(xyz-self.skin(xyz)))
            radius = min(self.cell_size, .5*(clearance-self.margin))
            if radius > max(tolerance, 1e-7):
                self.balls.setdefault(cell, []).append((xyz.copy(), radius))

    def State(self):
        return self.state
