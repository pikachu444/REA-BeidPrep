"""Recover locked CAD edge partitions from exact native face ancestry.

The native interface is identified by shared node IDs and recorded face IDs.
Only the common topological edges of those faces are considered. Public OCCT
point projection then recovers parameters and certifies each original segment.
"""
from __future__ import annotations

from collections import defaultdict
import numpy as np

from ..cae_core import PrepError


def native_boundary_constraints(session, face_ids_by_part):
    from ..application.feature_archives import load_feature
    from .cad_bindings import model_bindings
    from .cad_mesh_ancestry import exact_part_face_map

    bindings = defaultdict(list)
    for binding in model_bindings(session):
        bindings[binding['native_part_id']].append(binding)
    view = session.mesh_view(mutable=True)
    maps = {}
    archive = load_feature(session, 'cad-mesh-sources') or {'data': {}}
    ancestry = archive['data'].get('face_ancestry', {})

    def mapping(pid):
        if pid not in maps:
            if len(bindings[pid]) != 1:
                raise PrepError('invalid_face_ancestry', 'A locked CAD boundary needs unique source ownership.')
            parts = session._native_matches('PART', pid)
            if len(parts) == 1 and parts[0]['id'] not in ancestry:
                raise PrepError('missing_boundary_ancestry', 'This legacy mesh has no recorded per-element face map for automatic boundary seeding.')
            maps[pid] = exact_part_face_map(session, bindings[pid][0], include_deleted=True)
        return maps[pid]

    def origin(cell):
        pid = cell['part_id']
        key = (cell['resource_id'], cell['formulation'], cell['id'])
        return mapping(pid)[key]['face_id']

    selected, outside = defaultdict(list), defaultdict(list)
    present_nodes = set(map(int, view['node_ids']))
    for cell in view['cells']:
        if cell['type'] not in {'triangle', 'quad'}:
            continue
        pid = cell['part_id']
        # A full PART needs no origin read until it has an external interface.
        whole = pid in face_ids_by_part and len(bindings[pid]) == 1 and set(face_ids_by_part[pid]) == set(bindings[pid][0]['face_ids'])
        chosen = pid in face_ids_by_part and (whole or origin(cell) in face_ids_by_part[pid])
        edges = selected if chosen else outside
        nodes = cell['nodes']
        for i in range(len(nodes)):
            edges[tuple(sorted((nodes[i], nodes[(i + 1) % len(nodes)])))].append(cell)
    for pid, faces in face_ids_by_part.items():
        parts = session._native_matches('PART', pid)
        if len(parts) != 1 or parts[0]['id'] not in ancestry:
            continue  # Legacy whole-PART review keeps its existing seam gate.
        for value in mapping(pid).values():
            if not value.get('deleted'):
                continue
            cell = value['cell']; nodes = cell['nodes']
            for i in range(len(nodes)):
                edge = tuple(sorted((nodes[i], nodes[(i + 1) % len(nodes)])))
                if value['face_id'] in faces:selected[edge].append(cell)
                elif set(edge) <= present_nodes:outside[edge].append(cell)
    segments, sources, uids = [], set(), set()
    for edge in sorted(selected.keys() & outside.keys()):
        if len(selected[edge]) != 1 or len(outside[edge]) != 1:
            raise PrepError('nonmanifold_boundary', 'A locked CAD interface must have one native surface element on each side.')
        cells = [selected[edge][0], outside[edge][0]]
        faces = [origin(cell) for cell in cells]
        owners = [bindings[cell['part_id']][0] for cell in cells]
        if owners[0]['shape_sha256'] != owners[1]['shape_sha256'] or owners[0].get('cad_uid') != owners[1].get('cad_uid'):
            raise PrepError('invalid_face_ancestry', 'A locked interface must retain the exact same CAD source and body identity.')
        if faces[0] == faces[1]:
            raise PrepError('invalid_face_ancestry', 'The selected region cuts through one CAD face rather than its topological boundary.')
        sources.add(owners[0]['shape_sha256']); uids.add(owners[0].get('cad_uid'))
        segments.append({'nodes': list(edge), 'faces': faces})
    if not segments:
        return None
    if len(sources) != 1 or len(uids) != 1:
        raise PrepError('invalid_face_ancestry', 'One replacement boundary must belong to one exact CAD source identity.')
    coordinates = dict(zip(map(int, view['node_ids']), view['points']))
    nodes = {str(node): list(coordinates[node]) for segment in segments for node in segment['nodes']}
    unit = (session._model_resource(None).unit_context().get('global') or {}).get('length')
    return {'source_sha256': sources.pop(), 'cad_uid': uids.pop(), 'length_unit': unit,
            'nodes': nodes, 'segments': segments}


def recover_partitions(geometry, boundary, *, source_unit):
    """Return exact normalized edge parameters for verified native interfaces."""
    from netgen.occ import Pnt

    factors = {'m': 1., 'mm': .001, 'cm': .01, 'um': 1e-6, 'in': .0254}
    if boundary.get('length_unit') not in factors or source_unit not in factors:
        raise ValueError('Locked interface coordinates need supported source and model units.')
    factor = factors[boundary['length_unit']] / factors[source_unit]
    points = {int(node): np.asarray(value, float) * factor for node, value in boundary['nodes'].items()}
    if any(point.shape != (3,) or not np.isfinite(point).all() for point in points.values()):
        raise ValueError('Locked interface coordinates must be finite three-dimensional points.')
    edge_ids = {edge: index for index, edge in enumerate(geometry.edges)}
    face_edges = [{edge_ids[edge] for edge in face.edges} for face in geometry.faces]
    parameters, edge_nodes, edge_segments = {}, defaultdict(dict), defaultdict(set)

    def parameter(edge_id, node):
        key = (edge_id, node)
        if key in parameters:
            return parameters[key]
        edge = geometry.edges[edge_id]
        first, last = map(float, edge.parameter_interval)
        if not last > first:
            return None
        target = points[node]
        scale = max(float(edge.mass), 1.)
        tolerance = scale * 1e-10
        start, end = np.asarray(tuple(edge.start)), np.asarray(tuple(edge.end))
        if np.linalg.norm(target - start) <= tolerance:
            value = 0.
        elif np.linalg.norm(target - end) <= tolerance:
            value = 1.
        else:
            try:
                # Public Netgen Split delegates to OCCT IntTools_Context;
                # its result exposes the exact projected curve parameter.
                pieces = edge.Split(Pnt(*map(float, target)))
                projected = float(pieces[0].parameter_interval[1])
                value = (projected - first) / (last - first)
                actual = np.asarray(tuple(edge.Value(projected)))
                if not 0. < value < 1. or np.linalg.norm(actual - target) > tolerance:
                    value = None
            except Exception:
                value = None
        parameters[key] = value
        return value

    for segment in boundary['segments']:
        a, b = segment['nodes']; left, right = segment['faces']
        if a == b or a not in points or b not in points or not (0 <= left < len(face_edges) and 0 <= right < len(face_edges)):
            raise ValueError('Locked interface contains invalid native nodes or CAD faces.')
        matches = []
        for edge_id in face_edges[left] & face_edges[right]:
            values = [parameter(edge_id, node) for node in (a, b)]
            if all(value is not None for value in values):
                matches.append((edge_id, values))
        if len(matches) != 1:
            raise ValueError('A native interface segment does not belong to exactly one common CAD edge; its old partition cannot be proved.')
        edge_id, values = matches[0]
        edge_nodes[edge_id].update(zip((a, b), values))
        native_edge = tuple(sorted((a, b)))
        if native_edge in edge_segments[edge_id]:
            raise ValueError('A locked CAD interface contains a repeated native segment.')
        edge_segments[edge_id].add(native_edge)
    result = {}
    for edge_id, nodes in edge_nodes.items():
        edge = geometry.edges[edge_id]
        ordered = sorted(nodes, key=nodes.get)
        values = np.asarray([nodes[node] for node in ordered])
        closed = np.linalg.norm(np.asarray(tuple(edge.start)) - np.asarray(tuple(edge.end))) <= max(float(edge.mass), 1.) * 1e-10
        if closed and len(ordered) < 3:
            raise ValueError('A closed CAD edge needs at least three distinct native boundary nodes.')
        if not len(values) or values[0] != 0. or (not closed and values[-1] != 1.):
            raise ValueError('A locked native interface does not cover the complete exact CAD edge.')
        if np.any(np.diff(values) <= 1e-14):
            raise ValueError('A locked CAD edge has repeated native nodes at one curve parameter.')
        expected = {tuple(sorted(pair)) for pair in zip(ordered, ordered[1:])}
        if closed:
            expected.add(tuple(sorted((ordered[-1], ordered[0]))))
        if expected != edge_segments[edge_id]:
            raise ValueError('The native interface connectivity is not the ordered exact CAD edge partition.')
        result[edge_id] = values[1:] if closed else values[1:-1]
    return result
