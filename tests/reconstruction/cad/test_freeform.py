import numpy as np
import pytest

pytest.importorskip('OCC.Core.BRepPrimAPI', reason='pythonocc-core CAD runtime required')
from fixture_geometry import make_fixture,cut,cylinder
from caelab_prep.reconstruction.cad.freeform import fit_medial_surface
from caelab_prep.reconstruction.cad.audit import surface_area,surface_samples
from caelab_prep.reconstruction.cad.midsurface import _faces,ExtractionCancelled


def paired_faces(solid):
    return sorted(_faces(solid),key=surface_area,reverse=True)[:2]


def test_variable_curved_wall_has_verified_sampled_distance_balance():
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    solid=make_fixture('variable_curved_plate');before=surface_area(solid);a,b=paired_faces(solid)
    result=fit_medial_surface(a,b,solid)
    assert BRepCheck_Analyzer(result.shape).IsValid()
    assert 2400<surface_area(result.shape)<2500
    assert result.maximum_sampled_balance_error<=1e-4
    for point in surface_samples(result.shape,11):
        da=GeomAPI_ProjectPointOnSurf(point,BRep_Tool.Surface(a)).LowerDistance()
        db=GeomAPI_ProjectPointOnSurf(point,BRep_Tool.Surface(b)).LowerDistance()
        assert abs(da-db)<1e-4
    thickness=[x['thickness'] for x in result.thickness_samples]
    assert min(thickness)<2.5 and max(thickness)>5
    assert not result.coverage_verified and not result.junctions_verified
    assert surface_area(solid)==before


def test_trimmed_freeform_keeps_the_through_hole():
    from OCC.Core.TopAbs import TopAbs_WIRE
    from OCC.Core.TopExp import TopExp_Explorer
    solid=make_fixture('variable_curved_plate');plain=fit_medial_surface(*paired_faces(solid),solid)
    perforated=cut(solid,cylinder(4,40,(30,20,-20)))
    result=fit_medial_surface(*paired_faces(perforated),perforated)
    assert 40<surface_area(plain.shape)-surface_area(result.shape)<70
    count=0;iterator=TopExp_Explorer(result.shape,TopAbs_WIRE)
    while iterator.More():count+=1;iterator.Next()
    assert count>=2


def test_fitted_surface_cancellation_and_periodic_limit_are_explicit():
    solid=make_fixture('variable_curved_plate')
    with pytest.raises(ExtractionCancelled):fit_medial_surface(*paired_faces(solid),solid,cancel=lambda:True)
    periodic=make_fixture('spherical_shell')
    with pytest.raises(NotImplementedError,match='Periodic'):
        fit_medial_surface(*paired_faces(periodic),periodic)


def test_no_deadline_fitting_and_invalid_grid_contract():
    solid=make_fixture('variable_curved_plate');faces=paired_faces(solid)
    result=fit_medial_surface(*faces,solid,time_limit_seconds=None)
    assert result.maximum_sampled_balance_error<=1e-4
    with pytest.raises(ExtractionCancelled):fit_medial_surface(*faces,solid,time_limit_seconds=None,cancel=lambda:True)
    with pytest.raises(ExtractionCancelled):fit_medial_surface(*faces,solid,grids=(130,),cancel=lambda:True)
    for grids in [(True,),(4,),(5.5,),()]:
        with pytest.raises(ValueError,match='grid sizes'):fit_medial_surface(*faces,solid,grids=grids)


def test_reused_support_projector_resets_between_distinct_point_queries():
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools
    from caelab_prep.reconstruction.cad.freeform import _SupportProjector,_project,_expanded,_xyz
    solid=make_fixture('variable_curved_plate')
    for face in paired_faces(solid):
        surface=BRep_Tool.Surface(face);domain=breptools.UVBounds(face);bounds=_expanded(domain,.25)
        projector=_SupportProjector(surface,bounds)
        points=[_xyz(surface.Value(float(u),float(v)))+np.array([.03,-.02,.07])
                for u in np.linspace(domain[0],domain[1],4) for v in np.linspace(domain[2],domain[3],4)]
        for point in points+[points[0],points[-1],points[0]]:
            assert np.allclose(projector(point),_project(point,surface,bounds),rtol=0,atol=1e-11)


def test_finite_support_distance_includes_boundary_and_corner_minima():
    from OCC.Core.Geom import Geom_Plane
    from OCC.Core.gp import gp_Pln,gp_Pnt,gp_Dir
    from caelab_prep.reconstruction.cad.freeform import _SupportProjector
    surface=Geom_Plane(gp_Pln(gp_Pnt(0,0,0),gp_Dir(0,0,1)))
    projector=_SupportProjector(surface,(0.,1.,0.,1.))
    # A surface-normal projection is absent for the outside points. Their
    # closest locations are nevertheless well-defined on the bounded patch.
    points=[(.5,.5,1.),(2.,.5,1.),(2.,2.,1.),(-1.,.5,-2.),(.5,.5,1.)]
    for point in points:
        expected=np.array([np.clip(point[0],0,1),np.clip(point[1],0,1),0.])
        assert np.allclose(projector(np.array(point)),expected,rtol=0,atol=1e-12)


def test_nonuniform_tensor_surface_preserves_cubic_geometry_and_uv_order():
    from caelab_prep.reconstruction.cad.freeform import _tensor_surface,_xyz
    u=np.array([0.,.03,.19,.4,.75,1.]);v=np.array([0.,.12,.42,.8,1.])
    def analytic(a,b):return np.array([a,b,a**3+a*b+2*b**3])
    points=np.array([[analytic(a,b) for b in v] for a in u])
    surface=_tensor_surface(u,v,points)
    for a in np.linspace(0,1,9):
        for b in np.linspace(0,1,11):
            assert np.allclose(_xyz(surface.Value(float(a),float(b))),analytic(a,b),rtol=0,atol=1e-12)


def test_known_v_only_error_cannot_return_a_medial_candidate(monkeypatch):
    from fixture_geometry import box
    from caelab_prep.reconstruction.cad import freeform
    from OCC.Core.Geom import Geom_BSplineSurface
    from OCC.Core.TColgp import TColgp_Array2OfPnt
    from OCC.Core.TColStd import TColStd_Array1OfReal,TColStd_Array1OfInteger
    from OCC.Core.gp import gp_Pnt
    # A compact V ridge vanishes on every boundary and at the 19x19 interior
    # audit positions. A V midpoint probe sees it while the U probes do not.
    # It represents a bad interpolant between correct median-plane samples.
    knots=[0.]*4+[.039,.040,.041,.042,.043,.044]+[1.]*4
    poles=TColgp_Array2OfPnt(1,3,1,10)
    for i in range(3):
        for j in range(10):
            z=1.+(.002 if i==1 and j==4 else 0.)
            poles.SetValue(i+1,j+1,gp_Pnt(5.*i,10.*sum(knots[j+1:j+4])/3,z))
    def arrays(values,counts):
        positions=TColStd_Array1OfReal(1,len(values));multiplicities=TColStd_Array1OfInteger(1,len(values))
        for i,(value,count) in enumerate(zip(values,counts),1):
            positions.SetValue(i,value);multiplicities.SetValue(i,count)
        return positions,multiplicities
    uk,um=arrays([0.,1.],[3,3])
    vk,vm=arrays([0.,.039,.040,.041,.042,.043,.044,1.],[4,1,1,1,1,1,1,4])
    bad=Geom_BSplineSurface(poles,uk,vk,um,vm,2,3,False,False)
    monkeypatch.setattr(freeform,'_tensor_surface',lambda *args:bad)
    solid=box(10,10,2)
    with pytest.raises(ValueError,match='distance balance'):
        freeform.fit_medial_surface(*paired_faces(solid),solid,grids=(13,),max_grid_size=13)


@pytest.mark.parametrize('inner_knots',[[.013,.014,.015,.018,.019,.020],[.039,.040,.041,.042,.043,.044]])
def test_local_cell_probe_rejects_mixed_error_between_all_global_probes(monkeypatch,inner_knots):
    from fixture_geometry import box
    from caelab_prep.reconstruction.cad import freeform
    from OCC.Core.Geom import Geom_BSplineSurface
    from OCC.Core.TColgp import TColgp_Array2OfPnt
    from OCC.Core.TColStd import TColStd_Array1OfReal,TColStd_Array1OfInteger
    from OCC.Core.gp import gp_Pnt
    # Both axes contain a compact cubic bump inside the first interpolation
    # cell. Node lines, axis midpoint probes, the 19x19 grid and boundaries
    # all miss it; a local cell Gauss point measures the actual deviation.
    knots=[0.]*4+inner_knots+[1.]*4
    poles=TColgp_Array2OfPnt(1,10,1,10)
    for i in range(10):
        for j in range(10):
            poles.SetValue(i+1,j+1,gp_Pnt(10.*sum(knots[i+1:i+4])/3,
                10.*sum(knots[j+1:j+4])/3,1.+(.01 if i==4 and j==4 else 0.)))
    positions=TColStd_Array1OfReal(1,8);multiplicities=TColStd_Array1OfInteger(1,8)
    for i,(value,count) in enumerate(zip([0.]+inner_knots+[1.],[4,1,1,1,1,1,1,4]),1):
        positions.SetValue(i,value);multiplicities.SetValue(i,count)
    bad=Geom_BSplineSurface(poles,positions,positions,multiplicities,multiplicities,3,3,False,False)
    monkeypatch.setattr(freeform,'_tensor_surface',lambda *args:bad)
    solid=box(10,10,2)
    with pytest.raises(ValueError,match='distance balance'):
        freeform.fit_medial_surface(*paired_faces(solid),solid,grids=(13,),max_grid_size=13)


def test_resume_parameter_grid_keeps_input_checks_and_cancellation():
    solid=make_fixture('variable_curved_plate');faces=paired_faces(solid)
    valid=np.array([0.,.1,.2,.7,1.])
    with pytest.raises(ExtractionCancelled):
        fit_medial_surface(*faces,solid,initial_grid=(valid,valid),cancel=lambda:True)
    for invalid in ([0.,.5,1.],[0.,.1,.1,.7,1.],[0.,.1,float('nan'),.7,1.],[0.,.1,.2,.7,2.]):
        with pytest.raises(ValueError,match='Initial grid'):
            fit_medial_surface(*faces,solid,initial_grid=(invalid,valid))
