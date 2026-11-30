"""Check numerical values echoed by the executed public solver."""
from pathlib import Path
import json,re
import argparse
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('output',type=Path)
ROOT=parser.parse_args().output.resolve()
receipt=json.loads((ROOT/'receipt.json').read_text())
checks=[]
for label,phase,needle,expected in [
 ('material_modulus','0000',"YOUNG'S MODULUS",220.),
 ('law2_conditional_0','0000','YIELD COEFFICIENT A',.3),
 ('law2_conditional_1','0000','YIELD STRESS',.3),
 ('deck_version_2024','0000','INVERS: MANUAL VERSION',2024),
 ('engine_free_dt','0001','TIME STEP SCALE FACTOR',.45)]:
 lines=(ROOT/'cases'/label/('column_'+phase+'.out')).read_text().splitlines()
 line=next(line for line in lines if needle in line)
 value=float(re.findall(r'[-+]?\d+(?:\.\d*)?(?:[EeDd][-+]?\d+)?',line)[-1].replace('D','E'))
 assert abs(value-expected)<=max(abs(expected),1)*1e-10,(label,value,expected)
 checks.append({'case':label,'field':needle,'expected':expected,'solver_echo':value})
for count in (3,4):
 label=f'function_{count}_points'
 text=(ROOT/'cases'/label/'column_0000.out').read_text()
 table=text.split('    X                     Y',1)[1].split('TABLES',1)[0]
 pairs=[]
 for line in table.splitlines():
  tokens=line.split()
  if len(tokens)==2:
   try:pairs.append(list(map(float,tokens)))
   except ValueError:pass
 expected=[[0.,0.],[.002,1.],[.004,0.]]+([[.006,0.]] if count==4 else [])
 assert pairs==expected,(label,pairs)
 checks.append({'case':label,'field':'FUNCT 17 points','expected':expected,'solver_echo':pairs})
receipt['solver_readback_assertions']=checks
receipt['solver_readback_passed']=len(checks)
(ROOT/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
print({'passed':len(checks)})
