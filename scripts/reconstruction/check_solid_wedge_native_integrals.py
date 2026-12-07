#!/usr/bin/env python3
"""Compare the actual solid-wedge Fortran module with independent 3x3x3 quadrature."""
from pathlib import Path
import argparse,importlib.util,itertools,json,subprocess
import numpy as np
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--driver',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
W=args.output.resolve();W.mkdir(parents=True,exist_ok=True)
repo=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('independent_integrals',repo/'scripts/reconstruction/audit_pyramid_solver_recordings.py');o=importlib.util.module_from_spec(spec);spec.loader.exec_module(o)
corners=o._CORNERS.astype(int); rotations=[]
for axes in itertools.permutations(range(3)):
    for signs in itertools.product((-1,1),repeat=3):
        matrix=np.eye(3,dtype=int)[list(axes)]*np.asarray(signs)[:,None]
        if round(np.linalg.det(matrix))==1:
            rotations.append(np.asarray([np.where((corners==c).all(axis=1))[0][0] for c in corners@matrix.T]))
base=np.asarray((1,2,3,3,4,5,6,6)); right=np.asarray(((0,0,0),(1,0,0),(0,1,0),(0,0,1),(1,0,1),(0,1,1)),dtype=float)
geometries={'right':right,'affine':right@np.asarray(((1,.3,.2),(0,1,.1),(0,0,1.7))).T,'tapered':np.asarray(((0,0,0),(1.4,0,0),(-.2,1.1,0),(.1,0,1.3),(1.2,.1,1.3),(-.1,1.05,1.3))), 'warped':np.asarray(((0,0,0),(1.4,0,.05),(-.2,1.1,.02),(.1,0,1.3),(1.2,.1,1.2),(-.1,1.05,1.5)))}
cases=[];arrays={}
def execute(conn,xyz,velocity):
    text=' '.join(map(str,conn))+'\n'+'\n'.join(' '.join(format(v,'.17g') for v in row) for row in np.vstack((xyz,velocity)))+'\n'
    result=subprocess.run([str(args.driver.resolve())],input=text,capture_output=True,text=True,check=True,timeout=30)
    lines=result.stdout.splitlines(); return lines[0].split(),[np.fromstring(line,sep=' ') for line in lines[1:]]
for label,xyz in geometries.items():
    velocity=xyz@np.asarray(((2,-1,0),(1,0,3),(0,.5,0))).T
    for index,permutation in enumerate(rotations):
        conn=base[permutation];flags,native=execute(conn,xyz,velocity);assert flags==['T','T'],flags
        x,v=xyz[conn-1],velocity[conn-1]
        volume,first,ni,_,q=o._brick_integrals(x);mass=ni*.825;parts=np.zeros(20)
        parts[0]=mass.sum();parts[1:4]=mass@x;parts[4:7]=mass@(x*x)[:,[[1,2],[2,0],[0,1]]].sum(axis=2)
        parts[7:10]=-mass@(x[:,[0,1,2]]*x[:,[1,2,0]]);parts[10:13]=mass@v;parts[13]=.5*mass@(v*v).sum(axis=1)
        weights=ni/volume;moments=8*np.concatenate((weights@v,[weights@(v*v).sum(axis=1)],weights@x,weights@(x*x),weights@(x[:,[0,1,2]]*x[:,[1,2,0]])))
        expected=[np.r_[volume,ni],mass,parts,ni*.3*4.5,moments]
        for a,e in zip(native,expected):np.testing.assert_allclose(a,e,rtol=2e-12,atol=1e-13)
        physical=np.asarray([mass[conn==nid].sum() for nid in range(1,7)])
        if label in ('right','affine'):np.testing.assert_allclose(physical,np.full(6,.825*volume/6),rtol=2e-12,atol=1e-13)
        name=f'{label}_{index}';arrays[name+'_native']=np.concatenate(native);arrays[name+'_oracle']=np.concatenate(expected);arrays[name+'_quadrature']=np.asarray(q)
        cases.append({'name':name,'connection':conn.tolist(),'volume':volume,'center':(first/volume).tolist(),'physical_nodal_mass':physical.tolist(),'max_abs_error':float(np.max(abs(np.concatenate(native)-np.concatenate(expected))))})
invalid=((1,1,2,3,4,5,6,6),(1,2,3,1,4,2,5,6),(1,2,3,1,4,5,6,2),(1,1,1,2,3,4,5,6))
for conn in invalid:assert execute(conn,right,np.zeros((6,3)))[0][0]=='F'
assert execute((1,3,2,2,4,6,5,5),right,np.zeros((6,3)))[0]==['T','F']
for r,s,t in ((-.8,.3,-.9),(.4,-.5,.2),(.1,.999999,.5)):
    q1=np.prod(1+corners*np.asarray((r,s,t)),axis=1)/8
    x=(1+r)*(1-s)/4;y=(1+s)/2;z=(1+t)/2
    linear=np.asarray(((1-x-y)*(1-z),x*(1-z),y*(1-z),(1-x-y)*z,x*z,y*z))
    np.testing.assert_allclose([q1[base==nid].sum() for nid in range(1,7)],linear,rtol=1e-10,atol=1e-15)
report={'cases':cases,'malformed_rejected':len(invalid),'inverted_rejected':True,'wedge_basis_equivalence':True,'method':'Actual Fortran 2x2x2 geometry/mass assembly versus independent 3x3x3 quadrature, 24 proper reference cube rotations per geometry'}
(W/'wedge-native-integrals.json').write_text(json.dumps(report,indent=2)+'\n');np.savez(W/'wedge-native-integrals.npz',**arrays)
print(json.dumps({'cases':len(cases),'max_abs_error':max(c['max_abs_error'] for c in cases),'invalid_rejected':len(invalid),'inverted_rejected':True}))
