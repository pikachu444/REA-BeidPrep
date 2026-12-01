"""Explicit conservative recheck of native OUT using original surface rays.

This does not repair a solid, enlarge a tolerance or replace its default CAD
classifier. The opt-in wrapper retains native IN/ON and only promotes an OUT
when three independent finite, strictly interior, transverse surface rays
all have consistent oriented crossings. Ambiguous evidence stays unaccepted.

The first supported domain is a valid bounded solid with one closed oriented
shell. Multiple shells, including enclosed cavities, are deliberately outside
this helper's contract; through-holes in one shell remain holes. Validity and
finite rays are not a global geometric self-intersection proof.
"""
from __future__ import annotations

import math
import numpy as np


CLASSIFICATION_METHOD = 'native_out_with_oriented_support_rays'


class SupportRayClassifier:
    """Keep native classifications unless three exact support rays agree IN."""

    def __init__(self, solid, check=None):
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
        from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
        from OCC.Core.BRepCheck import BRepCheck_Analyzer
        from OCC.Core.BRepBndLib import brepbndlib
        from OCC.Core.Bnd import Bnd_Box
        from OCC.Core.TopAbs import (TopAbs_SOLID, TopAbs_SHELL, TopAbs_EDGE,
                                     TopAbs_FORWARD, TopAbs_REVERSED, TopAbs_OUT)
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopoDS import topods
        from .midsurface import _faces

        if solid.IsNull() or solid.ShapeType() != TopAbs_SOLID or not BRepCheck_Analyzer(solid).IsValid():
            raise ValueError('Support-ray classification requires one valid original solid')
        shells = []
        iterator = TopExp_Explorer(solid, TopAbs_SHELL)
        while iterator.More():
            shells.append(iterator.Current()); iterator.Next()
        if len(shells) != 1 or not shells[0].Closed():
            raise ValueError('Support-ray classification requires one closed shell; cavities and multiple shells are unsupported')
        self.faces = _faces(solid)
        edge_uses = []
        for face in self.faces:
            if face.Orientation() not in (TopAbs_FORWARD, TopAbs_REVERSED):
                raise ValueError('Original shell face orientation is ambiguous')
            iterator = TopExp_Explorer(face, TopAbs_EDGE)
            while iterator.More():
                edge = topods.Edge(iterator.Current()); iterator.Next()
                if BRep_Tool.Degenerated(edge):
                    # A collapsed parametric boundary is not a physical
                    # crossing between two faces. It still participates in
                    # every surface-ray query and strict UV classification.
                    continue
                index = next((i for i, (other, _) in enumerate(edge_uses) if other.IsSame(edge)), None)
                if index is None:
                    edge_uses.append((edge, [edge.Orientation()]))
                else:
                    edge_uses[index][1].append(edge.Orientation())
        if any(len(uses) != 2 or set(uses) != {TopAbs_FORWARD, TopAbs_REVERSED} for _, uses in edge_uses):
            raise ValueError('Original shell edges must have two opposite oriented uses')
        self.native = BRepClass3d_SolidClassifier()
        self.native.Load(solid)
        self.native.PerformInfinitePoint(1e-7)
        if self.native.Rejected() or self.native.State() != TopAbs_OUT:
            raise ValueError('Original solid does not have an unambiguous bounded outward orientation')
        box = Bnd_Box(); brepbndlib.Add(solid, box)
        if box.IsVoid() or box.IsWhole():
            raise ValueError('Original solid requires finite bounds')
        bounds = np.asarray(box.Get(), dtype=float)
        if not np.isfinite(bounds).all():
            raise ValueError('Original solid requires finite bounds')
        self.low, self.high = bounds[:3], bounds[3:]
        self.center = (self.low+self.high)/2
        self.diagonal = float(np.linalg.norm(self.high-self.low))
        if self.diagonal <= 0:
            raise ValueError('Original solid requires nonzero bounds')
        self.adaptors = [BRepAdaptor_Surface(face) for face in self.faces]
        self.check = check or (lambda: None)
        self.state = TopAbs_OUT
        self.last_evidence = None
        self.rechecks = 0
        self.promotions = 0

    def _support_hits(self, face, adaptor, line, length, tolerance):
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.BRepClass import BRepClass_FaceClassifier
        from OCC.Core.BRepTools import breptools
        from OCC.Core.Geom import Geom_Line
        from OCC.Core.GeomAPI import GeomAPI_IntCS
        from OCC.Core.TopAbs import TopAbs_IN, TopAbs_ON, TopAbs_OUT
        from OCC.Core.gp import gp_Pnt2d
        query = GeomAPI_IntCS(Geom_Line(line), BRep_Tool.Surface(face))
        if not query.IsDone() or query.NbSegments():
            raise RuntimeError('Original support intersection is incomplete or coincident')
        u0, u1, v0, v1 = breptools.UVBounds(face)

        def aliases(value, period, low, high):
            if period is None:
                return (value,)
            center = round(((low+high)/2-value)/period)
            return tuple(value+(center+shift)*period for shift in (0, -1, 1))

        hits = []
        for index in range(1, query.NbPoints()+1):
            u, v, parameter = query.Parameters(index)
            if not all(math.isfinite(value) for value in (u, v, parameter)):
                raise RuntimeError('Original support returned nonfinite intersection parameters')
            if parameter < -tolerance or parameter > length+tolerance:
                continue
            us = aliases(u, adaptor.UPeriod() if adaptor.IsUPeriodic() else None, u0, u1)
            vs = aliases(v, adaptor.VPeriod() if adaptor.IsVPeriodic() else None, v0, v1)
            accepted = None
            for a in us:
                for b in vs:
                    state = BRepClass_FaceClassifier(face, gp_Pnt2d(a, b), tolerance).State()
                    if state not in (TopAbs_IN, TopAbs_ON, TopAbs_OUT):
                        # Missing an entry into a through-hole would leave
                        # only an outer exit and invert the ray's conclusion.
                        raise RuntimeError('Original trim classification is unknown')
                    if state in (TopAbs_IN, TopAbs_ON):
                        accepted = (float(parameter), float(a), float(b), state)
                        break
                if accepted is not None:
                    break
            if accepted is not None:
                hits.append(accepted)
        return hits

    def _ray_state(self, position, direction, tolerance):
        from OCC.Core.TopAbs import TopAbs_IN
        from OCC.Core.gp import gp_Pnt, gp_Lin, gp_Dir
        from .midsurface import _normal

        direction = np.asarray(direction, dtype=float)
        direction /= np.linalg.norm(direction)
        line = gp_Lin(gp_Pnt(*map(float, position)), gp_Dir(*map(float, direction)))
        # The endpoint lies beyond the original bounded body for every query,
        # including queries already outside its bounding box.
        length = float(np.linalg.norm(position-self.center)) + 2*self.diagonal
        hits = []
        for index, (face, adaptor) in enumerate(zip(self.faces, self.adaptors)):
            self.check()
            try:
                candidates = self._support_hits(face, adaptor, line, length, tolerance)
            except RuntimeError as exc:
                return dict(state='unresolved', reason='incomplete_support_intersection', face_index=index, detail=str(exc))
            for parameter, u, v, trim_state in candidates:
                if parameter <= tolerance:
                    return dict(state='unresolved', reason='query_on_original_surface', face_index=index)
                if trim_state != TopAbs_IN:
                    return dict(state='unresolved', reason='intersection_on_trim_boundary', face_index=index)
                point, normal = _normal(face, adaptor, u, v)
                residual = float(np.linalg.norm(np.asarray(point.Coord())-(position+parameter*direction)))
                outward = float(np.dot(normal, direction))
                if not math.isfinite(residual) or residual > tolerance:
                    return dict(state='unresolved', reason='surface_ray_residual', face_index=index, residual=residual)
                if not math.isfinite(outward) or abs(outward) <= 1e-7:
                    return dict(state='unresolved', reason='tangent_or_undefined_normal', face_index=index)
                hits.append(dict(parameter=float(parameter), face_index=index, uv=[u, v],
                                 outward_dot_direction=outward, residual=residual))
        hits.sort(key=lambda hit: hit['parameter'])
        if any(right['parameter']-left['parameter'] <= tolerance for left, right in zip(hits[:-1], hits[1:])):
            return dict(state='unresolved', reason='coincident_crossings', hits=hits)
        # Traversal ends outside the bounded solid. Crossings must alternate
        # entry/exit and the final crossing must point outward; parity alone
        # would wrongly accept overlapping or oppositely oriented sheets.
        signs = [hit['outward_dot_direction'] > 0 for hit in hits]
        if signs and (not signs[-1] or any(a == b for a, b in zip(signs[:-1], signs[1:]))):
            return dict(state='unresolved', reason='inconsistent_oriented_crossings', hits=hits)
        return dict(state='inside' if len(hits) % 2 else 'outside', hits=hits)

    def support_evidence(self, point, tolerance):
        position = np.asarray(point.Coord(), dtype=float)
        if not np.isfinite(position).all() or not math.isfinite(tolerance) or tolerance != 1e-7:
            raise ValueError('Support-ray classification uses finite original coordinates and tolerance 1e-7')
        directions = ((1., .3141592653589793, .2718281828459045),
                      (.1618033988749895, 1., .4142135623730951),
                      (.2718281828459045, .5772156649015329, 1.))
        records = [self._ray_state(position, vector, tolerance) for vector in directions]
        states = [record['state'] for record in records]
        agreed = states[0] if len(set(states)) == 1 and states[0] != 'unresolved' else 'unresolved'
        return dict(state=agreed, rays=records)

    def Perform(self, point, tolerance):
        from OCC.Core.TopAbs import TopAbs_IN, TopAbs_ON, TopAbs_OUT, TopAbs_UNKNOWN
        if not math.isfinite(tolerance) or tolerance != 1e-7:
            raise ValueError('Support-ray classification uses tolerance 1e-7')
        position = np.asarray(point.Coord(), dtype=float)
        if not np.isfinite(position).all():
            raise ValueError('Support-ray classification requires finite original coordinates')
        self.check()
        self.native.Perform(point, tolerance)
        self.state = self.native.State()
        self.last_evidence = dict(method='native', state=int(self.state), rejected=bool(self.native.Rejected()))
        if self.state in (TopAbs_IN, TopAbs_ON) and not self.native.Rejected():
            return
        self.state = TopAbs_OUT
        if np.any(position < self.low-tolerance) or np.any(position > self.high+tolerance):
            self.last_evidence['bounded_outside'] = True
            return
        self.rechecks += 1
        evidence = self.support_evidence(point, tolerance)
        self.last_evidence['support_recheck'] = evidence
        if evidence['state'] == 'inside':
            self.state = TopAbs_IN
            self.promotions += 1
        elif evidence['state'] == 'unresolved':
            self.state = TopAbs_UNKNOWN

    def State(self):
        return self.state
