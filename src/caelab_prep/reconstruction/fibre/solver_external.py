"""OptiStruct/Nastran executable adapter for a bounded secant design check.

A user-provided licensed executable runs separate linear-static deck copies.
The source and its includes are never edited. Numerical adapter tests are not
proof that a commercial solver has run; reports identify the actual backend.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import numpy as np
from .mechanics import rotate_stiffness, rotate_stress
from .solver import constitutive


def _dependency():
    try:
        from pyNastran.bdf.bdf import BDF
    except (ImportError,AttributeError) as exc:
        raise RuntimeError('A compatible pyNastran BDF/OP2 installation is required; pyNastran 1.4.1 does not support current NumPy 2.x') from exc
    return BDF


def _hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _validate_master(field, count):
    resolved = field.resolved(count)
    curves = resolved[1]
    if any(c is None for c in curves):
        raise ValueError('The external secant design check requires a calibrated hardening curve')
    keys = {(c.modulus,c.curve.strain.tobytes(),c.curve.stress.tobytes()) for c in curves}
    if len(keys) != 1:
        raise ValueError('The external design check supports one calibrated fibre material/master curve')
    return resolved


def iterate_secant(element_ids, field, solve_linear, *, level=1., max_probes=15,
                   tolerance=.02, progress=None, cancelled=None):
    """Independent bounded iteration; solve_linear(C_global, probe, level)->Nx6.

    Status is ok/fails only after every element converges; an exhausted limit is
    not_verified, never a falsely certified failure. Used by the process adapter
    and by separate contract tests with a labelled linear-solve test double.
    """
    ids = np.asarray(element_ids)
    if ids.ndim!=1 or not len(ids) or ids.dtype.kind not in 'iu' or np.any(ids<1) or len(np.unique(ids))!=len(ids):
        raise ValueError('Unique positive native element IDs are required')
    if type(max_probes) is not int or not 1<=max_probes<=15 or not 0<tolerance<.1 or not np.isfinite(level) or level<=0:
        raise ValueError('Use 1..15 probes, a positive load level and tolerance below 0.1')
    mats,curves,hills,axes,breaks = _validate_master(field,len(ids))
    directional_weights=field.directional_weights(len(ids))
    plastic=np.zeros(len(ids));equiv=np.zeros(len(ids));alpha=np.ones(len(ids));previous_sign=np.zeros(len(ids))
    stress=np.zeros((len(ids),6));history=[];failure_index=np.zeros(len(ids));failed=np.zeros(len(ids),bool)
    secant=np.array([rotate_stiffness(m.stiffness(),q) for m,q in zip(mats,axes)])
    solved_plastic=plastic.copy()
    status='not_verified';message='The probe limit was reached without a converged state.'
    for probe in range(1,max_probes+1):
        if cancelled and cancelled():
            status='cancelled';message='The external check was cancelled.';break
        try:
            stress=np.asarray(solve_linear(secant.copy(),probe,level),float)
        except InterruptedError:
            status='cancelled';message='The external check was cancelled.';break
        if stress.shape!=(len(ids),6) or not np.isfinite(stress).all():
            raise ValueError('The solver must return one finite global centroid stress tensor for every mapped element')
        solved_plastic=plastic.copy()
        previous_equivalent=equiv.copy()
        target=np.zeros(len(ids));horizontal=np.zeros(len(ids));vertical=np.zeros(len(ids));ends=np.zeros(len(ids));outside=np.zeros(len(ids),bool)
        for index,(mat,curve,hill,axis) in enumerate(zip(mats,curves,hills,axes)):
            local=rotate_stress(stress[index],axis)
            if field.directional_hardening is not None:
                from .directional_hardening import direction_measure
                coefficients=field.directional_hardening.coefficients(direction_measure(local),directional_weights[index])
                curve=field.directional_hardening.curve_at(coefficients)
            q=float(hill.equivalent(local));equiv[index]=q
            scale=mat.young[0]/curve.modulus
            end=float(curve.plastic_table()[-1,0])
            if breaks is not None:end=float(breaks[index].strain(local)[0])
            ends[index]=end
            target[index]=float(curve.plastic_at_stress(q/scale))
            elastic_work=float(local@mat.compliance()@local)/max(q,1e-30)
            outside[index]=bool(curve.past_table(q/scale))
            table=curve.plastic_table()
            predicted=scale*float(np.interp(plastic[index],table[:,0],table[:,1]))
            yielded=q>scale*table[0,1]
            vertical[index]=(q-predicted)/max(predicted,1e-12) if yielded else 0.
            # Near a flat/end segment, update from the strain held by the current
            # linear solve; this keeps the target on the same secant relation.
            segment=int(np.clip(np.searchsorted(table[:,0],plastic[index],side='right')-1,0,len(table)-2))
            hardening=0. if plastic[index]>=table[-1,0] else (table[segment+1,1]-table[segment,1])*scale/(table[segment+1,0]-table[segment,0])
            denominator=elastic_work+plastic[index]
            if yielded and (outside[index] or q>=.95*table[-1,1]*scale or hardening*elastic_work/max(q,1e-30)<1/19):
                held=plastic[index]*q/previous_equivalent[index] if previous_equivalent[index]>0 else plastic[index]
                denominator=elastic_work+held
                elastic_factor=elastic_work/max(q,1e-30)*scale
                combined=table[:,0]+elastic_factor*table[:,1]
                target[index]=float(np.interp(denominator,combined,table[:,0],left=0.))
                if denominator>combined[-1]:target[index]=denominator-elastic_factor*table[-1,1]
            horizontal[index]=(target[index]-plastic[index])/max(denominator,1e-12)
        worst=float(max(np.max(np.abs(horizontal)),np.max(np.abs(vertical))))
        # The stress and plastic state refer to the SAME linear solve here.
        failure_index=plastic/np.maximum(ends,1e-30)
        failed=failure_index>=1-1e-12
        for index,(mat,axis) in enumerate(zip(mats,axes)):
            local=rotate_stress(stress[index],axis)
            ee=float(local@mat.compliance()@local)/max(equiv[index],1e-30)
            failed[index] |= plastic[index]>0 and ee/max(ee+plastic[index],1e-30)<.05
        row={'probe':probe,'worst_residual':worst,'failed_count':int(failed.sum()),'outside_curve_count':int(outside.sum())}
        history.append(row)
        if progress:progress(row)
        if probe>=2 and worst<=tolerance and not outside.any():
            status='fails' if failed.any() else 'ok';message='All mapped elements converged at the specified design load.';break
        correction=target-plastic;signs=np.sign(np.where(np.abs(correction)>1e-12,correction,0))
        if probe>1:alpha=np.clip(np.where(signs*previous_sign<0,alpha*.5,alpha*1.3),.1,2.)
        previous_sign=np.where(signs!=0,signs,previous_sign)
        plastic=np.maximum(plastic+alpha*correction,0.)
        secant=np.array([rotate_stiffness(np.linalg.inv(mat.compliance()+plastic[j]/max(equiv[j],1e-30)*hills[j].flow_matrix()),axes[j]) for j,mat in enumerate(mats)])
    critical=np.flatnonzero(failed) if status=='fails' else np.argsort(-failure_index)[:10]
    return {'status':status,'message':message,'solves':len(history),'direct':True,'level':float(level),
            'margin':float(failure_index.max()) if status in ('ok','fails') else None,
            'elements':[{'id':int(ids[j]),'failure_index':float(failure_index[j])} for j in critical],
            'stress':stress.tolist(),'plastic_strain':solved_plastic.tolist(),'history':history}


def prepare_deck(source, destination, element_ids, stiffness, densities, *, level=1., subcase_id=None, expected_mesh=None):
    """Preserve a supported source BDF and replace only mapped solid properties."""
    BDF=_dependency();source=Path(source)
    raw=source.read_text(encoding='utf-8',errors='strict')
    if '/BEGIN' in raw.upper() or '/MAT/LAW93' in raw.upper() or '/END' in raw.upper():
        raise ValueError('Radioss/LAW93 models use their nonlinear solver directly; this adapter requires an OptiStruct/Nastran deck')
    model=BDF(debug=False);model.read_bdf(str(source),xref=False,validate=True)
    if model.sol not in (None,101,'STATICS'):
        raise ValueError('The secant design check requires linear static SOL 101')
    if model.reject_cards or model.reject_lines:
        raise ValueError('The input contains unsupported cards; refusing a potentially incomplete solver copy')
    if expected_mesh is not None:
        def value(name):
            return expected_mesh[name] if isinstance(expected_mesh,dict) else getattr(expected_mesh,name)
        node_ids=np.asarray(value('node_ids'),dtype=np.int64)
        expected_ids=np.asarray(value('element_ids'),dtype=np.int64)
        if hasattr(expected_mesh,'coordinates'):
            points=np.asarray(expected_mesh.coordinates('mm'),float)
        else:
            points=np.asarray(value('points'),float)
        if isinstance(expected_mesh,dict):
            cells=expected_mesh.get('cells',expected_mesh.get('connectivity'))
        else:
            cells=getattr(expected_mesh,'connectivity',None)
            if cells is None:cells=expected_mesh.cells
        if points.shape!=(len(node_ids),3) or not np.isfinite(points).all() or len(np.unique(node_ids))!=len(node_ids) or len(np.unique(expected_ids))!=len(expected_ids) or cells is None or len(cells)!=len(expected_ids):
            raise ValueError('Expected mesh identity/coordinate contract is incomplete')
        model.cross_reference()
        for node,point in zip(node_ids,points):
            if int(node) not in model.nodes or not np.allclose(model.nodes[int(node)].get_position(),point,rtol=1e-9,atol=1e-7):
                raise ValueError(f'External deck node {node} does not match the mapped model coordinates in mm')
        cells_by_id={int(e):tuple(int(node_ids[n]) for n in c) for e,c in zip(expected_ids,cells)}
        for eid in element_ids:
            actual=model.elements.get(int(eid))
            if actual is None or int(eid) not in cells_by_id or tuple(actual.node_ids)!=cells_by_id[int(eid)]:
                raise ValueError(f'External deck element {eid} does not match the mapped model connectivity')
        model.uncross_reference()
    cases=[s for k,s in model.subcases.items() if k!=0]
    if subcase_id is None:
        if len(cases)!=1:raise ValueError('Choose one subcase explicitly when the deck contains multiple subcases')
        subcase=cases[0]
    else:
        if subcase_id not in model.subcases or subcase_id==0:raise ValueError('The requested subcase is absent')
        subcase=model.subcases[subcase_id]
    # Keep global inherited controls, and exactly the selected load case.
    model.case_control_deck.subcases={k:v for k,v in model.subcases.items() if k in (0,subcase.id)}
    subcase.add('STRESS','ALL',['PLOT'],'STRESS-type')
    subcase.add('DISPLACEMENT','ALL',['PLOT'],'STRESS-type')
    model.add_param('POST',[-1])
    if level!=1:
        if not subcase.has_parameter('LOAD'):raise ValueError('Load scaling needs an explicit static LOAD case-control entry')
        old=int(subcase.get_parameter('LOAD')[0]);new=max([0,*model.loads,*model.load_combinations])+1
        model.add_load(new,float(level),[1.],[old]);subcase.add('LOAD',new,[],'STRESS-type')
        # Prescribed displacement SPCD/SPC values need an independent scaling
        # contract; do not silently scale forces alone for such cases.
        if any(getattr(c,'type','')=='SPCD' for cards in model.loads.values() for c in cards):
            raise ValueError('Non-unit scaling of prescribed displacements is not supported')
        if any(any(abs(float(x))>0 for x in getattr(c,'enforced',[])) for cards in model.spcs.values() for c in cards):
            raise ValueError('Non-unit scaling of nonzero SPC displacements is not supported')
    mid=max([0,*model.materials])+1;pid=max([0,*model.properties])+1
    matrices=np.asarray(stiffness,float)
    if matrices.shape!=(len(element_ids),6,6) or not np.isfinite(matrices).all():raise ValueError('One finite 6x6 stiffness is required per element')
    densities=np.asarray(densities,float)
    if densities.shape!=(len(element_ids),) or not np.isfinite(densities).all() or np.any(densities<=0):raise ValueError('One positive density is required per element')
    for index,eid in enumerate(element_ids):
        element=model.elements.get(int(eid))
        if element is None or element.type not in ('CTETRA','CHEXA') or len(element.node_ids) not in (4,8,10):
            raise ValueError(f'Mapped element {eid} must be an existing CTETRA4/10 or CHEXA8')
        if element.type=='CTETRA' and len(element.node_ids) not in (4,10) or element.type=='CHEXA' and len(element.node_ids)!=8:
            raise ValueError('Higher-order solids are not supported')
        matrix=matrices[index]
        if not np.allclose(matrix,matrix.T,rtol=1e-9,atol=1e-9) or np.linalg.eigvalsh(matrix)[0]<=0:raise ValueError('Material stiffness must be symmetric positive definite')
        model.add_mat9(mid+index,*[float(matrix[i,j]) for i in range(6) for j in range(i,6)],rho=float(densities[index]))
        model.add_psolid(pid+index,mid+index,cordm=0)
        element.pid=pid+index
    destination=Path(destination);destination.parent.mkdir(parents=True,exist_ok=True)
    model.write_bdf(str(destination),size=16,is_double=True,enddata=True)
    return destination,subcase.id


def read_centroid_stress(path,element_ids,subcase_id):
    """Require complete, unique centroid coverage in the basic coordinate frame."""
    _dependency()
    from pyNastran.op2.op2 import read_op2
    model=read_op2(str(path),debug=False,build_dataframe=False)
    wanted={int(eid):i for i,eid in enumerate(element_ids)};stress=np.full((len(wanted),6),np.nan);seen=set()
    for name in ('ctetra_stress','chexa_stress'):
        tables=getattr(model.op2_results.stress,name,{})
        for key,table in tables.items():
            case=key[0] if isinstance(key,tuple) else key
            if case!=subcase_id:continue
            if not table.is_real or table.data.shape[0]!=1:raise ValueError('Only a single real static stress state is supported')
            headers=table.get_headers()
            positions=[headers.index(k) for k in ('oxx','oyy','ozz','txy','tyz','txz')]
            cids={int(e):int(cid) for e,cid in table.element_cid}
            for row,(eid,node) in enumerate(table.element_node):
                if node!=0 or int(eid) not in wanted:continue
                if int(eid) in seen:raise ValueError('Duplicate solid centroid stress results')
                if cids.get(int(eid))!=0:raise ValueError('Solid stress output is not in the verified basic/global frame')
                stress[wanted[int(eid)]]=table.data[0,row,positions];seen.add(int(eid))
    if not np.isfinite(stress).all():raise ValueError('OP2 is missing finite global centroid stress for mapped elements')
    return stress


def _run(command,cwd,log_path,timeout,cancelled):
    with Path(log_path).open('wb') as log:
        proc=subprocess.Popen(command,cwd=cwd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=os.name!='nt')
        start=time.monotonic()
        try:
            while proc.poll() is None:
                if cancelled and cancelled():raise InterruptedError('External solver cancelled')
                if time.monotonic()-start>timeout:raise TimeoutError('External solver exceeded its configured timeout')
                time.sleep(.05)
        except BaseException:
            if os.name!='nt':os.killpg(proc.pid,signal.SIGTERM)
            else:proc.terminate()
            try:proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                if os.name!='nt':os.killpg(proc.pid,signal.SIGKILL)
                else:proc.kill()
                proc.wait()
            raise
        if proc.returncode:raise RuntimeError(f'External solver exited with status {proc.returncode}; see {log_path}')


def run_external_design_check(deck_path,element_ids,field,executable,work_dir,*,solver='optistruct',level=1.,max_probes=15,tolerance=.02,timeout=21600.,subcase_id=None,extra_args=(),expected_mesh=None,units='mm-N-MPa',cancelled=None,progress=None):
    if units!='mm-N-MPa':raise ValueError('External deck units must explicitly be mm, N and MPa')
    if solver not in ('optistruct','nastran'):raise ValueError('Choose OptiStruct or Nastran')
    if not np.isfinite(timeout) or timeout<=0:raise ValueError('A positive solver timeout is required')
    executable=Path(executable).expanduser().resolve()
    if not executable.is_file() or not os.access(executable,os.X_OK):raise ValueError('Choose an executable OptiStruct/Nastran file')
    source=Path(deck_path).resolve();digest=_hash(source)
    mats,_,_,_,_=_validate_master(field,len(element_ids))
    work_dir=Path(work_dir);work_dir.mkdir(parents=True,exist_ok=True)
    run=Path(tempfile.mkdtemp(prefix='fibre-check-',dir=work_dir))
    densities=np.array([m.density for m in mats])*1e-12 # kg/m3 -> tonne/mm3 for N/mm/MPa/s
    artifacts=[]
    frozen_source=None
    def linear(stiffness,probe,load):
        nonlocal frozen_source
        if _hash(source)!=digest:raise ValueError('The source deck changed during the design check')
        directory=run/f'probe-{probe:02d}';directory.mkdir()
        deck,case=prepare_deck(frozen_source or source,directory/'analysis.fem',element_ids,stiffness,densities,level=load if frozen_source is None else 1.,subcase_id=subcase_id,expected_mesh=expected_mesh)
        if frozen_source is None:frozen_source=deck
        command=[str(executable),str(deck),*map(str,extra_args)]
        if solver=='nastran':command+=['scr=yes','old=no']
        _run(command,directory,directory/'solver.log',timeout,cancelled)
        op2=deck.with_suffix('.op2')
        if not op2.is_file():raise RuntimeError(f'External solver did not produce {op2.name}; see {directory / "solver.log"}')
        artifacts.append({'probe':probe,'deck':str(deck),'deck_sha256':_hash(deck),'op2':str(op2),'op2_sha256':_hash(op2),'command':command})
        return read_centroid_stress(op2,element_ids,case)
    result=iterate_secant(element_ids,field,linear,level=level,max_probes=max_probes,tolerance=tolerance,progress=progress,cancelled=cancelled)
    result.update(backend=f'external-{solver}',executable=str(executable),source=str(source),source_sha256=digest,work_dir=str(run),artifacts=artifacts)
    (run/'design_check.json').write_text(json.dumps(result,indent=2)+'\n')
    return result
