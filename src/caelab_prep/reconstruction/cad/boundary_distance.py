"""Optional native distance candidates on original face-bound pcurves.

Imported BREP edge curves can differ from their surface-bound representation
within the edge tolerance. Native point/face distance accepts an interior
surface extremum and otherwise uses the separate 3D edge. Including the
original pcurve evaluated on its original surface supplies the omitted trim
boundary without repairing either representation or filling a hole.

This is a separate metric from FaceGroupProjector. Its results must never be
loaded from a native-only point checkpoint under the old fingerprint.

Current support limitation: every nonanalytic pcurve must complete its native
curve-on-surface extrema query. A degenerate sphere pole currently causes an
explicit query error. A Degenerated flag alone is not used to discard a pcurve
or replace it by a vertex; imported representations may disagree within their
stored tolerance. General degenerate-curve support remains unfinished.
"""
from __future__ import annotations

import math
import numpy as np

DISTANCE_METHOD = 'native_plus_parametric_boundaries'


class FaceBoundaryProjector:
    """Minimum over native candidates and each original face's trim boundary.

    Extrema_ExtPC works on the native curve-on-surface adaptor; there is no
    sampled polygon, fitted curve, or substituted support surface. Original
    3D edge candidates remain eligible. The original face wires, including
    holes and both oriented seam occurrences, define the extra candidates.
    The class is opt-in and does not alter default extraction or input CAD.
    """

    def __init__(self, faces):
        from OCC.Core.Adaptor3d import Adaptor3d_CurveOnSurface
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
        from OCC.Core.Extrema import Extrema_ExtPC
        from OCC.Core.Geom2dAdaptor import Geom2dAdaptor_Curve
        from OCC.Core.TopAbs import TopAbs_EDGE
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopoDS import topods
        from .face_groups import FaceGroupProjector

        self.faces = tuple(faces)
        free_flags = [face.Free() for face in self.faces]
        try:
            self.native = FaceGroupProjector(self.faces)
        finally:
            # Adding a standalone face to a native compound clears its Free
            # ownership flag. Restore that bookkeeping on the original faces.
            for face, free in zip(self.faces, free_flags):
                face.Free(free)
        self.boundaries = []
        self.last_candidate = None
        for face_index, face in enumerate(self.faces):
            surface = BRepAdaptor_Surface(face, False)
            iterator = TopExp_Explorer(face, TopAbs_EDGE)
            occurrence = 0
            while iterator.More():
                edge = topods.Edge(iterator.Current())
                iterator.Next()
                pcurve, first, last = BRep_Tool.CurveOnSurface(edge, face)
                if pcurve is None or not all(map(math.isfinite, (first, last))) or first >= last:
                    raise ValueError('An original face boundary needs a bounded native pcurve')
                curve2d = Geom2dAdaptor_Curve(pcurve, first, last)
                curve3d = Adaptor3d_CurveOnSurface(curve2d, surface)
                extrema = Extrema_ExtPC()
                extrema.Initialize(curve3d, first, last, 1e-10)
                # Keep all native adaptor owners alive with the reusable query.
                self.boundaries.append((face_index, occurrence, face, surface,
                    pcurve, curve2d, curve3d, extrema, first, last))
                occurrence += 1

    def __call__(self, point):
        from OCC.Core.BRepClass import BRepClass_FaceClassifier
        from OCC.Core.ElCLib import elclib
        from OCC.Core.GeomAbs import GeomAbs_Line, GeomAbs_Circle
        from OCC.Core.TopAbs import TopAbs_IN, TopAbs_ON
        from OCC.Core.gp import gp_Pnt

        xyz = np.asarray(point, dtype=float)
        result = self.native(xyz)
        query = gp_Pnt(*map(float, xyz))
        best = float(np.dot(xyz-result, xyz-result))
        self.last_candidate = dict(kind='native', squared_distance=best)
        for face_index, occurrence, face, surface, pcurve, curve2d, curve3d, extrema, first, last in self.boundaries:
            parameters = [first, last]
            kind = curve3d.GetType()
            if kind == GeomAbs_Line:
                # Extrema_ExtPC reports not-done when the unconstrained line
                # foot is outside a segment. Its exact bounded minimum is the
                # clamped parameter, not a numerical search failure.
                parameters.append(max(first, min(last, elclib.Parameter(curve3d.Line(), query))))
            elif kind == GeomAbs_Circle:
                circle = curve3d.Circle()
                offset = xyz-np.asarray(circle.Location().Coord())
                x = float(np.dot(offset, circle.XAxis().Direction().Coord()))
                y = float(np.dot(offset, circle.YAxis().Direction().Coord()))
                if x != 0. or y != 0.:
                    angle = math.atan2(y, x)
                    for turn in range(math.ceil((first-angle)/(2*math.pi)), math.floor((last-angle)/(2*math.pi))+1):
                        parameters.append(angle+turn*2*math.pi)
                # On the circle axis the distance is constant; an endpoint is
                # an exact minimum and the native stationary solver is singular.
            else:
                extrema.Perform(query)
                if not extrema.IsDone():
                    raise ValueError('Native distance to an original face boundary failed')
                parameters.extend(extrema.Point(i).Parameter() for i in range(1, extrema.NbExt()+1))
            for parameter in parameters:
                if not math.isfinite(parameter) or not first <= parameter <= last:
                    raise ValueError('A native boundary extremum left its original parameter range')
                position = curve3d.Value(float(parameter))
                distance = query.SquareDistance(position)
                if distance >= best:
                    continue
                # Membership is checked on the original finite face; this does
                # not admit a projection into a hole or outside a trimmed wire.
                if BRepClass_FaceClassifier(face, pcurve.Value(float(parameter)), 1e-7).State() not in (TopAbs_IN, TopAbs_ON):
                    raise ValueError('An original pcurve candidate lies outside its finite face')
                best = distance
                result = np.asarray(position.Coord(), dtype=float)
                self.last_candidate = dict(kind='parametric_boundary', face_index=face_index,
                    edge_occurrence=occurrence, parameter=float(parameter), squared_distance=best)
        return result


from .normal_medial import NormalMedialSolver


class BoundaryNormalMedialSolver(NormalMedialSolver):
    """Use the explicit union metric with the unchanged original-normal search.

    The inherited first-solid-exit, trimmed-anchor and final-inside checks are
    retained. This class is separately fingerprinted; native-only solved points
    are not valid checkpoints for this metric, even at unchanged coordinates.
    """

    def __init__(self, solid, source_face, support_groups, tolerance=1e-7, check=None):
        super().__init__(solid, source_face, support_groups, tolerance, check)
        self.projectors = tuple(FaceBoundaryProjector(group) for group in self.groups)
