"""Typed application actions dispatched on the owning GUI thread."""
from __future__ import annotations
import base64
from hashlib import sha256
from importlib import import_module
from uuid import uuid4
import numpy as np
from ...cae_core import PrepError


def _meta(level='structure',write=False,long=False):return {'read_level':level,'write':write,'long':long}


class AutomationHub:
    def __init__(self,host,policy):
        self.host=host;self.session=host.session;self.policy=policy;self.adapters={}
        self.actions={'model.describe':_meta(),'model.parts':_meta(),'model.cards':_meta(),
                      'model.select_nodes':_meta(),'view.camera':_meta('local'),
                      'view.parts':_meta('local'),'view.capture':_meta('full'),
                      'files.list':_meta('local'),'model.export':_meta('structure',True)}
        self.schemas={
            'model.describe':{},'model.parts':{'offset':int,'limit':int,'query':str},
            'model.cards':{'offset':int,'limit':int,'query':str},
            'model.select_nodes':{'bounds':list,'tolerance':(int,float),'mode':str},
            'view.camera':{'view':str},'view.parts':{'mode':str,'parts':list},
            'view.capture':{},'files.list':{'templates':bool},'model.export':{'file':str}}
        from .model import ModelAutomation
        model = ModelAutomation(host, policy)
        self.actions.update(model.actions)
        self.adapters.update({action:model for action in model.actions})
        from .presentations import PresentationAutomation
        presentation=PresentationAutomation(host,policy)
        self.actions.update(presentation.actions)
        self.adapters.update({action:presentation for action in presentation.actions})
        for package,name in [('results','ResultsAutomation'),('runner','RunnerAutomation'),('cards','CardsAutomation'),('cad','CADAutomation')]:
            module=f'caelab_prep.reconstruction.{package}.automation'
            try:cls=getattr(import_module(module),name)
            except ModuleNotFoundError as exc:
                if exc.name==module:continue
                raise
            adapter=cls(host,policy)
            for action in adapter.actions:
                if action in self.actions:raise RuntimeError('Duplicate automation action.')
                self.adapters[action]=adapter
            self.actions.update(adapter.actions)
        if 'cad.import' in self.adapters:
            from .tooling import ToolingAutomation
            tooling=ToolingAutomation(host,policy,self.adapters['cad.import'])
            for action in tooling.actions:
                if action in self.actions:raise RuntimeError('Duplicate automation action.')
                self.adapters[action]=tooling
            self.actions.update(tooling.actions)

    def descriptions(self):
        def object_schema(properties,required=()):
            return {'type':'object','properties':properties,'required':list(required),'additionalProperties':False}
        result={}
        types={str:'string',int:'integer',bool:'boolean',list:'array',(int,float):'number'}
        required={'model.select_nodes':['bounds'],'view.camera':['view'],'view.parts':['mode'],'model.export':['file']}
        for action,fields in self.schemas.items():
            result[action]=object_schema({k:{'type':types[t]} for k,t in fields.items()},required.get(action,()))
        for action in ('model.parts','model.cards'):
            result[action]['properties']['offset']['minimum']=0
            result[action]['properties']['limit'].update(minimum=1,maximum=200,default=200)
        result['model.select_nodes']['properties']['bounds'].update(minItems=3,maxItems=3,items={
            'type':'array','minItems':2,'maxItems':2,'items':{'type':'number'}})
        result['model.select_nodes']['properties']['mode']['enum']=['replace','add','toggle','subtract']
        result['view.camera']['properties']['view']['enum']=['fit','isometric','front','back','top','bottom','left','right']
        result['view.parts']['properties']['mode']['enum']=['show','hide','only','all']
        result['view.parts']['properties']['parts']['items']=object_schema({
            'document_id':{'type':'string'},'resource_id':{'type':'string'},'native_scope':{'type':'string'}},['resource_id','native_scope'])
        for action,adapter in self.adapters.items():result[action]=adapter.schemas[action]
        return result

    def prepare(self, action, params):
        adapter = self.adapters.get(action)
        prepare = getattr(adapter, 'prepare', None)
        return prepare(action, params) if prepare is not None else params

    def dispatch(self,action,params):
        if action not in self.actions:raise PrepError('method_not_found','Unknown application action.')
        if not isinstance(params,dict):raise PrepError('invalid_request','Action arguments must be an object.')
        if action in self.adapters:return self.adapters[action].dispatch(action,params)
        fields=self.schemas[action]
        if set(params)-set(fields):raise PrepError('invalid_request','Unknown action parameter.')
        for key,value in params.items():
            kind=fields[key]
            if not isinstance(value,kind) or isinstance(value,bool) and kind is not bool:
                raise PrepError('invalid_request','An action parameter has the wrong type.')
        if action=='files.list':return {'files':self.policy.list_files(template=params.get('templates',False))}
        if action=='model.describe':
            value=self.session.describe()
            keys=('document_id','document_epoch','revision','dirty','name','node_count','element_count','can_undo','can_redo')
            return {key:value[key] for key in keys}
        if action in {'model.parts','model.cards'}:
            offset=params.get('offset',0);limit=params.get('limit',200)
            if offset<0 or not 1<=limit<=200:raise PrepError('invalid_request','Use a nonnegative offset and a page size between 1 and 200.')
            values=self.session.list_cards()
            if action=='model.parts':values=[c for c in values if c['keyword'].startswith('/PART/')]
            query=params.get('query','').casefold()
            values=[{**{key:c[key] for key in ('id','keyword','title','resource_id') if key in c},
                     'reference':{'document_id':self.session.document.id,'resource_id':self.session._find_card(c['id']).id,'native_scope':c['keyword']}}
                    for c in values if query in (c['keyword']+' '+c['title']).casefold()]
            return {'items':values[offset:offset+limit],'total':len(values),'offset':offset,
                    'next_offset':offset+limit if offset+limit<len(values) else None}
        if action=='model.select_nodes':
            bounds=np.asarray(params.get('bounds'),float);tolerance=params.get('tolerance',0)
            if bounds.shape!=(3,2) or not np.isfinite(bounds).all() or np.any(bounds[:,0]>bounds[:,1]) or not np.isfinite(tolerance) or tolerance<0:
                raise PrepError('invalid_request','Supply finite ordered x/y/z ranges and nonnegative tolerance.')
            view=self.session.mesh_view();points=np.asarray(view['points']);selected=np.asarray(view['node_ids'])[np.all((points>=bounds[:,0]-tolerance)&(points<=bounds[:,1]+tolerance),axis=1)]
            self.session.select_entities('node',selected.tolist(),mode=params.get('mode','replace'))
            self.host.refresh_document();return {'selected_count':len(selected)}
        if action=='model.export':
            if not isinstance(params.get('file'),str):raise PrepError('invalid_request','An output filename is required.')
            target=self.policy.resolve_file(params['file'],write=True)
            result=self.session.export_rad(target)
            return {'file':params['file'],'result':self.policy.redact(result)}
        viewport=self.host.viewport
        if viewport is None:raise PrepError('viewport_unavailable','This document window has no 3D viewport.')
        if action=='view.camera':
            mode=params.get('view')
            if mode=='fit':viewport.fit_view()
            elif mode=='isometric':viewport.isometric_view()
            elif mode in {'front','top','right'}:viewport.standard_view(mode)
            elif mode in {'back','bottom','left'}:
                direction,up={'back':((0,1,0),(0,0,1)),'bottom':((0,0,-1),(0,1,0)),'left':((-1,0,0),(0,0,1))}[mode]
                viewport.orient_view(direction,up)
            else:raise PrepError('invalid_request','Choose fit, isometric or a named orthogonal view.')
            return {'view':mode}
        if action=='view.parts':
            mode=params.get('mode');parts=params.get('parts',[])
            if mode=='all':viewport.show_all_parts()
            elif mode=='hide':viewport.hide_parts(parts)
            elif mode=='only':viewport.isolate_parts(parts)
            elif mode=='show':
                viewport.set_hidden_parts(viewport._hidden_parts-viewport._part_keys(parts))
            else:raise PrepError('invalid_request','Choose show, hide, only or all.')
            viewport.render();return {'applied':True}
        if action=='view.capture':
            from PySide6.QtCore import QBuffer,QIODevice,QPoint
            from PySide6.QtGui import QImage,QPainter,QGuiApplication
            from vtkmodules.util.numpy_support import vtk_to_numpy
            viewport.render()
            # QWidget.grab omits the native OpenGL child on Windows. Read the
            # complete render window, including VTK annotation/axes renderers.
            render=viewport._widget.GetRenderWindow()
            capture=viewport.vtk.vtkWindowToImageFilter();capture.SetInput(render)
            capture.SetInputBufferTypeToRGB();capture.ReadFrontBufferOff();capture.Update()
            data=capture.GetOutput();width,height,_=data.GetDimensions()
            scalars=data.GetPointData().GetScalars()
            if scalars is None or width<1 or height<1:
                raise PrepError('render_failed','The application could not capture its 3D view.')
            pixels=np.flipud(vtk_to_numpy(scalars).reshape(height,width,3)).copy()
            picture=QImage(pixels.data,width,height,width*3,QImage.Format.Format_RGB888).copy()
            # The viewport's visible empty/error hint is a Qt overlay. Preserve
            # it in the same viewport scope; this is not a desktop screenshot.
            overlay=viewport._hint.isVisible()
            if overlay:
                painter=QPainter(picture)
                painter.scale(width/max(1,viewport.width()),height/max(1,viewport.height()))
                viewport._hint.render(painter,viewport._hint.mapTo(viewport,QPoint(0,0)))
                painter.end()
            buffer=QBuffer();buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            if not picture.save(buffer,'PNG'):raise PrepError('render_failed','The application could not encode its 3D view.')
            raw=bytes(buffer.data());identity=uuid4().hex
            self.policy.artifacts[identity]={'bytes':raw,'mime_type':'image/png','source':'view.capture'}
            return {'capture_id':identity,'mime_type':'image/png','data':base64.b64encode(raw).decode(),'width':picture.width(),'height':picture.height(),
                    'capture_scope':'viewport','capture_method':'vtk_framebuffer_with_qt_overlay' if overlay else 'vtk_framebuffer',
                    'renderer':render.GetClassName(),'qt_platform':QGuiApplication.platformName(),
                    'render_capabilities':render.ReportCapabilities(),
                    'framebuffer_rgb_sha256':sha256(pixels.tobytes()).hexdigest(),
                    'framebuffer_range':list(data.GetScalarRange())}
        raise PrepError('method_not_found','Unknown application action.')
