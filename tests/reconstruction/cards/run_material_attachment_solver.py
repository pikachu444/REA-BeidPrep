"""Reproduce material-attachment readback against a public Starter binary."""
from pathlib import Path
import json,hashlib,subprocess,re,sys
from caelab_prep.application import PrepSession
from caelab_prep.radioss.deck import DeckResource
from caelab_prep.reconstruction.cards import CardRegistry,CardDocument,CardError,create_card
from caelab_prep.reconstruction.cards.material_attachment import prepare_attachment,commit_attachment
from caelab_prep.reconstruction.runner.service import RunRequest,runtime_environment
import argparse
parser=argparse.ArgumentParser(description='Run authored material attachment cases through the public Starter.')
parser.add_argument('--solver-root',type=Path,required=True)
parser.add_argument('--fixtures',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
ROOT=args.output.resolve();ROOT.mkdir(parents=True,exist_ok=True)
FIX=args.fixtures.resolve();RUNTIME=args.solver_root.resolve();REG=CardRegistry.builtin()
original=(FIX/'column_0000.rad').read_bytes()
fixture=next(item for item in json.loads((FIX/'manifest.json').read_text())['files'] if item['name']=='column_0000.rad')
assert hashlib.sha256(original).hexdigest()==fixture['sha256'], 'Public fixture differs from its pinned manifest'
base=original.replace(b'      2017',b'      2019');deck=DeckResource(base)
mat=next(c for c in deck.cards if c.keyword.startswith('/MAT'));text=''.join(deck.lines[mat.start:mat.stop])
c=create_card(REG.get('/MAT/LAW3',2019),{'header.mat_ID':71},version=2019,use_defaults=False)
values={'mat_title':'Own material 71','MAT_RHO':7.8e-6,'MAT_E':210.,'MAT_NU':.3,'MAT_SIGY':.3,'MAT_BETA':0.,'MAT_HARD':.1,'MAT_EPS':1e20,'MAT_SIG':1e20,'MAT_PC':-1e20}
c=c.edit({f.path:values[f.spec.name] for f in c.fields if f.spec.name in values});base=base.replace(text.encode(),c.text.encode())
deck=DeckResource(base);part=next(c for c in deck.cards if c.keyword=='/PART/1');text=''.join(deck.lines[part.start:part.stop]);c=CardDocument(text,REG.get('/PART',2019),2019);field=next(f for f in c.fields if f.spec.reference=='MAT');base=base.replace(text.encode(),c.edit({field.path:71}).text.encode())

def add(s,mat,k,values):
 d=prepare_attachment(s,mat,k,version=2019);c=d.candidate.edit({f.path:values[f.spec.name] for f in d.candidate.fields if f.spec.name in values});return commit_attachment(s,d,c)

receipt={'scope':'Authored material/attachment values on a pinned public 12-node two-brick fixture; Starter parse and numeric echo, not Engine fracture or EOS physical equivalence. Duplicate EOS is a deliberate raw-input negative control rejected by the product adapter.', 'fixture':fixture,'binary_sha256':hashlib.sha256((RUNTIME/'exec/starter_linux64_gf').read_bytes()).hexdigest(),'cases':[]}
for label in ['baseline','two_fail','one_eos','fail_and_eos','wrong_fail_link','wrong_eos_link','duplicate_eos_raw_control','included_material']:
 folder=ROOT/'solver'/label;folder.mkdir(parents=True,exist_ok=True);source=folder/'column_0000.rad';source.write_bytes(base)
 if label=='included_material':
  raw_deck=DeckResource(base);block=next(c for c in raw_deck.cards if c.keyword.startswith('/MAT/'));material_raw=''.join(raw_deck.lines[block.start:block.stop]).encode();(folder/'material.inc').write_bytes(material_raw);source.write_bytes(base.replace(material_raw,b'#include material.inc\n'))
 s=PrepSession();s.open_rad(source);mat=next(c['id'] for c in s.list_cards() if c['keyword'].startswith('/MAT'))
 if label in ['two_fail','fail_and_eos','wrong_fail_link','included_material']:
  for c3 in ([.33,.44] if label=='two_fail' else [.33]):add(s,mat,'/FAIL/BIQUAD',{'c1':1.5,'c2':.3,'c3':c3,'c4':.12,'c5':.24,'P_thickfail':1.,'M-Flag':0,'S-Flag':2})
 if label in ['one_eos','fail_and_eos','wrong_eos_link','duplicate_eos_raw_control','included_material']:add(s,mat,'/EOS/LINEAR',{'eos_title':'Own EOS 71','P0':.012,'B':175.,'Psh':0.})
 raw=s.document.resources[s._root_id].render()
 if label=='duplicate_eos_raw_control':
  try:prepare_attachment(s,mat,'/EOS/LINEAR',version=2019)
  except CardError as exc:assert 'already has /EOS' in str(exc)
  else:raise AssertionError('Application allowed duplicate EOS')
  duplicate=create_card(REG.get('/EOS/LINEAR',2019),{'header.mat_ID':71,'r000[0].eos_title':'Own second EOS 71','r001[0].P0':.034,'r001[0].B':190.,'r001[0].Psh':0.},version=2019,use_defaults=False)
  raw=raw.replace(b'/END',duplicate.text.encode()+b'/END')
 if label=='wrong_fail_link':raw=raw.replace(b'/FAIL/BIQUAD/71',b'/FAIL/BIQUAD/72')
 if label=='wrong_eos_link':raw=raw.replace(b'/EOS/LINEAR/71',b'/EOS/LINEAR/72')
 source.write_bytes(raw)
 req=RunRequest(str(source),str(RUNTIME/'exec/starter_linux64_gf'),str(RUNTIME/'exec/engine_linux64_gf'),solver_root=str(RUNTIME))
 p=subprocess.run([req.starter_executable,'-i',source.name,'-nt','1','-np','1'],cwd=folder,env=runtime_environment(req),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=30)
 (folder/'starter.log').write_bytes(p.stdout);out=list(folder.glob('*.out'));detail=out[0].read_text(errors='replace') if out else ''
 item={'case':label,'exit_code':p.returncode,'input_sha256':hashlib.sha256(raw).hexdigest(),'normal':b'NORMAL TERMINATION' in p.stdout,'stdout_sha256':hashlib.sha256(p.stdout).hexdigest(),'out_files':[p.name for p in out]}
 number=r'([-+0-9.Ee]+)'
 readback={'material_numbers':[int(x) for x in re.findall(r'MATERIAL NUMBER .*?=\s*(\d+)',detail)],
  'failure_models':re.findall(r'FAILURE MODEL TYPE .*?=\s*(\w+)',detail),
  'failure_c3':[float(x) for x in re.findall(r'C3 \(SIMPLE TENSION\).*?=\s*'+number,detail)],
  'eos_material_ids':[int(x) for x in re.findall(r'MATERIAL ID .*?=\s*(\d+)',detail)],
  'eos_initial_pressure':[float(x) for x in re.findall(r'INITIAL PRESSURE.*?=\s*'+number,detail)],
  'eos_bulk_modulus':[float(x) for x in re.findall(r'BULK MODULUS.*?=\s*'+number,detail)],
  'warning_ids':sorted(set(map(int,re.findall(r'WARNING ID\s*:\s*(\d+)',detail)))),
  'error_ids':sorted(set(map(int,re.findall(r'ERROR ID\s*:\s*(\d+)',detail))))}
 item['readback']=readback;item['listing_sha256']=hashlib.sha256(detail.encode()).hexdigest()
 item['solver_commit']=re.search(r'CommitID:\s*(\w+)',detail)[1]
 if label=='wrong_fail_link':assert readback['warning_ids']==[3050] and not readback['failure_models']
 elif label=='wrong_eos_link':assert p.returncode==2 and readback['error_ids']==[1663]
 else:
  assert p.returncode==0 and item['normal'] and not readback['error_ids'] and not readback['warning_ids']
  assert readback['material_numbers']==[71]
  expected_fail=[.33,.44] if label=='two_fail' else [.33] if label in ('fail_and_eos','included_material') else []
  assert readback['failure_c3']==expected_fail and readback['failure_models']==['BIQUAD']*len(expected_fail)
  expected_eos=2 if label=='duplicate_eos_raw_control' else int(label in ('one_eos','fail_and_eos','included_material'))
  assert readback['eos_material_ids']==[71]*expected_eos
  assert readback['eos_initial_pressure']==([.012,.034] if expected_eos==2 else [.012] if expected_eos else [])
  assert readback['eos_bulk_modulus']==([175.,190.] if expected_eos==2 else [175.] if expected_eos else [])
  if label=='included_material':
   assert (folder/'material.inc').read_bytes()==material_raw
   item['include_sha256']=hashlib.sha256(material_raw).hexdigest()
 item['expectations_passed']=True
 receipt['cases'].append(item);print(label,item['exit_code'],item['normal'],flush=True)
 (ROOT/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')

assert (FIX/'column_0000.rad').read_bytes()==original, 'Original public fixture was changed'
