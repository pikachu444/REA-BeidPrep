import numpy as np
import pytest
from PySide6.QtCore import Qt
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.symbols import read_session
from caelab_prep.reconstruction.editing import CoordinateEdit
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_symbols import SymbolsController,SymbolsDialog,install_symbols_action


def native_session(tmp_path):
    fixed=lambda values:''.join(f'{v:10}' for v in values)
    text='/NODE\n'+''.join(f'{i:10d}{x:20g}{y:20g}{z:20g}\n' for i,x,y,z in [(1,0,0,0),(2,1,0,0),(3,1,1,0),(4,0,1,0)])
    text+='/GRNOD/NODE/1\nOwn group\n'+fixed([1,2,3,4])+'\n/FUNCT/1\nOwn curve\n'+f'{0:20g}{-2:20g}\n{1:20g}{3:20g}\n'
    text+='/BCS/1\nOwn support\n'+fixed(['111 111',0,1])+'\n/CLOAD/2\nOwn load\n'+fixed([1,'X',0,0,1,0])+f'{1:20g}{-3:20g}\n'
    text+='/SURF/SEG/4\nOwn surface\n'+fixed([1,1,2,3,4])+'\n/PLOAD/3\nOwn pressure\n'+fixed([4,1,0,0,0,0])+f'{1:20g}{-3:20g}\n/END\n'
    path=tmp_path/'model.rad';path.write_text(text);session=PrepSession();session.open_rad(str(path));return session


def test_native_reader_keeps_native_bytes_and_pressure_tracks_mesh_and_undo(tmp_path):
    session=native_session(tmp_path);before=session.document.tokens();symbols=read_session(session)
    assert len(symbols)==3 and not any(s.diagnostic for s in symbols)
    assert session.document.tokens()==before
    pressure=next(s for s in symbols if s.kind=='pressure');np.testing.assert_allclose(pressure.pressure_centres,[[.5,.5,0]])
    gesture=CoordinateEdit(session,[1,2,3,4]);gesture.preview('translate',delta=[0,0,2]);gesture.commit()
    np.testing.assert_allclose(read_session(session)[-1].pressure_centres,[[.5,.5,2]])
    session.undo();np.testing.assert_allclose(read_session(session)[-1].pressure_centres,[[.5,.5,0]])
    assert session.document.tokens()==before


@pytest.mark.usefixtures('qt_widgets')
def test_actual_qt_visibility_isolate_color_refresh_new_document_and_no_mutation(tmp_path,qt_app):
    session=native_session(tmp_path);host=MainWindow(session,enable_viewport=False)
    action=install_symbols_action(host);action.trigger();dialog=host.symbols_dialog;controller=host.symbols_controller
    assert dialog.table.rowCount()==3 and not any(controller.visible.values())
    before=session.document.tokens();item=dialog.table.item(0,0);item.setCheckState(Qt.CheckState.Checked)
    assert controller.visible[('BCS',1)] and session.document.tokens()==before
    controller.set_all(True);dialog.table.selectRow(1);dialog.isolate()
    assert controller.visible=={('BCS',1):False,('CLOAD',2):True,('PLOAD',3):False}
    controller.set_color(('CLOAD',2),'#abcdef');controller.refresh(force=True)
    assert controller.colors[('CLOAD',2)]=='#abcdef' and controller.visible[('CLOAD',2)]
    dialog.family.setCurrentText('CLOAD');assert dialog.table.rowCount()==1
    gesture=CoordinateEdit(session,[1]);gesture.preview('translate',delta=[0,0,2]);gesture.commit();controller.refresh()
    assert controller.symbols[1].positions[0,2]==2
    session.undo();controller.refresh();assert controller.symbols[1].positions[0,2]==0
    assert controller.visible[('CLOAD',2)]
    session.new_document('Other',{'mass':'kg','length':'mm','time':'ms'});controller.refresh()
    assert not controller.symbols and not controller.colors and not controller.visible
    dialog.close()


def test_duplicate_node_identity_is_explicit_and_not_rendered(tmp_path):
    session=native_session(tmp_path)
    resource=session._model_resource(None);state,_=resource.inserted_state('/NODE\n'+f'{1:10d}{100:20g}{0:20g}{0:20g}\n')
    session.dispatcher.execute(resource.id,state,'Own duplicate-node case',kind='structure')
    symbols=read_session(session)
    assert all(1 in symbol.missing_nodes for symbol in symbols)
    assert not any(1 in symbol.node_ids for symbol in symbols)


def test_native_unknown_subtype_remains_visible_as_a_diagnostic(tmp_path):
    session=native_session(tmp_path);resource=session._model_resource(None)
    state,_=resource.inserted_state('/INIVEL/AXIS/9\nOwn axis case\n'+f'{1:10d}{1:10d}\n')
    session.dispatcher.execute(resource.id,state,'Own axis case',kind='structure')
    symbols=read_session(session);symbol=next(s for s in symbols if s.card.native_id==9)
    assert symbol.diagnostic and symbol.card.keyword=='/INIVEL/AXIS'


def test_vtk_instancing_layers_orientation_and_constant_pixel_size(tmp_path):
    import vtk
    from caelab_prep.reconstruction.symbols.render import SymbolOverlay
    session=native_session(tmp_path);symbols=read_session(session)
    renderer=vtk.vtkRenderer();window=vtk.vtkRenderWindow();window.SetOffScreenRendering(1);window.SetSize(400,300);window.AddRenderer(renderer)
    camera=renderer.GetActiveCamera();camera.ParallelProjectionOn();camera.SetParallelScale(2)
    overlay=SymbolOverlay(renderer,window);overlay.set_symbols(symbols,{s.key:True for s in symbols})
    assert len(overlay.layers)==2 and overlay.layers[0].GetPreserveDepthBuffer() and not overlay.layers[1].GetPreserveDepthBuffer()
    assert overlay.mappers and all(not actor.GetPickable() for actor in overlay.actors)
    scale=overlay.mappers[0][0].GetScaleFactor();camera.SetParallelScale(4)
    assert overlay.mappers[0][0].GetScaleFactor()==pytest.approx(2*scale)
    for mapper,pixels in overlay.mappers:
        assert mapper.GetInput().GetNumberOfPoints()>0 and mapper.GetInput().GetPointData().GetArray('direction') is not None
    overlay.close();assert window.GetRenderers().GetNumberOfItems()==1
    window.Finalize()


def test_actual_offscreen_depth_occlusion_keeps_faint_hidden_symbols():
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy
    from caelab_prep.reconstruction.symbols import NativeCard,ModelGeometry,read_symbols
    from caelab_prep.reconstruction.symbols.render import SymbolOverlay
    renderer=vtk.vtkRenderer();renderer.SetBackground(.9,.9,.9)
    window=vtk.vtkRenderWindow();window.SetOffScreenRendering(1);window.SetSize(300,240);window.AddRenderer(renderer)
    camera=renderer.GetActiveCamera();camera.SetPosition(0,0,5);camera.SetFocalPoint(0,0,0);camera.ParallelProjectionOn();camera.SetParallelScale(1);camera.SetClippingRange(.1,100)
    plane=vtk.vtkPlaneSource();plane.SetOrigin(-1,-1,.5);plane.SetPoint1(1,-1,.5);plane.SetPoint2(-1,1,.5)
    mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(plane.GetOutputPort());actor=vtk.vtkActor();actor.SetMapper(mapper);actor.GetProperty().SetColor(.6,.6,.6);actor.GetProperty().LightingOff();renderer.AddActor(actor)
    overlay=SymbolOverlay(renderer,window)
    def render(z):
        symbols=read_symbols([NativeCard('/GRNOD/NODE',1,lines=(f'{1:10d}',)),NativeCard('/CLOAD',1,{'grnd_ID':1,'Dir':'X'})],ModelGeometry([1],[[0,0,z]]))
        overlay.set_symbols(symbols,{('CLOAD',1):True},labels=False);window.Render()
        image=vtk.vtkWindowToImageFilter();image.SetInput(window);image.Update();pixels=vtk_to_numpy(image.GetOutput().GetPointData().GetScalars()).astype(float)
        return np.max(pixels[:,0]-pixels[:,1])
    hidden=render(0);front=render(1)
    assert hidden>10 and front>hidden*1.5
    overlay.close();window.Finalize()


@pytest.mark.usefixtures('qt_widgets')
def test_native_qt_viewport_and_symbol_controls_render_together(qt_app):
    from caelab_prep.reconstruction.editing import create_nodes
    session=PrepSession();session.new_document('Own viewport',{'mass':'kg','length':'mm','time':'ms'})
    create_nodes(session,[[0,0,0],[1,0,0],[0,1,0]])
    group=session.create_node_group('Own nodes',[1,2,3])
    session.create_boundary_condition('Own BCS',group['card_id'],[True,False,True],[False,False,False])
    before=session.document.tokens();host=MainWindow(session,enable_viewport=True);host.show();qt_app.processEvents()
    action=install_symbols_action(host);assert install_symbols_action(host) is action
    action.trigger();controller=host.symbols_controller;controller.set_all(True);qt_app.processEvents()
    assert controller.overlay is not None and not controller.error
    assert len(controller.overlay.mappers)==2
    assert session.document.tokens()==before
    controller.set_all(False);assert not controller.overlay.mappers


@pytest.mark.usefixtures('qt_widgets')
@pytest.mark.parametrize('profile',[None,'beidprep','hypermesh','prepomax','abaqus','comsol','nfx','meshfree','naksha'])
def test_mainwindow_startup_installs_symbols_in_every_profile(tmp_path,profile):
    session=native_session(tmp_path);before=session.document.tokens();host=MainWindow(session,presentation=profile,enable_viewport=False)
    assert host.symbols_action.objectName()=='reconstruction.symbols'
    host.symbols_action.trigger();controller=host.symbols_controller
    assert len(controller.symbols)==3 and not controller.error
    controller.set_all(True);host.symbols_dialog.close();controller.refresh(force=True)
    assert all(controller.visible.values()) and session.document.tokens()==before


@pytest.mark.usefixtures('qt_widgets')
def test_capacity_failure_is_reported_and_stale_symbols_are_cleared(tmp_path,monkeypatch):
    from caelab_prep.application import storage
    session=native_session(tmp_path);host=MainWindow(session,enable_viewport=False);host.symbols_action.trigger();controller=host.symbols_controller
    controller.set_all(True);before=session.document.tokens()
    def fail(*args,**kwargs):raise storage.ResourceCapacityError('resource_capacity','Own insufficient memory')
    monkeypatch.setattr(storage,'require_memory',fail);controller.refresh(force=True)
    assert not controller.symbols and 'Own insufficient memory' in host.symbols_dialog.status.text()
    assert session.document.tokens()==before


def test_all_glyph_shapes_walls_and_aggregated_gravity_render_without_invalid_vectors():
    import vtk
    from vtk.util.numpy_support import vtk_to_numpy
    from caelab_prep.reconstruction.symbols import NativeCard,ModelGeometry,read_symbols
    from caelab_prep.reconstruction.symbols.render import SymbolOverlay
    fixed=lambda values:''.join(f'{v:10d}' for v in values)
    cards=[NativeCard('/GRNOD/NODE',1,lines=(fixed([1,2,3,4]),)),NativeCard('/SURF/SEG',2,lines=(fixed([1,1,2,3,4]),)),
           NativeCard('/BCS',1,{'grnd_ID':1,'Trarot':'100 010'}),NativeCard('/CLOAD',2,{'grnd_ID':1,'Dir':'XX'}),
           NativeCard('/IMPVEL',3,{'grnd_ID':1,'Dir':'Z'}),NativeCard('/INIVEL/TRA',4,{'grnd_ID':1,'V_X':3,'V_Y':4}),
           NativeCard('/PLOAD',5,{'surf_ID':2}),NativeCard('/GRAV',6,{'grnd_ID':1,'Dir':'X','FscaleY':3}),NativeCard('/GRAV',7,{'grnd_ID':1,'Dir':'Y','FscaleY':4})]
    for i,kind in enumerate(('PLANE','PARAL','CYL','SPHER'),8):cards.append(NativeCard('/RWALL/'+kind,i,{'Z_M1':2,'Y_M2':2,'phi':4,'grnd_ID_1':1}))
    symbols=read_symbols(cards,ModelGeometry([1,2,3,4],[[0,0,0],[1,0,0],[1,1,0],[0,1,0]]));assert not any(s.diagnostic for s in symbols)
    renderer=vtk.vtkRenderer();window=vtk.vtkRenderWindow();window.SetOffScreenRendering(1);window.SetSize(400,300);window.AddRenderer(renderer)
    camera=renderer.GetActiveCamera();camera.ParallelProjectionOn();camera.SetPosition(3,3,5);camera.SetFocalPoint(0,0,0);camera.SetParallelScale(3)
    overlay=SymbolOverlay(renderer,window);overlay.set_symbols(symbols,{s.key:True for s in symbols});window.Render()
    assert overlay.inset.GetViewProps().GetNumberOfItems()==2
    assert len(overlay.actors)>20
    for mapper,_ in overlay.mappers:assert np.isfinite(vtk_to_numpy(mapper.GetInput().GetPointData().GetArray('direction'))).all()
    overlay.set_symbols(symbols,{s.key:True for s in symbols},labels=False)
    assert overlay.inset.GetViewProps().GetNumberOfItems()==1
    overlay.close();window.Finalize()


@pytest.mark.usefixtures('qt_widgets')
@pytest.mark.parametrize('first_close_ignored',[False,True])
def test_host_close_stops_timer_before_viewport_finalize_and_queued_refresh(tmp_path,qt_app,monkeypatch,first_close_ignored):
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    session=native_session(tmp_path);host=MainWindow(session,enable_viewport=True);host.show();qt_app.processEvents()
    host.symbols_action.trigger();controller=host.symbols_controller;controller.set_all(True)
    selection=session.selection()
    if first_close_ignored:
        host._busy=True;assert not host.close()
        assert controller.timer.isActive() and not controller._closed
        host._busy=False
    overlay=controller.overlay;window=overlay.window
    host._allow_close=True;assert host.close()
    assert host._closed and controller._closed and not controller.timer.isActive()
    assert host.viewport._widget._native_finalized
    assert controller.overlay is None and overlay.window is None
    assert window.GetRenderers().GetNumberOfItems()==1
    def forbidden_render():raise AssertionError('Render after viewport finalization')
    monkeypatch.setattr(window,'Render',forbidden_render)
    gesture=CoordinateEdit(session,[1]);gesture.preview('translate',delta=[0,0,2]);gesture.commit()
    QTimer.singleShot(0,lambda:controller.refresh(force=True));QTimer.singleShot(0,lambda:controller.set_all(True));QTest.qWait(350)
    assert not controller.timer.isActive() and not controller.symbols
    assert session.selection()['ids']==selection['ids']


@pytest.mark.usefixtures('qt_widgets')
def test_symbol_gpu_resources_release_once_before_deferred_gc_and_fresh_viewport(tmp_path,qt_app,monkeypatch):
    import gc,weakref
    from PySide6.QtCore import QCoreApplication,QEvent
    from shiboken6 import isValid
    for cycle in range(3):
        host=MainWindow(native_session(tmp_path),enable_viewport=True);host.show();qt_app.processEvents();host.symbols_action.trigger()
        controller=host.symbols_controller;controller.set_all(True);overlay=controller.overlay;window=overlay.window;layers=(*overlay.layers,overlay.inset)
        window.Render();releases=[]
        for index,layer in enumerate(layers):
            original=layer.ReleaseGraphicsResources
            def release(target,index=index,original=original):
                assert not getattr(host.viewport._widget,'_native_finalized',False)
                releases.append(index);return original(target)
            monkeypatch.setattr(layer,'ReleaseGraphicsResources',release)
        host._allow_close=True;assert host.close();assert releases==[0,1,2]
        assert controller.overlay is None and overlay.camera is None and overlay.window is None and not overlay.layers
        assert all(layer.GetViewProps().GetNumberOfItems()==0 for layer in layers)
        controller.shutdown();overlay.close();assert releases==[0,1,2]
        overlay._camera_changed();overlay.set_symbols(())
        ref=weakref.ref(overlay);del overlay;host.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);qt_app.processEvents();gc.collect()
        assert not isValid(host) and ref() is None
        # The next loop creates and actually renders a fresh native viewport.


@pytest.mark.usefixtures('qt_widgets')
def test_finalized_viewport_shutdown_skips_gpu_release(tmp_path,qt_app,monkeypatch):
    host=MainWindow(native_session(tmp_path),enable_viewport=True);host.show();qt_app.processEvents();host.symbols_action.trigger()
    controller=host.symbols_controller;controller.set_all(True);overlay=controller.overlay;window=overlay.window
    window.Render();window.Finalize();host.viewport._widget._native_finalized=True
    for layer in (*overlay.layers,overlay.inset):
        monkeypatch.setattr(layer,'ReleaseGraphicsResources',lambda *a:(_ for _ in ()).throw(AssertionError('GPU release after Finalize')))
    controller.shutdown();assert controller.overlay is None and overlay.window is None and not controller.timer.isActive()
    assert window.GetRenderers().GetNumberOfItems()==1
