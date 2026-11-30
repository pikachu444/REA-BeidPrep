"""Non-pickable VTK overlays with camera-relative glyph sizes."""
import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray
from .geometry import batches,gravity_vectors,world_per_pixel,wall_wire
from .core import COLORS,PIXELS


def poly_lines(lines):
    data=vtk.vtkPolyData();points=vtk.vtkPoints();cells=vtk.vtkCellArray()
    if isinstance(lines,np.ndarray):
        xyz=np.asarray(lines,float).reshape(-1,3);lengths=np.full(len(lines),lines.shape[1],np.int64)
    else:
        lines=[np.asarray(line,float).reshape(-1,3) for line in lines]
        xyz=np.concatenate(lines) if lines else np.empty((0,3));lengths=np.array([len(line) for line in lines],np.int64)
    offsets=np.r_[np.int64(0),np.cumsum(lengths,dtype=np.int64)];connectivity=np.arange(len(xyz),dtype=np.int64)
    points.SetData(numpy_to_vtk(xyz,deep=True));cells.SetData(numpy_to_vtkIdTypeArray(offsets,deep=True),numpy_to_vtkIdTypeArray(connectivity,deep=True))
    data.SetPoints(points);data.SetLines(cells);return data


def shape_source(kind):
    """Unit glyphs have their direction along +X and anchor at the origin."""
    if kind in ('arrow','arrow_end'):
        source=vtk.vtkArrowSource();source.SetTipResolution(12);source.SetShaftResolution(8);source.Update()
        if kind=='arrow':return source.GetOutput()
        transform=vtk.vtkTransform();transform.Translate(-1,0,0)
        filtered=vtk.vtkTransformFilter();filtered.SetInputData(source.GetOutput());filtered.SetTransform(transform);filtered.Update();return filtered.GetOutput()
    if kind=='dot':
        source=vtk.vtkSphereSource();source.SetRadius(.5);source.SetThetaResolution(8);source.SetPhiResolution(8);source.Update();return source.GetOutput()
    if kind=='cone':
        source=vtk.vtkConeSource();source.SetDirection(1,0,0);source.SetCenter(-.5,0,0);source.SetHeight(1);source.SetRadius(.35);source.SetResolution(12);source.Update();return source.GetOutput()
    if kind in ('arrow_open','arrow_dashed'):
        lines=[[(.7,.16,0),(1,0,0),(.7,-.16,0)],[(.7,0,.16),(1,0,0),(.7,0,-.16)]]
        lines += [[(a,0,0),(b,0,0)] for a,b in ([(0,1)] if kind=='arrow_open' else [(0,.18),(.3,.48),(.6,.8)])]
        return poly_lines(lines)
    if kind=='encastre':
        return poly_lines([[(-.1,y,z),(.1,y,z)] for y in (-.3,0,.3) for z in (-.3,0,.3)]+[[(-.1,-.4,-.4),(-.1,-.4,.4),(-.1,.4,.4),(-.1,.4,-.4),(-.1,-.4,-.4)]])
    angles=np.linspace(0,np.pi*1.65,42);arc=np.column_stack([np.zeros(len(angles)),np.cos(angles)*.45,np.sin(angles)*.45])
    end=arc[-1];tangent=np.array([0,-np.sin(angles[-1]),np.cos(angles[-1])]);radial=end/.45
    lines=[arc]
    if kind=='arcstop':lines.append([end-.2*radial,end+.2*radial])
    else:lines.append([end-.22*tangent+.12*radial,end,end-.22*tangent-.12*radial])
    return poly_lines(lines)


def rgb(color):
    return tuple(int(color[i:i+2],16)/255 for i in (1,3,5))


class SymbolOverlay:
    def __init__(self,renderer,window):
        self.main=renderer;self.window=window;self.camera=renderer.GetActiveCamera();self.layers=[];self.mappers=[];self.actors=[];self.labels=[];self.symbols=();self.visible={};self.colors={};self.compact=False;self.show_labels=True;self._updating=False;self._closed=False
        base=window.GetNumberOfLayers();window.SetNumberOfLayers(base+3)
        for level,preserve in ((base,True),(base+1,False)):
            layer=vtk.vtkRenderer();layer.SetLayer(level);layer.SetActiveCamera(self.camera);layer.InteractiveOff();layer.SetPreserveDepthBuffer(preserve);layer.PreserveColorBufferOn();window.AddRenderer(layer);self.layers.append(layer)
        self.inset=vtk.vtkRenderer();self.inset.SetLayer(base+2);self.inset.SetViewport(0,0,.24,.24);self.inset.InteractiveOff();self.inset.PreserveColorBufferOn();window.AddRenderer(self.inset)
        self.inset.GetActiveCamera().ParallelProjectionOn();self.inset.GetActiveCamera().SetParallelScale(1.5)
        self._camera_observer=self.camera.AddObserver('ModifiedEvent',self._camera_changed)
        self._window_observer=window.AddObserver('StartEvent',self._camera_changed)

    def close(self,*,release_graphics=True):
        if getattr(self,'_closed',False):return
        self._closed=True
        camera=self.camera;window=self.window;layers=(*self.layers,self.inset)
        camera.RemoveObserver(self._camera_observer);window.RemoveObserver(self._window_observer)
        try:
            # Only the accepted pre-Finalize path may touch the live context.
            # Deferred QObject destruction must not recreate a finalized one.
            if release_graphics and not window.GetNeverRendered():
                window.MakeCurrent()
                for layer in layers:layer.ReleaseGraphicsResources(window)
        finally:
            for layer in layers:layer.RemoveAllViewProps();window.RemoveRenderer(layer)
            self.actors=[];self.mappers=[];self.labels=[];self.layers=[];self.symbols=();self.visible={};self.colors={}
            self.main=None;self.camera=None;self.window=None;self.inset=None

    def _actor(self,mapper,color,renderer=None,opacity=1.):
        actor=vtk.vtkActor();actor.SetMapper(mapper);actor.PickableOff();actor.UseBoundsOff();actor.GetProperty().SetColor(*rgb(color));actor.GetProperty().SetOpacity(opacity);actor.GetProperty().SetLineWidth(2)
        (renderer or self.layers[0]).AddActor(actor);self.actors.append(actor);return actor

    def _ghosted(self,mapper,color):
        self._actor(mapper,color);self._actor(mapper,color,self.layers[1],.3)

    def set_symbols(self,symbols,visible=None,colors=None,compact=False,labels=True):
        if self._closed:return
        self.symbols=tuple(symbols);self.visible=visible or {};self.colors=colors or {};self.compact=compact;self.show_labels=labels
        for renderer in (*self.layers,self.inset):renderer.RemoveAllViewProps()
        self.actors=[];self.mappers=[];self.labels=[]
        generated,badges=batches(self.symbols,self.visible,self.colors,compact)
        for batch in generated:
            data=vtk.vtkPolyData();points=vtk.vtkPoints();points.SetData(numpy_to_vtk(batch.positions,deep=True));data.SetPoints(points)
            vectors=numpy_to_vtk(batch.directions,deep=True);vectors.SetName('direction');data.GetPointData().AddArray(vectors)
            mapper=vtk.vtkGlyph3DMapper();mapper.SetInputData(data);mapper.SetSourceData(shape_source(batch.shape));mapper.SetOrientationArray('direction');mapper.SetOrientationModeToDirection();mapper.OrientOn();mapper.SetScaleModeToNoDataScaling();mapper.ScalingOn();mapper.ScalarVisibilityOff()
            self.mappers.append((mapper,PIXELS[batch.shape]));self._ghosted(mapper,batch.color)
        if labels:
            for key,point,text,color in badges:
                actor=vtk.vtkBillboardTextActor3D();actor.SetInput(text);actor.SetPosition(*point);actor.SetDisplayOffset(6,8);actor.GetTextProperty().SetColor(*rgb(color));actor.GetTextProperty().SetFontSize(13);actor.PickableOff();actor.UseBoundsOff();self.layers[1].AddActor(actor);self.labels.append(actor)
        for s in self.symbols:
            if s.diagnostic or not self.visible.get(s.key,False):continue
            color=self.colors.get(s.key,COLORS[s.kind])
            if s.kind=='wall':
                length=float(np.linalg.norm(np.ptp(s.positions,axis=0)))/2 if len(s.positions)>1 else max(self.camera.GetParallelScale(),1.)
                mapper=vtk.vtkPolyDataMapper();mapper.SetInputData(poly_lines(wall_wire(s.wall,length)));self._ghosted(mapper,color)
            elif s.kind=='pressure' and len(s.segments):
                data=poly_lines(np.concatenate([s.segments,s.segments[:,:1]],axis=1));mapper=vtk.vtkPolyDataMapper();mapper.SetInputData(data);self._ghosted(mapper,color)
        gravities=gravity_vectors(self.symbols,self.visible);count=len(gravities)
        self.inset.GetActiveCamera().SetParallelScale(max(1.5,count*.8))
        for index,gravity in enumerate(gravities):
            vector=gravity['vector'];scale=np.max(abs(vector));error=gravity.get('error','');norm=0.;direction=np.zeros(3);point=[0,(index-(count-1)/2)*1.3,0]
            if scale and not error:
                length=np.linalg.norm(vector/scale);direction=(vector/scale)/length
                with np.errstate(over='ignore'):norm=scale*length
                if not np.isfinite(norm):error='Gravity magnitude exceeds finite numeric range'
            if norm and not error:
                data=vtk.vtkPolyData();points=vtk.vtkPoints();points.InsertNextPoint(*point);data.SetPoints(points);directions=numpy_to_vtk(np.array([direction]),deep=True);directions.SetName('direction');data.GetPointData().AddArray(directions)
                mapper=vtk.vtkGlyph3DMapper();mapper.SetInputData(data);mapper.SetSourceData(shape_source('arrow'));mapper.SetOrientationArray('direction');mapper.SetOrientationModeToDirection();mapper.SetScaleModeToNoDataScaling();mapper.SetScaleFactor(.8);mapper.ScalarVisibilityOff();self._actor(mapper,COLORS['gravity'],self.inset)
            if labels or error:
                label=vtk.vtkBillboardTextActor3D();label.SetPosition(*point);label.SetInput(error or f'g = {norm:.6g} {gravity["unit"]}'+(' ±' if gravity['reverses'] else ''));label.PickableOff();label.UseBoundsOff();label.GetTextProperty().SetFontSize(12);label.GetTextProperty().SetColor(*rgb(COLORS['gravity']));self.inset.AddActor(label);self.labels.append(label)
        self._camera_changed()

    def _camera_changed(self,*_):
        if self._closed or self._updating:return
        self._updating=True
        try:
            width,height=self.window.GetSize();scale=world_per_pixel(self.camera,height)
            for mapper,pixels in self.mappers:mapper.SetScaleFactor(scale*pixels)
            camera=self.inset.GetActiveCamera();direction=np.asarray(self.camera.GetPosition())-self.camera.GetFocalPoint();norm=np.linalg.norm(direction)
            if norm:camera.SetPosition(*(direction/norm*10));camera.SetFocalPoint(0,0,0);camera.SetViewUp(*self.camera.GetViewUp());camera.SetClippingRange(.01,100)
        finally:self._updating=False
