"""Concrete washer/rivet candidates with the existing live approval boundary."""
from __future__ import annotations
from collections.abc import Mapping
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import shutil
import weakref
from uuid import uuid4
from ...cae_core import PrepError
from ..cad.archive import load_document,materialize,store_worker_result
from ..cad_bindings import model_bindings
from ..results.automation import object_schema,validate,S
from ..connectors.geometry import Hole,HoleGroup
from ..connectors.bolts import bolt_plan
from ..connectors.service import adopt_plan
from ..sph.export import document_units


def number(low,high):return {'type':'number','minimum':low,'maximum':high}


UIDS={'type':'array','items':S,'minItems':2,'uniqueItems':True}
PARTS={'type':'array','items':{'type':'integer','minimum':1},'minItems':2,'uniqueItems':True}
EXPECTED=object_schema({'bodies':{'type':'array','items':S},'rings':{'type':'integer','minimum':0},
    'holes':{'type':'integer','minimum':0},
    'groups':{'type':'integer','minimum':0},'rbe2_cards':{'type':'integer','minimum':0},
    'new_nodes':{'type':'integer','minimum':0},'skipped_unmeshed':{'type':'integer','minimum':0},'candidate_sha256':S})
PARAMETERS=object_schema({'discovery':{'type':'string','enum':['cad','mesh']},'parts':PARTS,
    **{key:{'type':'number'} for key in ('d_min','d_max','pad','axis_tol_deg','min_span','max_span','circularity','area_ratio','rim_tolerance')}})


class ToolingAutomation:
    actions={
        'tooling.prepare_washers':{'read_level':'structure','write':False,'long':True,'view':True},
        'tooling.prepare_rivets':{'read_level':'full','write':False,'long':True,'view':True},
        'tooling.status':{'read_level':'structure','write':False,'long':False},
        'cad.make_washers':{'read_level':'structure','write':True,'long':False},
        'connectors.create_rivets':{'read_level':'full','write':True,'long':False}}
    schemas={
        'tooling.prepare_washers':object_schema({'body':S,'d_min':number(.1,1000),'d_max':number(.1,1000),'pad':number(.01,500)},['body']),
        'tooling.prepare_rivets':object_schema({'bodies':UIDS,'parts':PARTS,'discovery':{'type':'string','enum':['cad','mesh']},
            'd_min':number(.5,200),'d_max':number(.5,500),'axis_tol_deg':number(.1,45),'min_span':number(0,500),'max_span':number(.5,500),
            'circularity':number(.01,1),'area_ratio':{'type':'number','exclusiveMinimum':0},'rim_tolerance':{'type':'number','exclusiveMinimum':0}}),
        'tooling.status':object_schema({'plan_id':S},['plan_id']),
        'cad.make_washers':object_schema({'plan_id':S,'expected':EXPECTED,'parameters':PARAMETERS},['plan_id']),
        'connectors.create_rivets':object_schema({'plan_id':S,'expected':EXPECTED,'parameters':PARAMETERS},['plan_id'])}

    def __init__(self,host,policy,cad_adapter):
        self.host=host;self.session=host.session;self.policy=policy;self.cad=cad_adapter;self.plans={}
        reference=weakref.ref(self)
        def changed(*_):
            adapter=reference()
            if adapter is not None:
                for identity,plan in tuple(adapter.plans.items()):
                    if plan['state']=='candidate':adapter._settle(identity)
        self._unsubscribe=self.session.subscribe(changed)

    def _stamp(self):
        value=self.session.describe();return tuple(value[k] for k in ('document_id','document_epoch','revision'))

    def _bodies(self,identities):
        snapshot=load_document(self.session);all_bodies={body['uid']:body for body in snapshot['data']['bodies']}
        if len(all_bodies)!=len(snapshot['data']['bodies']):raise ValueError('CAD body identities are ambiguous.')
        if identities is None:identities=list(all_bodies)
        if any(identity not in all_bodies for identity in identities):raise ValueError('Choose current CAD body identities.')
        return snapshot,[all_bodies[identity] for identity in identities]

    @contextmanager
    def _input_folder(self):
        dialog=self.cad._dialog();process=dialog.process
        folder=dialog.root/('tooling-input-'+uuid4().hex);folder.mkdir()
        try:yield dialog,folder
        except Exception:
            # Validation/materialization can fail before there is a job receipt.
            # Never remove inputs after a new worker has acquired them.
            if dialog.process is process and folder.exists():shutil.rmtree(folder)
            raise

    def _start(self,kind,request,sources,input_folder):
        dialog=self.cad._dialog();stamp=self._stamp()
        native=dialog.start_job(request,adopt=False,worker_module='caelab_prep.reconstruction.automation.tooling_worker')
        handle=self.cad._record('import',dialog,native,retain_output=True)
        identity=handle['job_id'];self.plans[identity]={'kind':kind,'dialog_ref':weakref.ref(dialog),'workspace':dialog.workspace,
            'job':dialog.jobs[native],'input_folder':input_folder,'native_id':native,'stamp':stamp,
            'sources':sources,'state':'running','parameters':deepcopy(request['parameters'])}
        self.cad.listen(identity,self._job_updated);self.cad._observe(identity)
        return {**handle,'plan_id':identity,'model_changed':False,'status_action':'tooling.status','cancel_action':'cad.cancel'}

    def _job_updated(self,identity):self._settle(identity)

    def _discard_inputs(self,plan):
        folder=plan.get('input_folder')
        if folder is not None and folder.exists():shutil.rmtree(folder)
        plan.pop('input_folder',None)

    def _release(self,identity,plan):
        try:
            self._discard_inputs(plan)
            if not self.cad.release_outputs(identity):raise OSError(self.cad.jobs[identity].get('cleanup_error','Candidate cleanup is pending.'))
        except OSError as exc:plan['cleanup_error']=str(exc)
        else:plan.pop('cleanup_error',None);plan.pop('workspace',None)
        for key in ('native_plan','report','assets','folder','job'):plan.pop(key,None)

    def _washers(self,arguments):
        values={'d_min':4.,'d_max':10.,'pad':3.,**arguments};body_id=values.pop('body')
        if values['d_max']<values['d_min']:raise ValueError('Maximum hole diameter must be at least the minimum.')
        snapshot,bodies=self._bodies([body_id]);body=bodies[0]
        if body.get('metadata',{}).get('units')!='mm':raise ValueError('Washer action requires the normalized mm CAD body; its coordinate unit must be explicit.')
        with self._input_folder() as (dialog,folder):
            body,path=materialize(self.session,folder,body_id)[0]
            digest=hashlib.sha256(snapshot['files'][body['brep']]).hexdigest()
            return self._start('washers',{'operation':'washers_candidate','input_files':[str(path)],'body_metadata':[body],'parameters':values},[(body_id,digest)],folder)

    def _rivets(self,arguments):
        values={'discovery':'cad','d_min':2.,'d_max':30.,'axis_tol_deg':10.,'min_span':0.,'max_span':20.,
            'circularity':.3,'area_ratio':15.,'rim_tolerance':.1,**arguments}
        if values['d_max']<values['d_min'] or values['max_span']<values['min_span']:raise ValueError('Diameter and axial span intervals must be ordered.')
        if values['area_ratio']<=0 or values['rim_tolerance']<=0:raise ValueError('Area ratio and rim tolerance must be positive.')
        for key in ('bodies','parts'):
            if key in values and len(set(values[key]))!=len(values[key]):raise ValueError('Body and PART selections must not contain duplicates.')
        if values['discovery']=='cad' and 'parts' in values or values['discovery']=='mesh' and 'bodies' in values:
            raise ValueError('Choose CAD bodies for CAD discovery or native PART IDs for mesh discovery.')
        with self._input_folder() as (dialog,folder):
            view=self.session.mesh_view()
            if not view['cells']:raise ValueError('Generate or import an analysis mesh before preparing rivets.')
            sources=[];mappings=[];paths=[];bodies=[]
            if values['discovery']=='cad':
                snapshot,bodies=self._bodies(values.pop('bodies',None))
                if len(bodies)<2:raise ValueError('Rivets require at least two CAD bodies.')
                bindings=model_bindings(self.session,check_files=False)
                for body in bodies:
                    identity=body['uid'];raw=snapshot['files'][body['brep']];digest=hashlib.sha256(raw).hexdigest();sources.append((identity,digest))
                    _,path=materialize(self.session,folder,identity)[0];paths.append(str(path))
                    matching=[b for b in bindings if b.get('cad_uid')==identity]
                    if any(b['shape_sha256']!=digest for b in matching):raise ValueError('A selected CAD body has a stale analysis mesh binding.')
                    # Scan every selected body's geometry, including faces without a
                    # mesh binding. Bound faces below contribute actual native rims.
                    mappings.append({'body_id':identity,'shape_path':str(path),'shape_sha256':digest,'native_part_id':None,
                        'length_unit':body.get('metadata',{}).get('units'),'face_ids':None})
                    for binding in matching:
                        pid=binding['native_part_id']
                        if len(self.session._native_matches('PART',pid))!=1:raise ValueError('A mapped PART must have a unique native definition.')
                        mappings.append({'body_id':identity,'shape_path':str(path),'shape_sha256':digest,'native_part_id':pid,
                            'length_unit':body.get('metadata',{}).get('units'),'face_ids':binding.get('face_ids')})
            else:
                values['parts']=values.get('parts',sorted({cell['part_id'] for cell in view['cells'] if cell.get('part_id') is not None}))
                if len(values['parts'])<2:raise ValueError('Rivets require at least two native parts.')
                for pid in values['parts']:
                    if len(self.session._native_matches('PART',pid))!=1:raise ValueError('Every selected PART ID must resolve to one native source.')
            # Stream the frozen native projection. Converting the whole view to a
            # mutable copy and then a JSON string would retain two extra meshes.
            model_file=folder/'mesh.json'
            def encode(value):
                if isinstance(value,Mapping):return dict(value)
                raise TypeError('Unexpected value in native mesh projection.')
            with model_file.open('w',encoding='utf8') as stream:json.dump(view,stream,allow_nan=False,default=encode)
            request={'operation':'rivets_candidate','input_files':paths,'body_uids':[body['uid'] for body in bodies],
                     'mappings':mappings,'model_file':str(model_file),'model_length_unit':document_units(self.session).length_name,'parameters':values}
            return self._start('rivets',request,sources,folder)

    def _current(self,plan):
        if plan['stamp']!=self._stamp():raise ValueError('The native document changed after preparation; prepare the candidate again.')
        snapshot,bodies=self._bodies([uid for uid,_ in plan['sources']])
        by_id={body['uid']:body for body in bodies}
        if any(hashlib.sha256(snapshot['files'][by_id[uid]['brep']]).hexdigest()!=digest for uid,digest in plan['sources']):
            raise ValueError('Exact CAD geometry changed after preparation.')

    def _settle(self,identity):
        if identity not in self.plans:raise ValueError('Unknown tooling candidate.')
        plan=self.plans[identity]
        if plan['state'] in {'applied','failed','cancelled','stale'} and plan.get('cleanup_error'):self._release(identity,plan)
        if plan['state']=='candidate':
            try:self._current(plan)
            except Exception as exc:plan.update(state='stale',error=str(exc));self._release(identity,plan)
        if plan['state']!='running':return plan
        job=plan['job']
        if job['state']=='running':return plan
        if job['state']!='completed':
            plan.update(state=job['state'],error=job.get('error') or job.get('report',{}).get('error','Candidate failed.'))
            self._release(identity,plan);return plan
        try:
            self._current(plan);report=deepcopy(job['report']);summary=report['metadata']['tooling'];folder=job['folder']
            if plan['kind']=='washers':
                assets={}
                for body in report['bodies']:
                    for name in [body['brep'],body['preview']['file']]:
                        path=(folder/name).resolve()
                        if not path.is_relative_to(folder.resolve()):raise ValueError('Candidate asset escaped its job folder.')
                        assets[name]=hashlib.sha256(path.read_bytes()).hexdigest()
                digest=hashlib.sha256(json.dumps(assets,sort_keys=True).encode()).hexdigest()
                expected={'bodies':[uid for uid,_ in plan['sources']],'holes':summary['holes_scanned'],'rings':summary['rings_made'],'candidate_sha256':digest}
                plan.update(report=report,folder=folder,assets=assets)
            else:
                groups=[HoleGroup([Hole(**hole) for hole in row['holes']],tuple(row['axis_unit']),row['bin'],row['span_mm'],row.get('suppressed',False)) for row in report['metadata']['groups']]
                native=bolt_plan(self.session,groups,spider='RBE2',shank='RBE2',name='Rivet {bin}',skip_unmeshed=True)
                made=len(native.metadata['groups'])
                if made!=summary['groups_ready']:raise ValueError('Connector generation did not account for every ready group.')
                plan['skipped']=[{'group_index':index,'bodies':[hole.body_uid for hole in groups[index].holes],
                    'unmeshed_bodies':[hole.body_uid for hole in groups[index].holes if not hole.is_meshed or len(hole.node_ids)<3],
                    'reason':'At least one rim has fewer than three matching analysis-mesh nodes.'} for index in native.metadata['skipped_unmeshed']]
                expected={'bodies':[uid for uid,_ in plan['sources']],'holes':summary['holes_scanned'],'groups':made,'rbe2_cards':sum(text.startswith('/RBE2/') for text in native.texts),
                    'new_nodes':sum(text.startswith('/NODE\n') for text in native.texts),'skipped_unmeshed':len(native.metadata['skipped_unmeshed']),
                    'candidate_sha256':hashlib.sha256(''.join(native.texts).encode()).hexdigest()}
                plan['native_plan']=native
            plan.update(state='candidate',summary=summary,expected=expected)
            plan.pop('job',None);self._discard_inputs(plan)
        except Exception as exc:
            plan.update(state='failed',error=str(exc));self._release(identity,plan)
        return plan

    def prepare(self,action,arguments):
        validate(arguments,self.schemas[action])
        if action not in {'cad.make_washers','connectors.create_rivets'}:return arguments
        plan=self._settle(arguments['plan_id']);kind='washers' if action=='cad.make_washers' else 'rivets'
        if plan['kind']!=kind or plan['state']!='candidate':raise ValueError('A completed candidate of the requested kind is required.')
        self._current(plan)
        expected=deepcopy(plan['expected'])
        if 'expected' in arguments and arguments['expected']!=expected:raise ValueError('Candidate counts or digest differ from the reviewed request.')
        if 'parameters' in arguments and arguments['parameters']!=plan['parameters']:raise ValueError('Candidate parameters differ from the reviewed request.')
        return {'plan_id':arguments['plan_id'],'expected':expected,'parameters':deepcopy(plan['parameters'])}

    def _apply(self,action,arguments):
        values=self.prepare(action,arguments);plan=self.plans[values['plan_id']]
        if plan['kind']=='washers':
            if any(hashlib.sha256((plan['folder']/name).read_bytes()).hexdigest()!=digest for name,digest in plan['assets'].items()):raise ValueError('A reviewed washer asset changed; prepare again.')
        else:
            if hashlib.sha256(''.join(plan['native_plan'].texts).encode()).hexdigest()!=plan['expected']['candidate_sha256']:raise ValueError('Reviewed connector cards changed; prepare again.')
        plan['state']='applying'  # Its own atomic mutation must not stale this candidate.
        try:
            if plan['kind']=='washers':store_worker_result(self.session,plan['report'],plan['folder'],mode='replace',replace_uids=[uid for uid,_ in plan['sources']],expected_revision=plan['stamp'][2])
            else:adopt_plan(self.session,plan['native_plan'])
        except Exception:
            plan['state']='candidate';self._settle(values['plan_id']);raise
        plan.update(state='applied',applied_revision=self.session.document.revision)
        self._release(values['plan_id'],plan)
        self.host.refresh_document(rebuild_viewport=True)
        dialog=plan['dialog_ref']()
        if dialog is not None:
            from shiboken6 import isValid
            if isValid(dialog):dialog.refresh()
        return {'plan_id':values['plan_id'],'state':'applied','created':deepcopy(plan['expected']),'skipped':deepcopy(plan.get('skipped',[])),
                'revision':self.session.document.revision,'one_undo':True}

    def dispatch(self,action,arguments):
        if action not in self.actions:raise PrepError('method_not_found','Unknown tooling action.')
        validate(arguments,self.schemas[action])
        try:
            if action=='tooling.prepare_washers':return self._washers(arguments)
            if action=='tooling.prepare_rivets':return self._rivets(arguments)
            if action=='tooling.status':
                plan=self._settle(arguments['plan_id']);result={'plan_id':arguments['plan_id'],'state':plan['state'],'kind':plan['kind']}
                if 'error' in plan:result['error']=plan['error']
                if 'cleanup_error' in plan:result['cleanup_error']=plan['cleanup_error']
                if 'expected' in plan:
                    result.update(counts=deepcopy(plan['expected']),parameters=deepcopy(plan['parameters']),apply_action='cad.make_washers' if plan['kind']=='washers' else 'connectors.create_rivets')
                    if plan['state']=='candidate':result['apply_arguments']={'plan_id':arguments['plan_id'],'expected':deepcopy(plan['expected']),'parameters':deepcopy(plan['parameters'])}
                if 'skipped' in plan:result['skipped']=deepcopy(plan['skipped'])
                if 'applied_revision' in plan:result['revision']=plan['applied_revision']
                return self.policy.redact(result)
            return self._apply(action,arguments)
        except PrepError:raise
        except Exception as exc:raise PrepError('tooling_failed',str(exc)) from None
