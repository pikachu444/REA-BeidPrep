"""Bounded local comparison of medial branches using preserved point evidence.

This diagnostic does not fit, trim or mesh a surface. It retains the original
solid and limits each new point search to the first solid interval of a line.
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

ROOT=Path(__file__).resolve().parents[2]


def save(path,value):
    path.write_text(json.dumps(value,indent=2)+'\n')


def first_segment_root(start,direction,length,projectors,tolerance=1e-7):
    """March toward the first zero using the distance difference's 2-Lipschitz bound."""
    import numpy as np
    records=[];position=0.
    for iteration in range(256):
        point=start+position*direction
        distances=[float(np.linalg.norm(point-project(point))) for project in projectors]
        error=distances[0]-distances[1]
        records.append(dict(parameter=position,distances=distances,signed_balance=error))
        if abs(error)<=tolerance:
            if min(distances)<=tolerance:raise ValueError('The root is a degenerate group contact')
            return point,sum(distances),records
        if error>0:raise ValueError('The search crossed its first distance root')
        step=-error/2
        if position+step>length:raise ValueError('No first root was reached inside the original solid interval')
        position+=step
    raise ValueError('The first distance root did not converge')


def worker(request):
    import faulthandler
    import numpy as np
    import OCC
    sys.path.insert(0,str(ROOT/'src'))
    from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
    from OCC.Core.BRepClass import BRepClass_FaceClassifier
    from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
    from OCC.Core.TopAbs import TopAbs_IN,TopAbs_ON
    from OCC.Core.gp import gp_Pnt,gp_Pnt2d,gp_Dir,gp_Lin
    from OCC.Core.Bnd import Bnd_Box
    from OCC.Core.BRepBndLib import brepbndlib
    from caelab_prep.reconstruction.cad.midsurface import _faces,_normal
    from caelab_prep.reconstruction.cad.face_groups import FaceGroupProjector
    from caelab_prep.reconstruction.cad.fit_checkpoint import _brep_digest,MedialPointCheckpoint
    from caelab_prep.reconstruction.cad.io import read_shape,write_brep
    from caelab_prep.reconstruction.cad.rays import RobustShapeIntersector
    folder=Path(request['work']);started=time.monotonic()
    with (folder/'tracebacks.log').open('w') as fault:
        faulthandler.enable(file=fault,all_threads=True)
        faulthandler.register(signal.SIGUSR1,file=fault,all_threads=True)
        faulthandler.dump_traceback_later(5,repeat=True,file=fault)
        source=read_shape(request['source']);faces=_faces(source)
        checkpoint_path=Path(request['checkpoint'])
        manifest=json.loads((checkpoint_path/'checkpoint.json').read_text())
        signature=manifest['fingerprint']
        if signature.get('source_parameterization')=='original_trim_coons' and not request.get('mapped_boundary'):
            raise ValueError('This original affine-grid comparison requires its original Newton point evidence')
        if signature['solid_brep_sha256']!=_brep_digest(source):raise ValueError('Original source differs from the saved point geometry')
        checkpoint=MedialPointCheckpoint(checkpoint_path,signature)
        u,v,cache=checkpoint.load()
        if checkpoint.state!='matched':raise ValueError('Original point evidence is not intact')
        group_indices=signature['support_group_indices']
        groups=[[faces[i] for i in indices] for indices in group_indices]
        projectors=[FaceGroupProjector(group) for group in groups]
        source_face=faces[signature['pair_indices'][0]];adaptor=BRepAdaptor_Surface(source_face)
        source_bounds=signature['parameter_bounds'][2]
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_EDGE
        from OCC.Core.TopoDS import topods
        trim_edges=[];iterator=TopExp_Explorer(source_face,TopAbs_EDGE)
        while iterator.More():
            edge=topods.Edge(iterator.Current());iterator.Next()
            curve,first,last=BRep_Tool.CurveOnSurface(edge,source_face)
            trim_edges.append(dict(type=curve.DynamicType().Name(),orientation=int(edge.Orientation()),
                  parameters=[first,last],uv=[list(curve.Value(float(t)).Coord()) for t in np.linspace(first,last,5)]))
        trim_counts={}
        for n in (13,49):
            mask=[]
            for uu in np.linspace(source_bounds[0],source_bounds[1],n):
                mask.append([BRepClass_FaceClassifier(source_face,gp_Pnt2d(float(uu),float(vv)),1e-7).State() in (TopAbs_IN,TopAbs_ON)
                             for vv in np.linspace(source_bounds[2],source_bounds[3],n)])
            trim_counts[str(n)]=dict(inside=sum(sum(row) for row in mask),total=n*n,mask=mask)
        save(folder/'anchor-trim.json',dict(bounds=source_bounds,edges=trim_edges,grids=trim_counts))
        ray=RobustShapeIntersector(source,faces,1e-7)
        box=Bnd_Box();brepbndlib.Add(source,box);bounds=box.Get()
        ray_limit=float(np.linalg.norm(np.array(bounds[3:])-bounds[:3]))*2
        classifier=BRepClass3d_SolidClassifier();classifier.Load(source)
        def inside(point):
            classifier.Perform(gp_Pnt(*point),1e-7)
            return classifier.State() in (TopAbs_IN,TopAbs_ON)
        if request.get('mapped_boundary'):
            from caelab_prep.reconstruction.cad.trimmed_grid import OriginalTrimGrid
            from caelab_prep.reconstruction.cad.normal_medial import NormalMedialSolver
            grid=OriginalTrimGrid(source_face);solver=NormalMedialSolver(source,source_face,groups)
            records=[]
            write_brep(source,folder/'original-before.brep')
            grid_points=[request['grid_point']] if request.get('grid_point') else ((0.,0.),(.5,0.),(1.,0.),(0.,.5),(.5,.5),(1.,.5),(0.,1.),(.5,1.),(1.,1.))
            for s,t in grid_points:
                uv=grid(s,t);anchor,normal=_normal(source_face,adaptor,*uv)
                start=np.asarray(anchor.Coord());direction=-normal
                ray.Perform(gp_Lin(anchor,gp_Dir(*direction)),0,ray_limit)
                hits=sorted((ray.WParameter(k),k) for k in range(1,ray.NbPnt()+1) if ray.WParameter(k)>1e-7)
                record=dict(grid=[s,t],uv=uv,anchor=start.tolist(),hits=[
                     dict(distance=float(distance),face=next(n for n,face in enumerate(faces) if face.IsSame(ray.Face(k))))
                     for distance,k in hits],initial_inside=[dict(distance=float(distance),inside=inside(start+distance*direction))
                     for distance in (1e-9,1e-7,1e-6,1e-5,1e-4,.001,.01,.1,.5,1.,2.)])
                record['signed_offset_classification']=[]
                for distance in (-.01,-.001,-1e-4,-1e-5,-1e-6,-1e-7,-1e-9,0.,1e-9,1e-7,1e-6,1e-5,1e-4,.001,.01,.1,.5,1.):
                    point=start+distance*direction;classifier.Perform(gp_Pnt(*point),1e-7)
                    independent=BRepClass3d_SolidClassifier(source,gp_Pnt(*point),1e-7)
                    record['signed_offset_classification'].append(dict(distance=distance,state=int(classifier.State()),
                         fresh_classifier_state=int(independent.State()),distance_to_groups=[float(np.linalg.norm(point-project(point))) for project in projectors]))
                try:
                    point,thickness=solver(*uv)
                    record.update(status='returned',point=point.tolist(),thickness=thickness)
                except ValueError as exc:record.update(status='unresolved',reason=str(exc))
                records.append(record)
            write_brep(source,folder/'original-after.brep')
            save(folder/'worker-result.json',dict(status='completed',points=records,seconds=time.monotonic()-started,
                 original_brep_identical=(folder/'original-before.brep').read_bytes()==(folder/'original-after.brep').read_bytes(),
                 python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__))
            faulthandler.cancel_dump_traceback_later()
            return
        evidence=json.loads(Path(request['continuity']).read_text())
        indices=[] if request.get('trim_only') else sorted(set(tuple(node['index']) for jump in evidence['jumps'] for node in jump['nodes'] if node['anchor_inside_trim']))
        write_brep(source,folder/'original-before.brep')
        records=[]
        for i,j in indices:
            uu=source_bounds[0]+u[i]*(source_bounds[1]-source_bounds[0])
            vv=source_bounds[2]+v[j]*(source_bounds[3]-source_bounds[2])
            anchor,normal=_normal(source_face,adaptor,float(uu),float(vv))
            start=np.asarray(anchor.Coord(),float);old=cache[float(u[i]),float(v[j])][0]
            in_trim=BRepClass_FaceClassifier(source_face,gp_Pnt2d(float(uu),float(vv)),1e-7).State() in (TopAbs_IN,TopAbs_ON)
            nearest=projectors[1](start);nearest_vector=nearest-start;nearest_length=float(np.linalg.norm(nearest_vector))
            closest_parameter=float(np.dot(old-start,nearest_vector)/nearest_length**2)
            old_deviation=float(np.linalg.norm(old-(start+np.clip(closest_parameter,0,1)*nearest_vector)))
            record=dict(index=[i,j],source_uv=[float(uu),float(vv)],anchor=start.tolist(),anchor_inside_trim=in_trim,
                        old_middle=old.tolist(),old_nearest_segment_distance=old_deviation,
                        nearest_endpoint=nearest.tolist(),methods={})
            for name,direction,line_limit in [('normal',-normal,ray_limit),('nearest',nearest_vector/nearest_length,nearest_length)]:
                try:
                    if not in_trim:raise ValueError('Anchor is outside its original trimmed source face')
                    ray.Perform(gp_Lin(anchor,gp_Dir(*direction)),0,ray_limit)
                    hits=sorted((ray.WParameter(k),k) for k in range(1,ray.NbPnt()+1) if ray.WParameter(k)>2e-6)
                    if not hits:raise ValueError('No bounded original solid exit')
                    exit_distance,k=hits[0]
                    exit_face=next(n for n,face in enumerate(faces) if face.IsSame(ray.Face(k)))
                    if not inside(start+direction*min(exit_distance/2,1e-5)):
                        raise ValueError('Line initially points outside the original solid')
                    limit=min(exit_distance,line_limit)
                    point,thickness,trace=first_segment_root(start,direction,limit,projectors)
                    if not inside(point):raise ValueError('Distance root is outside the original solid')
                    record['methods'][name]=dict(status='returned',position=point.tolist(),inside=True,thickness=thickness,
                          source_ray_exit_face=exit_face,source_ray_exit_distance=float(exit_distance),
                          search_length=float(limit),trace=trace)
                except ValueError as exc:
                    record['methods'][name]=dict(status='unresolved',reason=str(exc))
            records.append(record)
            save(folder/'worker-result.json',dict(status='running',points=records))
        write_brep(source,folder/'original-after.brep')
        comparisons=[];by_index={tuple(row['index']):row for row in records}
        for jump in evidence['jumps']:
            if tuple(jump['index']) not in by_index or tuple(jump['other']) not in by_index:continue
            a,b=by_index[tuple(jump['index'])],by_index[tuple(jump['other'])]
            distances={}
            for method in ('normal','nearest'):
                if a['methods'][method]['status']==b['methods'][method]['status']=='returned':
                    distances[method]=float(np.linalg.norm(np.asarray(a['methods'][method]['position'])-b['methods'][method]['position']))
            comparisons.append(dict(indices=[jump['index'],jump['other']],anchor_distance=jump['anchor_distance'],
                                    old_middle_distance=jump['middle_distance'],new_middle_distances=distances))
        save(folder/'worker-result.json',dict(status='completed',points=records,adjacent_pairs=comparisons,
             original_brep_identical=(folder/'original-before.brep').read_bytes()==(folder/'original-after.brep').read_bytes(),
             seconds=time.monotonic()-started,python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__,
             scope='Finite point/root comparison only; no fitted patch or whole-solid extraction'))
        faulthandler.cancel_dump_traceback_later()


def main(args):
    import psutil
    folder=args.work.resolve();folder.mkdir(exist_ok=False)
    request={key:str(getattr(args,key).resolve()) for key in ('source','checkpoint','continuity','work')}
    request.update(timeout=args.timeout,memory_mib=args.memory_mib,trim_only=args.trim_only,mapped_boundary=args.mapped_boundary,
                   grid_point=args.grid_point)
    request['input_sha256']={key:hashlib.sha256(Path(request[key]).read_bytes()).hexdigest() for key in ('source','continuity')}
    save(folder/'request.json',request)
    (folder/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    save(folder/'code.json',dict(head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
         diff=subprocess.check_output(['git','diff'],cwd=ROOT,text=True)))
    snapshot=folder/'product-snapshot';snapshot.mkdir()
    for name in ('face_groups.py','midsurface.py','rays.py','fit_checkpoint.py','normal_medial.py','trimmed_grid.py'):
        (snapshot/name).write_bytes((ROOT/'src/caelab_prep/reconstruction/cad'/name).read_bytes())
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
                for child in family:
                    try:rss+=child.memory_info().rss
                    except psutil.Error:pass
                peak=max(peak,rss)
                if rss>args.memory_mib*1024**2:reason='resource_limit'
                elif time.monotonic()-started>args.timeout:reason='timeout'
                if reason:os.killpg(process.pid,signal.SIGUSR1);time.sleep(.01);os.killpg(process.pid,signal.SIGTERM);break
                time.sleep(.02)
            try:process.wait(timeout=1)
            except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait()
        finally:
            if process.poll() is None:os.killpg(process.pid,signal.SIGKILL);process.wait()
    result=dict(status=reason or ('completed' if process.returncode==0 else 'failed'),returncode=process.returncode,
                seconds=time.monotonic()-started,peak_tree_rss_bytes=peak)
    save(folder/'result.json',result);print(json.dumps(result,indent=2))


if __name__=='__main__':
    if '--worker' in sys.argv:worker(json.loads(Path(sys.argv[2]).read_text()))
    else:
        parser=argparse.ArgumentParser()
        for key in ('python','source','checkpoint','continuity','work'):parser.add_argument('--'+key,type=Path,required=True)
        parser.add_argument('--timeout',type=float,default=30)
        parser.add_argument('--memory-mib',type=float,default=512)
        parser.add_argument('--trim-only',action='store_true')
        parser.add_argument('--mapped-boundary',action='store_true')
        parser.add_argument('--grid-point',type=float,nargs=2)
        main(parser.parse_args())
