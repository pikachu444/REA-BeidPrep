"""Typed native card edits tested against the public solver, using copied inputs."""
from pathlib import Path
import hashlib,json,re,shutil,subprocess,sys
import argparse
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--solver-root',type=Path,required=True)
parser.add_argument('--fixtures',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
ROOT=args.output.resolve();ROOT.mkdir(parents=True,exist_ok=True)
RUNTIME=args.solver_root.resolve();FIXTURES=args.fixtures.resolve()
from caelab_prep.reconstruction.cards import CardRegistry,CardDocument,create_card
from caelab_prep.reconstruction.runner.service import RunRequest,runtime_environment
from caelab_prep.radioss import DeckResource
REGISTRY=CardRegistry.builtin()
BASE={n:(FIXTURES/n).read_bytes() for n in ('column_0000.rad','column_0001.rad')}
def digest(raw):return hashlib.sha256(raw).hexdigest()
def document(raw,keyword,version=2017):
    deck=DeckResource(raw)
    block=next(c for c in deck.cards if c.keyword==keyword)
    text=''.join(deck.lines[block.start:block.stop])
    return CardDocument(text,REGISTRY.get(keyword,version),version)
def field_edit(raw,keyword,name,value,ordinal=0,version=2017):
    card=document(raw,keyword,version)
    bound=[f for f in card.fields if f.spec.name==name][ordinal]
    changed=card.edit({bound.path:value},allow_layout_change=True)
    return raw.replace(card.text.encode('latin1'),changed.text.encode('latin1'),1),{'keyword':keyword,'field':bound.path,'before':bound.value,'after':changed.get(bound.path)}
def add(raw,card):return raw.replace(b'/END',card.text.encode('latin1')+b'/END',1)
def curve(n):
    schema=REGISTRY.get('/FUNCT',2017)
    draft=create_card(schema,{'header.fct_ID':17,'r000[0].fct_title':'Validation curve'},version=2017,repeat_counts={'r001':n},use_defaults=False)
    fields=[r.fields for r in draft.rows if r.path.startswith('r001')]
    vals={}
    for i,row in enumerate(fields):
        vals[row[0].path]=.004*i/(n-1);vals[row[1].path]=float(i%2)
    return draft.edit(vals)
def law2(flag):
    schema=REGISTRY.get('/MAT/LAW2',2017)
    draft=create_card(schema,{'header.mat_ID':1,'r002[0].Iflag':flag},version=2017,use_defaults=False)
    selected={'mat_title':'Conditional validation','rho_i':7.8e-6,'E':210.,'nu':.3,'Iflag':flag,
              'a':.3,'b':.1,'n':.2,'sigma_y':.3,'UTS':.4,'e_UTS':.2,
              'e_dot_0':.001,'m':1.,'Tmelt':1000.,'Tr':293.,'rho_Cp':.5}
    vals={f.path:selected[f.spec.name] for f in draft.fields if f.spec.name in selected}
    return draft.edit(vals)
def scenarios():
    yield 'baseline',dict(BASE),[]
    for label,file,keyword,name,value,ordinal in [
        ('material_modulus','column_0000.rad','/MAT/LAW1/1','E',220.,0),
        ('node_coordinate','column_0000.rad','/NODE','Xc',-.05,0),
        ('solid_property','column_0000.rad','/PROP/SOLID/1','Ismstr',1,0),
        ('node_group_array','column_0000.rad','/GRNOD/NODE/2','item_ID4',8,0),
        ('bcs_dofs','column_0000.rad','/BCS/1','Trarot','111111',0),
        ('deck_version_2024','column_0000.rad','/BEGIN','Invers',2024,0),
        ('engine_free_dt','column_0001.rad','/DT','Tscale',.45,0),
        ('engine_animation_interval','column_0001.rad','/ANIM/DT','Tfreq',.001,0)]:
        data=dict(BASE)
        try:data[file],change=field_edit(data[file],keyword,name,value,ordinal)
        except (StopIteration,IndexError) as exc:yield label,data,[{'setup_error':str(exc),'field':name}];continue
        yield label,data,[change]
    for count in [3,4]:
        data=dict(BASE);card=curve(3)
        if count==4:
            # Native field identifiers, not assumptions about the schema names.
            enlarged=card.rebuild({},repeat_counts={'r001':4})
            last=enlarged.rows[-1].fields
            card=enlarged.edit({last[0].path:.006,last[1].path:0.})
        data['column_0000.rad']=add(data['column_0000.rad'],card)
        yield 'function_'+str(count)+'_points',data,[{'keyword':'/FUNCT/17','values':card.values()}]
    for flag in [0,1]:
        data=dict(BASE);old=document(data['column_0000.rad'],'/MAT/LAW1/1');new=law2(flag)
        data['column_0000.rad']=data['column_0000.rad'].replace(old.text.encode('latin1'),new.text.encode('latin1'),1)
        yield 'law2_conditional_'+str(flag),data,[{'keyword':'/MAT/LAW2/1','values':new.values()}]
def main():
    receipt={'scope':'Public solver accepts these synthetic edits of a pinned public fixture. No claim of all registry/legacy/physics equivalence.',
        'input_sources':json.loads((FIXTURES/'manifest.json').read_text())['files'][-2:],
        'binary_sha256':{n:digest((RUNTIME/'exec'/n).read_bytes()) for n in ('starter_linux64_gf','engine_linux64_gf')},'cases':[]}
    previous=json.loads((ROOT/'receipt.json').read_text()) if (ROOT/'receipt.json').exists() else {}
    previous_cases={c['case']:c for c in previous.get('cases',[])}
    for label,data,changes in scenarios():
        cached=previous_cases.get(label)
        if cached and cached['status']=='passed' and cached['inputs']=={n:digest(raw) for n,raw in data.items()}:
            receipt['cases'].append(cached);print(label,'previous receipt retained',flush=True);continue
        case=ROOT/'cases'/label;case.mkdir(parents=True,exist_ok=True)
        for name,raw in data.items():(case/name).write_bytes(raw)
        item={'case':label,'changes':changes,'inputs':{n:digest(raw) for n,raw in data.items()},'phases':[]}
        if any('setup_error' in c for c in changes):item['status']='setup_failed';receipt['cases'].append(item);continue
        request=RunRequest(str(case/'column_0000.rad'),str(RUNTIME/'exec/starter_linux64_gf'),str(RUNTIME/'exec/engine_linux64_gf'),solver_root=str(RUNTIME))
        for phase,name in [('starter','column_0000.rad'),('engine','column_0001.rad')]:
            cmd=[getattr(request,phase+'_executable'),'-i',name,'-nt','1']+(['-np','1'] if phase=='starter' else [])
            try:
                result=subprocess.run(cmd,cwd=case,env=runtime_environment(request),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=45)
                output=result.stdout;exit_code=result.returncode
            except subprocess.TimeoutExpired as exc:output=exc.stdout or b'';exit_code='timeout'
            logfile=case/(phase+'.log');logfile.write_bytes(output)
            normal=b'NORMAL TERMINATION' in output;counts=re.findall(rb'(\d+) ERROR\(S\)',output)
            errors=int(counts[-1]) if counts else None
            state={'phase':phase,'exit_code':exit_code,'normal_termination':normal,'errors':errors,
                   'log':str(logfile.relative_to(ROOT)),'log_sha256':digest(output)}
            item['phases'].append(state)
            if exit_code!=0 or not normal or errors not in (0,None):break
        item['status']='passed' if len(item['phases'])==2 and all(p['exit_code']==0 and p['normal_termination'] for p in item['phases']) else 'failed'
        receipt['cases'].append(item);print(label,item['status'],flush=True)
        (ROOT/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    receipt['original_fixture_unchanged']=all((FIXTURES/n).read_bytes()==raw for n,raw in BASE.items())
    receipt['counts']={status:sum(c['status']==status for c in receipt['cases']) for status in ('passed','failed','setup_failed')}
    (ROOT/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n');print(receipt['counts'])
if __name__=='__main__':main()
