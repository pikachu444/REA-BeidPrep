"""Measure exact closed-surface admission on a generated subdivided cube.

No vendor artifacts or commercial runtime are used. Timings cover admission,
not file generation, GUI work, or tetrahedralization.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from caelab_prep.application.surface_tet import load_closed_surface,_aabb_pairs


def run(subdivisions,output,python_only=False):
    if subdivisions<1:raise ValueError('Subdivisions must be positive.')
    points=[];lookup={};triangles=[]
    def node(xyz):
        key=tuple(xyz)
        if key not in lookup:lookup[key]=len(points);points.append(tuple(map(float,xyz)))
        return lookup[key]
    for axis in range(3):
        u,v=(axis+1)%3,(axis+2)%3
        for side in (0,subdivisions):
            for i in range(subdivisions):
                for j in range(subdivisions):
                    face=[]
                    for a,b in ((i,j),(i+1,j),(i+1,j+1),(i,j+1)):
                        p=[0,0,0];p[axis]=side;p[u]=a;p[v]=b;face.append(node(p))
                    if side==0:face.reverse()
                    triangles.extend(((face[0],face[1],face[2]),(face[0],face[2],face[3])))
    lines=['$MeshFormat','2.2 0 8','$EndMeshFormat','$PhysicalNames','1','2 7 "Cube boundary"','$EndPhysicalNames','$Nodes',str(len(points))]
    lines.extend(str(i+1)+' '+' '.join(map(repr,p)) for i,p in enumerate(points))
    lines.extend(('$EndNodes','$Elements',str(len(triangles))))
    lines.extend(f'{i+1} 2 2 7 1 '+' '.join(str(n+1) for n in t) for i,t in enumerate(triangles))
    lines.extend(('$EndElements',''))
    output=Path(output);output.parent.mkdir(parents=True,exist_ok=True);source=output.with_suffix('.msh')
    source.write_text('\n'.join(lines));before=source.read_bytes()
    bounds=[(tuple(min(points[v][a] for v in t)for a in range(3)),tuple(max(points[v][a] for v in t)for a in range(3))) for t in triangles]
    old_checks=0;active=[]
    for lo,hi in sorted(bounds):
        old_checks+=len(active);active=[(l,h)for l,h in active if h[0]>=lo[0]];active.append((lo,hi))
    native_available=False
    if not python_only:
        try:
            from caelab_prep.reconstruction.native._loader import load_native
            native_available=hasattr(load_native(),'caelab_surface_separate_batch')
        except (ImportError,RuntimeError,OSError):pass
    if python_only:
        from caelab_prep.reconstruction.native import surface
        def unavailable(*args,**kwargs):raise RuntimeError('Explicit Fraction-only measurement')
        surface.SeparationFilter=unavailable
    start=time.perf_counter();result=load_closed_surface(source,length_unit='mm');elapsed=time.perf_counter()-start
    report=dict(schema_version=1,scope='Independent exact surface admission only; shared host timing, no GUI/mesher/vendor runtime claim.',
        subdivisions=subdivisions,nodes=len(points),triangles=len(triangles),
        source_sha256=hashlib.sha256(before).hexdigest(),source_unchanged=source.read_bytes()==before,
        old_sweep_comparisons=old_checks,bvh_candidate_pairs=sum(1 for _ in _aabb_pairs(bounds)),
        native_separation_filter=native_available,seconds=elapsed,signed_volume=result.signed_volume,
        expected_volume=subdivisions**3)
    assert report['source_unchanged'] and result.signed_volume==subdivisions**3
    output.write_text(json.dumps(report,indent=2)+'\n');return report


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--subdivisions',type=int,default=14)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--python-only',action='store_true')
    args=parser.parse_args();print(json.dumps(run(args.subdivisions,args.output,args.python_only),indent=2))
