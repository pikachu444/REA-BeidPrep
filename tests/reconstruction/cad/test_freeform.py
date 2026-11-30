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
