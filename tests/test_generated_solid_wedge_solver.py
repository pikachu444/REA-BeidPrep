"""Independent physical probes for the explicitly selected solid Wedge6 build.

Set CAELAB_SOLID_WEDGE_STARTER/ENGINE and optionally
CAELAB_SOLID_WEDGE_CONVERTER to run the actual native checks. The prescribed
patch covers stress, energy, volume, mass and COM; the free patch has three
independent solved top-Z DOFs. A normal exit never substitutes for physics.
No production writer or connectivity mapper supplies these independent decks.

Primary references:
https://help.altair.com/hwsolvers/rad/topics/solvers/rad/brick_starter_r.htm
https://help.altair.com/hwsolvers/rad/topics/solvers/rad/prop_type14_solid_starter_r.htm
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

import numpy as np
import pytest

from test_generated_mixed_solver import (
    _integers, _reals, _starter_mass_center, _variables,
    _RHO, _E, _NU, _DURATION, _STRAIN_RATE,
)

def _geometry(kind):
    nodes=((0.,0.,0.),(1.,0.,0.),(0.,1.,0.),(0.,0.,1.),(1.,0.,1.),(0.,1.,1.))
    if kind=='wedge': return nodes,[(1,(1,2,3,3,4,5,6,6))],[],{1:.5}
    nodes=(*nodes,(-1.,0.,0.),(-1.,1.,0.),(-1.,0.,1.),(-1.,1.,1.),(.25,.25,2.))
    bricks=[(1,(7,1,3,8,9,4,6,10)),(2,(1,2,3,3,4,5,6,6))]
    tets=[(3,(4,5,6,11))]; volumes={1:1.,2:.5,3:1/6}
    if kind=='skewed_mixed':
        nodes=tuple((x+.3*y+.2*z,y+.1*z,1.7*z) for x,y,z in nodes)
        volumes={k:v*1.7 for k,v in volumes.items()}
    return nodes,bricks,tets,volumes

def _mass_center(kind):
    if kind=='wedge': return (1/3,1/3,.5)
    centers=((-0.5,.5,.5),(1/3,1/3,.5),(.3125,.3125,1.25)); volumes=(1,.5,1/6)
    x,y,z=(sum(v*c[a] for v,c in zip(volumes,centers))/sum(volumes) for a in range(3))
    return (x+.3*y+.2*z,y+.1*z,1.7*z) if kind=='skewed_mixed' else (x,y,z)

def _deck(kind, mode, isolid):
    nodes, bricks, tetrahedra, volumes = _geometry(kind)
    lines = ["#RADIOSS STARTER\n/BEGIN\nIndependent solid Wedge6 physical probe\n",
             _integers(2024, 0), "                  Mg                  mm                   s\n" * 2,
             "/MAT/LAW1/1\nElastic steel\n", _reals(_RHO), _reals(_E, _NU),
             "/PROP/SOLID/1\nExplicit experimental formulation\n",
             _integers(isolid, 4, 0, 0, 0, 0, 1000, 1).rstrip("\n") + _reals(0),
             _reals(1.1, .05, .1, 0, 0), _reals(0, 0, 0, 0, 0), "/NODE\n"]
    lines += [f"{nid:10d}" + _reals(*point) for nid, point in enumerate(nodes, 1)]
    lines += ["/PART/1\nPatch\n", _integers(1, 1, 0), "/BRICK/1\n"]
    lines += [_integers(eid, *connection) for eid, connection in bricks]
    if tetrahedra:
        lines += ["/TETRA4/1\n"] + [_integers(eid, *connection) for eid, connection in tetrahedra]
    lines += ["/FUNCT/1\nAffine displacement\n", _reals(0, 0),
              _reals(_DURATION, _DURATION * _STRAIN_RATE)]
    # All translational DOFs have exact affine displacement. Rotation DOFs
    # are fixed as in the existing solver oracle. Fscale=0 means default 1,
    # hence zero X displacement uses BCS instead of an imposed zero scale.
    for nid, point in enumerate(nodes, 1):
        coefficient = point[0 if mode == "extension" else 1]
        fixed = "111" if coefficient == 0 else "011"
        lines += [f"/GRNOD/NODE/{nid}\nNode {nid}\n", _integers(nid),
                  f"/BCS/{nid}\nGuide {nid}\n", f"{fixed:>6} 111" + _integers(0, nid)]
        if coefficient:
            lines += [f"/IMPDISP/{nid}\nAffine {nid}\n", _integers(1, "X", 0, 0, nid, 0, 0),
                      _reals(1, coefficient, 0, 1)]
    lines += ["/TH/BRIC/1\nSolids\n", _integers("SX", "SY", "SZ", "SXY", "IE", "VOL")]
    lines += [_integers(eid) for eid, _ in bricks + tetrahedra]
    component = "SX" if mode == "extension" else "SXY"
    if isolid == 17:
        lines += ["/TH/BRIC/2\nIntegration points\n",
                  _integers(*(f"{component}{i}{j}{k}" for i in (1, 2) for j in (1, 2) for k in (1, 2)))]
        lines += [_integers(eid) for eid, _ in bricks]
    lines += ["/TH/NODE/3\nNodes\n", _integers("DX", "DY", "DZ", "REACX", "REACY", "REACZ")]
    lines += [_integers(nid, 0) for nid in range(1, len(nodes) + 1)]
    lines += ["/END\n"]
    return "".join(lines), volumes, bricks

def _free_deck(isolid):
    deck=_deck('wedge','extension',isolid)[0].split('/FUNCT/1',1)[0]
    deck=deck.replace(_reals(1.1,.05,.1,0,0),_reals(1e-12,1e-12,.1,0,0))
    lines=[deck]
    for nid in range(1,7):
        fixed='111' if nid<=3 else '110'
        lines += [f'/GRNOD/NODE/{nid}\nNode {nid}\n',_integers(nid),f'/BCS/{nid}\nGuide {nid}\n',f'{fixed:>6} 111'+_integers(0,nid)]
    lines += ['/GRNOD/NODE/7\nAll top nodes\n',_integers(4,5,6),'/INIVEL/TRA/1\nIndependent free top velocities\n',_reals(0,0,1).rstrip('\n')+_integers(7,0),'/TH/NODE/4\nFree displacement\n',_integers('DZ')]
    lines += [_integers(nid,0) for nid in (4,5,6)]
    lines += ['/TH/NODE/5\nFree velocity\n',_integers('VZ')]
    lines += [_integers(nid,0) for nid in (4,5,6)]
    lines += ['/TH/BRIC/1\nSolids\n',_integers('SX','SY','SZ','SXY','IE','VOL'),_integers(1),'/END\n']
    engine='#RADIOSS ENGINE\n/RUN/patch/1\n3e-6\n/TFILE/4\n1e-9\n/DT\n0.2 0.0\n'
    return ''.join(lines),engine

def _free_oracle(folder,isolid):
    with (folder/'patchT01.csv').open() as stream:
        rows=[{k:float(v) for k,v in row.items() if k and v} for row in csv.DictReader(stream)]
    times=np.array([r['time'] for r in rows]); volume=.5
    c=_E*(1-_NU)/((1+_NU)*(1-2*_NU)); omega=np.sqrt(2*c/_RHO)
    expected_period=2*np.pi/omega; energy0=.25*_RHO*volume
    energy=np.array([r['INTERNAL ENERGY']+r['KINETIC ENERGY'] for r in rows])
    mass,*com=_starter_mass_center((folder/'patch_0000.out').read_text())
    failures=[]
    if not np.isclose(mass,volume*_RHO,rtol=1e-6,atol=1e-15): failures.append('total mass')
    if not np.allclose(com,_mass_center('wedge'),rtol=1e-6,atol=1e-9): failures.append('center of mass')
    displacements=[]; node_reports=[]
    for nid in (4,5,6):
        displacement=np.array([_variables(r,'Free displacement',nid)[0] for r in rows]); displacements.append(displacement)
        crossing=np.where(displacement[:-1]*displacement[1:]<0)[0]
        zero=times[crossing]-displacement[crossing]*(times[crossing+1]-times[crossing])/(displacement[crossing+1]-displacement[crossing])
        observed_period=2*np.diff(zero).mean() if len(zero)>1 else float('nan')
        period_ratio=observed_period/expected_period; amplitude_ratio=float(abs(displacement).max()*omega)
        if not np.isfinite(period_ratio) or abs(period_ratio-1)>2e-3: failures.append(f'node {nid} free period')
        if abs(amplitude_ratio-1)>2e-3: failures.append(f'node {nid} free amplitude')
        node_reports.append({'node':nid,'period':observed_period,'period_ratio':period_ratio,'amplitude_ratio':amplitude_ratio})
    mismatch=float(np.ptp(np.asarray(displacements),axis=0).max()*omega)
    if mismatch>2e-4: failures.append('independent top nodes no longer follow uniform extension mode')
    energy_error=float(abs(energy/energy0-1).max())
    if energy_error>2e-2: failures.append('total energy')
    if not np.isclose(energy[0],energy0,rtol=1e-6,atol=1e-15): failures.append('initial kinetic energy')
    np.savez(folder/'free-oracle.npz',time=times,displacements=np.asarray(displacements),expected_displacement=np.sin(omega*times)/omega,total_energy=energy)
    return {'scope':'Three independently free top Z DOFs, all bottom fixed, all XY fixed; no prescribed top displacement or constraint coupling. LAW1 infinitesimal uniform extension eigenmode.', 'isolid':isolid,'passed':not failures,'failed':failures,'starter_mass':mass,'starter_mass_center':com,'expected_mass_center':_mass_center('wedge'),'expected_period':expected_period,'expected_initial_energy':energy0,'observed_initial_energy':float(energy[0]),'maximum_relative_total_energy_error':energy_error,'maximum_top_relative_displacement_spread':mismatch,'nodes':node_reports}

def _atomic_json(path, data):
    temporary=path.with_suffix(path.suffix+'.tmp')
    with temporary.open('w') as stream:
        json.dump(data,stream,indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
    temporary.replace(path)


def _limit_native_memory():
    import resource
    resource.setrlimit(resource.RLIMIT_AS,(3*1024**3,3*1024**3))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))


@pytest.fixture(scope='module')
def solid_wedge_solver():
    starter=os.environ.get('CAELAB_SOLID_WEDGE_STARTER')
    engine=os.environ.get('CAELAB_SOLID_WEDGE_ENGINE')
    if not starter or not engine:
        pytest.skip('Set CAELAB_SOLID_WEDGE_STARTER/ENGINE for the optional actual solver probe.')
    assert sys.platform=='linux', 'The measured native build is Linux x86_64 only.'
    installation=Path(starter).resolve().parents[1]
    converter=Path(os.environ.get('CAELAB_SOLID_WEDGE_CONVERTER',str(installation/'exec/th_to_csv_linux64_gf')))
    binaries=(Path(starter),Path(engine),converter)
    assert all(p.is_file() and os.access(p,os.X_OK) for p in binaries)
    return installation,binaries


def _run(folder,actual_solver,kind='wedge',mode='extension'):
    installation,binaries=actual_solver;folder.mkdir(parents=True,exist_ok=True)
    deck=_deck(kind,mode,17)[0]
    engine='#RADIOSS ENGINE\n/RUN/patch/1\n1e-5\n/TFILE/4\n1e-6\n'
    if mode=='free':deck,engine=_free_deck(17)
    (folder/'patch_0000.rad').write_text(deck)
    (folder/'patch_0001.rad').write_text(engine)
    env=dict(os.environ,PWD=str(folder),OPENCOURANT_PATH=str(installation),
        RAD_CFG_PATH=str(installation/'hm_cfg_files'),RAD_H3D_PATH=str(installation/'extlib/h3d/lib/linux64'),
        OMP_NUM_THREADS='1',OMP_STACKSIZE='400m',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    env['LD_LIBRARY_PATH']=os.pathsep.join(str(installation/p) for p in ('extlib/hm_reader/linux64','extlib/h3d/lib/linux64'))
    state={'active':True,'threads':1,'memory_limit_bytes':3*1024**3,'stage_timeout_seconds':30,
           'kind':kind,'mode':mode,'binaries':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in binaries}}
    outputs=[]
    try:
        for binary,args,stage in zip(binaries,(['-i','patch_0000.rad','-np','1'],['-i','patch_0001.rad'],['patchT01']),('starter','engine','converter')):
            state['stage']=stage;_atomic_json(folder/'ACTIVE.json',state)
            with (folder/f'{stage}.log').open('w') as log:
                child=subprocess.Popen([str(binary),*args],cwd=folder,env=env,stdout=log,stderr=subprocess.STDOUT,preexec_fn=_limit_native_memory)
                state['pid']=child.pid;_atomic_json(folder/'ACTIVE.json',state)
                try:returncode=child.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    child.kill();child.wait();raise
            output=(folder/f'{stage}.log').read_text(errors='replace');outputs.append(output)
            assert returncode==0, f'{stage} failed; retained {folder}/{stage}.log'
        assert 'NORMAL TERMINATION' in outputs[0] and '0 ERROR(S)' in outputs[0] and '0 WARNING(S)' in outputs[0]
        assert 'NORMAL TERMINATION' in outputs[1]
        assert int(re.search(r'TOTAL NUMBER OF CYCLES\s*:\s*(\d+)',outputs[1])[1])>1
        with (folder/'patchT01.csv').open() as stream:
            rows=[{k:float(v) for k,v in row.items() if k and v} for row in csv.DictReader(stream)]
        assert len(rows)>=8
        if mode=='free':
            report=_free_oracle(folder,17)
        else:
            assert rows[-1]['time']>=.8*_DURATION
            report=_affine_oracle(folder,kind,mode,rows)
        report['binaries']=state['binaries'];_atomic_json(folder/'physical-oracle.json',report)
        assert report['passed'], report
        return rows,report
    finally:
        state['active']=False;_atomic_json(folder/'ACTIVE.json',state)


def _affine_oracle(folder,kind,mode,rows):
    nodes,bricks,tets,volumes=_geometry(kind);volume=sum(volumes.values())
    modulus=_E*(1-_NU)/((1+_NU)*(1-2*_NU)) if mode=='extension' else _E/(2*(1+_NU))
    lame=_E*_NU/((1+_NU)*(1-2*_NU));failures=[]
    mass,*center=_starter_mass_center((folder/'patch_0000.out').read_text())
    if not math.isclose(mass,volume*_RHO,rel_tol=1e-6,abs_tol=1e-15):failures.append('Starter mass')
    if not np.allclose(center,_mass_center(kind),rtol=1e-6,atol=1e-9):failures.append('Starter center of mass')
    # All tested geometries are affine images of a cube, prism and tetrahedron.
    # Their physical row-sum masses are uniform over 8, 6 and 4 unique nodes.
    nodal_mass=np.zeros(len(nodes))
    for eid,connection in bricks+tets:
        physical=sorted(set(connection))
        for node in physical:nodal_mass[node-1]+=_RHO*volumes[eid]/len(physical)
    velocity=_STRAIN_RATE*np.asarray(nodes)[:,0 if mode=='extension' else 1]
    expected_ke=.5*np.dot(nodal_mass,velocity**2);expected_momentum=np.dot(nodal_mass,velocity)
    errors={'mass':0.,'stress':0.,'integration_stress':0.,'energy':0.,'energy_density':0.,'volume':0.,'kinetic_energy':0.,'momentum':0.}
    def error(category,actual,expected,scale=None,tolerance=2e-4):
        scale=abs(expected) if scale is None else scale
        value=abs(actual-expected)/max(scale,1e-30)
        errors[category]=max(errors[category],value)
        if not math.isfinite(value) or value>tolerance:failures.append(category)
    for row in rows:
        error('mass',row['MASS'],volume*_RHO,tolerance=1e-6)
        if row['time']<.3*_DURATION:continue
        strain=_STRAIN_RATE*row['time'];density=.5*modulus*strain**2;scale=modulus*strain
        stress=(scale,lame*strain,lame*strain,0) if mode=='extension' else (0,0,0,scale)
        error('energy',row['INTERNAL ENERGY'],density*volume)
        error('kinetic_energy',row['KINETIC ENERGY'],expected_ke,tolerance=2e-6)
        error('momentum',row['X-MOMENTUM'],expected_momentum,scale=max(abs(expected_momentum),_RHO*volume),tolerance=2e-6)
        for eid,initial_volume in volumes.items():
            values=_variables(row,'Solids',eid);assert len(values)==6
            for actual,expected in zip(values[:4],stress):error('stress',actual,expected,scale=scale)
            error('energy_density',values[4],density)
            error('volume',values[5],initial_volume*(1+strain if mode=='extension' else 1))
        for eid,_ in bricks:
            ip=_variables(row,'Integration points',eid);assert len(ip)==8
            for actual in ip:error('integration_stress',actual,scale)
    return {'scope':'Independent affine small-deformation LAW1/Isolid17/Ismstr4 physical oracle.',
            'passed':not failures,'failed':sorted(set(failures)),'kind':kind,'mode':mode,
            'starter_mass':mass,'expected_mass':volume*_RHO,'starter_mass_center':center,'expected_mass_center':_mass_center(kind),
            'maximum_relative_errors':errors,'expected_kinetic_energy':expected_ke,'expected_x_momentum':expected_momentum}


@pytest.mark.parametrize('kind',('wedge','mixed','skewed_mixed'))
@pytest.mark.parametrize('mode',('extension','shear'))
def test_solid_wedge_native_affine_mass_com_volume_stress_energy(solid_wedge_solver,tmp_path,kind,mode):
    _run(tmp_path,solid_wedge_solver,kind,mode)


def test_solid_wedge_native_free_dofs_follow_independent_extension_mode(solid_wedge_solver,tmp_path):
    _run(tmp_path,solid_wedge_solver,'wedge','free')
