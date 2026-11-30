"""Actual selected-runtime CAD workflow; outputs only small review artifacts.

Install the application and run ``beidprep-replica geometry-setup --install cad``
first. This harness also runs on Linux for preparation; its report names the OS.
The public STEP input stays in a temporary directory and is checksum verified.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import tempfile
import time
import traceback
from urllib.request import Request,urlopen

SOURCE='https://raw.githubusercontent.com/tpaviot/pythonocc-demos/02ad16678a01f2047d110331f77c8ceabd34bfb3/assets/models/face_recognition_sample_part.stp'
SHA256='de7b8a513ae923cd11de2323e798ac084cc94f9aa7d7a2a8adab65fc592f8d0b'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=Path('evaluation-output/geometry'))
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    report={'platform':platform.platform(),'source_url':SOURCE,'source_sha256':SHA256,'passed':False}
    native_handles=[]
    if os.name=='nt' and os.environ.get('BEIDPREP_MESA_DIR'):
        import ctypes
        mesa=Path(os.environ['BEIDPREP_MESA_DIR']).resolve()
        native_handles.extend([os.add_dll_directory(str(mesa)),ctypes.WinDLL(str(mesa/'opengl32.dll'))])
    from PySide6.QtCore import QCoreApplication,QEvent,Qt
    from PySide6.QtWidgets import QApplication,QPushButton
    from caelab_prep.application import PrepSession
    from caelab_prep.product_identity import configure_application
    from caelab_prep.reconstruction.geometry_runtime import load_configuration,inspect_runtime
    from caelab_prep.reconstruction.cad.archive import load_document
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_cad_document import CadDocumentDialog
    app=QApplication.instance() or QApplication([]);configure_application(app)
    if os.name=='nt' and app.platformName()!='windows':raise RuntimeError('Windows workflow requires the native windows Qt platform')
    report['qt_platform']=app.platformName()
    host=dialog=None
    def wait():
        deadline=time.monotonic()+120
        while dialog.process is not None and time.monotonic()<deadline:app.processEvents();time.sleep(.01)
        if dialog.process is not None:raise RuntimeError('CAD operation did not finish within the harness deadline')
        app.processEvents()
        if dialog.job_status()['state']!='adopted':raise RuntimeError(dialog.status.text())
    try:
        for key in ('CAELAB_CAD_PYTHON','CAELAB_NETGEN_ROOT','CAELAB_NETGEN_PYTHON','CAELAB_NETGEN_PREFIX'):
            os.environ.pop(key,None)
        runtime=load_configuration().get('cad',{})
        if not runtime.get('python'):raise RuntimeError('Install or select the CAD runtime before this workflow')
        report['runtime_check']=inspect_runtime('cad',runtime['python'])
        with tempfile.TemporaryDirectory(prefix='beidprep-public-cad-',dir=os.environ.get('RUNNER_TEMP')) as temporary:
            working=Path(temporary);source=working/'public-part.step'
            with urlopen(Request(SOURCE,headers={'User-Agent':'BeidPrep-Replica-evaluation'}),timeout=60) as response:
                body=response.read(1024*1024)
            if hashlib.sha256(body).hexdigest()!=SHA256:raise RuntimeError('Public STEP checksum mismatch')
            source.write_bytes(body)
            session=PrepSession();session.new_document('Public STEP runtime workflow',{'mass':'kg','length':'mm','time':'s'})
            host=MainWindow(session,enable_viewport=False);host._allow_close=True
            dialog=CadDocumentDialog(host,enable_preview=True)
            available=app.primaryScreen().availableGeometry()
            dialog.resize(max(640,available.width()-40),max(480,available.height()-60));dialog.move(available.left()+20,available.top()+20)
            dialog.show();app.processEvents()
            report['available_screen']=[available.width(),available.height()]
            report['dialog_size']=[dialog.rect().width(),dialog.rect().height()]
            if dialog.worker.text()!=runtime['python']:raise RuntimeError('CAD window did not use the persisted interpreter')
            dialog.import_files([source]);wait()
            before=load_document(session);bodies=before['data']['bodies']
            if not bodies:raise RuntimeError('Public STEP returned no bodies')
            index=max(range(len(bodies)),key=lambda i:abs(bodies[i]['topology']['signed_volume']))
            uid=bodies[index]['uid'];topology=bodies[index]['topology'];bounds=topology['bounds'];volume=abs(topology['signed_volume'])
            if not topology['valid'] or not volume>0:raise RuntimeError('Public STEP import is not a valid volume')
            axis=max(range(3),key=lambda i:bounds[i+3]-bounds[i])
            center=[(bounds[i]+bounds[i+3])/2 for i in range(3)];normal=[int(i==axis) for i in range(3)]
            dialog.table.selectRow(index);dialog.tabs.setCurrentIndex(1)
            dialog.operation.setCurrentIndex(dialog.operation.findData('trim'));dialog.mode.setCurrentIndex(dialog.mode.findData('replace'))
            dialog.origin.setText(', '.join(map(str,center)));dialog.normal.setText(', '.join(map(str,normal)));dialog.keep.setCurrentText('positive')
            next(b for b in dialog.findChildren(QPushButton) if b.text()=='Run geometry operation').click();wait()
            after=load_document(session);trimmed=next(b for b in after['data']['bodies'] if b['uid']==uid)['topology'];new_volume=abs(trimmed['signed_volume'])
            if [b for b in after['data']['bodies'] if b['uid']!=uid]!=[b for b in bodies if b['uid']!=uid]:
                raise RuntimeError('Trim changed an unselected source body')
            if not trimmed['valid'] or not 0<new_volume<volume:raise RuntimeError('Native trim did not produce a smaller valid solid')
            session.undo();dialog.refresh()
            if load_document(session)!=before:raise RuntimeError('Undo did not restore the imported source geometry')
            session.redo();dialog.refresh()
            if load_document(session)!=after:raise RuntimeError('Redo did not restore the trimmed result')
            project=working/'reopen.caeprep';session.save_project(project)
            if hashlib.sha256(source.read_bytes()).hexdigest()!=SHA256:raise RuntimeError('Source STEP was changed')
            source.unlink();session.open_project(project);dialog.refresh()
            selected_row=next(row for row in range(dialog.table.rowCount()) if dialog.table.item(row,0).data(Qt.UserRole)==uid)
            dialog.table.selectRow(selected_row);app.processEvents()
            reopened=load_document(session)
            if reopened!=after:raise RuntimeError('Project did not reopen independently of the source STEP')
            if dialog.viewport._grid.GetNumberOfCells()==0:raise RuntimeError('Reopened CAD preview has no rendered cells')
            from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter
            render_window=dialog.viewport._widget.GetRenderWindow();render_window.Render()
            capture=vtkWindowToImageFilter();capture.SetInput(render_window);capture.ReadFrontBufferOff();capture.Update()
            report['vtk_render_window']=render_window.GetClassName()
            report['framebuffer_range']=list(capture.GetOutput().GetScalarRange())
            if report['framebuffer_range'][0]==report['framebuffer_range'][1]:raise RuntimeError('Native CAD framebuffer is constant')
            from vtkmodules.vtkIOImage import vtkPNGWriter
            writer=vtkPNGWriter();writer.SetFileName(str(args.output/'cad-vtk-framebuffer.png'))
            writer.SetInputData(capture.GetOutput());writer.Write()
            report['vtk_actors']=dialog.viewport._renderer.GetActors().GetNumberOfItems()
            screen=app.primaryScreen()
            if screen is not None:
                app.processEvents();time.sleep(.15);app.processEvents()
                screen.grabWindow(dialog.winId()).save(str(args.output/'cad-window-native.png'))
                screen.grabWindow(0).save(str(args.output/'cad-screen.png'))
            if os.name=='nt':
                from PIL import ImageGrab
                ImageGrab.grab().save(args.output/'cad-desktop.png')
            dialog.grab().save(str(args.output/'cad-trim-reopened.png'))
            report.update(passed=True,import_bodies=len(bodies),import_faces=topology['face_count'],trimmed_faces=trimmed['face_count'],
                source_volume=volume,trimmed_volume=new_volume,undo_redo=True,archive_reopened_without_source=True,
                persisted_runtime_used=True,source_unchanged=True)
    except Exception as exc:
        report['error']=str(exc);(args.output/'failure.log').write_text(traceback.format_exc(),encoding='utf-8')
        if dialog is not None:dialog.grab().save(str(args.output/'cad-failure.png'))
    finally:
        if dialog is not None:dialog.close()
        if host is not None:host.close()
        deadline=time.monotonic()+10
        while dialog is not None and dialog.process is not None and time.monotonic()<deadline:app.processEvents();time.sleep(.02)
        app.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        (args.output/'workflow.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,indent=2))
    return 0 if report['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
