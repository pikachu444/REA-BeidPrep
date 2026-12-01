"""Join existing curved supports without retaining their external extensions.

Only source skins that share original topology on both sides of a wall may
trigger an offset-support extension.  A split fragment is excluded only when
its complete mapped pcurve footprint is separated from its original skin.
Neither a centroid nor a finite set of ownership samples is sufficient.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class ParameterAnchor:
    source_face: object
    source_index: int
    # Normalized fitted coordinates -> original source coordinates.  Offset
    # conversion preserves source UV coordinates and therefore uses None.
    bounds: tuple[float, float, float, float] | None = None


def parameter_footprint(face, bounds=None):
    """Copy all exact pcurve loops to XY, preserving holes and orientation.

    A disconnected or otherwise invalid UV wire is an inconclusive footprint,
    not permission to change the source or increase a sewing tolerance.
    """
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools, BRepTools_WireExplorer
    from OCC.Core.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
        BRepBuilderAPI_MakeWire, BRepBuilderAPI_MakeFace, BRepBuilderAPI_GTransform)
    from OCC.Core.BRepLib import breplib
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.Geom import Geom_Plane
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopAbs import TopAbs_WIRE, TopAbs_FORWARD
    from OCC.Core.TopoDS import topods
    from OCC.Core.gp import gp_Pln, gp_Pnt, gp_Dir, gp_GTrsf, gp_Mat, gp_XYZ

    plane = Geom_Plane(gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)))
    face = topods.Face(face.Oriented(TopAbs_FORWARD))
    outer = breptools.OuterWire(face)
    if outer.IsNull():
        raise ValueError('The source footprint has no outer wire')
    wires = [outer]
    explorer = TopExp_Explorer(face, TopAbs_WIRE)
    while explorer.More():
        wire = topods.Wire(explorer.Current())
        explorer.Next()
        if not wire.IsSame(outer):
            wires.append(wire)
    copied = []
    for wire in wires:
        builder = BRepBuilderAPI_MakeWire()
        explorer = BRepTools_WireExplorer(wire, face)
        while explorer.More():
            edge = explorer.Current()
            explorer.Next()
            curve, first, last = BRep_Tool.CurveOnSurface(edge, face)
            if curve is None or not all(map(math.isfinite, (first, last))):
                raise ValueError('The source footprint lacks a finite pcurve')
            maker = BRepBuilderAPI_MakeEdge(curve, plane, first, last)
            if not maker.IsDone():
                raise ValueError('Cannot construct a planar footprint edge')
            builder.Add(topods.Edge(maker.Edge().Oriented(edge.Orientation())))
            if not builder.IsDone():
                raise ValueError('Source pcurve loop is not connected at native precision')
        if not builder.IsDone():
            raise ValueError('Source pcurve wire has no ordered closed boundary')
        copied.append(builder.Wire())
    maker = BRepBuilderAPI_MakeFace(plane, copied[0], True)
    for wire in copied[1:]:
        maker.Add(wire)
    if not maker.IsDone():
        raise ValueError('Cannot construct the source parameter footprint')
    result = maker.Face()
    breplib.BuildCurves3d(result)
    if not BRepCheck_Analyzer(result).IsValid():
        raise ValueError('Source pcurve footprint is invalid at native precision')
    if bounds is not None:
        u0, u1, v0, v1 = bounds
        if not all(map(math.isfinite, bounds)) or u1 <= u0 or v1 <= v0:
            raise ValueError('A source parameter map needs finite increasing bounds')
        transform = gp_GTrsf(gp_Mat(u1-u0, 0, 0, 0, v1-v0, 0, 0, 0, 1), gp_XYZ(u0, v0, 0))
        result = BRepBuilderAPI_GTransform(result, transform, True).Shape()
        if not BRepCheck_Analyzer(result).IsValid():
            raise ValueError('Affine source footprint is invalid')
    return result


def _maximum_tolerance(shape):
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopAbs import TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE
    from OCC.Core.TopoDS import topods
    result = 0.
    for kind, cast in ((TopAbs_VERTEX, topods.Vertex), (TopAbs_EDGE, topods.Edge), (TopAbs_FACE, topods.Face)):
        explorer = TopExp_Explorer(shape, kind)
        while explorer.More():
            result = max(result, BRep_Tool.Tolerance(cast(explorer.Current())))
            explorer.Next()
    return result


def filter_external_extensions(faces, history, anchors):
    """Return retained faces and evidence for each attempted exclusion.

    ``anchors`` is keyed by the input face index recorded by the imprint
    history.  Only explicitly extended junction participants belong here.
    Any failed/ambiguous footprint is retained.  An entire input face is never
    discarded by this junction operation.
    """
    from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
    records = []
    source_footprints = {}
    discarded = set()
    groups = {}
    for index, face in enumerate(faces):
        owners = {owner for child, owner in history if child.IsSame(face)}
        if len(owners) != 1 or next(iter(owners)) not in anchors:
            continue
        owner = next(iter(owners))
        groups.setdefault(owner, []).append(index)
        anchor = anchors[owner]
        record = {'face': index, 'owner': owner, 'source_face': anchor.source_index,
                  'excluded': False}
        try:
            if anchor.source_index not in source_footprints:
                source_footprints[anchor.source_index] = parameter_footprint(anchor.source_face)
            source = source_footprints[anchor.source_index]
            candidate = parameter_footprint(face, anchor.bounds)
            query = BRepExtrema_DistShapeShape()
            query.LoadS1(source)
            query.LoadS2(candidate)
            query.SetDeflection(1e-9)
            query.Perform()
            if not query.IsDone():
                raise ValueError('Source footprint distance did not complete')
            # This guard is uncertainty in the separate XY construction.  It
            # does not change either the original or output CAD tolerances.
            uncertainty = _maximum_tolerance(source) + _maximum_tolerance(candidate) + 1e-9
            record.update(parameter_distance=query.Value(), parameter_uncertainty=uncertainty)
            if query.Value() > uncertainty:
                discarded.add(index)
                record['excluded'] = True
        except (ValueError, RuntimeError) as exc:
            record['inconclusive'] = str(exc)
        records.append(record)
    for indices in groups.values():
        if all(index in discarded for index in indices):
            discarded.difference_update(indices)
            for record in records:
                if record['face'] in indices:
                    record.update(excluded=False, inconclusive='Cannot discard an entire constructed wall fragment group')
    return [face for index, face in enumerate(faces) if index not in discarded], records


def extend_offset_junctions(faces, walls, anchors, skins, edge_owners, solid, check):
    """Use existing finite offset supports at two-sided adjacent fitted walls.

    Return input-owner indices so callers preserve wall/thickness provenance.
    Failed extensions retain the old face and carry their reason explicitly.
    """
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from .midsurface import _faces
    from .freeform import _trim_medial_surface

    neighbours = {skin.index: set() for skin in skins}
    for attached in edge_owners:
        for index in attached:
            neighbours[index].update(attached - {index})
    fitted = [i for i, wall in enumerate(walls) if wall.kind == 'fitted' and i in anchors and len(wall.members) == 2]
    requested = {}
    for index, wall in enumerate(walls):
        if wall.kind != 'offset' or index not in anchors or len(wall.members) != 2:
            continue
        source = anchors[index].source_index
        opposite = next((value for value in wall.members if value != source), None)
        if opposite is None:
            continue
        for other in fitted:
            target = anchors[other].source_index
            target_opposite = next((value for value in walls[other].members if value != target), None)
            same_sides = target in neighbours[source] and target_opposite in neighbours[opposite]
            crossed_sides = target_opposite in neighbours[source] and target in neighbours[opposite]
            # Wall sources are chosen independently (often the smaller skin),
            # so their anchor faces need not both be the outer or inner side.
            if same_sides or crossed_sides:
                requested.setdefault(index, set()).add(other)
    output = []
    provenance = []
    active = set()
    records = []
    for index, face in enumerate(faces):
        replacements = [face]
        if index in requested:
            check()
            record = {'input_face': index, 'wall_id': walls[index].index,
                      'adjacent_fitted_walls': sorted({walls[i].index for i in requested[index]}),
                      'extended': False}
            try:
                surface = BRep_Tool.Surface(face)
                bounds = surface.Bounds()
                if not all(math.isfinite(value) and abs(value) < 1e50 for value in bounds):
                    raise ValueError('The existing offset support has no finite extension domain')
                extended = _trim_medial_surface(surface, solid)
                replacements = _faces(extended)
                if not replacements or not BRepCheck_Analyzer(extended).IsValid():
                    raise ValueError('The solid-trimmed offset support is empty or invalid')
                active.update((index, *requested[index]))
                record.update(extended=True, support_bounds=list(bounds), faces=len(replacements))
            except (ValueError, RuntimeError) as exc:
                replacements = [face]
                record['reason'] = str(exc)
            records.append(record)
        output.extend(replacements)
        provenance.extend([index] * len(replacements))
    active_anchors = {i: anchors[owner] for i, owner in enumerate(provenance) if owner in active}
    return output, provenance, active_anchors, records
