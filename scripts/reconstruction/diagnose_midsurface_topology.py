"""Read-only bounded diagnosis of source wall pairs and saved medial topology."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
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
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def junction_surfaces(shape,indices,folder):
    """Isolate support intersection accuracy; these are not replacement faces."""
    import numpy as np
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopoDS import topods
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.io import write_brep
    all_faces=_faces(shape);faces=[]
    for index in indices:
        face=all_faces[index]
        faces.append(BRepBuilderAPI_MakeFace(BRep_Tool.Surface(face),*breptools.UVBounds(face),1e-7).Face())
    records=[]
    for approximation in (True,False):
        started=time.monotonic();name='approximate' if approximation else 'unapproximated'
        save(folder/f'{name}-started.json',dict(source_faces=indices,approximation=approximation,
             purpose='Intersection of saved output supports over their UV rectangles; not a trimming or coverage repair'))
        section=BRepAlgoAPI_Section(faces[0],faces[1],False)
        section.SetNonDestructive(True);section.SetRunParallel(False)
        section.Approximation(approximation);section.ComputePCurveOn1(True);section.ComputePCurveOn2(True)
        section.Build()
        record=dict(approximation=approximation,done=section.IsDone(),seconds=time.monotonic()-started,edges=[])
        if section.IsDone():
            write_brep(section.Shape(),folder/f'{name}-section.brep')
            explorer=TopExp_Explorer(section.Shape(),TopAbs_EDGE)
            while explorer.More():
                edge=topods.Edge(explorer.Current());explorer.Next()
                curve=BRepAdaptor_Curve(edge);lo,hi=curve.FirstParameter(),curve.LastParameter()
                pcurves=[BRep_Tool.CurveOnSurface(edge,face)[0] for face in faces]
                errors=[];mutual=[]
                for parameter in np.linspace(lo,hi,129):
                    point=curve.Value(float(parameter));surface_points=[]
                    for face,pcurve in zip(faces,pcurves):
                        if pcurve is None:continue
                        uv=pcurve.Value(float(parameter));surface_point=BRep_Tool.Surface(face).Value(uv.X(),uv.Y())
                        surface_points.append(surface_point);errors.append(point.Distance(surface_point))
                    if len(surface_points)==2:mutual.append(surface_points[0].Distance(surface_points[1]))
                record['edges'].append(dict(range=[lo,hi],tolerance=BRep_Tool.Tolerance(edge),
                    pcurves_present=[p is not None for p in pcurves],
                    max_curve_surface_distance=max(errors,default=None),max_between_surfaces=max(mutual,default=None)))
        records.append(record);save(folder/'junction-sections.json',records)


def worker(request):
    import faulthandler
    import numpy as np
    import OCC
    sys.path.insert(0,str(ROOT/'src'))
    from caelab_prep.reconstruction.cad.io import read_shape
    from caelab_prep.reconstruction.cad.midsurface import _faces,_measure,_sample_walls,_group,_edge_adjacency,MidsurfaceConfig
    from caelab_prep.reconstruction.cad.audit import surface_area
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.BRepTools import breptools
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
    from OCC.Core.TopLoc import TopLoc_Location
    from OCC.Core.TopoDS import topods
    folder=Path(request['work']);started=time.monotonic()
    fault=(folder/'tracebacks.log').open('w');faulthandler.enable(file=fault)
    faulthandler.register(signal.SIGUSR1,file=fault);faulthandler.dump_traceback_later(5,repeat=True,file=fault)
    try:
        shape=read_shape(request['source'])
        if request.get('junction_faces'):
            junction_surfaces(shape,request['junction_faces'],folder)
            save(folder/'worker-result.json',dict(status='completed',seconds=time.monotonic()-started,
                 python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__))
            return
        skins=[_measure(f,i) for i,f in enumerate(_faces(shape))]
        config=MidsurfaceConfig(samples_per_direction=request['samples'])
        _sample_walls(shape,skins,config,started+request['timeout']-2,None)
        edges,owners=_edge_adjacency(skins);walls=_group(skins,config,owners)
        neighbours=defaultdict(set)
        for attached in owners:
            for i in attached:neighbours[i].update(attached-{i})
        records=[]
        for skin in skins:
            values=[hit[1] for hit in skin.hits]
            records.append(dict(index=skin.index,kind=skin.kind,area=skin.area,width=skin.width,
                centre=skin.centre.tolist(),normal=skin.normal.tolist(),uv=breptools.UVBounds(skin.shape),
                support_uv=BRep_Tool.Surface(skin.shape).Bounds(),samples=skin.sample_count,
                hit_counts=dict(Counter(hit[0] for hit in skin.hits)),neighbours=sorted(neighbours[skin.index]),
                thickness_quantiles=np.quantile(values,[0,.1,.5,.9,1]).tolist() if values else None,
                hits=skin.hits if skin.index in request['faces'] else None))
        wall_records=[dict(index=w.index,members=w.members,sources=w.sources,support_faces=w.support_faces,
                           kind=w.kind,thickness=w.thickness) for w in walls]
        save(folder/'source-walls.json',dict(faces=records,walls=wall_records,seconds=time.monotonic()-started))
        if request.get('midsurface'):
            shape=read_shape(request['midsurface']);faces=_faces(shape)
            skins=[_measure(face,i) for i,face in enumerate(faces)]
            edges,owners=_edge_adjacency(skins)
            parents=list(range(len(faces)))
            def root(i):
                while parents[i]!=i:parents[i]=parents[parents[i]];i=parents[i]
                return i
            for attached in owners:
                for i in attached:parents[root(i)]=root(next(iter(attached)))
            components=defaultdict(list)
            for i in range(len(faces)):components[root(i)].append(i)
            records=[]
            for skin in skins:
                record=dict(index=skin.index,kind=skin.kind,area=skin.area,centre=skin.centre.tolist(),
                            normal=skin.normal.tolist(),uv=breptools.UVBounds(skin.shape),
                            valid=BRepCheck_Analyzer(skin.shape).IsValid(),orientation=int(skin.shape.Orientation()))
                if skin.index in request['mesh_faces']:
                    copied=topods.Face(BRepBuilderAPI_Copy(skin.shape,True,False).Shape())
                    mesh=BRepMesh_IncrementalMesh(copied,request['deflection'],False,.25,False)
                    tri=BRep_Tool.Triangulation(copied,TopLoc_Location())
                    record['display_mesh']=dict(done=mesh.IsDone(),status_flags=mesh.GetStatusFlags(),
                        nodes=0 if tri is None else tri.NbNodes(),triangles=0 if tri is None else tri.NbTriangles())
                records.append(record)
            save(folder/'saved-midsurface.json',dict(components=list(components.values()),faces=records,
                 edges=[dict(index=i,owners=sorted(attached)) for i,attached in enumerate(owners)],
                 area=surface_area(shape),valid=BRepCheck_Analyzer(shape).IsValid()))
        save(folder/'worker-result.json',dict(status='completed',seconds=time.monotonic()-started,
             python=sys.version,pythonocc=OCC.VERSION,numpy=np.__version__))
    finally:faulthandler.cancel_dump_traceback_later()


def execute(args):
    import psutil
    folder=args.work.resolve();folder.mkdir(parents=True,exist_ok=False)
    request=dict(source=str(args.source.resolve()),work=str(folder),faces=args.faces,samples=args.samples,
                 timeout=args.timeout,memory_mib=args.memory_mib,mesh_faces=args.mesh_faces,deflection=args.deflection)
    if args.junction_faces:request['junction_faces']=args.junction_faces
    if args.midsurface:request['midsurface']=str(args.midsurface.resolve())
    request['input_sha256']={key:hashlib.sha256(Path(request[key]).read_bytes()).hexdigest()
                              for key in ('source','midsurface') if key in request}
    save(folder/'request.json',request)
    save(folder/'code.json',dict(head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
         diff=subprocess.check_output(['git','diff'],cwd=ROOT,text=True)))
    (folder/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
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
                if reason:
                    os.killpg(process.pid,signal.SIGUSR1);time.sleep(.01);os.killpg(process.pid,signal.SIGTERM);break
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
        parser.add_argument('--source',required=True,type=Path);parser.add_argument('--midsurface',type=Path)
        parser.add_argument('--work',required=True,type=Path);parser.add_argument('--python',required=True,type=Path)
        parser.add_argument('--faces',nargs='+',type=int,default=[63,67,80,82]);parser.add_argument('--samples',type=int,default=5)
        parser.add_argument('--mesh-faces',nargs='*',type=int,default=[]);parser.add_argument('--deflection',type=float,default=.1)
        parser.add_argument('--junction-faces',nargs=2,type=int)
        parser.add_argument('--timeout',type=float,default=40);parser.add_argument('--memory-mib',type=float,default=512)
        execute(parser.parse_args())
