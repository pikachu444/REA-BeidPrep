"""Exact CAD-face origin of adopted native surface elements.

This is provenance, not a geometric coverage or mesh-quality certificate.
Deleting some/all original rows is distinguishable from a never-meshed face;
changed or newly inserted connectivity is explicitly unknown. Node movement
preserves origin, while a different CAD BREP invalidates the face identity.
"""
from __future__ import annotations

from collections import defaultdict
from copy import copy
from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile, BadZipFile

import numpy as np

from ..application.feature_archives import load_feature
from ..application.storage import require_memory, ResourceCapacityError
from ..cae_core import PrepError
from .cad_bindings import PREFIX, validate_binding

_FAMILIES = {'triangle': ('SH3N', 3), 'quad': ('SHELL', 4)}


def verify_current_cad_source(session, cad_uid, source_sha256):
    """A known document UID must still denote the exact archived CAD bytes."""
    if cad_uid is None:
        return
    archive = load_feature(session, 'cad-document') or {'data': {}, 'files': {}}
    try:
        bodies = [body for body in archive['data'].get('bodies', ()) if body.get('uid') == cad_uid]
        if len(bodies) != 1 or sha256(archive['files'][bodies[0]['brep']]).hexdigest() != source_sha256:
            raise ValueError('CAD body identity changed.')
    except (KeyError, TypeError, ValueError) as exc:
        raise PrepError('cad_source_changed', 'The current archived CAD body does not match this source. Remesh the current geometry with its current face mapping.') from exc


def ancestry_spec(part, blocks, element_ids, binding):
    """Validate mesher face tags before any native document mutation."""
    tags = part.get('cad_face_ids')
    spec = {'part_id': binding['native_part_id'], 'binding': binding, 'blocks': {}}
    if tags is None:
        return spec
    if not isinstance(tags, dict) or set(tags) != set(blocks) or set(blocks) - set(_FAMILIES):
        raise PrepError('invalid_face_ancestry', 'Every generated shell family needs exact CAD face tags.')
    allowed = set(binding.get('face_ids', ()))
    offset = 0
    for kind, cells in blocks.items():
        values = np.asarray(tags[kind])
        if (values.ndim != 1 or len(values) != len(cells) or values.dtype.kind not in 'iu'
                or any(int(face) not in allowed for face in np.unique(values))):
            raise PrepError('invalid_face_ancestry', 'CAD face tags must match every generated element and its bound faces.')
        family, width = _FAMILIES[kind]
        spec['blocks'][family] = (np.asarray(element_ids[offset:offset + len(cells)], dtype=np.int64),
                                  values.astype(np.int64), width)
        offset += len(cells)
    return spec


def exact_part_face_map(session, binding, *, include_deleted=False):
    """Resolve every current shell row to its recorded face, never proximity.

    Missing recorded rows are permitted (explicit deletion); changed, new,
    ambiguous or moved rows cannot authorize a partial replacement.
    """
    verify_current_cad_source(session, binding.get('cad_uid'), binding['shape_sha256'])
    pid = binding['native_part_id']
    parts = session._native_matches('PART', pid)
    if len(parts) != 1:
        raise PrepError('invalid_face_ancestry', 'Partial remesh needs a unique native PART.')
    part = parts[0]
    archive = load_feature(session, 'cad-mesh-sources') or {'data': {}, 'files': {}}
    entry = archive['data'].get('face_ancestry', {}).get(part['id'])
    if (not isinstance(entry, dict) or entry.get('part_id') != pid
            or entry.get('part_resource_id') != part['resource_id']
            or entry.get('part_card_id') != part['id']
            or entry.get('source_sha256') != binding['shape_sha256']
            or entry.get('cad_uid') != binding.get('cad_uid')
            or set(entry.get('face_ids', ())) != set(binding.get('face_ids', ()))):
        raise PrepError('invalid_face_ancestry', 'Partial remesh needs the unchanged exact element-to-face map.')
    view = session.mesh_view(mutable=True)
    current, all_keys = defaultdict(list), defaultdict(list)
    for cell in view['cells']:
        key = (cell['resource_id'], cell['formulation'], cell['id'])
        all_keys[key].append(cell)
        if cell.get('part_id') == pid: current[key].append(cell)
    counts = session._raw_node_counts()
    result, recorded = {}, set()
    try:
        raw = archive['files'][entry['asset']]
        if entry.get('schema') not in {1, 2} or sha256(raw).hexdigest() != entry['sha256']:
            raise ValueError('Invalid ancestry digest or version.')
        with ZipFile(BytesIO(raw)) as compressed:
            require_memory(sum(item.file_size for item in compressed.infolist()) * 4,
                           label='Partial CAD remesh ancestry')
        with np.load(BytesIO(raw), allow_pickle=False) as payload:
            if set(payload.files) != set(entry['blocks']): raise ValueError('Ancestry blocks differ.')
            for name, descriptor in entry['blocks'].items():
                family = descriptor.get('family', name)
                width = {'SH3N': 3, 'SHELL': 4}[family]
                rows = payload[name]
                if rows.dtype.kind not in 'iu' or rows.ndim != 2 or rows.shape[1] != width + 2:
                    raise ValueError('Invalid ancestry array.')
                for row in rows:
                    eid, face = map(int, row[:2])
                    if face not in binding['face_ids']: raise ValueError('Face outside bound source.')
                    key = (descriptor['resource_id'], family, eid)
                    if key in recorded: raise ValueError('Repeated recorded native element identity.')
                    recorded.add(key)
                    found = current.get(key, ())
                    if not found:
                        if all_keys.get(key): raise ValueError('Recorded element moved outside its PART.')
                        if include_deleted:
                            result[key] = {'face_id': face, 'deleted': True, 'cell': {
                                'id': eid, 'part_id': pid, 'formulation': family,
                                'type': 'triangle' if family == 'SH3N' else 'quad',
                                'resource_id': descriptor['resource_id'], 'card_id': descriptor['card_id'],
                                'nodes': list(map(int, row[2:]))}}
                        continue
                    if (key in result or len(found) != 1 or len(all_keys[key]) != 1
                            or found[0]['card_id'] != descriptor['card_id']
                            or tuple(found[0].get('nodes', ())) != tuple(row[2:])
                            or found[0].get('parse_error')
                            or any(len(view['node_resources'].get(int(n), ())) != 1 or counts.get(int(n)) != 1 for n in row[2:])):
                        raise ValueError('Recorded native identity, connectivity or node ownership changed.')
                    result[key] = {'face_id': face, 'cell': found[0]}
        if set(current) != {key for key, value in result.items() if not value.get('deleted')}:
            raise ValueError('The PART contains unrecorded native elements.')
    except ResourceCapacityError:
        raise
    except (KeyError, ValueError, TypeError, OSError, EOFError, BadZipFile) as exc:
        raise PrepError('invalid_face_ancestry', 'Exact CAD face ancestry is unavailable: ' + str(exc)) from exc
    return result


def stage_ancestry(session, states, archive, specs):
    """Update archive in the same staged transaction as append/remesh/fill."""
    if not specs:
        return
    tagged = {spec['part_id'] for spec in specs if spec['blocks']}
    if not tagged and not archive['data'].get('face_ancestry'):
        return
    require_memory(sum(len(values[0]) * (8 * (values[2] + 2) + 160)
                       for spec in specs for values in spec['blocks'].values())
                   + sum(len(spec.get('retained', ())) * 240 for spec in specs),
                   label='CAD element ancestry working arrays')
    parts, cells = defaultdict(list), defaultdict(list)
    requested = {spec['part_id'] for spec in specs}
    for resource in session._deck_resources():
        future = resource
        if resource.id in states:
            future = copy(resource)
            future.restore(states[resource.id])
        for card in future.cards:
            words = card.keyword.upper().strip('/').split('/')
            if words[0] == 'PART' and len(words) >= 2 and int(words[1]) in requested:
                parts[int(words[1])].append((future.id, card.id))
        if tagged:
            for cell in future.mesh_projection()['cells']:
                if cell.get('part_id') in tagged:
                    cells[(cell['part_id'], cell['formulation'], cell['id'])].append(cell)
    entries = archive['data'].setdefault('face_ancestry', {})
    for spec in specs:
        pid, binding = spec['part_id'], spec['binding']
        if len(parts[pid]) != 1:
            raise PrepError('invalid_face_ancestry', 'A CAD ancestry PART must have a unique native definition.')
        rid, cid = parts[pid][0]
        previous = entries.pop(cid, None)
        if previous:
            archive['files'].pop(previous['asset'], None)
        # Replacing a tagged PART without a new face map invalidates its map.
        # It must never accidentally inherit old element IDs reused by remesh.
        if not spec['blocks']:
            continue
        arrays, descriptors, chunks = {}, {}, defaultdict(list)
        for family, (identifiers, faces, width) in spec['blocks'].items():
            for eid, face in zip(identifiers, faces):
                matches = cells[(pid, family, int(eid))]
                if len(matches) != 1 or len(matches[0].get('nodes', ())) != width or matches[0].get('parse_error'):
                    raise PrepError('invalid_face_ancestry', 'An adopted element has no unique readable native row.')
                cell = matches[0]
                chunks[(family, cell['resource_id'], cell['card_id'])].append((int(eid), int(face), *cell['nodes']))
        for retained in spec.get('retained', ()):
            old, face = retained['cell'], retained['face_id']
            family, eid = old['formulation'], old['id']
            matches = cells[(pid, family, eid)]
            if retained.get('deleted'):
                if matches:
                    raise PrepError('invalid_face_ancestry', 'An untouched deleted face element identity was reused during replacement.')
                chunks[(family, old['resource_id'], old['card_id'])].append((eid, face, *old['nodes']))
                continue
            if (len(matches) != 1 or matches[0]['resource_id'] != old['resource_id']
                    or matches[0]['card_id'] != old['card_id']
                    or tuple(matches[0]['nodes']) != tuple(old['nodes']) or matches[0].get('parse_error')):
                raise PrepError('invalid_face_ancestry', 'A retained native face row changed during partial replacement.')
            chunks[(family, old['resource_id'], old['card_id'])].append((eid, face, *old['nodes']))
        schema = 2 if spec.get('retained') else 1
        for index, ((family, mesh_rid, mesh_cid), rows) in enumerate(chunks.items()):
            key = family if schema == 1 else f'{family}_{index:06d}'
            if key in arrays:
                raise PrepError('invalid_face_ancestry', 'A generated family must retain its native block identity.')
            arrays[key] = np.asarray(rows, dtype=np.int64)
            descriptors[key] = {'resource_id': mesh_rid, 'card_id': mesh_cid}
            if schema == 2: descriptors[key]['family'] = family
        buffer = BytesIO()
        np.savez_compressed(buffer, **arrays)
        raw = buffer.getvalue()
        asset = f'face-ancestry/{cid}.npz'
        archive['files'][asset] = raw
        entries[cid] = {'schema': schema, 'part_id': pid, 'part_resource_id': rid,
                       'part_card_id': cid, 'cad_uid': binding.get('cad_uid'),
                       'source_sha256': binding['shape_sha256'], 'face_ids': binding['face_ids'],
                       'blocks': descriptors, 'asset': asset, 'sha256': sha256(raw).hexdigest()}


def face_mesh_status(session, cad_uid, source_sha256, face_ids):
    """Return complete/partial/absent/unknown for exact archived CAD faces.

    Complete means all recorded cells still exist; partial means some were
    deleted. Neither asserts that these cells geometrically cover a CAD face.
    Unknown includes legacy/untagged meshes, replacement connectivity, an
    ambiguous native identity, unreadable provenance, or a different BREP.
    """
    requested = tuple(dict.fromkeys(face_ids))
    if any(type(face) is not int or face < 0 for face in requested):
        raise ValueError('CAD face IDs must be nonnegative integers.')
    result = {face: {'state': 'absent', 'current_cells': 0, 'original_cells': 0, 'reason': ''}
              for face in requested}

    def unknown(faces, reason):
        for face in set(faces) & set(result):
            result[face]['state'] = 'unknown'
            result[face]['reason'] = reason

    def finish():
        for value in result.values():
            if value['state'] != 'unknown' and value['current_cells']:
                value['state'] = 'complete' if value['current_cells'] == value['original_cells'] else 'partial'
        return {'faces': result, **{state: tuple(face for face, value in result.items() if value['state'] == state)
                                   for state in ('complete', 'partial', 'absent', 'unknown')}}

    with session._lock:
        cad = load_feature(session, 'cad-document') or {'data': {}, 'files': {}}
        bodies = [body for body in cad['data'].get('bodies', ()) if body.get('uid') == cad_uid]
        if (not isinstance(cad_uid, str) or not cad_uid or len(bodies) != 1
                or sha256(cad['files'].get(bodies[0].get('brep'), b'')).hexdigest() != source_sha256):
            unknown(requested, 'The CAD UID and exact archived BREP do not match.')
            return finish()
        face_count = bodies[0].get('topology', {}).get('face_count')
        if type(face_count) is not int or face_count < 0:
            unknown(requested, 'Exact CAD face inventory is unavailable.')
            return finish()
        unknown((face for face in requested if face >= face_count), 'The face is outside this exact BREP inventory.')
        archive = load_feature(session, 'cad-mesh-sources') or {'data': {}, 'files': {}}
        entries = archive['data'].get('face_ancestry', {})
        if not isinstance(entries, dict) or any(not isinstance(value, dict) for value in entries.values()):
            unknown(requested, 'CAD element ancestry metadata is unreadable.')
            return finish()
        parts, bindings, part_ids = defaultdict(list), {}, {}
        all_cells, all_keys = defaultdict(list), defaultdict(list)
        for resource in session._deck_resources():
            for card in resource.cards:
                words = card.keyword.upper().strip('/').split('/')
                if words[0] != 'PART' or len(words) < 2:
                    continue
                pid = int(words[1])
                parts[pid].append((resource.id, card.id))
                part_ids[card.id] = (resource.id, pid)
                values = [line[len(PREFIX):] for line in resource.lines[card.start:card.stop] if line.startswith(PREFIX)]
                try:
                    parsed = [validate_binding(json.loads(value)) for value in values]
                except (ValueError, TypeError, KeyError):
                    unknown(requested, 'A native CAD binding is unreadable.')
                    continue
                relevant = [binding for binding in parsed if binding.get('cad_uid') == cad_uid
                            or (not binding.get('cad_uid') and binding['shape_sha256'] == source_sha256)]
                if relevant:
                    bindings[card.id] = relevant
            for cell in resource.mesh_projection()['cells']:
                all_cells[cell['part_id']].append(cell)
                all_keys[(cell['resource_id'], cell['formulation'], cell['id'])].append(cell)
        node_owners = session.mesh_view()['node_resources']
        node_counts = session._raw_node_counts()
        tracked = set()
        for cid, entry in entries.items():
            if entry.get('cad_uid') != cad_uid:
                continue
            faces = entry.get('face_ids', requested)
            if entry.get('source_sha256') != source_sha256:
                unknown(requested, 'Existing mesh provenance belongs to an earlier CAD BREP.')
                continue
            pid = entry.get('part_id')
            current_parts = parts.get(pid, ())
            if (entry.get('part_card_id') != cid or (cid in part_ids
                    and part_ids[cid] != (entry.get('part_resource_id'), pid))):
                unknown(faces, 'The recorded PART identity does not match its native card.')
                continue
            if current_parts and (len(current_parts) != 1 or current_parts[0] != (entry.get('part_resource_id'), cid)):
                unknown(faces, 'Native PART identity was replaced, renumbered, or duplicated.')
                continue
            if current_parts:
                current_binding = bindings.get(cid, ())
                if (len(current_binding) != 1 or current_binding[0].get('cad_uid') != cad_uid
                        or current_binding[0]['shape_sha256'] != source_sha256
                        or set(current_binding[0].get('face_ids', ())) != set(faces)
                        or current_binding[0]['native_part_id'] != pid):
                    unknown(faces, 'The native PART binding no longer matches its recorded CAD origin.')
                    continue
            tracked.add(cid)
            current, matched = defaultdict(list), set()
            for cell in all_cells.get(pid, ()):
                key = (cell['resource_id'], cell['formulation'], cell['id'])
                current[key].append(cell)
            try:
                raw = archive['files'][entry['asset']]
                if entry.get('schema') not in {1, 2} or sha256(raw).hexdigest() != entry['sha256']:
                    raise ValueError('Invalid ancestry asset digest or version.')
                with ZipFile(BytesIO(raw)) as compressed:
                    require_memory(sum(item.file_size for item in compressed.infolist()) * 4,
                                   label='CAD element ancestry readback')
                with np.load(BytesIO(raw), allow_pickle=False) as payload:
                    if set(payload.files) != set(entry['blocks']):
                        raise ValueError('Ancestry families differ.')
                    for name, descriptor in entry['blocks'].items():
                        family = descriptor.get('family', name)
                        width = {'SH3N': 3, 'SHELL': 4}[family]
                        rows = payload[name]
                        if rows.dtype.kind not in 'iu' or rows.ndim != 2 or rows.shape[1] != 2 + width:
                            raise ValueError('Invalid ancestry array.')
                        if len(set(map(int, rows[:, 0]))) != len(rows) or any(int(face) not in faces for face in np.unique(rows[:, 1])):
                            raise ValueError('Invalid ancestry identity or face.')
                        for row in rows:
                            eid, face = map(int, row[:2])
                            if face in result:
                                result[face]['original_cells'] += 1
                            key = (descriptor['resource_id'], family, eid)
                            found = current.get(key, ())
                            if not found:
                                if all_keys.get(key):
                                    unknown([face], 'A recorded element moved to another native PART.')
                                continue
                            matched.add(key)
                            if (len(found) != 1 or found[0]['card_id'] != descriptor['card_id']
                                    or tuple(found[0].get('nodes', ())) != tuple(row[2:])
                                    or found[0].get('parse_error') or not current_parts
                                    or any(len(node_owners.get(int(node), ())) != 1 or node_counts.get(int(node)) != 1 for node in row[2:])):
                                unknown([face], 'Recorded element identity/connectivity or node ownership changed.')
                            elif face in result:
                                result[face]['current_cells'] += 1
                if set(current) - matched:
                    unknown(faces, 'This PART contains elements without verified CAD face ancestry.')
            except ResourceCapacityError:
                raise
            except (KeyError, ValueError, TypeError, OSError, EOFError, BadZipFile):
                unknown(faces, 'CAD element ancestry is unreadable or inconsistent.')
        for cid, values in bindings.items():
            if cid not in tracked:
                for binding in values:
                    # Even an empty legacy PART does not certify its historical
                    # element-to-face association; do not infer from PART alone.
                    unknown(binding.get('face_ids', requested), 'This CAD binding has no current exact element-to-face map.')
        return finish()
