"""Reproduce elementwise native thickness and reference-mass observations.

Run with PYTHONPATH=src and the project Python containing meshioplusplus.
Only generated files in --output are written. Solver input is independently
constructed from public native formats; no recovered program code is used.
"""
from pathlib import Path
import hashlib,json,re,subprocess,sys
import numpy as np
from caelab_prep.radioss.modeling import integer,real,material_block,shell_block
from caelab_prep.reconstruction.thickness import thickness_cards,apply_shell_thickness
from caelab_prep.reconstruction.runner.service import RunRequest,runtime_environment
import argparse
parser=argparse.ArgumentParser(description='Run public OpenCourant on independent physical/initial-state thickness fixtures')
parser.add_argument('--solver-root',required=True,type=Path)
parser.add_argument('--output',required=True,type=Path)
args=parser.parse_args()
ROOT=args.output.resolve();ROOT.mkdir(parents=True,exist_ok=True)
RUNTIME=args.solver_root.resolve()
points=np.array([(0,0,0),(1,0,0),(1,1,0),(0,1,0),(2,0,0),(3,0,0),(3,1,0),(2,1,0),(4,0,0),(5,0,0),(4,1,0),(6,0,0),(7,0,0),(6,1,0)],float)
blocks={'quad':np.array([[0,1,2,3],[4,5,6,7]]),'triangle':np.array([[8,9,10],[11,12,13]])}
ids=[101,102,201,202];thickness=np.array([.1,.2,.3,.4])
base='#RADIOSS STARTER\n/BEGIN\nthickness\n'+integer(2024)+f'{0:10d}'+'\n'+''.join(f'{s:>20}' for s in ['kg','mm','ms'])+'\n'+''.join(f'{s:>20}' for s in ['kg','mm','ms'])+'\n/NODE\n'
base+=''.join(integer(i+1)+''.join(real(v) for v in point)+'\n' for i,point in enumerate(points))
base+=material_block(1,'own elastic shell',1.,1.,.3)+shell_block(1,'base thickness',1.)
base+='/PART/1\nown shell patch\n'+integer(1)+integer(1)+f'{0:10d}'+'\n'
offset=0
for kind,cells in blocks.items():
 base+=('/SHELL/1' if kind=='quad' else '/SH3N/1')+'\n'
 for row in cells:
  base+=integer(ids[offset])+''.join(integer(int(n)+1) for n in row)+'\n';offset+=1
engine='#RADIOSS ENGINE\n/RUN/thickness/1\n.001\n/ANIM/DT\n0.0 .001\n/ANIM/ELEM/THICK\n/PRINT/-1\n/DT\n.5 0.0\n/END\n'
receipt={'scope':'Independent two quad and two triangle shell inputs; actual Starter mass and Engine A001 thickness readback','binary_sha256':{name:hashlib.sha256((RUNTIME/'exec'/name).read_bytes()).hexdigest() for name in ['starter_linux64_gf','engine_linux64_gf']},'inputs':{'areas':[1.,1.,.5,.5],'density':1.,'property_thickness':1.,'element_ids':ids,'thickness':thickness.tolist()},'cases':[]}
cases=[('property_only',base,3.,[1.]*4),('initial_state',base+''.join(thickness_cards(blocks,ids,thickness,property_keyword='/PROP/SHELL/1')),3.,thickness.tolist()),('physical_reference',apply_shell_thickness([base],blocks,ids,thickness,property_keyword='/PROP/SHELL/1')[0],.65,thickness.tolist())]
for name,body,expected,expected_thickness in cases:
 folder=ROOT/name;folder.mkdir(exist_ok=True)
 raw=(body+'/END\n').encode('ascii');(folder/'thickness_0000.rad').write_bytes(raw);(folder/'thickness_0001.rad').write_text(engine)
 req=RunRequest(str(folder/'thickness_0000.rad'),str(RUNTIME/'exec/starter_linux64_gf'),str(RUNTIME/'exec/engine_linux64_gf'),solver_root=str(RUNTIME))
 phases=[]
 for phase in ['starter','engine']:
  cmd=[getattr(req,phase+'_executable'),'-i',f'thickness_{0 if phase=="starter" else 1:04}.rad','-nt','1']+(['-np','1'] if phase=='starter' else [])
  result=subprocess.run(cmd,cwd=folder,env=runtime_environment(req),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=45)
  (folder/(phase+'.log')).write_bytes(result.stdout)
  phases.append({'phase':phase,'exit_code':result.returncode,'normal_termination':b'NORMAL TERMINATION' in result.stdout,'log_sha256':hashlib.sha256(result.stdout).hexdigest()})
  if result.returncode!=0:break
 out=(folder/'thickness_0000.out').read_text(errors='replace')
 mass=re.search(r'TOTAL MASS AND MASS CENTER\s*-+\s*MASS\s+X\s+Y\s+Z\s+([0-9.EeDd+-]+)',out)
 value=float(mass[1].replace('D','E')) if mass else None
 item={'name':name,'native_input_sha256':hashlib.sha256(raw).hexdigest(),'expected_mass':expected,'starter_mass':value,'phases':phases}
 from caelab_prep.reconstruction.results import read_frame
 animation=read_frame(folder/'thicknessA001')
 observed_thickness={int(eid):float(v) for eid,v in zip(animation.element_ids,animation.fields['Thickness'].values[:,0])}
 item['animation_thickness_by_eid']=observed_thickness
 item['animation_sha256']=hashlib.sha256((folder/'thicknessA001').read_bytes()).hexdigest()
 item['starter_output_sha256']=hashlib.sha256((folder/'thickness_0000.out').read_bytes()).hexdigest()
 item['expected_animation_thickness']=expected_thickness
 item['passed']=all(abs(observed_thickness[eid]-v)<2e-8 for eid,v in zip(ids,expected_thickness)) and value is not None and abs(value-expected)<1e-12 and all(p['exit_code']==0 and p['normal_termination'] for p in phases) and len(phases)==2
 receipt['cases'].append(item);print(json.dumps(item),flush=True)
(ROOT/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
