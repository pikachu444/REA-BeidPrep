"""Full public Tutorial12 solver workflow, using its published material cards.

This checks Windows execution and result handling, not reconstructed Fibre
calibration equivalence. The complete 0.02 s public Engine schedule is retained.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import tempfile
import time
import traceback
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import zipfile

from windows_public_inputs import ALLOWED_HOSTS, TUTORIAL_URL, digest, mesh_inventory, write_json

RESULTS_URL='https://pub-3d346e5fed0845b883a9ed3f431dd593.r2.dev/BeidPrep_tutorial_results_2.0b.zip'
MEMBERS={
    'test_bar_fibre_0000.rad':'e9f5eccc803be6f80992e62f41e9fe1d4df3b4ac919930e659211cdb5ca43f6e',
    'test_bar_fibre.inc':'30460125af687a1bfcc50aeb7edcc33e005e76dcb79e2c6544177cfee48d6853',
}
ENGINE_SHA256='5aa001ed0cd6d6de951f505f332eae2f62d5cc2ed590382694d16bd4b93438c1'


class PublicZip(io.RawIOBase):
    """Read exact public ZIP entries without downloading unrelated tutorials."""
    def __init__(self,url):
        self.url=url;self.position=0;self.cached={};self.transfers=[]
        data,start,end,self.size=self.fetch('bytes=-65557');self.cached[start]=data

    def fetch(self,value):
        request=Request(self.url,headers={'Range':value,'Accept-Encoding':'identity','User-Agent':'BeidPrep-Replica-solver-workflow'})
        with urlopen(request,timeout=60) as response:
            final=urlsplit(response.geturl())
            if final.scheme!='https' or final.hostname not in ALLOWED_HOSTS:raise ValueError('Unexpected public archive redirect')
            match=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',response.headers.get('Content-Range',''))
            if response.status!=206 or match is None:raise OSError('Public archive server did not return a byte range')
            start,end,total=map(int,match.groups());data=response.read(end-start+2)
            if len(data)!=end-start+1:raise OSError('Incomplete public archive range')
        self.transfers.append({'range':value,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()})
        return data,start,end,total

    def seekable(self):return True
    def readable(self):return True
    def tell(self):return self.position
    def seek(self,offset,whence=0):
        self.position=offset if whence==0 else self.position+offset if whence==1 else self.size+offset
        return self.position

    def read(self,n=-1):
        if n<0:n=self.size-self.position
        n=min(n,self.size-self.position)
        if n<=0:return b''
        for start,data in self.cached.items():
            if start<=self.position and self.position+n<=start+len(data):
                result=data[self.position-start:self.position-start+n];self.position+=n;return result
        begin=self.position;data,start,end,total=self.fetch(f'bytes={begin}-{begin+n-1}')
        if start!=begin or end!=begin+n-1 or total!=self.size:raise OSError('Public archive changed during transfer')
        self.cached[start]=data;self.position+=n;return data


def prepare_inputs(work,*,local_results=None,local_engine=None):
    original=work/'public-inputs';original.mkdir()
    receipts=[]
    for url,folder,files in ((RESULTS_URL,'results',MEMBERS),(TUTORIAL_URL,'deck',{'test_bar_0001.rad':ENGINE_SHA256})):
        local=local_results if folder=='results' else local_engine
        remote=None if local else PublicZip(url)
        archive=None if local else zipfile.ZipFile(remote)
        try:
            for name,expected in files.items():
                body=(Path(local)/name).read_bytes() if folder=='results' and local else Path(local).read_bytes() if local else archive.read('BeidPrep_tutorial_files/12_Fibre_module/'+folder+'/'+name)
                if hashlib.sha256(body).hexdigest()!=expected:raise ValueError('Public input changed: '+name)
                (original/name).write_bytes(body)
            receipts.append({'url':url,'member_sha256':files,'transfers':remote.transfers if remote else 'existing public input files'})
        finally:
            if archive:archive.close()
    source=work/'원본_해석';source.mkdir()
    for name in MEMBERS:shutil.copy2(original/name,source/name)
    engine=(original/'test_bar_0001.rad').read_bytes()
    if not engine.startswith(b'/RUN/test_bar/1\n'):raise ValueError('Unexpected public Engine run name')
    (source/'test_bar_fibre_0001.rad').write_bytes(engine.replace(b'/RUN/test_bar/1\n',b'/RUN/test_bar_fibre/1\n',1))
    return source,{'downloads':receipts,'engine_change':'Only /RUN/test_bar/1 renamed /RUN/test_bar_fibre/1; end time, output intervals and physics unchanged.',
        'source_sha256':{p.name:digest(p) for p in source.iterdir()},'inventory':mesh_inventory(source/'test_bar_fibre_0000.rad')}


def numerical_summary(folder):
    import numpy as np
    from caelab_prep.reconstruction.results import read_frame,read_history
    from caelab_prep.reconstruction.fibre.tutorial_validation import history_tensile_trace,trace_statistics
    units={'mass':'Mg','length':'mm','time':'s'}
    history=read_history(folder/'test_bar_fibreT01',units=units)
    trace=history_tensile_trace(history,force_channel='radioss_th:rbody:1:1:FY',
        lower_displacement_channel='radioss_th:node:2:104395:DY',upper_displacement_channel='radioss_th:node:2:104345:DY',
        gauge_length_mm=50,initial_area_mm2=40,force_sign=1)
    times=np.linspace(trace.time[0],trace.time[-1],201)
    report={'history_curves':len(history.curves),'history_samples':len(trace.time),'time_window_s':[float(trace.time[0]),float(trace.time[-1])],
        'first_3ms':trace_statistics(trace.window(0,.003)),
        'trace':{'time_s':times.tolist(),'engineering_stress_MPa':np.interp(times,trace.time,trace.stress).tolist(),
                 'engineering_strain':np.interp(times,trace.time,trace.strain).tolist()},'frames':{}}
    for number in (8,61):
        frame=read_frame(folder/f'test_bar_fibreA{number:03}',units=units)
        solid=frame.cell_types==12
        if int(solid.sum())!=6080:raise RuntimeError('Result lost physical Tutorial12 solid elements')
        values=frame.fields['Von Mises'].scalar();valid=solid&np.isfinite(values);rows=np.flatnonzero(valid)
        row=int(rows[np.argmax(values[valid])])
        report['frames'][str(number)]={'time_s':frame.time,'physical_solids':int(solid.sum()),'display_links':int((frame.cell_types==3).sum()),
            'maximum_von_mises_MPa':float(values[row]),'maximum_element_id':frame.native_element_id(row)}
    return report


def compare_linux(actual,path):
    import numpy as np
    reference=json.loads(path.read_text())
    if reference['source_sha256']!=actual['source_sha256']:raise RuntimeError('Linux comparison used different solver inputs')
    baseline=reference['numerical'];observed=actual['numerical'];t=np.asarray(baseline['trace']['time_s'])
    a=observed['trace'];mask=(t>=a['time_s'][0])&(t<=a['time_s'][-1]);result={}
    for key in ('engineering_stress_MPa','engineering_strain'):
        expected=np.asarray(baseline['trace'][key])[mask];values=np.interp(t[mask],a['time_s'],a[key]);difference=values-expected
        scale=max(float(np.max(np.abs(expected))),1e-30)
        result[key]={'samples':int(mask.sum()),'RMSE':float(np.sqrt(np.mean(difference**2))),
            'maximum_absolute_error':float(np.max(np.abs(difference))),'normalized_RMSE_percent':float(np.sqrt(np.mean(difference**2)))/scale*100}
    def commit(solver):
        match=re.search(r'CommitID:\s*([0-9a-f]{40})',solver.get('banner',''))
        return match.group(1) if match else None
    reference_solver=reference.get('solver',{});actual_solver=actual.get('solver',{})
    reference_commit=commit(reference_solver);actual_commit=commit(actual_solver)
    return {'baseline':reference['platform'],'same_input_sha256':True,'baseline_solver':reference_solver,
        'same_release':reference_solver.get('release')==actual_solver.get('release'),
        'baseline_source_commit':reference_commit,'observed_source_commit':actual_commit,
        'same_source_commit':reference_commit is not None and reference_commit==actual_commit,
        'interpretation':'Observed platform/compiler differences; this is not proof of all numerical equivalence. Different release or source commit also confounds a platform comparison.',
        'interpolation':'Shared physical times, no extrapolation, shifting or smoothing',
        'whole_run_comparison':result,'baseline_first_3ms':baseline['first_3ms'],'observed_first_3ms':observed['first_3ms']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path('evaluation-output/solver'))
    parser.add_argument('--existing-solver',type=Path);parser.add_argument('--local-results',type=Path);parser.add_argument('--local-engine',type=Path)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    report={'scope':__doc__,'platform':platform.platform(),'passed':False};handles=[];app=host=runner=runtime=None
    if os.name=='nt':
        import ctypes
        mesa=Path(os.environ['BEIDPREP_MESA_DIR']);handles=[os.add_dll_directory(str(mesa)),ctypes.WinDLL(str(mesa/'opengl32.dll'))]
    from PySide6.QtCore import QCoreApplication,QEvent,Qt
    from PySide6.QtWidgets import QApplication
    from caelab_prep.application import PrepSession
    from caelab_prep.product_identity import configure_application
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_runner import RunnerDialog
    from caelab_prep.reconstruction.runner.service import TERMINAL
    from caelab_prep.reconstruction.runtime_install import catalog,native_target
    app=QApplication.instance() or QApplication([]);configure_application(app)
    def wait(predicate,seconds):
        end=time.monotonic()+seconds
        while not predicate() and time.monotonic()<end:app.processEvents();time.sleep(.02)
        app.processEvents()
        if not predicate():raise TimeoutError('Native workflow did not settle before its deadline')
    def show(window):
        area=app.primaryScreen().availableGeometry();window.resize(max(640,area.width()-40),max(480,area.height()-65));window.move(area.left()+20,area.top()+20)
        window.show();window.raise_();app.processEvents()
    def capture(window,name,render=None):
        app.processEvents();time.sleep(.15);app.processEvents()
        window.grab().save(str(args.output/(name+'-qt.png')))
        if os.name=='nt':
            from PIL import ImageGrab
            ImageGrab.grab().save(args.output/(name+'-desktop.png'))
            app.primaryScreen().grabWindow(window.winId()).save(str(args.output/(name+'-native.png')))
        if render is not None:
            from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter
            from vtkmodules.vtkIOImage import vtkPNGWriter
            render.Render();image=vtkWindowToImageFilter();image.SetInput(render);image.ReadFrontBufferOff();image.Update()
            writer=vtkPNGWriter();writer.SetFileName(str(args.output/(name+'-framebuffer.png')));writer.SetInputData(image.GetOutput());writer.Write()
            return {'class':render.GetClassName(),'range':list(image.GetOutput().GetScalarRange())}
    try:
        if os.name=='nt' and app.platformName()!='windows':raise RuntimeError('Native Windows Qt is required')
        report['qt_platform']=app.platformName()
        work=Path(tempfile.mkdtemp(prefix='beidprep-solver-workflow-',dir=os.environ.get('RUNNER_TEMP')))
        source,inputs=prepare_inputs(work,local_results=args.local_results,local_engine=args.local_engine)
        report['inputs']=inputs;report['source_sha256']=inputs['source_sha256']
        if inputs['inventory']['solids']['count']!=6080:raise RuntimeError('The complete public6080-solid model is required')
        session=PrepSession();session.open_rad(source/'test_bar_fibre_0000.rad')
        host=MainWindow(session,enable_viewport=False);host._allow_close=True
        requested=source/'실행기록' if os.name=='nt' else work/'runs'
        runner=RunnerDialog(host,run_root=requested);show(runner)
        runtime=runner._open_runtime();show(runtime);runtime.destination.setText(str(work/'solver'))
        selected=[];runtime.selected.connect(selected.append)
        if args.existing_solver:runtime.existing.setText(str(args.existing_solver));runtime.use_button.click()
        else:runtime.install_button.click();wait(lambda:not runtime._jobs,1200)
        if not selected:raise RuntimeError(runtime.status.text())
        selected=selected[-1];package=catalog()[native_target()]
        report['solver']={'selection':selected,'release':package.release,'archive_sha256':package.sha256,'threads':1,'processes':1,
            'executables':{k:digest(selected[k]) for k in ('starter','engine')},'installation_action':'existing selection' if args.existing_solver else 'native RuntimeDialog download/install'}
        capture(runtime,'solver-installed');runtime.close();runtime=None
        runner.starter.setText(str(source/'test_bar_fibre_0000.rad'));runner.threads.setValue(1);runner.processes.setValue(1);runner.timeout.setValue(1800)
        for key,value in {'mass':'Mg','length':'mm','time':'s'}.items():runner.unit_fields[key].setCurrentText(value)
        show(runner)
        if os.name=='nt':
            if not runner._path_problem or not runner._path_problem.fixable:raise RuntimeError('Expected real ANSI path diagnosis for Korean run folder')
            report['path_diagnosis']={'encoding':runner._path_problem.issues[0].encoding,'before':str(requested),'source':str(source)}
            capture(runner,'unicode-path-diagnosis');runner.safe_run_button.click()
        else:runner.start_button.click()
        if not runner.run_id:raise RuntimeError(runner.status.text())
        report['execution_folder']=runner.run_root.text();report['run_id']=runner.run_id
        live=None;live_first=None;live_counts=[];last_count=-1;deadline=time.monotonic()+1850
        while time.monotonic()<deadline:
            app.processEvents();record=runner.service.snapshot(runner.run_id)
            cache=record.get('results_file',{});count=cache.get('files',0)
            if count!=last_count:live_counts.append({'frames':count,'state':record['state'],'cycle':record.get('progress',{}).get('cycle')});last_count=count
            if live is None and count>=2 and record['state'] not in TERMINAL:
                runner.result_button.click();live=runner.result_dialog
                if live is None:raise RuntimeError(runner.status.text())
                show(live);wait(lambda:not live._loading,60)
                if live.frame is None:raise RuntimeError(live.status.text())
                live.field.setCurrentIndex(live.field.findData('Von Mises'));live.live_results.follow.setChecked(True)
                live_first=len(live.paths);capture(live,'live-results',live.vtk_widget.GetRenderWindow())
            if record['state'] in TERMINAL:break
            time.sleep(.02)
        else:raise TimeoutError('Full public solver run exceeded its execution deadline')
        report['run']={k:record.get(k) for k in ('state','stages','progress','control_state','results_file','error')}
        folder=Path(record['workdir'])
        report['solver']['banner']='\n'.join((folder/'test_bar_fibre_0001.out').read_text(errors='replace').splitlines()[:26]) if (folder/'test_bar_fibre_0001.out').is_file() else ''
        for path in folder.glob('*.log'):
            (args.output/path.name).write_text('\n'.join(path.read_text(errors='replace').splitlines()[-400:]),encoding='utf-8')
        if record['state']!='completed':raise RuntimeError(record.get('error') or record['state'])
        if live is None:raise RuntimeError('No live native result view was established during the full run')
        wait(lambda:len(live.paths)>=61 and live.frame_index==60 and not live._loading,90)
        report['live_results']={'opened_frames':live_first,'final_frames':len(live.paths),'observed_counts':live_counts,'follow_final_index':live.frame_index}
        if live.field.currentData()!='Von Mises':raise RuntimeError('Live result refresh lost the selected stress field')
        report['result_render']=capture(live,'completed-results',live.vtk_widget.GetRenderWindow())
        runner.history_button.click();wait(lambda:not live._loading,60)
        if not live.curves:raise RuntimeError(live.status.text())
        live.curve_list.blockSignals(True)
        for row,curve in enumerate(live.curves):live.curve_list.item(row).setCheckState(Qt.CheckState.Checked if curve.name in {'radioss_th:node:2:104395:DY','radioss_th:node:2:104345:DY'} else Qt.CheckState.Unchecked)
        live.curve_list.blockSignals(False);live.draw_history();capture(live,'completed-history')
        report['history_gui']={'curves':len(live.curves),'selected_gauge_nodes':[104395,104345]}
        report['numerical']=numerical_summary(folder)
        if report['numerical']['time_window_s'][1]<.0199:raise RuntimeError('History does not reach the complete public20ms run')
        if any(digest(source/name)!=expected for name,expected in inputs['source_sha256'].items()):raise RuntimeError('Source model or included material bytes changed')
        report['source_unchanged']=True
        baseline=Path(__file__).with_name('solver_tutorial12_linux.json')
        if os.name=='nt' and baseline.is_file():report['linux_comparison']=compare_linux(report,baseline)
        show(runner);capture(runner,'completed-runner');report['passed']=True
    except Exception as exc:
        report['error']=str(exc);(args.output/'failure.log').write_text(traceback.format_exc(),encoding='utf-8')
        if runner is not None:capture(runner,'failed-runner')
    finally:
        if runtime is not None:runtime.close()
        if runner is not None:runner.close()
        if host is not None:host.close()
        app.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        write_json(args.output/'workflow.json',report);print(json.dumps(report,indent=2))
    return 0 if report['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
