"""Bounded native-call observation of one identified pair on the whole CAD solid.

This is diagnostic work, not an extraction result for the whole model.  It saves
the fitted surface before each Boolean so a failed kernel call is reproducible.
"""
from __future__ import annotations
import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def save(folder, name, value):
    (folder/name).write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')


def surface_info(face):
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools
    from caelab_prep.reconstruction.cad.audit import surface_area
    surface=BRep_Tool.Surface(face)
    result=dict(type=surface.DynamicType().Name(),face_uv=breptools.UVBounds(face),
                support_uv=surface.Bounds(),area=surface_area(face))
    if result['type']=='Geom_BSplineSurface':
        from OCC.Core.Geom import Geom_BSplineSurface
        surface=Geom_BSplineSurface.DownCast(surface)
    for method in ('UDegree','VDegree','NbUPoles','NbVPoles','NbUKnots','NbVKnots','IsURational','IsVRational'):
        if hasattr(surface,method):result[method]=getattr(surface,method)()
    return result


def compare_fits(request, solid, a, b, folder):
    import numpy as np
    from OCC.Core.Approx import Approx_ChordLength,Approx_IsoParametric,Approx_Centripetal
    from OCC.Core.GeomAPI import GeomAPI_PointsToBSplineSurface
    from OCC.Core.GeomAbs import GeomAbs_C2
    from OCC.Core.TColgp import TColgp_Array2OfPnt
    from OCC.Core.gp import gp_Pnt
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
    from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON
    from caelab_prep.reconstruction.cad.freeform import _SupportProjector,_support_bounds,_xyz
    from caelab_prep.reconstruction.cad.io import write_brep
    values=np.load(request['fit_samples'])['points'];nu,nv=values.shape[:2]
    points=TColgp_Array2OfPnt(1,nu,1,nv)
    for i in range(nu):
        for j in range(nv):points.SetValue(i+1,j+1,gp_Pnt(*values[i,j]))
    pa=_SupportProjector(BRep_Tool.Surface(a),_support_bounds(BRep_Tool.Surface(a),breptools.UVBounds(a),.25))
    pb=_SupportProjector(BRep_Tool.Surface(b),_support_bounds(BRep_Tool.Surface(b),breptools.UVBounds(b),.25))
    classifier=BRepClass3d_SolidClassifier();classifier.Load(solid)
    records=[]
    methods=[('chord8',Approx_ChordLength,8,False),('iso8',Approx_IsoParametric,8,False),
             ('chord3',Approx_ChordLength,3,False),('iso3',Approx_IsoParametric,3,False),
             ('centripetal3',Approx_Centripetal,3,False),
             ('interpolate_iso',Approx_IsoParametric,3,True),('interpolate_chord',Approx_ChordLength,3,True)]
    for name,param,degree,interpolate in methods:
        started=time.monotonic()
        if interpolate:
            fit=GeomAPI_PointsToBSplineSurface();fit.Interpolate(points,param,False)
        else:fit=GeomAPI_PointsToBSplineSurface(points,param,3,degree,GeomAbs_C2,1e-5)
        surface=fit.Surface();face=BRepBuilderAPI_MakeFace(surface,1e-7).Face()
        record=dict(name=name,uv_shape=[nu,nv],surface=surface_info(face),fit_seconds=time.monotonic()-started)
        write_brep(face,folder/f'{name}.brep')
        errors=[];xyz=[]
        for u in (np.arange(25)+.5)/25:
            for v in (np.arange(25)+.5)/25:
                p=surface.Value(float(u),float(v));q=_xyz(p);xyz.append(q)
                classifier.Perform(p,1e-7)
                if classifier.State() in (TopAbs_IN,TopAbs_ON):
                    errors.append(abs(float(np.linalg.norm(q-pa(q)))-float(np.linalg.norm(q-pb(q)))))
        record.update(inside_samples=len(errors),maximum_inside_balance_error=max(errors,default=None),
                      sampled_bounds=[np.min(xyz,axis=0).tolist(),np.max(xyz,axis=0).tolist()],
                      seconds=time.monotonic()-started)
        records.append(record);save(folder,'fit-comparison.json',records)


def worker(request):
    import faulthandler
    import traceback
    import numpy as np
    import OCC
    sys.path.insert(0,str(ROOT/'src'))
    from caelab_prep.reconstruction.cad.io import read_shape,write_brep
    from caelab_prep.reconstruction.cad import freeform
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.audit import surface_area
    folder=Path(request['work']);started=time.monotonic()
    fault=(folder/'tracebacks.log').open('w')
    faulthandler.enable(file=fault,all_threads=True)
    faulthandler.register(signal.SIGUSR1,file=fault,all_threads=True)
    faulthandler.dump_traceback_later(5,repeat=True,file=fault)
    def mark(event,**extra):
        rss=next(int(x.split()[1])*1024 for x in Path('/proc/self/status').read_text().splitlines() if x.startswith('VmRSS:'))
        with (folder/'phases.jsonl').open('a') as log:
            log.write(json.dumps(dict(event=event,seconds=time.monotonic()-started,rss_bytes=rss,**extra))+'\n')
    save(folder,'runtime.json',dict(python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__,executable=sys.executable))
    solid=read_shape(request['source']);faces=_faces(solid)
    a,b=faces[request['face_a']],faces[request['face_b']]
    save(folder,'source-pair.json',dict(face_count=len(faces),a=surface_info(a),b=surface_info(b)))
    if request.get('fit_samples'):
        compare_fits(request,solid,a,b,folder)
        faulthandler.cancel_dump_traceback_later()
        return
    lines,first=inspect.getsourcelines(freeform.fit_medial_surface)
    phases={}
    needles={'fit = GeomAPI_PointsToBSplineSurface':'fit_enter','if not fit.IsDone()':'fit_exit',
             'trim = BRepAlgoAPI_Common':'common_enter','if not trim.IsDone()':'common_exit',
             'if last_error <= balance_tolerance':'balance_result',
             'surface = _tensor_surface':'fit_enter','bad_u={};bad_v={}':'fit_exit',
             'shape = _trim_medial_surface':'common_enter','if not BRepCheck_Analyzer(shape)':'common_exit',
             'new_u,new_v=refined':'balance_result'}
    for offset,line in enumerate(lines):
        for text,event in needles.items():
            if text in line:phases[first+offset]=event
    observed=set()
    def trace(frame,event,arg):
        if event!='line' or frame.f_code is not freeform.fit_medial_surface.__code__:return trace
        phase=phases.get(frame.f_lineno)
        if phase is None:return trace
        grid=frame.f_locals.get('grid')
        uv_shape=[len(frame.f_locals.get(k,())) for k in ('u_values','v_values')]
        key=(grid,tuple(uv_shape),phase)
        if key in observed:return trace
        observed.add(key)
        record=dict(grid=grid,uv_shape=uv_shape,line=frame.f_lineno)
        if phase=='fit_enter' and isinstance(frame.f_locals.get('points'),np.ndarray):
            # Preserve solved points even if later native fitting/trimming is
            # interrupted, together with the nonuniform rectangular grid.
            np.savez_compressed(folder/f'grid-{uv_shape[0]}x{uv_shape[1]}-solved-points.npz',
                                points=frame.f_locals['points'],u_values=frame.f_locals['u_values'],
                                v_values=frame.f_locals['v_values'])
        if phase=='common_enter':
            extended=frame.f_locals.get('extended')
            if extended is None:
                from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
                extended=BRepBuilderAPI_MakeFace(frame.f_locals['surface'],1e-7).Face()
            record['surface']=surface_info(extended)
            write_brep(extended,folder/f'grid-{grid}-untrimmed.brep')
            p=frame.f_locals['points']
            points=p if isinstance(p,np.ndarray) else np.array([[[p.Value(i,j).X(),p.Value(i,j).Y(),p.Value(i,j).Z()]
                              for j in range(1,grid+1)] for i in range(1,grid+1)])
            np.savez_compressed(folder/f'grid-{grid}-points.npz',points=points,
                                u_values=frame.f_locals.get('u_values',np.linspace(0,1,len(points))),
                                v_values=frame.f_locals.get('v_values',np.linspace(0,1,points.shape[1])))
        if phase=='balance_result':
            record['maximum_balance_error']=frame.f_locals['last_error']
            record['bad_u_intervals']=len(frame.f_locals.get('bad_u',{}))
            record['bad_v_intervals']=len(frame.f_locals.get('bad_v',{}))
            shape=frame.f_locals.get('shape')
            if shape is not None:
                record['trimmed_area']=surface_area(shape);record['trimmed_faces']=len(_faces(shape))
                write_brep(shape,folder/f'grid-{grid}-trimmed.brep')
        mark(phase,**record)
        return trace
    def global_trace(frame,event,arg):
        return trace if frame.f_code is freeform.fit_medial_surface.__code__ else None
    sys.settrace(global_trace)
    try:
        result=freeform.fit_medial_surface(a,b,solid,time_limit_seconds=request['timeout']-2)
        write_brep(result.shape,folder/'midsurface.brep')
        save(folder,'worker-result.json',dict(status='returned',maximum_balance_error=result.maximum_sampled_balance_error,
             sampling_grid=result.sampling_grid,area=surface_area(result.shape),faces=len(_faces(result.shape)),
             thickness_samples=result.thickness_samples,seconds=result.elapsed_seconds))
    except BaseException as exc:
        save(folder,'worker-result.json',dict(status='failed',exception=type(exc).__name__,message=str(exc)))
        traceback.print_exc()
        raise
    finally:
        sys.settrace(None);faulthandler.cancel_dump_traceback_later()


def execute(args):
    import psutil
    folder=args.work.resolve();folder.mkdir(parents=True,exist_ok=False)
    request=dict(source=str(args.source.resolve()),source_sha256=hashlib.sha256(args.source.read_bytes()).hexdigest(),
                 work=str(folder),face_a=args.face_a,face_b=args.face_b,timeout=args.timeout,memory_mib=args.memory_mib,
                 purpose='Identified-pair diagnostic with the unchanged whole solid; not whole-model validation')
    if args.fit_samples:request['fit_samples']=str(args.fit_samples.resolve())
    save(folder,'request.json',request)
    save(folder,'code.json',dict(head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
         diff=subprocess.check_output(['git','diff','--','src/caelab_prep/reconstruction/cad'],cwd=ROOT,text=True)))
    (folder/'freeform.py').write_bytes((ROOT/'src/caelab_prep/reconstruction/cad/freeform.py').read_bytes())
    env=dict(os.environ,OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',PYTHONNOUSERSITE='1')
    for key in ('PYTHONPATH','PYTHONHOME','PYTHONUSERBASE'):env.pop(key,None)
    started=time.monotonic();peak=0;reason=None
    with (folder/'worker.log').open('w') as log:
        process=subprocess.Popen([str(args.python),str(Path(__file__).resolve()),'--worker',str(folder/'request.json')],
                                 cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        parent=psutil.Process(process.pid)
        try:
            while process.poll() is None:
                try:family=[parent,*parent.children(recursive=True)]
                except psutil.Error:family=[parent]
                rss=0
                for p in family:
                    try:rss+=p.memory_info().rss
                    except psutil.Error:pass
                peak=max(peak,rss)
                if rss>args.memory_mib*1024**2:reason='resource_limit'
                elif time.monotonic()-started>args.timeout:reason='timeout'
                if reason:
                    os.killpg(process.pid,signal.SIGUSR1);time.sleep(.01)
                    os.killpg(process.pid,signal.SIGTERM);break
                time.sleep(.01)
            try:process.wait(timeout=1)
            except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait()
        finally:
            if process.poll() is None:os.killpg(process.pid,signal.SIGKILL);process.wait()
    result=dict(status=reason or ('completed' if process.returncode==0 else 'failed'),returncode=process.returncode,
                seconds=time.monotonic()-started,peak_tree_rss_bytes=peak)
    save(folder,'result.json',result);print(json.dumps(result,indent=2))


if __name__=='__main__':
    if '--worker' in sys.argv:
        worker(json.loads(Path(sys.argv[2]).read_text()))
    else:
        parser=argparse.ArgumentParser()
        parser.add_argument('--source',type=Path,required=True);parser.add_argument('--work',type=Path,required=True)
        parser.add_argument('--python',type=Path,required=True)
        parser.add_argument('--face-a',type=int,required=True);parser.add_argument('--face-b',type=int,required=True)
        parser.add_argument('--fit-samples',type=Path)
        parser.add_argument('--timeout',type=float,default=90);parser.add_argument('--memory-mib',type=float,default=768)
        execute(parser.parse_args())
