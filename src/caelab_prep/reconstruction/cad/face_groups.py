"""Opposing connected skin groups and exact finite-group point distances.

These groups retain small transition skins. They are candidates for medial
construction, not a claim of complete extraction or verified wall coverage.
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
import math

import numpy as np


@dataclass(frozen=True)
class FaceGroupPair:
    sides: tuple[tuple[int, ...], tuple[int, ...]]
    sampled_area_overlap: tuple[float, float]
    connected_sides: bool
    bipartite: bool

    @property
    def reciprocal_overlap(self):
        return min(self.sampled_area_overlap)


def validate_support_groups(solid,groups,anchors=()):
    """Apply the same original-face contract to every group-based entry point."""
    from .midsurface import _faces
    groups=tuple(tuple(group) for group in groups)
    if len(groups)!=2 or not all(groups):raise ValueError('Medial fitting requires two nonempty support groups')
    originals=_faces(solid)
    if any(not any(face.IsSame(original) for original in originals) for group in groups for face in group):
        raise ValueError('Medial support groups must consist of original solid faces')
    if any(not any(anchor.IsSame(face) for face in group) for anchor,group in zip(anchors,groups)):
        raise ValueError('The fitting anchors must belong to their corresponding support groups')
    if any(left.IsSame(right) for left in groups[0] for right in groups[1]):
        raise ValueError('Opposing support groups must not share an original face')
    return groups


def opposing_face_groups(skins, edge_owners, thickness_to_width=.8):
    """Group measured opposing rays without discarding short transition faces.

    Normal opposition and first-hit distances are already checked by the ray
    sampler. A short fragment may use the width of its opposite skin; a long
    ray through an end cap may not. Original adjacency is checked separately
    on each side, and odd pairing cycles are returned as unresolved evidence.
    """
    neighbours = defaultdict(set)
    for attached in edge_owners:
        for index in attached:
            neighbours[index].update(attached - {index})
    paired = defaultdict(set)
    for skin in skins:
        for target, distance, *_ in skin.hits:
            if target in neighbours[skin.index]:
                continue
            if distance > thickness_to_width*max(skin.width, skins[target].width):
                continue
            paired[skin.index].add(target)
            paired[target].add(skin.index)
    seen = set()
    groups = []
    for seed in sorted(paired):
        if seed in seen:
            continue
        colors = {seed: 0}
        queue = deque([seed])
        bipartite = True
        while queue:
            index = queue.popleft()
            for target in sorted(paired[index]):
                if target not in colors:
                    colors[target] = 1-colors[index]
                    queue.append(target)
                elif colors[target] == colors[index]:
                    bipartite = False
        seen.update(colors)
        sides = tuple(tuple(sorted(index for index, color in colors.items() if color == side)) for side in (0, 1))
        def connected(indices):
            if not indices:
                return False
            reached = {indices[0]}
            pending = [indices[0]]
            allowed = set(indices)
            while pending:
                additions = (neighbours[pending.pop()] & allowed)-reached
                reached.update(additions)
                pending.extend(additions)
            return reached == allowed
        def overlap(side, opposite):
            total = math.fsum(skins[index].area for index in side)
            measured = 0.
            for index in side:
                skin = skins[index]
                if skin.sample_area_measure > 0:
                    fraction = math.fsum(skin.hit_area_measure.get(target, 0.) for target in opposite)/skin.sample_area_measure
                    measured += skin.area*fraction
            return measured/total if total > 0 else 0.
        groups.append(FaceGroupPair(sides, (overlap(sides[0], sides[1]), overlap(sides[1], sides[0])),
                                   all(connected(side) for side in sides), bipartite))
    return groups


class FaceGroupProjector:
    """Closest point on the actual trimmed native faces, holes and boundaries.

    The native target is initialized once. Every query computes an exact CAD
    distance, not a nearest tessellation node or an untrimmed support minimum.
    This class changes neither input faces nor their tolerances.
    """
    def __init__(self, faces):
        from OCC.Core.BRep import BRep_Builder
        from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
        from OCC.Core.TopoDS import TopoDS_Compound
        from OCC.Core.TopAbs import TopAbs_FACE
        self.faces = tuple(faces)
        if not self.faces or any(face.IsNull() or face.ShapeType() != TopAbs_FACE for face in self.faces):
            raise ValueError('A distance group requires nonempty CAD faces')
        self.shape = TopoDS_Compound()
        builder = BRep_Builder()
        builder.MakeCompound(self.shape)
        for face in self.faces:
            builder.Add(self.shape, face)
        self.query = BRepExtrema_DistShapeShape()
        self.query.LoadS2(self.shape)
        self.query.SetDeflection(1e-9)
        self.query.SetMultiThread(False)

    def __call__(self, point):
        from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCC.Core.gp import gp_Pnt
        point = np.asarray(point, dtype=float)
        if point.shape != (3,) or not np.isfinite(point).all():
            raise ValueError('A distance query requires one finite XYZ point')
        self.query.LoadS1(BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, point))).Vertex())
        self.query.Perform()
        if not self.query.IsDone() or not self.query.NbSolution():
            raise ValueError('Finite face-group distance failed')
        result = self.query.PointOnShape2(1)
        return np.array(result.Coord(), dtype=float)
