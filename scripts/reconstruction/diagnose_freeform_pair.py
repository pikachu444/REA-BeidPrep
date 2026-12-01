"""Bounded native-call observation of one identified pair on the whole CAD solid.

This is diagnostic work, not an extraction result for the whole model.  It saves
the fitted surface before each Boolean so a failed kernel call is reproducible.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


class PointCheckpointSaved(Exception):
    pass


class FitProbeSaved(Exception):
    pass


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
    support_groups=None
    if request.get('support_groups'):
        path=Path(request['support_groups']);data=json.loads(path.read_text())
        source_hash=data.get('source_sha256')
        if source_hash is None:
            source_hash=json.loads((path.parent/'request.json').read_text())['input_sha256']['source']
        if source_hash!=request['source_sha256']:raise ValueError('Face-group provenance does not match the original CAD input')
        group=data['group']
        if not group['connected_sides'] or not group['bipartite'] or min(group['sampled_area_overlap'])<.5:
            raise ValueError('Face-group topology and reciprocal overlap were not established')
        sides=group['sides'];side=0 if request['face_a'] in sides[0] else 1
        if request['face_a'] not in sides[side] or request['face_b'] not in sides[1-side]:
            raise ValueError('Selected fitting anchors do not belong to opposite group sides')
        support_groups=tuple(tuple(faces[index] for index in sides[s]) for s in (side,1-side))
        save(folder,'support-groups.json',dict(source_sha256=source_hash,group=group,
             ordered_sides=[sides[side],sides[1-side]],metric='minimum distance to actual trimmed original CAD face groups'))
    if request.get('transition_side'):
        from inspect_group_partition import inspect_group_partition
        inspect_group_partition(request,solid,folder,support_groups)
        faulthandler.cancel_dump_traceback_later()
        return
    if request.get('split_face') is not None:
        from inspect_group_split import inspect_group_split
        inspect_group_split(request,solid,folder,support_groups)
        faulthandler.cancel_dump_traceback_later()
        return
    if request.get('inspect_fitted_support'):
        from inspect_group_fit import inspect_group_fit
        inspect_group_fit(request,solid,folder,support_groups)
        faulthandler.cancel_dump_traceback_later()
        return
    if request.get('trim_surface'):
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.BRepTools import breptools
        from OCC.Core.BRepCheck import BRepCheck_Analyzer
        from caelab_prep.reconstruction.cad.audit import surface_samples
        surface=BRep_Tool.Surface(_faces(read_shape(request['trim_surface']))[0])
        mark('resume_common_enter')
        result=freeform._trim_medial_surface(surface,solid)
        mark('resume_common_exit')
        write_brep(result,folder/'resumed-midsurface.brep')
        mark('resume_brep_saved')
        valid=BRepCheck_Analyzer(result).IsValid();mark('resume_validated',valid=valid)
        supports=[BRep_Tool.Surface(face) for face in (a,b)]
        if support_groups:
            from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
            projectors=[FaceGroupProjector(group) for group in support_groups]
        else:
            projectors=[freeform._SupportProjector(surf,freeform._support_bounds(surf,breptools.UVBounds(face),.25))
                        for surf,face in zip(supports,(a,b))]
        records={}
        for tag,points in [('interior',surface_samples(result,51)),('boundary',freeform._boundary_samples(result,101))]:
            errors=[];failures=[]
            for point in points:
                xyz=freeform._xyz(point)
                error=abs(np.linalg.norm(xyz-projectors[0](xyz))-np.linalg.norm(xyz-projectors[1](xyz)))
                errors.append(float(error))
                if error>1e-4:failures.append(dict(position=xyz.tolist(),balance_error=float(error)))
            records[tag]=dict(samples=len(errors),maximum_balance_error=max(errors,default=None),failures=failures)
        save(folder,'worker-result.json',dict(status='returned',valid=valid,area=surface_area(result),
             faces=len(_faces(result)),audits=records,seconds=time.monotonic()-started,
             limitation='Reopened fitted support and exact trim only; no full extraction, shared-junction repair or continuous error bound'))
        faulthandler.cancel_dump_traceback_later()
        return
    if request.get('fit_samples'):
        compare_fits(request,solid,a,b,folder)
        faulthandler.cancel_dump_traceback_later()
        return
    def observe(phase,**state):
        if phase.startswith('point_') and not (request.get('trace_points') or request.get('stop_after_new_points')):return
        record={key:value for key,value in state.items()
                if key not in {'u_values','v_values','points','surface','shape'}}
        if 'u_values' in state:record['uv_shape']=[len(state['u_values']),len(state['v_values'])]
        grid=state.get('grid')
        if phase=='common_enter':
            from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
            extended=BRepBuilderAPI_MakeFace(state['surface'],1e-7).Face()
            record['surface']=surface_info(extended)
            write_brep(extended,folder/f'grid-{grid}-untrimmed.brep')
        if phase=='common_exit':
            write_brep(state['shape'],folder/f'grid-{grid}-native-trim.brep')
        if phase=='fit_exit':
            from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
            write_brep(BRepBuilderAPI_MakeFace(state['surface'],1e-7).Face(),folder/f'grid-{grid}-fitted-support.brep')
        mark(phase,**record)
        if phase=='fit_enter' and request.get('stop_after_points'):raise PointCheckpointSaved()
        if phase=='point_solved' and request.get('stop_after_new_points') and state['solved_points']>=request['stop_after_new_points']:
            raise PointCheckpointSaved()
        if phase=='balance_result' and request.get('stop_after_balance'):raise FitProbeSaved(record)
        if phase=='checkpoint_loaded' and request.get('resume_checkpoint') and state['state']!='matched':
            raise ValueError('Requested resume checkpoint did not match; refusing an unplanned full point solve: '+state['state'])
    try:
        options={}
        if support_groups:
            options['support_groups']=support_groups
            options['group_point_method']=request.get('group_point_method','newton')
        if request.get('resume_grid'):
            with np.load(request['resume_grid']) as saved:
                options['initial_grid']=(saved['u_values'],saved['v_values'])
        result=freeform.fit_medial_surface(a,b,solid,time_limit_seconds=request['timeout']-2,
            checkpoint_directory=folder/'point-checkpoint',input_sha256=request['source_sha256'],observer=observe,**options)
        write_brep(result.shape,folder/'midsurface.brep')
        save(folder,'worker-result.json',dict(status='returned',maximum_balance_error=result.maximum_sampled_balance_error,
             sampling_grid=result.sampling_grid,area=surface_area(result.shape),faces=len(_faces(result.shape)),
             thickness_samples=result.thickness_samples,seconds=result.elapsed_seconds,
             checkpoint_reused_points=result.checkpoint_reused_points,
             checkpoint_reclassified_points=result.checkpoint_reclassified_points,solved_points=result.solved_points))
    except PointCheckpointSaved:
        save(folder,'worker-result.json',dict(status='points_checkpointed',seconds=time.monotonic()-started,
             scope='Solved points only; no fitted or accepted surface'))
    except FitProbeSaved as exc:
        save(folder,'worker-result.json',dict(status='unaccepted_fit_probe',seconds=time.monotonic()-started,
             **exc.args[0],scope='One refinement stage and measured failures; not an accepted surface'))
    except BaseException as exc:
        save(folder,'worker-result.json',dict(status='failed',exception=type(exc).__name__,message=str(exc)))
        traceback.print_exc()
        raise
    finally:
        faulthandler.cancel_dump_traceback_later()


def execute(args):
    import psutil
    folder=args.work.resolve();folder.mkdir(parents=True,exist_ok=False)
    request=dict(source=str(args.source.resolve()),source_sha256=hashlib.sha256(args.source.read_bytes()).hexdigest(),
                 work=str(folder),face_a=args.face_a,face_b=args.face_b,timeout=args.timeout,memory_mib=args.memory_mib,
                 purpose='Identified-pair diagnostic with the unchanged whole solid; not whole-model validation')
    if args.fit_samples:request['fit_samples']=str(args.fit_samples.resolve())
    if args.inspect_fitted_support:
        request['inspect_fitted_support']=str(args.inspect_fitted_support.resolve())
        request['audit_checkpoint']=str(args.audit_checkpoint.resolve())
    if args.split_face is not None:
        request.update(split_face=args.split_face,split_domain=args.split_domain,
                       audit_checkpoint=str(args.audit_checkpoint.resolve()))
        if args.resume_split_checkpoint:
            request['resume_split_checkpoint']=str(args.resume_split_checkpoint.resolve())
    if args.transition_side:
        request.update(transition_side=args.transition_side, transition_r_nodes=args.transition_r_nodes,
                       transition_seed=[str(path.resolve()) for path in args.transition_seed])
        if args.partition_refine_from:
            request['partition_refine_from']=str(args.partition_refine_from.resolve())
        if args.transition_v_grid:
            import numpy as np
            with np.load(args.transition_v_grid,allow_pickle=False) as saved:
                request['transition_v_values']=saved['v_values'].tolist()
            request['transition_v_grid_sha256']=hashlib.sha256(args.transition_v_grid.read_bytes()).hexdigest()
    if args.support_groups:
        request['support_groups']=str(args.support_groups.resolve())
        request['support_groups_sha256']=hashlib.sha256(args.support_groups.read_bytes()).hexdigest()
        request['group_point_method']=args.group_point_method
    request['stop_after_points']=args.stop_after_points
    request['trace_points']=args.trace_points;request['stop_after_new_points']=args.stop_after_new_points
    request['stop_after_balance']=args.stop_after_balance
    if args.trim_surface:
        request['trim_surface']=str(args.trim_surface.resolve())
        request['trim_surface_sha256']=hashlib.sha256(args.trim_surface.read_bytes()).hexdigest()
    if args.resume_grid:
        request['resume_grid']=str(args.resume_grid.resolve())
        request['resume_grid_sha256']=hashlib.sha256(args.resume_grid.read_bytes()).hexdigest()
    if args.resume_checkpoint:
        import shutil
        request['resume_checkpoint']=str(args.resume_checkpoint.resolve())
        shutil.copytree(args.resume_checkpoint,folder/'point-checkpoint')
    save(folder,'request.json',request)
    save(folder,'code.json',dict(head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
         diff=subprocess.check_output(['git','diff','--','src/caelab_prep/reconstruction/cad'],cwd=ROOT,text=True)))
    for name in ('freeform.py','fit_checkpoint.py','face_groups.py','normal_medial.py','trimmed_grid.py','midsurface.py','rays.py','transition_patches.py'):
        (folder/name).write_bytes((ROOT/'src/caelab_prep/reconstruction/cad'/name).read_bytes())
    (folder/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (folder/'inspect_group_fit.py').write_bytes(Path(__file__).with_name('inspect_group_fit.py').read_bytes())
    (folder/'inspect_group_split.py').write_bytes(Path(__file__).with_name('inspect_group_split.py').read_bytes())
    (folder/'inspect_group_partition.py').write_bytes(Path(__file__).with_name('inspect_group_partition.py').read_bytes())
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
        parser.add_argument('--resume-split-checkpoint',type=Path)
        parser.add_argument('--inspect-fitted-support',type=Path)
        parser.add_argument('--audit-checkpoint',type=Path)
        parser.add_argument('--split-face',type=int)
        parser.add_argument('--split-domain',type=float,nargs=4)
        parser.add_argument('--transition-side',choices=('left','right','both'))
        parser.add_argument('--transition-r-nodes',type=int,default=13)
        parser.add_argument('--transition-seed',type=Path,action='append',default=[])
        parser.add_argument('--partition-refine-from',type=Path)
        parser.add_argument('--transition-v-grid',type=Path)
        parser.add_argument('--trim-surface',type=Path)
        parser.add_argument('--resume-grid',type=Path)
        parser.add_argument('--resume-checkpoint',type=Path)
        parser.add_argument('--support-groups',type=Path)
        parser.add_argument('--group-point-method',choices=('newton','normal_first_exit'),default='newton')
        parser.add_argument('--stop-after-points',action='store_true')
        parser.add_argument('--trace-points',action='store_true')
        parser.add_argument('--stop-after-new-points',type=int)
        parser.add_argument('--stop-after-balance',action='store_true')
        parser.add_argument('--timeout',type=float,default=90);parser.add_argument('--memory-mib',type=float,default=768)
        execute(parser.parse_args())
