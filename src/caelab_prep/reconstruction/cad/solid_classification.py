"""Confirm negative native solid classifications using unambiguous CAD rays.

A ray through a trim boundary or tangent point is not counted. Two transverse
rays must agree before overriding OUT. This retains exact CAD intersections;
there is no tessellation, displaced query point, or enlarged tolerance.
"""
from __future__ import annotations

import numpy as np


class ConfirmedSolidClassifier:
    directions = ((1., .371, .683), (.233, 1., .619), (.417, .293, 1.),
                  (-.713, 1., .257), (.539, -.817, 1.))

    def __init__(self, solid):
        from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
        from OCC.Core.IntCurvesFace import IntCurvesFace_ShapeIntersector
        from OCC.Core.Bnd import Bnd_Box
        from OCC.Core.BRepBndLib import brepbndlib
        self.native = BRepClass3d_SolidClassifier()
        self.native.Load(solid)
        self.ray = IntCurvesFace_ShapeIntersector()
        self.ray.Load(solid, 1e-7)
        box = Bnd_Box()
        brepbndlib.Add(solid, box, False)
        bounds = box.Get()
        self.length = 2*float(np.linalg.norm(np.array(bounds[3:])-bounds[:3]))
        self.confirmed_inside = 0
        self.ambiguous = 0

    def Perform(self, point, tolerance):
        from OCC.Core.TopAbs import TopAbs_IN, TopAbs_OUT
        from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
        from OCC.Core.gp import gp_Lin, gp_Dir
        from .midsurface import _normal
        self.native.Perform(point, tolerance)
        self.state = self.native.State()
        if self.state != TopAbs_OUT:
            return
        votes = []
        for direction in self.directions:
            vector = np.asarray(direction)/np.linalg.norm(direction)
            try:
                self.ray.Perform(gp_Lin(point, gp_Dir(*vector)), tolerance, self.length)
                if not self.ray.IsDone():
                    continue
                hits = []
                valid = True
                for i in range(1, self.ray.NbPnt()+1):
                    if self.ray.State(i) != TopAbs_IN:
                        valid = False
                        break
                    face = self.ray.Face(i)
                    _, normal = _normal(face, BRepAdaptor_Surface(face), self.ray.UParameter(i), self.ray.VParameter(i))
                    dot = float(np.dot(normal, vector))
                    if abs(dot) < 1e-8:
                        valid = False
                        break
                    hits.append((self.ray.WParameter(i), dot))
                hits.sort()
                if not valid or any(b[0]-a[0] <= tolerance for a, b in zip(hits, hits[1:])):
                    continue
                inside = bool(len(hits) % 2)
                # Oriented crossings must alternate between exiting and
                # entering, ending with an exit into the unbounded region.
                expected = [1 if (len(hits)-i) % 2 else -1 for i in range(len(hits))]
                if any(dot*sign <= 0 for (_, dot), sign in zip(hits, expected)):
                    continue
                votes.append(inside)
            except RuntimeError:
                continue
            if len(votes) >= 2:
                if all(votes):
                    self.state = TopAbs_IN
                    self.confirmed_inside += 1
                elif any(votes):
                    self.ambiguous += 1
                return
        self.ambiguous += 1

    def State(self):
        return self.state
