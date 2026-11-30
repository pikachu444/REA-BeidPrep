"""Route CAD face meshes into the native parts created at midsurface extraction."""
from __future__ import annotations

from collections import defaultdict
from copy import copy, deepcopy
from hashlib import sha256
from pathlib import Path

import numpy as np

from ..application.feature_archives import FeatureArchive
from ..cae_core import PrepError
from ..radioss.modeling import integer
from .adoption import _validated_blocks
from .cad.archive import FEATURE, load_document
from .cards.session import is_readonly
from .surface_session import SurfaceRemesh, _stamp, _DeckBatch


class CadPartFill:
    """Use current archived face/PART ownership; preserve native PROP definitions."""

    def __init__(self, session, cad_uid, source_sha256, geometry_revision):
        self.session = session
        self.service = SurfaceRemesh(session)
        self.stamp = _stamp(session)
        self.archive = load_document(session)
        matches = [b for b in self.archive['data']['bodies'] if b['uid'] == cad_uid]
        if len(matches) != 1:
            raise PrepError('invalid_cad_body', 'Select one current archived CAD body.')
        self.body = matches[0]
        metadata = self.body.get('metadata', {})
        if type(geometry_revision) is not int or metadata.get('geometry_revision', 0) != geometry_revision:
            raise PrepError('stale_cad_geometry', 'CAD geometry revision changed before meshing.')
        if sha256(self.archive['files'][self.body['brep']]).hexdigest() != source_sha256:
            raise PrepError('cad_source_changed', 'Generated mesh does not use the current archived CAD shape.')
        if not metadata.get('face_part_ids'):
            raise PrepError('missing_cad_parts', 'This CAD body has no extraction-time face/PART assignments.')
        self.cad_uid, self.source_sha256, self.geometry_revision = cad_uid, source_sha256, geometry_revision

    def prepare(self, points, blocks, face_ids, *, ownership, source_path, length_unit,
                material_by_part=None, own_part_id=None, recipe=None, thickness=None):
        """Face indices and thickness arrays follow each connectivity block's rows.

        ``ownership`` is the CAD worker report containing ``cad_face_bodies``.
        Materials are document MAT UUIDs keyed by native PART ID. Omitting a
        material retains an existing valid assignment; blank MAT requires a
        deliberate selection. Unmapped/deleted face parts require ``own_part_id``.
        """
        session = self.session
        with session._lock:
            if _stamp(session) != self.stamp:
                raise PrepError('stale_cad_candidate', 'The document changed before CAD part filling.')
            if ownership.get('source_sha256') != self.source_sha256:
                raise PrepError('cad_source_changed', 'The topology report and archived CAD source differ.')
            if Path(source_path).resolve() != Path(ownership['source_path']).resolve():
                raise PrepError('cad_source_changed', 'Use the exact source inspected by the CAD worker.')
            faces = ownership.get('cad_face_bodies')
            if not isinstance(faces, list) or not faces:
                raise PrepError('missing_cad_ownership', 'The mesh requires actual CAD face/body ownership.')
            metadata = self.body.get('metadata', {})
            expected_count = self.body.get('topology', metadata.get('topology', {})).get('face_count')
            if expected_count is not None and expected_count != len(faces):
                raise PrepError('cad_face_mismatch', 'CAD archive and mesher face inventories differ.')
            if own_part_id is not None and (type(own_part_id) is not int or own_part_id <= 0):
                raise PrepError('invalid_part_selection', 'Fallback PART must be an explicit positive native ID.')
            raw_points = np.asarray(points)
            cells = _validated_blocks(len(raw_points), blocks)
            if set(cells) - {'triangle', 'quad'}:
                raise PrepError('incompatible_mesh', 'Extraction thickness parts require a shell mesh.')
            if set(face_ids) != set(cells):
                raise PrepError('missing_face_ids', 'Supply one face-index array for every nonempty mesh family.')
            materials = {} if material_by_part is None else dict(material_by_part)
            if any(type(pid) is not int or pid <= 0 for pid in materials):
                raise PrepError('invalid_material_assignment', 'Material selections must use positive native PART IDs.')
            routing, native, face_arrays = defaultdict(dict), {}, {}
            table = {int(face): int(pid) for face, pid in metadata['face_part_ids'].items()}
            fallback_faces = set()
            resolved_faces, matches_by_part = {}, {}
            def matches_for(pid):
                if pid is None:
                    return []
                if pid not in matches_by_part:
                    matches_by_part[pid] = session._native_matches('PART', pid)
                return matches_by_part[pid]
            for kind, values in cells.items():
                ids = np.asarray(face_ids[kind])
                if ids.shape != (len(values),) or ids.dtype.kind not in 'iu' or np.any(ids < 0) or np.any(ids >= len(faces)):
                    raise PrepError('invalid_face_ids', 'Generated element face indices must match the archived shape.')
                face_arrays[kind] = ids
                unique_faces, inverse = np.unique(ids, return_inverse=True)
                destinations = []
                for face in unique_faces:
                    if int(face) in resolved_faces:
                        destinations.append(resolved_faces[int(face)])
                        continue
                    pid = table.get(int(face))
                    matches = matches_for(pid)
                    if len(matches) > 1:
                        raise PrepError('ambiguous_reference', 'An extraction PART is multiply defined.')
                    if not matches:
                        pid = own_part_id
                        fallback_faces.add(int(face))
                        matches = matches_for(pid)
                    if len(matches) != 1:
                        raise PrepError('missing_face_part', 'An unmapped/deleted face requires an existing explicit fallback PART.', {'face_id': int(face)})
                    entry = self.archive['data'].get('parts', {}).get(str(pid))
                    if pid != own_part_id:
                        if not entry or entry.get('cad_uid') != self.cad_uid or entry.get('native_card_id') != matches[0]['id']:
                            raise PrepError('stale_cad_part', 'Archived face/PART ownership no longer matches its native definition.')
                    native[pid] = matches[0]
                    resolved_faces[int(face)] = pid
                    destinations.append(pid)
                destinations = np.asarray(destinations)[inverse]
                for pid in np.unique(destinations):
                    routing[int(pid)][kind] = np.flatnonzero(destinations == pid)
            if set(materials) - set(routing):
                raise PrepError('invalid_material_assignment', 'A material selection names a PART with no generated elements.')
            thickness_arrays = self._thickness_arrays(cells, thickness)
            prepared, assignments, empty = [], {}, set()
            meshed = {c['part_id'] for c in self.service.view['cells']}
            for pid, indices in sorted(routing.items()):
                record = native[pid]
                resource = self.service.resources[record['resource_id']]
                card = resource.card(record['id'])
                data = [self.service.lines[resource.id][i] for i in card.data]
                if len(data) < 2:
                    raise PrepError('invalid_part', 'The native PART assignment row is missing.')
                try:
                    prop_id = int(data[1][:10])
                    existing_mat = int(data[1][10:20].strip() or 0)
                except ValueError as exc:
                    raise PrepError('invalid_part', 'Native PART property/material references are unreadable.') from exc
                if len(session._native_matches('PROP', prop_id)) != 1:
                    raise PrepError('invalid_property', 'The existing PART must retain a valid native property.')
                if pid in materials:
                    _, _, identity = session._unique_card(materials[pid], 'MAT')
                    mat_id = identity[1]
                else:
                    mat_id = existing_mat
                    if mat_id <= 0 or len(session._native_matches('MAT', mat_id)) != 1:
                        raise PrepError('material_selection_required', f'Select a material explicitly for PART {pid}.')
                assignments[pid] = (mat_id, prop_id, resource, card)
                if pid not in meshed:
                    empty.add(pid)
                else:
                    previous = self.service.bindings.get(pid, ())
                    if len(previous) != 1 or previous[0].get('cad_uid') != self.cad_uid:
                        raise PrepError('stale_cad_part', 'Existing mesh is not linked to this exact archived CAD UID; verify its ownership before replacing it.')
                selected_faces = sorted({int(face) for kind, selected in indices.items() for face in face_arrays[kind][selected]})
                body_ids = sorted({owner for face in selected_faces for owner in faces[face]})
                binding = {'shape_path': str(source_path), 'shape_sha256': self.source_sha256,
                    'body_id': body_ids[0] if len(body_ids) == 1 else 'multiple', 'body_ids': body_ids,
                    'face_ids': selected_faces, 'face_body_ids': {str(face): faces[face] for face in selected_faces},
                    'ownership': 'occt-topology', 'length_unit': ownership.get('coordinate_unit', length_unit),
                    'cad_uid': self.cad_uid, 'geometry_revision': self.geometry_revision}
                row = {'part_id': pid, 'blocks': {kind: cells[kind][selected] for kind, selected in indices.items()}, 'cad_binding': binding}
                row['cad_face_ids'] = {kind: face_arrays[kind][selected] for kind, selected in indices.items()}
                if thickness_arrays is not None:
                    row['thickness'] = {kind: thickness_arrays[kind][selected] for kind, selected in indices.items()}
                entry = self.archive['data'].get('parts', {}).get(str(pid), {})
                if entry.get('requires_spatial_thickness_field') and thickness_arrays is None:
                    raise PrepError('missing_thickness_field', 'This nominal property requires the measured spatial thickness field.')
                prepared.append(row)
            candidate = self.service.prepare(points, prepared, length_unit=length_unit, recipe=recipe, _empty_parts=empty)
            self._check_unselected_seams(candidate, prepared, empty)
            data = deepcopy(self.archive['data'])
            material_drafts = {}
            for pid, (mat_id, prop_id, resource, card) in assignments.items():
                if resource.id not in material_drafts:
                    draft = copy(resource)
                    if resource.id in candidate._states:
                        draft.restore(candidate._states[resource.id])
                    material_drafts[resource.id] = _DeckBatch(draft)
                batch = material_drafts[resource.id]
                draft = batch.resource
                current = draft.card(card.id)
                lines = draft.lines[current.start:current.stop]
                assignment_index = current.data[1] - current.start
                old = lines[assignment_index]
                lines[assignment_index] = old[:10] + integer(mat_id) + old[20:]
                batch.replace(current, ''.join(lines))
                if is_readonly(resource):
                    candidate.blocked.append({'part_id': pid, 'reason': 'Solver-written initial-state PART assignments are read-only.'})
                if str(pid) in data.get('parts', {}):
                    data['parts'][str(pid)].update(material_id=mat_id, property_id=prop_id)
            for rid, batch in material_drafts.items():
                candidate._states[rid] = batch.finish()
            body = next(b for b in data['bodies'] if b['uid'] == self.cad_uid)
            body['metadata'].update(analysis_source_sha256=self.source_sha256, analysis_binding_requires_revalidation=False,
                                    analysis_face_part_ids={str(face): row['part_id'] for row in prepared for face in row['cad_binding']['face_ids']})
            archive = FeatureArchive(session.document.id, FEATURE, data, self.archive['files'])
            candidate._states[archive.id] = archive.snapshot()
            candidate.diagnostics.append('Reused extraction-time PART/PROP definitions; explicitly assigned materials and routed mesh share one Undo operation.')
            if fallback_faces:
                candidate.diagnostics.append(f'Unmapped or deleted face assignments {sorted(fallback_faces)} use explicit PART {own_part_id}.')
            return candidate

    @staticmethod
    def _thickness_arrays(cells, thickness):
        if thickness is None:
            return None
        if isinstance(thickness, dict):
            if set(thickness) != set(cells):
                raise PrepError('invalid_thickness', 'Thickness arrays must cover each generated shell family.')
            if any(np.asarray(thickness[kind]).dtype.kind not in 'iuf' for kind in cells):
                raise PrepError('invalid_thickness', 'Thickness requires real numeric values.')
            result = {kind: np.asarray(thickness[kind], dtype=float) for kind in cells}
        else:
            if np.asarray(thickness).dtype.kind not in 'iuf':
                raise PrepError('invalid_thickness', 'Thickness requires real numeric values.')
            values = np.asarray(thickness, dtype=float)
            if values.shape != (sum(map(len, cells.values())),):
                raise PrepError('invalid_thickness', 'Thickness must match the total generated element count.')
            result, offset = {}, 0
            for kind, rows in cells.items():
                result[kind] = values[offset:offset+len(rows)]
                offset += len(rows)
        if any(a.shape != (len(cells[k]),) or not np.isfinite(a).all() or np.any(a <= 0) for k, a in result.items()):
            raise PrepError('invalid_thickness', 'Every generated shell needs a finite positive physical thickness.')
        return result

    def _check_unselected_seams(self, candidate, prepared, empty):
        # Initial fill has no retired native boundary from which to prove node
        # identity. Never create a disconnected coincident seam silently.
        from scipy.spatial import cKDTree
        selected = {row['part_id'] for row in prepared}
        outside = [c for c in self.service.view['cells'] if c['part_id'] not in selected]
        if not empty or not outside:
            return
        old_points = dict(zip(self.service.view['node_ids'], self.service.view['points']))
        by_body = defaultdict(set)
        for cell in outside:
            bindings = self.service.bindings.get(cell['part_id'], ())
            if len(bindings) != 1 or bindings[0]['shape_sha256'] != self.source_sha256:
                continue
            for owner in bindings[0].get('body_ids', ()):
                by_body[owner].update(cell['nodes'])
        trees = {}
        scale = max(float(np.ptp(candidate.points, axis=0).max()), 1.)
        for row in prepared:
            if row['part_id'] not in empty:
                continue
            indices = np.unique(np.concatenate([a.ravel() for a in row['blocks'].values()]))
            for owner in row['cad_binding']['body_ids']:
                if owner not in by_body:
                    continue
                if owner not in trees:
                    trees[owner] = cKDTree([old_points[n] for n in sorted(by_body[owner])])
                distances, _ = trees[owner].query(candidate.points[indices])
                if np.any(distances <= scale * 1e-10):
                    candidate.blocked.append({'part_id': row['part_id'],
                        'reason': 'An empty part touches an unselected existing mesh. Include the adjacent assigned parts in the replacement; partial initial fill needs a verified locked CAD-edge mapping.'})
                    break

    def commit(self, candidate):
        return self.service.commit(candidate)
