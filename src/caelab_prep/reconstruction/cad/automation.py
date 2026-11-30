"""Strict JSON actions for the same CAD import and meshing dialogs as the GUI."""
from __future__ import annotations
import secrets
import re
import shutil
import weakref
from copy import deepcopy
from uuid import uuid4
from ..results.automation import object_schema,validate,S,B,I,N,FILES
from ..results.contracts import ResultError
from .archive import load_document

EDGE_SEED=object_schema({'n_nodes':{'type':'integer','minimum':2},'bias':{'type':'number','exclusiveMinimum':0}},('n_nodes',))
INDEX_KEYS={'pattern':'^(0|[1-9][0-9]*)$'}


class CADAutomation:
    actions={
        'cad.describe':{'read_level':'structure','write':False,'long':False},
        'cad.import':{'read_level':'structure','write':True,'long':True},
        'cad.mesh':{'read_level':'structure','write':True,'long':True},
        'cad.status':{'read_level':'structure','write':False,'long':False},
        'cad.cancel':{'read_level':'structure','write':True,'long':False}}
    schemas={
        'cad.describe':object_schema({}),
        'cad.import':object_schema({'files':FILES,'sewing':B,'sewing_tolerance':{'type':'number','minimum':1e-10,'maximum':1000},'general_fuse':B,
            'quality':{'type':'string','enum':['Fast','Balanced','Fine']},'brep_unit':{'type':'string','enum':['mm','m','cm','um','in']}},('files',)),
        'cad.mesh':object_schema({'body_uid':S,'body_uids':FILES,'file':S,'size':{'type':'number','minimum':1e-8,'maximum':1e12},'dimension':{'type':'integer','enum':[2,3]},
            'grading':{'type':'number','minimum':.0001,'maximum':1},'threads':{'type':'integer','minimum':1,'maximum':1024},
            'surface_mode':{'type':'string','enum':['tri-only','quad-dom','quad-only']},
            'structured':B,
            'face_ids':{'type':'array','items':I,'minItems':1,'uniqueItems':True},
            'edge_seeds':{'type':'object','propertyNames':INDEX_KEYS,'additionalProperties':EDGE_SEED},
            'curvature_safety':{'type':'number','minimum':.01,'maximum':1e6},'segments_per_edge':{'type':'number','minimum':.01,'maximum':1e6},
            'face_sizes':{'type':'object','propertyNames':INDEX_KEYS,'additionalProperties':{'type':'number','exclusiveMinimum':0}},
            'brep_unit':{'type':'string','enum':['mm','m','cm','um','in']}},('size',)),
        'cad.status':object_schema({'job_id':S}),
        'cad.cancel':object_schema({'job_id':S,'cancel_token':S},('job_id','cancel_token'))}

    def __init__(self,host,policy):self.host=host;self.policy=policy;self.jobs={};self.latest=None
    def dispatch(self,action,params):
        if action not in self.actions:raise ResultError('ACTION','Unknown CAD action')
        validate(params,self.schemas[action])
        try:return getattr(self,'_'+action.split('.')[1])(params)
        except ResultError:raise
        except Exception as exc:
            if hasattr(exc,'code'):raise
            raise ResultError('CAD_OPERATION','CAD operation failed; inspect the native CAD dialog') from None
    def _dialog(self):
        dialog=getattr(self.host,'reconstruction_cad_document_dialog',None)
        if dialog is None:
            action=getattr(self.host,'reconstruction_cad_document_action',None)
            if action is None:raise ResultError('HOST','The native CAD document action is not installed')
            action.trigger();dialog=self.host.reconstruction_cad_document_dialog
        return dialog
    def _describe(self,p):
        data=load_document(self.host.session)['data'];bodies=[]
        for body in data['bodies']:
            topology=body.get('topology',body.get('metadata',{}).get('topology',{}))
            bodies.append({key:body.get(key) for key in ('uid','name','visible','style','opacity','part_id','provenance')} | {
                'length_unit':body.get('metadata',{}).get('units'),'face_count':topology.get('face_count'),'solid_count':topology.get('solid_count'),
                'coverage_verified':body.get('metadata',{}).get('coverage_verified',False)})
        return {'bodies':bodies,'body_count':len(bodies),'part_count':len(data.get('parts',{})),'property_count':len(data.get('properties',{})),
                'subset_count':len(data.get('subsets',{})),'exact_geometry_embedded':True,'vendor_equivalence_verified':False}
    def _record(self,kind,dialog,native_id=None,*,retain_output=False):
        identity=uuid4().hex;token=secrets.token_urlsafe(24)
        self.jobs[identity]={'kind':kind,'dialog':dialog,'dialog_ref':weakref.ref(dialog),'native_id':native_id,
            'token':token,'retain_output':retain_output,'listeners':[]};self.latest=identity
        # A QObject receiver keeps worker signals on the GUI thread. Only an
        # in-flight job owns the dialog; completed receipts contain no widget.
        from PySide6.QtCore import QObject,Slot
        adapter=weakref.ref(self)
        class Observer(QObject):
            @Slot()
            def settled(self):
                target=adapter()
                if target is not None:target._observe(identity)
            @Slot()
            def closed(self):
                target=adapter()
                if target is not None:target._observe(identity,closed=True)
        observer=Observer(dialog)
        dialog.finished.connect(observer.closed)
        if kind=='import':
            process=dialog.process
            if process is not None:
                process.finished.connect(observer.settled);process.errorOccurred.connect(observer.settled)
        else:
            self.jobs[identity]['generation_id']=dialog.generation_id
            dialog.generation_state_changed.connect(observer.settled)
        status=self._mesh_live_status(identity,dialog) if kind=='mesh' else {'job_id':identity,'state':'running'}
        return dict(status,cancel_token=token,asynchronous=True)

    def _mesh_live_status(self,identity,dialog):
        review=dialog._pending_replacement
        if dialog.generation_state=='awaiting_review' and review is not None:
            return {'job_id':identity,'state':'awaiting_review','operator_review_required':True,
                'review':{'parts':[{'part_id':pid,'face_ids':list(faces)} for pid,faces in sorted(review['parts'].items())],
                    'existing_element_count':review['check']['element_count'],
                    'deleted_element_count':review['check']['deleted_element_count'],
                    'source_sha256':review['signature'][2]},
                'message':'Choose Replace or Cancel in the native CAD mesh dialog. Adoption remains a separate operation.',
                'adopted':False}
        return {'job_id':identity,'state':'running'}

    def listen(self,identity,callback):
        self.jobs[identity]['listeners'].append(weakref.WeakMethod(callback))

    def release_outputs(self,identity):
        job=self.jobs[identity]
        if 'receipt' not in job:return False
        job['retain_output']=False
        folder=job.get('folder')
        try:
            if folder is not None and folder.exists():shutil.rmtree(folder)
        except OSError as exc:
            job['cleanup_error']=str(exc)
            if 'receipt' in job:job['receipt']['cleanup_error']=str(exc)
            return False
        job.pop('folder',None);job.pop('cleanup_error',None)
        if 'receipt' in job:job['receipt'].pop('cleanup_error',None)
        return True

    def _observe(self,identity,*,closed=False):
        job=self.jobs[identity]
        if 'receipt' in job:
            if closed:job['receipt']['view_closed']=True
            if job.get('cleanup_error'):self.release_outputs(identity)
            return
        dialog=job.get('dialog') or job['dialog_ref']()
        if dialog is None:return
        if job['kind']=='import':
            receipt=dialog.job_status(job['native_id']);receipt['job_id']=identity
            native=dialog.jobs[job['native_id']]
            if receipt['state']=='running':return
            job['folder']=native['folder']
        else:
            state=dialog.generation_state
            if job['generation_id']!=dialog.generation_id:state='stale'
            elif dialog.task is not None:return
            elif closed and state=='awaiting_review':state='cancelled'
            elif state=='awaiting_review' and dialog._pending_replacement is not None:return
            mesh=dialog.mesh
            if state not in {'candidate','cancelled','stale','failed'}:state='failed'
            if state!='candidate':mesh=None
            receipt={'job_id':identity,'state':state,
                'node_count':len(mesh.points) if mesh is not None else None,'triangle_count':len(mesh.triangles) if mesh is not None else None,
                'quad_count':len(mesh.quads) if mesh is not None else None,'tetrahedron_count':len(mesh.tetrahedra) if mesh is not None else None,
                'surface_mode':dialog.surface_mode.currentData(),'selected_face_ids':mesh.report.get('selected_face_ids') if mesh is not None else None,
                'adopted':False,'adoption_requires_region_material_and_property':True}
            if state in {'failed','stale'}:receipt['message']=dialog.status.text()
            # This is the completed generation's receipt, not whichever mesh a
            # later manual Generate/Adopt operation displays in this dialog.
            receipt['generation_receipt']=True
        if closed:receipt['view_closed']=True
        job['receipt']=deepcopy(receipt)
        for callback_ref in job.pop('listeners',[]):
            callback=callback_ref()
            if callback is not None:callback(identity)
        if job['kind']=='import':
            report=native.get('report',{})
            native['report']={'status':report.get('status'),'error':report.get('error'),
                'bodies':[{'uid':body.get('uid')} for body in report.get('bodies',[])]}
            native.pop('log',None)
            if not job['retain_output'] or receipt['state'] in {'cancelled','failed','stale'}:self.release_outputs(identity)
        job.pop('dialog',None)
    def _import(self,p):
        paths=[self.policy.resolve_file(name) for name in p['files']]
        if any(not path.is_file() for path in paths):raise ResultError('PATH','Every CAD input must be an existing file')
        dialog=self._dialog();dialog.quality.setCurrentText(p.get('quality','Balanced'))
        native=dialog.import_files(paths,**{key:p[key] for key in ('sewing','sewing_tolerance','general_fuse','brep_unit') if key in p})
        return self._record('import',dialog,native)
    def _mesh(self,p):
        if sum(key in p for key in ('body_uid','body_uids','file'))!=1:raise ResultError('PARAMS','Choose exactly one body UID, body UID list or input filename')
        if 'face_ids' in p and len(set(p['face_ids']))!=len(p['face_ids']):raise ResultError('PARAMS','CAD face IDs must be distinct')
        if p.get('dimension',2)==3 and ('face_ids' in p or p.get('surface_mode','tri-only')!='tri-only'):
            raise ResultError('PARAMS','Volume meshing requires all faces and triangular boundary facets')
        for key in ('edge_seeds','face_sizes'):
            for identity,value in p.get(key,{}).items():
                if not isinstance(identity,str) or re.fullmatch(INDEX_KEYS['pattern'],identity) is None:
                    raise ResultError('PARAMS','CAD face and edge keys must be canonical zero-based decimal strings')
                if key=='edge_seeds':
                    validate(value,EDGE_SEED,'params.edge_seeds.'+identity)
                    if value.get('bias',1)<=0:raise ResultError('PARAMS','Edge bias must be positive')
                else:
                    validate(value,{'type':'number'},'params.face_sizes.'+identity)
                    if value<=0:raise ResultError('PARAMS','Local face size must be positive')
        existing=getattr(self.host,'reconstruction_cad_mesh_dialog',None)
        if existing is not None and (existing.task is not None or existing._pending_replacement is not None):
            raise ResultError('BUSY','A CAD mesh is running or awaiting replacement review')
        if 'body_uid' in p:dialog=self._dialog().mesh_body(p['body_uid'])
        elif 'body_uids' in p:dialog=self._dialog().mesh_bodies(p['body_uids'])
        else:
            from ...ui.reconstruction_cad_mesh import CadMeshingDialog
            source=self.policy.resolve_file(p['file'])
            if not source.is_file():raise ResultError('PATH','CAD input does not exist')
            dialog=CadMeshingDialog(self.host,source=source);self.host.reconstruction_cad_mesh_dialog=dialog
            owner_ref,dialog_ref=weakref.ref(self.host),weakref.ref(dialog)
            def release_view():
                owner,current=owner_ref(),dialog_ref()
                if owner is not None and getattr(owner,'reconstruction_cad_mesh_dialog',None) is current:
                    owner.reconstruction_cad_mesh_dialog=None
            dialog.finished.connect(release_view);dialog.finished.connect(dialog.deleteLater);dialog.show()
        if 'brep_unit' in p and dialog.unit.isEnabled():dialog.unit.setCurrentText(p['brep_unit'])
        dialog.size.setValue(p['size']);dialog.dimension.setCurrentIndex(dialog.dimension.findData(p.get('dimension',2)));dialog.grading.setValue(p.get('grading',.3));dialog.threads.setValue(p.get('threads',1))
        dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData(p.get('surface_mode','tri-only')))
        dialog.structured.setChecked(p.get('structured',True))
        dialog.faces.setText(', '.join(map(str,p.get('face_ids',[]))))
        dialog.seeds.setText(', '.join(f"{edge}:{seed['n_nodes']}:{seed.get('bias',1)}" for edge,seed in p.get('edge_seeds',{}).items()))
        dialog.curvature.setValue(p.get('curvature_safety',2));dialog.segments.setValue(p.get('segments_per_edge',1))
        dialog.local_sizes.setText(', '.join(f'{face}:{size}' for face,size in p.get('face_sizes',{}).items()))
        dialog.start()
        if dialog.task is None and dialog._pending_replacement is None:raise ResultError('CAD_MESH','Native CAD meshing did not start')
        return self._record('mesh',dialog)
    def _status(self,p):
        identity=p.get('job_id',self.latest)
        if identity is None:return {'state':'idle'}
        job=self.jobs.get(identity)
        if job is None:raise ResultError('JOB','Unknown CAD job')
        self._observe(identity)
        if 'receipt' in job:return self.policy.redact(deepcopy(job['receipt']))
        if job['kind']=='mesh':
            dialog=job.get('dialog') or job['dialog_ref']()
            if dialog is not None:return self.policy.redact(self._mesh_live_status(identity,dialog))
        return {'job_id':identity,'state':'running'}
    def _cancel(self,p):
        job=self.jobs.get(p['job_id'])
        if job is None or not secrets.compare_digest(job['token'],p['cancel_token']):raise ResultError('JOB','Unknown CAD job or invalid cancellation token')
        self._observe(p['job_id'])
        if 'receipt' in job:return {'job_id':p['job_id'],'cancellation_requested':False}
        dialog=job.get('dialog') or job['dialog_ref']()
        if job['kind']=='import':
            accepted=dialog is not None and dialog.latest_job==job['native_id'] and dialog.job_status(job['native_id'])['state']=='running'
            if accepted:accepted=dialog.cancel()
        else:
            accepted=dialog is not None and job['generation_id']==dialog.generation_id and (dialog.task is not None or dialog._pending_replacement is not None)
            if accepted:
                if dialog.task is not None:dialog.cancel_event.set()
                else:dialog._cancel_replacement()
        return {'job_id':p['job_id'],'cancellation_requested':bool(accepted)}
