"""Exercise the installed patched Netgen through native CAD meshing workflows."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import time
import traceback
from urllib.request import Request,urlopen

SOURCE='https://raw.githubusercontent.com/tpaviot/pythonocc-demos/02ad16678a01f2047d110331f77c8ceabd34bfb3/assets/models/face_recognition_sample_part.stp'
SHA256='de7b8a513ae923cd11de2323e798ac084cc94f9aa7d7a2a8adab65fc592f8d0b'


def check_dialog_access(dialog, app, controls=(), feedback=()):
    """Measure native frame and actual scrolled controls, not requested sizes."""
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QAccessible
    app.processEvents()
    available=dialog.screen().availableGeometry()
    if not available.contains(dialog.frameGeometry()):
        raise RuntimeError(f'CAD dialog frame is outside available screen: {dialog.frameGeometry()} / {available}')
    result={'available_screen':list(available.getRect()),'frame':list(dialog.frameGeometry().getRect()),'controls':{}}
    scroll=dialog.controls_scroll
    for name in controls:
        widget=getattr(dialog,name)
        scroll.ensureWidgetVisible(widget)
        app.processEvents()
        rect=QRect(widget.mapToGlobal(QPoint()),widget.rect().size())
        view=QRect(scroll.viewport().mapToGlobal(QPoint()),scroll.viewport().rect().size())
        interface=QAccessible.queryAccessibleInterface(widget)
        if widget.isHidden() or not view.contains(rect) or not available.contains(rect):
            raise RuntimeError(f'CAD control {name} cannot be fully exposed by scrolling: {rect} / {view}')
        if interface is None or not available.contains(interface.rect()):
            raise RuntimeError(f'CAD control {name} has no on-screen accessible rectangle')
        result['controls'][name]={'rect':list(rect.getRect()),'accessible_rect':list(interface.rect().getRect()),'enabled':widget.isEnabled()}
    result['feedback']={}
    for name in feedback:
        widget=getattr(dialog,name)
        if widget.isHidden():
            result['feedback'][name]={'shown':False}
            continue
        points=[]
        for point in (QPoint(1,1),QPoint(max(1,widget.width()-2),max(1,widget.height()-2))):
            content_point=widget.mapTo(scroll.widget(),point)
            scroll.ensureVisible(content_point.x(),content_point.y(),2,2)
            app.processEvents()
            location=widget.mapToGlobal(point)
            view=QRect(scroll.viewport().mapToGlobal(QPoint()),scroll.viewport().rect().size())
            if not view.contains(location) or not available.contains(location):
                raise RuntimeError(f'CAD feedback {name} is not fully reachable by scrolling')
            points.append(list(location.toTuple()))
        result['feedback'][name]={'shown':True,'reachable_corners':points}
    return result


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=Path('evaluation-output/netgen'))
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    report={'platform':platform.platform(),'public_source':SOURCE,'source_sha256':SHA256,'passed':False,'workflows':{}}
    handles=[]
    if os.name=='nt' and os.environ.get('BEIDPREP_MESA_DIR'):
        import ctypes
        mesa=Path(os.environ['BEIDPREP_MESA_DIR']).resolve()
        handles.extend([os.add_dll_directory(str(mesa)),ctypes.WinDLL(str(mesa/'opengl32.dll'))])
    from PySide6.QtCore import QCoreApplication,QEvent,Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from caelab_prep.application import PrepSession
    from caelab_prep.product_identity import configure_application
    from caelab_prep.reconstruction.geometry_runtime import load_configuration,inspect_runtime
    from caelab_prep.reconstruction.netgen_fill import _runtime
    from caelab_prep.reconstruction.cad_meshing import mesh_cad
    from caelab_prep.reconstruction.structured_surface import arc_fractions
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
    import numpy as np
    from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter
    from vtkmodules.vtkIOImage import vtkPNGWriter
    app=QApplication.instance() or QApplication([]);configure_application(app)
    host=dialog=None
    try:
        if os.name=='nt' and app.platformName()!='windows':raise RuntimeError('Native Windows Qt platform is required')
        report['qt_platform']=app.platformName()
        for key in ('CAELAB_NETGEN_ROOT','CAELAB_NETGEN_PYTHON','CAELAB_NETGEN_PREFIX'):os.environ.pop(key,None)
        runtime=load_configuration().get('netgen',{})
        if not runtime.get('python'):raise RuntimeError('Install or select the patched Netgen runtime first')
        report['runtime_check']=inspect_runtime('netgen',runtime['python'],runtime.get('prefix',''))
        if not report['runtime_check']['usable']:raise RuntimeError('Exact OCCT edge bindings are absent')
        python,env,prefix=_runtime()
        if python!=runtime['python']:raise RuntimeError('Persistent Netgen selection was not used')
        with tempfile.TemporaryDirectory(prefix='beidprep-netgen-workflow-',dir=os.environ.get('RUNNER_TEMP')) as temporary:
            work=Path(temporary);source=work/'public-part.step'
            with urlopen(Request(SOURCE,headers={'User-Agent':'BeidPrep-Replica-evaluation'}),timeout=60) as response:body=response.read(1024*1024)
            if hashlib.sha256(body).hexdigest()!=SHA256:raise RuntimeError('Public STEP checksum mismatch')
            source.write_bytes(body)
            rectangle=work/'edge-seeds.step'
            make_rectangle=('import os,sys; _dll_handles=[]; '
                '_dll_handles.extend(os.add_dll_directory(p) for p in os.environ.get("PATH","").split(os.pathsep) '
                'if os.name=="nt" and p and os.path.isdir(p)); '
                'from netgen.occ import WorkPlane; WorkPlane().Rectangle(2,1).Face().WriteStep(sys.argv[1])')
            subprocess.run([python,'-c',make_rectangle,str(rectangle)],env=env,check=True,capture_output=True)
            edge_checks=[]
            for bias in (1.,1.05):
                seeded=mesh_cad(rectangle,size=.25,surface_mode='quad-dom',edge_seeds={0:{'n_nodes':9,'bias':bias}},structured=True)
                segments=seeded.boundary_edges[seeded.boundary_edge_ids==0];nodes=np.unique(segments)
                if len(segments)!=8 or len(nodes)!=9 or not len(seeded.quads):raise RuntimeError('Exact edge node count did not reach the analysis mesh')
                xyz=seeded.points[nodes];axis=int(np.argmax(np.ptp(xyz,axis=0)));values=np.sort(xyz[:,axis]);observed=(values-values[0])/(values[-1]-values[0])
                expected=np.r_[0.,arc_fractions(9,bias),1.]
                error=min(float(np.max(np.abs(observed-expected))),float(np.max(np.abs(observed-(1-expected[::-1])))))
                if error>1e-10:raise RuntimeError('Exact edge bias was not retained in the mesh coordinates')
                edge_checks.append({'bias':bias,'nodes':len(nodes),'segments':len(segments),'quads':len(seeded.quads),'maximum_fraction_error':error})
            report['exact_edges']=edge_checks
            for dimension in (2,3):
                session=PrepSession();session.new_document('Public CAD mesh',{'mass':'kg','length':'mm','time':'s'})
                material=session.create_material('Steel',7.8e-6,210000,.3)['card_id']
                prop=(session.create_shell_property('Shell',1.) if dimension==2 else session.create_solid_property('Solid'))['card_id']
                host=MainWindow(session,enable_viewport=False);host._allow_close=True
                dialog=CadMeshingDialog(host,source=source,enable_preview=True)
                dialog.size.setValue(30.);dialog.dimension.setCurrentIndex(dialog.dimension.findData(dimension))
                dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData('tri-only'))
                available=app.primaryScreen().availableGeometry()
                dialog.resize(max(640,available.width()-40),max(480,available.height()-60));dialog.move(available.left()+20,available.top()+20)
                dialog.show();app.processEvents()
                initial_access=check_dialog_access(dialog,app)
                before=session.document.tokens();dialog.start();end=time.monotonic()+240
                while dialog.task is not None and time.monotonic()<end:app.processEvents();time.sleep(.01)
                if dialog.task is not None or dialog.mesh is None:raise RuntimeError(dialog.status.text())
                mesh=dialog.mesh
                if set(map(int,mesh.face_ids))!=set(range(mesh.report['face_count'])):raise RuntimeError('A public CAD face is absent from the mesh')
                if dimension==3 and not len(mesh.tetrahedra):raise RuntimeError('Public solid returned no volume cells')
                for row in range(dialog.regions.rowCount()):
                    for column,value in ((2,material),(3,prop)):
                        combo=dialog.regions.cellWidget(row,column);combo.setCurrentIndex(combo.findData(value))
                result_access=check_dialog_access(dialog,app,('generate','cancel','adopt_button','save_button'))
                dialog.grab().save(str(args.output/f'cad-mesh-{dimension}-bottom-window.png'))
                dialog.screen().grabWindow(dialog.winId()).save(str(args.output/f'cad-mesh-{dimension}-bottom-window-native.png'))
                if os.name=='nt':
                    from PIL import ImageGrab
                    ImageGrab.grab().save(args.output/f'cad-mesh-{dimension}-bottom-desktop.png')
                check_dialog_access(dialog,app,('adopt_button',))
                adopted=[];dialog.adopted.connect(adopted.append)
                QTest.mouseClick(dialog.adopt_button,Qt.MouseButton.LeftButton)
                if len(adopted)!=1:raise RuntimeError(dialog.status.text())
                adopted_access=check_dialog_access(dialog,app,feedback=('quality_warning','status'))
                after=session.document.tokens();session.undo()
                if session.document.tokens()!=before:raise RuntimeError('Mesh adoption was not one complete Undo')
                session.redo()
                if session.document.tokens()!=after:raise RuntimeError('Mesh Redo changed the adopted result')
                project=work/f'mesh-{dimension}.caeprep';session.save_project(project)
                reopened=PrepSession();reopened.open_project(project)
                if reopened.document.tokens()!=after:raise RuntimeError('Mesh archive did not reopen exactly')
                native=work/f'mesh-{dimension}.rad';session.export_rad(native)
                native_session=PrepSession();native_session.open_rad(native)
                if len(native_session.mesh_view()['cells'])!=len(session.mesh_view()['cells']):raise RuntimeError('Native export/reopen lost mesh elements')
                # Keep the original top/full-preview captures as well as the
                # new bottom-action captures; no result or geometry is hidden.
                dialog.controls_scroll.verticalScrollBar().setValue(0)
                dialog.controls_scroll.horizontalScrollBar().setValue(0)
                app.processEvents()
                render=dialog.viewport._widget.GetRenderWindow();render.Render()
                capture=vtkWindowToImageFilter();capture.SetInput(render);capture.ReadFrontBufferOff();capture.Update()
                writer=vtkPNGWriter();writer.SetFileName(str(args.output/f'cad-mesh-{dimension}-framebuffer.png'));writer.SetInputData(capture.GetOutput());writer.Write()
                dialog.grab().save(str(args.output/f'cad-mesh-{dimension}-window.png'))
                screen=app.primaryScreen()
                if screen is not None:
                    app.processEvents();time.sleep(.15);app.processEvents()
                    screen.grabWindow(dialog.winId()).save(str(args.output/f'cad-mesh-{dimension}-window-native.png'))
                    screen.grabWindow(0).save(str(args.output/f'cad-mesh-{dimension}-screen.png'))
                if os.name=='nt':
                    from PIL import ImageGrab
                    ImageGrab.grab().save(args.output/f'cad-mesh-{dimension}-desktop.png')
                report['workflows'][str(dimension)]={'points':len(mesh.points),'faces':mesh.report['face_count'],'triangles':len(mesh.triangles),'tetrahedra':len(mesh.tetrahedra),
                    'vtk_render_window':render.GetClassName(),'framebuffer_range':list(capture.GetOutput().GetScalarRange()),'available_screen':[available.width(),available.height()],
                    'dialog_size':[dialog.width(),dialog.height()],'one_undo':True,'archive_reopen':True,'native_export_reopen':True,
                    'screen_access':{'initial':initial_access,'generated':result_access,'adopted':adopted_access},'adopted_with_visible_button':True}
                dialog.close();host.close();app.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete);dialog=host=None
            if hashlib.sha256(source.read_bytes()).hexdigest()!=SHA256:raise RuntimeError('Source STEP was modified')
            report.update(passed=True,persisted_runtime_used=True,source_unchanged=True)
    except Exception as exc:
        report['error']=str(exc);(args.output/'failure.log').write_text(traceback.format_exc(),encoding='utf-8')
    finally:
        if dialog is not None:dialog.close()
        if host is not None:host.close()
        deadline=time.monotonic()+15
        while dialog is not None and dialog.task is not None and time.monotonic()<deadline:app.processEvents();time.sleep(.02)
        app.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        (args.output/'workflow.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8');print(json.dumps(report,indent=2))
    return 0 if report['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
