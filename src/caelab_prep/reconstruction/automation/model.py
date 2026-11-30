"""Material/property, node-group and rigid-connector application actions.

The live owner enforces grants, current document handles and idle state.
Selection-derived requests are bound to explicit nodes before an approval is
queued, because changing the selection does not change the document revision.
All mutations reuse the same native commands as the application UI.
"""
from __future__ import annotations

from uuid import UUID

from ...cae_core import PrepError
from ...radioss.modeling import title as native_title
from ..connectors.service import adopt_plan, rbe2_plan


def _object(properties, required=()):
    return {'type':'object', 'properties':properties, 'required':list(required),
            'additionalProperties':False}


_ID = {'oneOf':[{'type':'integer', 'minimum':1}, {'type':'string', 'format':'uuid'}]}
_NODES = {'type':'array', 'minItems':1, 'uniqueItems':True,
          'items':{'type':'integer', 'minimum':1}}
_TITLE = {'type':'string'}


class ModelAutomation:
    actions = {name:{'read_level':'full', 'write':True, 'long':False} for name in (
        'model.assign_part', 'model.create_node_group', 'model.create_rbe2')}
    schemas = {
        'model.assign_part':_object({'part':_ID, 'material':_ID, 'property':_ID}, ['part']),
        'model.create_node_group':_object({'nodes':_NODES, 'title':_TITLE}),
        'model.create_rbe2':_object({'nodes':_NODES, 'title':_TITLE,
            'centre_node':{'type':'integer', 'minimum':1},
            'dof':{'type':'array', 'minItems':6, 'maxItems':6,
                   'items':{'type':'integer', 'enum':[0,1]}, 'default':[1,1,1,1,1,1]}}),
    }

    def __init__(self, host, policy):
        self.host, self.session, self.policy = host, host.session, policy

    def _card(self, value, namespace):
        if type(value) is int:
            if value < 1:
                raise PrepError('invalid_reference', 'Native IDs must be positive integers.')
            matches = self.session._native_matches(namespace, value)
            if len(matches) != 1:
                raise PrepError('dangling_reference' if not matches else 'ambiguous_reference',
                                'The native card ID must resolve to exactly one source.',
                                {'namespace':namespace, 'native_id':value})
            value = matches[0]['id']
        elif isinstance(value, str):
            try:
                UUID(value)
            except ValueError:
                raise PrepError('invalid_reference', 'Supply a card UUID or integer native ID.') from None
        else:
            raise PrepError('invalid_reference', 'Supply a card UUID or integer native ID.')
        self.session._unique_card(value, namespace)
        return value

    def prepare(self, action, arguments):
        if action not in self.actions or not isinstance(arguments, dict):
            raise PrepError('invalid_request', 'Unknown model action or invalid arguments.')
        schema = self.schemas[action]
        if set(arguments) - schema['properties'].keys() or set(schema['required']) - arguments.keys():
            raise PrepError('invalid_request', 'Arguments do not match the model action schema.')
        values = dict(arguments)
        if action == 'model.assign_part':
            if not {'material', 'property'} & values.keys():
                raise PrepError('invalid_request', 'Supply a material, a property, or both.')
            for key, namespace in (('part','PART'), ('material','MAT'), ('property','PROP')):
                if key in values:
                    values[key] = self._card(values[key], namespace)
            return values
        if 'title' in values and not isinstance(values['title'], str):
            raise PrepError('invalid_request', 'The title must be text.')
        if 'title' in values:
            native_title(values['title'])
        if 'nodes' not in values:
            selection = self.session.selection()
            if selection['kind'] != 'node' or not selection['ids']:
                raise PrepError('invalid_selection', 'Select nodes first or supply explicit node IDs.')
            values['nodes'] = list(selection['ids'])
        nodes = values['nodes']
        if not isinstance(nodes, list) or any(type(node) is not int for node in nodes):
            raise PrepError('invalid_request', 'Node IDs must be an array of positive integers.')
        values['nodes'] = sorted(self.session._node_members(nodes))
        if action == 'model.create_rbe2':
            if 'centre_node' in values:
                master = values['centre_node']
                if type(master) is not int:
                    raise PrepError('invalid_request', 'The centre node must be a positive integer.')
                self.session._node_members([master])
                if master in values['nodes']:
                    raise PrepError('invalid_request', 'The centre node must be separate from the dependent nodes.')
            if 'dof' in values:
                flags = values['dof']
                if (not isinstance(flags, list) or len(flags) != 6
                        or any(type(v) is not int or v not in (0,1) for v in flags) or not any(flags)):
                    raise PrepError('invalid_request', 'Choose six 0/1 DOFs with at least one enabled.')
        return values

    def dispatch(self, action, arguments):
        with self.session._lock:
            values = self.prepare(action, arguments)
            stamp = {'expected_document_id':self.session.document.id,
                     'expected_revision':self.session.document.revision}
            if action == 'model.assign_part':
                result = self.session.assign_part(values['part'],
                    material_id=values.get('material'), property_id=values.get('property'), **stamp)
                assignment = self.session.part_assignments(values['part'])
                response = {key:assignment[key] for key in (
                    'card_id','resource_id','native_part_id','native_material_id','native_property_id')}
            elif action == 'model.create_node_group':
                result = self.session.create_node_group(values.get('title', 'Node group'), values['nodes'], **stamp)
                _, _, identity = self.session._unique_card(result['card_id'], 'GRNOD')
                response = {'card_id':result['card_id'], 'node_group':identity[1], 'nodes':values['nodes']}
            else:
                try:
                    plan = rbe2_plan(self.session, values['nodes'], master=values.get('centre_node'),
                        flags=values.get('dof', [1]*6), name=values.get('title', 'Rigid connector'))
                    result = adopt_plan(self.session, plan)
                except ValueError as exc:
                    raise PrepError('invalid_request', str(exc)) from None
                response = {'rbe2':plan.metadata['constraint_ids'][0], 'centre_node':plan.metadata['master'],
                            'nodes':plan.metadata['dependent_nodes']}
                for card_id in result['card_ids']:
                    resource = self.session._find_card(card_id)
                    if resource.card(card_id).keyword.startswith('/GRNOD/NODE/'):
                        response['node_group'] = self.session._unique_card(card_id, 'GRNOD')[2][1]
            self.host.refresh_document()
            return {**response, 'revision':self.session.document.revision, 'change':result.get('change')}
