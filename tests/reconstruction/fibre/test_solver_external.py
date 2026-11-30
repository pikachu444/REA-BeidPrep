from pathlib import Path
import numpy as np
import pytest
from caelab_prep.reconstruction.fibre.mechanics import Orthotropy
from caelab_prep.reconstruction.fibre.curves import HardeningCurve
from caelab_prep.reconstruction.fibre.solver import MaterialField
from caelab_prep.reconstruction.fibre.solver_external import iterate_secant,prepare_deck,run_external_design_check,_run


def field(breaks=None):
    return MaterialField(Orthotropy.isotropic(1000,.3),HardeningCurve.bilinear(1000,20,100,.3),break_strains=breaks)


def test_bounded_iteration_analytic_linear_solve_contract():
    stiffness=[]
    def linear(c,probe,level):stiffness.append(c.copy());return [[30*level,0,0,0,0,0]]
    result=iterate_secant([1701],field(),linear)
    assert result['status']=='ok' and result['solves']==2
    assert result['plastic_strain'][0]==pytest.approx(.09)
    assert result['elements'][0]['id']==1701
    strain=np.linalg.solve(stiffness[-1][0],np.array([30,0,0,0,0,0]))
    np.testing.assert_allclose(strain,[.12,-.054,-.054,0,0,0],atol=1e-12)
    failed=iterate_secant([1701],field([.04,.04,.04]),linear)
    assert failed['status']=='fails' and failed['margin']>1


def test_limit_missing_data_multimaterial_and_cancellation():
    result=iterate_secant([9],field(),lambda c,p,l:[[30,0,0,0,0,0]],max_probes=1)
    assert result['status']=='not_verified' and result['margin'] is None and result['plastic_strain']==[0]
    with pytest.raises(ValueError,match='1..15'):iterate_secant([9],field(),None,max_probes=16)
    with pytest.raises(ValueError,match='finite'):iterate_secant([9],field(),lambda *a:[[np.nan]*6])
    other=HardeningCurve.bilinear(1000,25,100,.3)
    f=field();f.materials=(f.materials,)*2;f.hardening=(f.hardening,other)
    with pytest.raises(ValueError,match='one calibrated'):iterate_secant([8,9],f,None)
    assert iterate_secant([9],field(),None,cancelled=lambda:True)['status']=='cancelled'


def source_deck(path):
    from pyNastran.bdf.bdf import BDF
    from pyNastran.bdf.case_control_deck import CaseControlDeck
    m=BDF(debug=False);m.sol=101;m.case_control_deck=CaseControlDeck(['SUBCASE 1','  SPC = 1','  LOAD = 2'])
    for i,p in enumerate([[0,0,0],[1,0,0],[0,1,0],[0,0,1]],1):m.add_grid(i,p)
    m.add_mat1(1,1000.,None,.3);m.add_psolid(1,1);m.add_ctetra(1701,1,[1,2,3,4]);m.add_spc1(1,'123',[1]);m.add_spc1(1,'23',[2]);m.add_spc1(1,'3',[3]);m.add_force(2,2,1.,[1.,0.,0.]);m.write_bdf(str(path),size=16,enddata=True)
    return path


def test_real_bdf_round_trip_preserves_source_and_scales_load(tmp_path):
    pytest.importorskip('pyNastran')
    from pyNastran.bdf.bdf import BDF
    source=source_deck(tmp_path/'source.bdf');before=source.read_bytes();c=np.array([field().materials.stiffness()]);path,case=prepare_deck(source,tmp_path/'copy.fem',[1701],c,[1.4e-9],level=.5)
    assert source.read_bytes()==before and case==1
    m=BDF(debug=False);m.read_bdf(str(path),xref=False)
    prop=m.properties[m.elements[1701].pid];material=m.materials[prop.mid]
    assert prop.cordm==0 and material.type=='MAT9'
    np.testing.assert_allclose(material.D(),c[0],rtol=1e-13)
    assert len(m.nodes)==4 and m.subcases[1].get_parameter('LOAD')[0]!=2
    combo=m.load_combinations[m.subcases[1].get_parameter('LOAD')[0]][0];assert combo.scale==.5 and combo.load_ids==[2]


def test_radioss_gate_and_no_executable_claim(tmp_path):
    source=tmp_path/'rad.rad';source.write_text('/BEGIN\nModel\n/MAT/LAW93/1\n')
    with pytest.raises(ValueError,match='Radioss'):prepare_deck(source,tmp_path/'bad.fem',[1],np.zeros((1,6,6)),[1])
    with pytest.raises(ValueError,match='executable'):run_external_design_check(source,[1],field(),tmp_path/'missing',tmp_path)


def test_process_exit_timeout_and_cancel(tmp_path):
    import sys
    _run([sys.executable,'-c','print("test harness only")'],tmp_path,tmp_path/'process.log',2,None)
    assert 'test harness only' in (tmp_path/'process.log').read_text()
    with pytest.raises(RuntimeError,match='status 3'):_run([sys.executable,'-c','raise SystemExit(3)'],tmp_path,tmp_path/'exit.log',2,None)
    with pytest.raises(TimeoutError):_run([sys.executable,'-c','import time;time.sleep(10)'],tmp_path,tmp_path/'timeout.log',.1,None)
    with pytest.raises(InterruptedError):_run([sys.executable,'-c','import time;time.sleep(10)'],tmp_path,tmp_path/'cancel.log',2,lambda:True)


def test_external_mapping_requires_matching_coordinates_and_connectivity(tmp_path):
    from caelab_prep.reconstruction.fibre.solver import FEMMesh
    source=source_deck(tmp_path/'source.bdf');c=np.array([field().materials.stiffness()])
    points=np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1]],float)
    mesh=FEMMesh(points,tetra=[[0,1,2,3]],element_ids=[1701])
    prepare_deck(source,tmp_path/'good.fem',[1701],c,[1.4e-9],expected_mesh=mesh)
    wrong=FEMMesh(points*2,tetra=[[0,1,2,3]],element_ids=[1701])
    with pytest.raises(ValueError,match='coordinates'):prepare_deck(source,tmp_path/'bad.fem',[1701],c,[1.4e-9],expected_mesh=wrong)
    wrong=FEMMesh(points,tetra=[[0,2,1,3]],element_ids=[1701])
    with pytest.raises(ValueError,match='connectivity'):prepare_deck(source,tmp_path/'bad.fem',[1701],c,[1.4e-9],expected_mesh=wrong)


@pytest.mark.parametrize('case',__import__('json').loads(Path(__file__).with_name('secant_observations.json').read_text())['cases'])
def test_unchanged_original_secant_observations(case):
    from caelab_prep.reconstruction.fibre.mechanics import z_rotation
    c=[]
    def linear(matrix,probe,level):c.append(matrix.copy());return [case['stress']]
    f=MaterialField(Orthotropy.isotropic(1000*case['scale'],.3),HardeningCurve.bilinear(1000,20,100,.3),axes=z_rotation(case['angle']))
    result=iterate_secant([1701],f,linear)
    assert result['status']=='ok' and result['solves']==2
    np.testing.assert_allclose(c[-1],case['expected_stiffness'],rtol=1e-12,atol=5e-11)
    np.testing.assert_allclose(result['plastic_strain'],case['expected_plastic'],atol=1e-14)
