import numpy as np
import pytest
from caelab_prep.reconstruction.fibre.solver import FEMMesh, MaterialField, integration_points, constitutive, solve
from caelab_prep.reconstruction.fibre.mechanics import Orthotropy,HillYield,z_rotation,rotate_stress
from caelab_prep.reconstruction.fibre.curves import HardeningCurve

TET=np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1]],float)
HEX=np.array([[0,0,0],[1,0,0],[1,1,0],[0,1,0],[0,0,1],[1,0,1],[1,1,1],[0,1,1]],float)


def problem(kind='tet',stress=10):
    points=TET if kind=='tet' else HEX
    mesh=FEMMesh(points,tetra=[[0,1,2,3]] if kind=='tet' else None,hexa=[list(range(8))] if kind=='hex' else None)
    target=np.array([stress,0,0,0,0,0]);force=np.zeros(points.size)
    for b,w in integration_points(points):force+=b.T@target*w
    constraints={(0,0):0,(0,1):0,(0,2):0,(1,1):0,(1,2):0,(2,2):0} if kind=='tet' else {(n,a):0. for n,p in enumerate(points) for a in range(3) if p[a]==0}
    force=force.reshape(-1,3)
    for key in constraints:force[key]=0
    return mesh,constraints,force


@pytest.mark.parametrize('kind',['tet','hex'])
def test_elastic_uniaxial_displacement_stress_reaction(kind):
    mesh,bc,f=problem(kind);material=Orthotropy.isotropic(1000,.3)
    result=solve(mesh,MaterialField(material),bc,f,steps=2)
    assert result.status=='converged' and result.last.residual<1e-10
    np.testing.assert_allclose(result.last.displacement,mesh.points*np.array([.01,-.003,-.003]),atol=1e-13)
    np.testing.assert_allclose(result.last.stress,[[10,0,0,0,0,0]],atol=1e-10)
    np.testing.assert_allclose((result.last.reaction+f).sum(0),0,atol=1e-12)
    volume=1/6 if kind=='tet' else 1
    assert result.last.strain_energy==pytest.approx(.5*10*.01*volume)


@pytest.mark.parametrize('kind',['tet','hex'])
def test_plastic_bilinear_exact_uniaxial(kind):
    mesh,bc,f=problem(kind,30);mat=Orthotropy.isotropic(1000,.3);curve=HardeningCurve.bilinear(1000,20,100,.3)
    result=solve(mesh,MaterialField(mat,curve),bc,f,steps=3,tolerance=1e-11)
    assert result.status=='converged'
    p=(30-20)/100+20/1000-30/1000
    expected=mesh.points*np.array([30/1000+p,-.3*30/1000-p/2,-.3*30/1000-p/2])
    np.testing.assert_allclose(result.last.displacement,expected,atol=1e-10)
    np.testing.assert_allclose(result.last.stress,[[30,0,0,0,0,0]],atol=1e-8)
    assert result.last.plastic_strain[0]==pytest.approx(p)


def test_tangent_matches_finite_difference_and_rotation():
    mat=Orthotropy((1800,1000,800),(.25,.2,.3),(400,350,300));hill=HillYield((1,1.1,1.2,1,1,1));curve=HardeningCurve.bilinear(1800,20,150,.5)
    strain=np.array([.07,-.02,.01,.035,.009,-.008]);axes=z_rotation(31)
    state=constitutive(strain,mat,curve,hill,axes);delta=1e-7
    derivative=np.column_stack([(constitutive(strain+np.eye(6)[j]*delta,mat,curve,hill,axes)['stress']-constitutive(strain-np.eye(6)[j]*delta,mat,curve,hill,axes)['stress'])/(2*delta) for j in range(6)])
    np.testing.assert_allclose(state['tangent'],derivative,rtol=1e-6,atol=2e-5)
    np.testing.assert_allclose(state['secant']@strain,state['stress'],atol=1e-10)


def test_failure_nonconvergence_cancellation_and_invalid_mesh():
    mesh,bc,f=problem('tet',30);mat=Orthotropy.isotropic(1000,.3);curve=HardeningCurve.bilinear(1000,20,100,.3)
    failed=solve(mesh,MaterialField(mat,curve,break_strains=[.04,.04,.04]),bc,f,steps=3)
    assert failed.status=='failure' and failed.last.failed[0]
    stopped=solve(mesh,MaterialField(mat,curve),bc,f,steps=1,max_iterations=1,tolerance=1e-12)
    assert stopped.status=='nonconverged'
    assert solve(mesh,MaterialField(mat),bc,f,cancelled=lambda:True).status=='cancelled'
    bad=FEMMesh(TET,tetra=[[0,2,1,3]])
    with pytest.raises(ValueError,match='Inverted'):solve(bad,MaterialField(mat),bc,f)
    with pytest.raises(ValueError,match='rigid'):solve(mesh,MaterialField(mat),{},f)


def test_element_patch_all_affine_strain_components():
    gradient=np.array([[.03,.04,-.05],[.02,-.01,.06],[.03,.05,.02]])
    expected=np.array([.03,-.01,.02,.06,.11,-.02])
    for points in (TET,HEX+np.array([100,-100,30])):
        u=points@gradient.T+np.array([.1,-.3,.4])
        for b,w in integration_points(points):np.testing.assert_allclose(b@u.ravel(),expected,atol=1e-14)


def test_connected_two_material_hex_assembly():
    points=np.array([[x,y,z] for x in (0.,1.,2.) for z in (0.,1.) for y in (0.,1.)])
    lookup={tuple(p):i for i,p in enumerate(points)}
    cells=[[lookup[tuple(p+[x,0,0])] for p in HEX] for x in (0,1)]
    mesh=FEMMesh(points,hexa=cells)
    constraints={(n,a):0. for n,p in enumerate(points) for a in range(3) if p[a]==0}
    loads=np.zeros_like(points);loads[points[:,0]==2,0]=2.5
    result=solve(mesh,MaterialField((Orthotropy.isotropic(1000,0),Orthotropy.isotropic(2000,0))),constraints,loads,steps=1)
    assert result.status=='converged'
    np.testing.assert_allclose(result.last.displacement[:,0],np.where(points[:,0]<=1,points[:,0]*.01,.015),atol=1e-12)
    np.testing.assert_allclose(result.last.stress,np.tile([10,0,0,0,0,0],(2,1)),atol=1e-10)


def test_insufficient_constraints_rejected_even_at_zero_load():
    mesh,bc,f=problem('hex')
    bad={(n,0):0. for n in range(8)}
    with pytest.raises(ValueError,match='rigid'):solve(mesh,MaterialField(Orthotropy.isotropic(1000,.3)),bad,np.zeros_like(f))
