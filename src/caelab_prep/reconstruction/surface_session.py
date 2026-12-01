"""Exact selected CAD mesh replacement with native dependency and seam checks.

The reference gate follows observed replacement behavior; numerical meshing stays
in the CAD worker. This module never guesses CAD ownership from proximity.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import numpy as np

from ..cae_core import PrepError
from ..radioss.modeling import integer, real, title
from .adoption import FAMILIES, NativeIdAllocator, PROPERTY_FAMILIES_BY_DIMENSION, _validated_points, _validated_blocks
from .cad_bindings import PREFIX, encode_binding, model_bindings, validate_binding
from .cards.document import CardDocument
from .cards.model import CardError
from .cards.registry import CardRegistry
from .cards.session import declared_version, is_readonly


def _stamp(session):
    return (session.document.id, session.document.revision,
            session._document_epoch, session.document.tokens())


def _body(binding):
    if (not binding or binding.get('ownership') != 'occt-topology'
            or binding.get('body_id', '').lower() in {'surface', 'multiple', 'unknown', ''}):
        return None
    identity = binding['body_id']
    if binding.get('body_ids', [identity]) != [identity]:
        return None
    if any(owners != [identity] for owners in binding.get('face_body_ids', {}).values()):
        return None
    return binding['shape_sha256'], binding['body_id']


def _ownership(binding):
    if not binding or binding.get('ownership') != 'occt-topology':
        return None
    return (binding['shape_sha256'], tuple(sorted(binding['body_ids'])),
            tuple(sorted((int(face), tuple(sorted(owners))) for face, owners in binding['face_body_ids'].items())))


def _key(cell):
    return cell['resource_id'], cell['formulation'], cell['id']


def _shell_edges(cells):
    edges = Counter()
    for cell in cells:
        if cell['type'] not in {'triangle', 'quad'}:
            continue
        nodes = cell['nodes']
        edges.update(tuple(sorted((nodes[i], nodes[(i + 1) % len(nodes)]))) for i in range(len(nodes)))
    return edges


def _element_scope(keyword):
    words = keyword.upper().strip('/').split('/')
    families = {'GRSHEL': {'SHELL', 'SH4N'}, 'GRSH3N': {'SH3N'},
                'GRQUAD': {'QUAD'}, 'GRTRIA': {'TRIA'}, 'GRBRIC': {'BRICK', 'TETRA4', 'TETRA10', 'PENTA6', 'PYRA5'},
                'GRBEAM': {'BEAM'}}
    if words[0] in families:
        return families[words[0]]
    if words[0] == 'TH' and len(words) > 1:
        return {'SHEL': {'SHELL', 'SH4N'}, 'SHELL': {'SHELL', 'SH4N'}, 'SH3N': {'SH3N'},
                'QUAD': {'QUAD'}, 'TRIA': {'TRIA'}, 'BRIC': families['GRBRIC'], 'BRICK': families['GRBRIC']}.get(words[1])
    return None


class _DeckBatch:
    """Accumulate native card states and validate their combined layout once."""
    def __init__(self, resource):
        self.resource = resource
        self.state = resource.snapshot()
        self.created = {item['id']: item for item in self.state['created']}

    def replace(self, card, text):
        resource = self.resource
        resource._validate_replacement(card.keyword, text)
        if card.keyword.upper() == '/NODE':
            identifiers = {str(int(resource.lines[row][:10])) for row in card.data}
            self.state['node_positions'] = {key: value for key, value in self.state['node_positions'].items() if key not in identifiers}
        if card.id in self.created:
            self.created[card.id]['text'] = text
        else:
            self.state['replaced'][card.id] = text
        self.state['patches'].pop(card.id, None)

    def insert(self, texts):
        self.state['created'].extend({'id': str(uuid4()), 'text': text} for text in texts)

    def finish(self):
        return self.resource.prepare_state(self.state)


def _geometry_issues(before, after, blocks):
    """Check degeneration and orientation after locking seam coordinates."""
    issues = []
    for kind, cells in blocks.items():
        old, new = before[cells], after[cells]
        old = old - old[:, :1]
        new = new - new[:, :1]
        scale = np.maximum(np.max(np.abs(old), axis=(1, 2)), np.max(np.abs(new), axis=(1, 2)))
        safe = np.where(scale > 0, scale, 1)[:, None, None]
        old, new = old / safe, new / safe
        invalid = (scale <= 0) | ~np.isfinite(scale)
        if kind in {'triangle', 'quad'}:
            corners = [(0, 1, 2)] if kind == 'triangle' else [(i, (i + 1) % 4, (i - 1) % 4) for i in range(4)]
            for a, b, c in corners:
                previous = np.cross(old[:, b] - old[:, a], old[:, c] - old[:, a])
                current = np.cross(new[:, b] - new[:, a], new[:, c] - new[:, a])
                invalid |= np.einsum('ij,ij->i', previous, current) <= 0
            if kind == 'quad':
                reference = np.cross(new[:, 1], new[:, 2])
                for a, b, c in corners:
                    current = np.cross(new[:, b] - new[:, a], new[:, c] - new[:, a])
                    invalid |= np.einsum('ij,ij->i', reference, current) <= 0
        elif kind in {'tetra', 'tetra10', 'wedge', 'pyramid'}:
            splits = {'tetra': [(0, 1, 2, 3)], 'tetra10': [(0, 1, 2, 3)],
                      'wedge': [(0, 1, 2, 3), (1, 2, 3, 4), (2, 3, 4, 5)],
                      'pyramid': [(0, 1, 2, 4), (0, 2, 3, 4)]}[kind]
            for a, b, c, d in splits:
                for p in (old, new):
                    invalid |= np.einsum('ij,ij->i', p[:, b] - p[:, a], np.cross(p[:, c] - p[:, a], p[:, d] - p[:, a])) <= 0
            if kind == 'tetra10':
                from ..application.tet10_geometry import certify_straight_tet10
                for i, p in enumerate(after[cells]):
                    invalid[i] |= not certify_straight_tet10(p.tolist())['certified_positive']
        elif kind == 'hexahedron':
            from itertools import product
            from ..application.mesh_edit_candidates import _hex_jacobian
            for i, p in enumerate(new):
                invalid[i] |= any(_hex_jacobian(p, *sample)[0] <= 0 for sample in product((-1., 0., 1.), repeat=3))
        else:
            invalid |= np.linalg.norm(new[:, 1] - new[:, 0], axis=1) <= 0
        if np.any(invalid):
            issues.append({'family': kind, 'element_indices': np.flatnonzero(invalid).tolist(),
                           'reason': 'Generated or seam-locked elements are degenerate, inverted, or have reversed orientation.'})
    return issues


@dataclass
class SurfaceCandidate:
    stamp: tuple
    points: np.ndarray
    node_ids: tuple
    parts: tuple
    retired_node_ids: tuple
    retired_element_keys: tuple
    retained_seam_node_ids: tuple
    blocked: list = field(default_factory=list)
    diagnostics: list = field(default_factory=list)
    _states: dict = field(default_factory=dict, repr=False)
    _additions: tuple = field(default_factory=tuple, repr=False)
    _source_hashes: tuple = field(default_factory=tuple, repr=False)
    ended: bool = False

    @property
    def admissible(self):
        return not self.blocked and not self.ended

    def cancel(self):
        self.ended = True


class SurfaceRemesh:
    """Replace bound PARTs or their exactly recorded CAD face subsets."""

    def __init__(self, session):
        self.session = session
        with session._lock:
            session._check_model_edit(None, None)
            if session._relations_resource().snapshot()['stale_targets']:
                raise PrepError('stale_mesh_targets', 'Resolve stale mesh targets before remeshing.')
            self.stamp = _stamp(session)
            self.resources = {r.id: r for r in session._deck_resources()}
            self.lines = {r.id: r.render().decode('latin1').splitlines(keepends=True) for r in self.resources.values()}
            self.view = session.mesh_view(mutable=True)
            self.bindings = defaultdict(list)
            for binding in model_bindings(session):
                self.bindings[binding['native_part_id']].append(binding)
            from ..application.feature_archives import load_feature
            archive = load_feature(session, 'cad-mesh-sources') or {'data': {}}
            ancestry = archive['data'].get('face_ancestry', {})
            if not isinstance(ancestry, dict):
                raise PrepError('invalid_face_ancestry', 'CAD face ancestry metadata is unreadable.')
            self.ancestry_cards = set(ancestry)

    def prepare(self, points, parts, *, length_unit, recipe=None, seam_tolerance=None, _empty_parts=(), new_parts=()):
        """Parts contain existing native ``part_id``, new blocks and CAD binding.

        Retained seam coordinates are locked, not merely welded to a nearby
        point. ``seam_tolerance`` is a coordinate matching tolerance in model
        units; it does not authorize movement or cross-body node merging.
        """
        session = self.session
        with session._lock:
            if _stamp(session) != self.stamp:
                raise PrepError('stale_surface_candidate', 'The model changed before preparation.')
            rows = tuple(parts)
            if not rows or any(type(p.get('part_id')) is not int or p['part_id'] < 1 for p in rows):
                raise PrepError('invalid_part_selection', 'Select existing positive native PART IDs.')
            allocator = NativeIdAllocator(session)
            new_rows = tuple(dict(row, part_id=allocator.reserve('PART')[0]) for row in new_parts)
            new_ids = {row['part_id'] for row in new_rows}
            rows = (*rows, *new_rows)
            selected = {p['part_id'] for p in rows}
            empty_parts = frozenset(_empty_parts) | new_ids
            if not empty_parts <= selected:
                raise PrepError('invalid_part_selection', 'Empty part scope must be part of this candidate.')
            if len(selected) != len(rows):
                raise PrepError('invalid_part_selection', 'Select each existing PART once.')
            target = session._model_resource(None)
            if (target.unit_context().get('global') or {}).get('length') != length_unit:
                raise PrepError('unit_mismatch', 'Generated and model length units must match.')
            xyz = _validated_points(points)
            prepared, owners, bindings, properties_by_part, blocked = [], {}, {}, {}, []
            partial, new_assignments = {}, {}
            for row in rows:
                blocks = _validated_blocks(len(xyz), row['blocks'])
                dimension = {FAMILIES[k][2] for k in blocks}
                if len(dimension) != 1:
                    raise PrepError('incompatible_property', 'Each PART requires one element dimension.')
                if row['part_id'] in new_ids:
                    owner, card = target, None
                    _, _, mat = session._unique_card(row.get('material_id'), 'MAT')
                    _, _, prop = session._unique_card(row.get('property_id'), 'PROP')
                    property_id = prop[1]
                    new_assignments[row['part_id']] = (mat[1], property_id, row.get('name', 'New CAD region'))
                else:
                    matches = session._native_matches('PART', row['part_id'])
                    if len(matches) != 1:
                        raise PrepError('ambiguous_reference', f"PART {row['part_id']} is missing or repeated.")
                    owner = self.resources[matches[0]['resource_id']]
                    card = owner.card(matches[0]['id'])
                    data = [self.lines[owner.id][i] for i in card.data]
                    try:
                        property_id = int(data[1][:10])
                    except (IndexError, ValueError) as exc:
                        raise PrepError('invalid_part', 'The selected PART property is unreadable.') from exc
                owners[row['part_id']] = (owner, card)
                properties = session._native_matches('PROP', property_id)
                if len(properties) != 1:
                    raise PrepError('ambiguous_reference', 'The selected PART property is missing or repeated.')
                propname = properties[0]['keyword'].upper().strip('/').split('/')[1]
                properties_by_part[row['part_id']] = properties[0]['keyword']
                if propname not in PROPERTY_FAMILIES_BY_DIMENSION.get(next(iter(dimension)), ()):
                    raise PrepError('incompatible_property', 'Keep the existing PART and choose mesh dimension compatible with its property.')
                old_bindings = self.bindings.get(row['part_id'], ())
                old = old_bindings[0] if len(old_bindings) == 1 else None
                binding = dict(row.get('cad_binding') or old or {}, native_part_id=row['part_id'])
                binding.pop('resource_id', None)
                # Source bytes are checked once per source by _archive after
                # all regions are prepared, before any document mutation.
                validate_binding(binding)
                if _ownership(binding) is None:
                    blocked.append({'part_id': row['part_id'], 'reason': 'The replacement has no verified CAD face/body ownership.'})
                elif row['part_id'] in empty_parts and old is None:
                    pass  # CadPartFill has checked the authoritative CAD archive.
                elif _ownership(old) is None:
                    blocked.append({'part_id': row['part_id'], 'reason': 'Existing CAD body ownership is unknown; a surface label or proximity is not body evidence.'})
                elif old.get('cad_uid') and binding.get('cad_uid') != old['cad_uid']:
                    blocked.append({'part_id': row['part_id'], 'reason': 'Replacement must preserve the exact existing CAD document body identity.'})
                elif _ownership(old) != _ownership(binding):
                    old_faces, new_faces = set(old.get('face_ids', ())), set(binding.get('face_ids', ()))
                    subset = (new_faces < old_faces and old['shape_sha256'] == binding['shape_sha256']
                        and old.get('cad_uid') == binding.get('cad_uid')
                        and all(old['face_body_ids'].get(str(face)) == binding['face_body_ids'].get(str(face)) for face in new_faces)
                        and row.get('cad_face_ids') is not None)
                    if subset:
                        from .cad_mesh_ancestry import exact_part_face_map
                        mapping = exact_part_face_map(session, old, include_deleted=True)
                        partial[row['part_id']] = (new_faces, mapping)
                        # PART ownership includes the unaffected native faces.
                        original_path = binding.get('source_original_path')
                        binding = dict(old, shape_path=binding['shape_path'])
                        if original_path is not None:
                            binding['source_original_path'] = original_path
                        binding.pop('resource_id', None)
                    else:
                        blocked.append({'part_id': row['part_id'], 'reason': 'Replacement source, faces or body ownership differ; a face subset needs exact current element ancestry and generated face tags.'})
                elif card is not None and card.id in self.ancestry_cards:
                    from .cad_mesh_ancestry import exact_part_face_map
                    mapping = exact_part_face_map(session, old, include_deleted=True)
                    if any(value.get('deleted') for value in mapping.values()):
                        partial[row['part_id']] = (set(old['face_ids']), mapping)
                bindings[row['part_id']] = binding
                prepared.append((row, blocks))
            all_cells = tuple(self.view['cells'])
            removed = tuple(c for c in all_cells if c.get('part_id') in selected and
                (c['part_id'] not in partial or partial[c['part_id']][1][_key(c)]['face_id'] in partial[c['part_id']][0]))
            historical = tuple(value['cell'] for faces, mapping in partial.values() for value in mapping.values()
                if value.get('deleted') and value['face_id'] in faces)
            retained_history = tuple(value['cell'] for faces, mapping in partial.values() for value in mapping.values()
                if value.get('deleted') and value['face_id'] not in faces)
            restored_parts = {cell['part_id'] for cell in historical}
            # Deleted provenance remains authoritative until that face is
            # replaced; never silently reuse an untouched historical identity.
            reserved_elements, reserved_nodes = set(), set()
            for _, mapping in partial.values():
                for value in mapping.values():
                    if value.get('deleted'):
                        reserved_elements.add(value['cell']['id'])
                        reserved_nodes.update(value['cell']['nodes'])
            meshed_parts = {c['part_id'] for c in removed}
            if meshed_parts & empty_parts or meshed_parts | empty_parts | restored_parts != selected:
                raise PrepError('empty_mesh', 'Every selected PART must contain an existing mesh to replace.')
            replacement_rows = {row['part_id']: row for row in rows}
            native_shell_rows = {}
            for cell in removed:
                if cell['formulation'] not in {'SHELL', 'SH4N', 'SH3N'}:
                    continue
                resource = self.resources[cell['resource_id']]
                card = resource.card(cell['card_id'])
                key = (resource.id, card.id)
                if key not in native_shell_rows:
                    native_shell_rows[key] = {int(self.lines[resource.id][i][:10]): self.lines[resource.id][i] for i in card.data}
                line = native_shell_rows[key][cell['id']]
                for name, start, stop in (('physical thickness', 80, 100), ('orientation angle', 60, 80)):
                    raw = line[start:stop].strip()
                    if not raw:
                        continue
                    try:
                        value = float(raw.replace('D', 'E').replace('d', 'e'))
                    except ValueError:
                        value = float('nan')
                    if value == 0:
                        continue
                    if name == 'physical thickness' and replacement_rows[cell['part_id']].get('thickness') is not None:
                        continue
                    blocked.append({'part_id': cell['part_id'], 'element_id': cell['id'],
                        'reason': f'Existing element {name} would be lost. Supply a verified replacement field mapping before remeshing; automatic mapping is not implemented.'})
            retired_keys, outside, retired_nodes, seams, node_xyz = self._retirement(removed, bindings, blocked,
                historical=historical, retained_history=retained_history)
            used_indices = sorted({int(i) for _, blocks in prepared for a in blocks.values() for i in a.flat})
            scale = max(float(np.ptp(xyz, axis=0).max()), 1.0)
            tolerance = scale * 1e-10 if seam_tolerance is None else float(seam_tolerance)
            if not np.isfinite(tolerance) or tolerance < 0:
                raise PrepError('invalid_tolerance', 'Seam matching tolerance must be finite and nonnegative.')
            node_ids = [None] * len(xyz)
            before_lock = xyz.copy()
            if seams:
                from scipy.spatial import cKDTree
                tree = cKDTree(xyz[used_indices])
                near = tree.query_ball_point([node_xyz[n] for n in sorted(seams)], tolerance)
            else:
                near = []
            for node, candidates in zip(sorted(seams), near):
                matches = [used_indices[i] for i in candidates if np.linalg.norm(xyz[used_indices[i]] - node_xyz[node]) <= tolerance]
                if len(matches) != 1 or node_ids[matches[0]] is not None:
                    blocked.append({'node_id': node, 'reason': 'The generated mesh must contain exactly one matching locked seam node.'})
                    continue
                index = matches[0]
                node_ids[index] = node
                xyz[index] = node_xyz[node]  # Preserve exact existing coordinates.
            # Keeping every old boundary point is insufficient: a generated
            # extra vertex can split an old edge and leave a hanging node.
            # Require the exact native interface edges, without spatial
            # inference, in the complete generated surface boundary.
            old_edges, outside_edges = _shell_edges((*removed, *historical)), _shell_edges((*outside, *retained_history))
            generated_edges = Counter()
            for _, blocks in prepared:
                for kind, cells in blocks.items():
                    if kind not in {'triangle', 'quad'}:
                        continue
                    for cell in cells:
                        for i in range(len(cell)):
                            a, b = node_ids[int(cell[i])], node_ids[int(cell[(i + 1) % len(cell)])]
                            if a is not None and b is not None:
                                generated_edges[tuple(sorted((a, b)))] += 1
            for edge in old_edges.keys() & outside_edges.keys():
                if not set(edge) <= seams:continue  # No surviving native edge to preserve.
                if old_edges[edge] != 1 or outside_edges[edge] != 1 or generated_edges[edge] != 1:
                    blocked.append({'node_ids': list(edge),
                        'reason': 'The generated surface must preserve each exact native interface edge; added boundary subdivisions or nonmanifold joins are not conforming.'})
            if new_ids:
                from scipy.spatial import cKDTree
                for row, blocks in prepared:
                    if row['part_id'] not in new_ids: continue
                    binding = bindings[row['part_id']]
                    body = _body(binding)
                    neighbors = set()
                    for cell in outside:
                        candidates = self.bindings.get(cell['part_id'], ())
                        if len(candidates) != 1 or candidates[0]['shape_sha256'] != binding['shape_sha256']: continue
                        if _body(candidates[0]) == body or body is None or _body(candidates[0]) is None:
                            neighbors.update(cell['nodes'])
                    if not neighbors: continue
                    if any(node not in node_xyz for node in neighbors):
                        raise PrepError('ambiguous_node', 'An unselected same-body mesh has missing node coordinates.')
                    tree = cKDTree([node_xyz[node] for node in sorted(neighbors)])
                    indices = sorted({int(i) for cells in blocks.values() for i in cells.flat})
                    near = tree.query_ball_point(xyz[indices], tolerance)
                    for index, matches in zip(indices, near):
                        if matches and node_ids[index] is None:
                            blocked.append({'part_id': row['part_id'], 'point_index': index,
                                'reason': 'A new CAD region touches an unselected same-body mesh without a proven locked interface. Include that neighboring face in the replacement.'})
            for row, blocks in prepared:
                blocked.extend(dict(issue, part_id=row['part_id']) for issue in _geometry_issues(before_lock, xyz, blocks))
            allocator.used.setdefault('NODE', set()).difference_update(retired_nodes)
            remaining_ids = {c['id'] for c in outside}
            retired_only = {c['id'] for c in removed} - remaining_ids
            allocator.used.setdefault('ELEMENT', set()).difference_update(retired_only)
            allocator.used['ELEMENT'].update(reserved_elements)
            allocator.used['NODE'].update(reserved_nodes)
            free = [i for i in used_indices if node_ids[i] is None]
            if free:
                for index, node in zip(free, allocator.reserve('NODE', len(free))):
                    node_ids[index] = node
            states, drafts = {}, {}
            retired_cards = {(c['resource_id'], c['card_id']) for c in removed}
            retained_cards = {(c['resource_id'], c['card_id']) for c in outside}
            retired_ids_by_card = defaultdict(set)
            for cell in removed: retired_ids_by_card[(cell['resource_id'], cell['card_id'])].add(cell['id'])
            for resource in self.resources.values():
                draft = _DeckBatch(resource)
                for card in resource.cards:
                    removed_lines = set()
                    if (resource.id, card.id) in retired_cards:
                        if (resource.id, card.id) in retained_cards:
                            identifiers = retired_ids_by_card[(resource.id, card.id)]
                            removed_lines = {i for i in card.data if int(self.lines[resource.id][i][:10]) in identifiers}
                        else: removed_lines = set(card.data)
                    elif card.keyword.upper().strip('/').split('/')[0] == 'NODE':
                        removed_lines = {i for i in card.data if int(self.lines[resource.id][i][:10]) in retired_nodes}
                    if removed_lines:
                        text = ''.join(line for i, line in enumerate(self.lines[resource.id][card.start:card.stop], card.start) if i not in removed_lines)
                        draft.replace(card, text)
                if draft.state != resource.snapshot():
                    drafts[resource.id] = draft
            def draft_for(resource):
                if resource.id not in drafts:
                    drafts[resource.id] = _DeckBatch(resource)
                return drafts[resource.id]
            if free:
                text = '/NODE' + target.newline + ''.join(integer(node_ids[i]) + ''.join(real(float(v)) for v in xyz[i]) + target.newline for i in free)
                draft = draft_for(target)
                draft.insert([text])
            records = []
            ancestry = []
            for row, blocks in prepared:
                part_id = row['part_id']
                owner, part_card = owners[part_id]
                # Publish into the first existing mesh resource for this PART.
                mesh_owner = self.resources[next((c['resource_id'] for c in removed if c['part_id'] == part_id), owner.id)]
                draft = draft_for(mesh_owner)
                if part_id in new_ids:
                    mat_id, prop_id, name = new_assignments[part_id]
                    draft.insert([mesh_owner.newline.join([f'/PART/{part_id}', title(name),
                        encode_binding(bindings[part_id]), integer(prop_id)+integer(mat_id)+f'{0:10d}', ''])])
                element_ids = allocator.reserve('ELEMENT', sum(map(len, blocks.values())))
                cursor, texts = 0, []
                for kind, connectivity in blocks.items():
                    lines = [f'/{FAMILIES[kind][0]}/{part_id}']
                    for cell in connectivity:
                        nodes = [node_ids[int(i)] for i in cell]
                        eid = element_ids[cursor]
                        cursor += 1
                        if kind == 'tetra10':
                            from ..application.tet10_geometry import native_tet10_nodes
                            lines.extend([integer(eid), ''.join(integer(n) for n in native_tet10_nodes(nodes))])
                        else:
                            lines.append(integer(eid) + ''.join(integer(n) for n in nodes))
                    texts.append(mesh_owner.newline.join(lines) + mesh_owner.newline)
                if row.get('thickness') is not None:
                    from .thickness import apply_shell_thickness
                    texts = apply_shell_thickness(texts, blocks, element_ids, row['thickness'],
                        property_keyword=properties_by_part[part_id])
                draft.insert(texts)
                binding = bindings[part_id]
                if part_card is not None:
                    original = self.lines[owner.id][part_card.start:part_card.stop]
                    lines = [encode_binding(binding) + owner.newline if line.startswith(PREFIX) else line for line in original]
                    if part_id in empty_parts and not any(line.startswith(PREFIX) for line in original):
                        lines.insert(2, encode_binding(binding) + owner.newline)
                    if row.get('cad_binding') is not None and ''.join(lines) != ''.join(original):
                        pd = draft_for(owner)
                        pd.replace(part_card, ''.join(lines))
                records.append({'part_id': part_id, 'element_ids': tuple(element_ids), 'cad_binding': binding})
                from .cad_mesh_ancestry import ancestry_spec
                spec = ancestry_spec(row, blocks, element_ids, binding)
                if part_id in partial:
                    faces, mapping = partial[part_id]
                    spec['retained'] = [value for value in mapping.values() if value['face_id'] not in faces]
                ancestry.append(spec)
            for rid, draft in drafts.items():
                if is_readonly(self.resources[rid]):
                    blocked.append({'resource_id': rid, 'reason': 'Solver-written initial-state includes are read-only.'})
                states[rid] = draft.finish()
            relations = session._relations_resource()
            relation_state = relations.snapshot()
            for rid in drafts:
                relation_state['mesh_revisions'][rid] = relation_state['mesh_revisions'].get(rid, 0) + 1
            states[relations.id] = relation_state
            additions, sources = self._archive(states, records, recipe, ancestry)
            return SurfaceCandidate(self.stamp, xyz, tuple(node_ids), tuple(records), tuple(sorted(retired_nodes)),
                                    tuple(sorted(retired_keys)), tuple(sorted(seams)), blocked,
                                    ['Existing PART assignments and comments are preserved; native references are checked before replacement.'],
                                    states, additions, sources)

    def preflight(self, part_ids, *, face_ids_by_part=None):
        """Check exact existing PART dependencies before a CAD preview worker starts.

        This is a read-only first gate. Generation, seam matching, field mapping,
        and commit still perform their complete candidate checks afterwards.
        """
        with self.session._lock:
            if _stamp(self.session) != self.stamp:
                raise PrepError('stale_surface_candidate', 'The model changed before replacement review.')
            selected = set(part_ids)
            if not selected or any(type(pid) is not int or pid <= 0 for pid in selected):
                raise PrepError('invalid_part_selection', 'Select positive native PART IDs.')
            bindings, blocked = {}, []
            for pid in sorted(selected):
                matches = self.session._native_matches('PART', pid)
                if len(matches) != 1 or len(self.bindings.get(pid, ())) != 1:
                    raise PrepError('ambiguous_reference', f'PART {pid} has no unique native CAD binding.')
                bindings[pid] = self.bindings[pid][0]
                if _ownership(bindings[pid]) is None:
                    blocked.append({'part_id': pid, 'reason': 'Existing CAD face/body ownership is unverified.'})
                if is_readonly(self.resources[matches[0]['resource_id']]):
                    blocked.append({'part_id': pid, 'reason': 'The native PART is in a read-only resource.'})
            maps = {}
            if set(face_ids_by_part or {}) - selected:
                raise PrepError('invalid_part_selection', 'Face scope must name selected PARTs.')
            for pid in selected:
                bound = set(bindings[pid].get('face_ids', ()))
                faces = set((face_ids_by_part or {}).get(pid, bound))
                if not faces or not faces <= bound:
                    raise PrepError('invalid_part_selection', 'Selected faces must belong to the exact bound PART.')
                part = self.session._native_matches('PART', pid)[0]
                if faces < bound or part['id'] in self.ancestry_cards:
                    from .cad_mesh_ancestry import exact_part_face_map
                    maps[pid] = (faces, exact_part_face_map(self.session, bindings[pid], include_deleted=True))
            removed = tuple(c for c in self.view['cells'] if c.get('part_id') in selected and
                (c['part_id'] not in maps or maps[c['part_id']][1][_key(c)]['face_id'] in maps[c['part_id']][0]))
            historical = tuple(value['cell'] for faces, mapping in maps.values() for value in mapping.values()
                if value.get('deleted') and value['face_id'] in faces)
            retained_history = tuple(value['cell'] for faces, mapping in maps.values() for value in mapping.values()
                if value.get('deleted') and value['face_id'] not in faces)
            if {c['part_id'] for c in (*removed, *historical)} != selected:
                raise PrepError('empty_mesh', 'A selected replacement PART has no existing mesh.')
            _, _, retired_nodes, seams, _ = self._retirement(removed, bindings, blocked,
                historical=historical, retained_history=retained_history)
            for cell in removed:
                if is_readonly(self.resources[cell['resource_id']]):
                    blocked.append({'part_id': cell['part_id'], 'reason': 'Existing mesh is in a read-only resource.'})
            return {'blocked': tuple(blocked), 'element_count': len(removed),
                    'deleted_element_count': len(historical),
                    'retired_node_count': len(retired_nodes), 'retained_node_count': len(seams),
                    'part_counts': {pid: sum(c['part_id'] == pid for c in removed) for pid in sorted(selected)}}

    def _retirement(self, removed, bindings, blocked, *, historical=(), retained_history=()):
        all_cells = tuple(self.view['cells'])
        if any(c.get('parse_error') or not c.get('nodes') for c in all_cells):
            raise PrepError('mesh_inventory_incomplete', 'Repair unreadable native elements before checking remesh joins.')
        retired_keys = {_key(c) for c in removed}
        outside = tuple(c for c in all_cells if _key(c) not in retired_keys)
        old_nodes = {n for c in removed for n in c['nodes']}
        node_xyz = {int(n): np.asarray(p, dtype=float) for n, p in zip(self.view['node_ids'], self.view['points'])}
        outside_nodes = {n for c in outside for n in c['nodes']}
        outside_nodes.update(n for c in retained_history for n in c['nodes'] if n in node_xyz)
        historical_nodes = {n for c in historical for n in c['nodes']}
        seams = (old_nodes | historical_nodes) & outside_nodes
        retired_nodes = old_nodes - seams
        counts = self.session._raw_node_counts()
        if any(len(self.view['node_resources'].get(n, ())) != 1 or counts.get(n) != 1 or n not in node_xyz for n in old_nodes | seams):
            raise PrepError('ambiguous_node', 'Selected mesh has missing or multiply defined node IDs.')
        node_bodies = defaultdict(set)
        for cell in (*removed, *historical):
            for node in cell['nodes']:
                node_bodies[node].add(_body(bindings[cell['part_id']]))
        for cell in (*outside, *retained_history):
            shared = set(cell['nodes']) & seams
            if not shared:
                continue
            candidates = self.bindings.get(cell['part_id'], ())
            body = _body(candidates[0]) if len(candidates) == 1 else None
            if body is None or any(node_bodies[node] != {body} for node in shared):
                blocked.append({'part_id': cell['part_id'], 'element_id': cell['id'], 'node_ids': sorted(shared),
                                'reason': 'The selected mesh is joined to another or unproved CAD body.'})
        self._references(removed, retired_nodes, blocked)
        if historical:self._references(historical, set(), blocked)
        return retired_keys, outside, retired_nodes, seams, node_xyz

    def _references(self, removed, retired_nodes, blocked):
        registry = CardRegistry.builtin()
        version = declared_version(self.session) or 2026
        retired_cards = {(c['resource_id'], c['card_id']) for c in removed}
        removed_ids = {c['id'] for c in removed}
        for resource in self.resources.values():
            for card in resource.cards:
                if (resource.id, card.id) in retired_cards or card.keyword.upper() == '/NODE':
                    continue
                try:
                    schema = registry.get(card.keyword, version)
                    parsed = CardDocument(self.session.card_text(card.id), schema, version)
                except CardError as exc:
                    # Unknown native syntax cannot certify a numeric dependency.
                    tokens = {abs(int(t)) for i in card.data for t in self.lines[resource.id][i].split() if t.lstrip('+-').isdigit()}
                    if tokens & (removed_ids | retired_nodes):
                        blocked.append({'card_id': card.id, 'keyword': card.keyword, 'reason': 'An unmodeled layout may reference retiring entities.', 'detail': str(exc)})
                    continue
                scope = _element_scope(card.keyword)
                applicable = {c['id'] for c in removed if scope is None or c['formulation'] in scope}
                invalid, affected = [], []
                for value in parsed.fields:
                    if value.spec.role != 'reference' or value.spec.reference not in {'NODE', 'ELEM'}:
                        continue
                    targets = retired_nodes if value.spec.reference == 'NODE' else applicable
                    if value.error and targets:
                        invalid.append(value.path)
                    elif isinstance(value.value, int) and abs(value.value) in targets:
                        affected.append(value.path)
                if invalid or affected:
                    blocked.append({'card_id': card.id, 'keyword': card.keyword, 'fields': affected, 'invalid_fields': invalid,
                                    'reason': 'A native reference targets retiring mesh entities; resolve it before remeshing.'})

    def _archive(self, states, records, recipe, ancestry):
        from ..application.feature_archives import FeatureArchive, load_feature
        archive = load_feature(self.session, 'cad-mesh-sources') or {'data': {'sources': {}}, 'files': {}}
        hashes, checked = [], {}
        for record in records:
            binding = record['cad_binding']
            path = Path(binding['shape_path'])
            key = (str(path.resolve()), binding['shape_sha256'])
            if key in checked:
                continue
            raw = path.read_bytes()
            digest = sha256(raw).hexdigest()
            if digest != binding['shape_sha256']:
                raise PrepError('cad_source_changed', 'The CAD source changed during replacement preparation.')
            asset = digest + '/source' + path.suffix.lower()
            archive['files'][asset] = raw
            archive['data'].setdefault('sources', {})[digest] = {'asset': asset, 'length_unit': binding['length_unit'], 'original_name': path.name}
            hashes.append((str(path), digest))
            checked[key] = digest
        if recipe is not None:
            part_ids = [r['part_id'] for r in records]
            entries = archive['data'].setdefault('recipes', {})
            previous = [k for k, v in entries.items() if set(v.get('part_ids', ())) == set(part_ids)]
            key = previous[0] if len(previous) == 1 else str(uuid4())
            entries[key] = dict(deepcopy(recipe), part_ids=part_ids, source_sha256=records[0]['cad_binding']['shape_sha256'])
        from .cad_mesh_ancestry import stage_ancestry
        stage_ancestry(self.session, states, archive, ancestry)
        feature = FeatureArchive(self.session.document.id, 'cad-mesh-sources', archive['data'], archive['files'])
        states[feature.id] = feature.snapshot()
        additions = () if feature.id in self.session.document.resources else (feature,)
        return additions, tuple(hashes)

    def commit(self, candidate):
        session = self.session
        with session._lock:
            session._check_model_edit(candidate.stamp[1], candidate.stamp[0])
            if candidate.ended or _stamp(session) != candidate.stamp:
                raise PrepError('stale_surface_candidate', 'Prepare a fresh CAD remesh candidate.')
            if candidate.blocked:
                raise PrepError('remesh_dependencies', 'Resolve the remesh ownership, seam or reference diagnostics.', {'blocked': candidate.blocked})
            if session._relations_resource().snapshot()['stale_targets']:
                raise PrepError('stale_mesh_targets', 'Resolve stale mesh targets before replacement.')
            for path, digest in candidate._source_hashes:
                if sha256(Path(path).read_bytes()).hexdigest() != digest:
                    raise PrepError('cad_source_changed', 'The CAD source changed after replacement preparation.')
            from .cad_bindings import protect_cad_sources
            with protect_cad_sources(session, [part.get('cad_binding') for part in candidate.parts]):
                change = session.dispatcher.execute_many(deepcopy(candidate._states), 'Replace selected CAD mesh',
                    additions=candidate._additions, expected_revision=session.document.revision, kind='structure')
            candidate.ended = True
            return {'node_ids': candidate.node_ids, 'parts': list(candidate.parts), 'retained_seam_node_ids': candidate.retained_seam_node_ids,
                    'change': change.to_dict() if change else None, 'diagnostics': list(candidate.diagnostics)}
