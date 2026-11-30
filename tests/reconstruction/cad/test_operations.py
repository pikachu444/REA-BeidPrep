import math
import pytest
pytest.importorskip('OCC.Core.BRepPrimAPI',reason='pythonocc-core CAD runtime required')
from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox,BRepPrimAPI_MakeCylinder
from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCC.Core.gp import gp_Pnt,gp_Ax2,gp_Dir,gp_Pln
from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Copy,BRepBuilderAPI_MakeFace
from OCC.Core.TopAbs import TopAbs_FACE
from OCC.Core.TopoDS import topods
from caelab_prep.reconstruction.cad import operations as op
from caelab_prep.reconstruction.cad.holes import scan_holes,make_washers,remove_holes


def perforated(solid=True):
    box=BRepPrimAPI_MakeBox(40,30,3).Shape()
    for x in (10,30):box=BRepAlgoAPI_Cut(box,BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x,15,-1),gp_Dir(0,0,1)),2,5).Shape()).Shape()
    if solid:return box
    return max(op.subshapes(box,TopAbs_FACE),key=lambda face:op.topology_report(face)['surface_area'])


@pytest.mark.parametrize('mode,volume',[('union',1500),('difference',500),('intersection',500)])
def test_boolean_volume_and_input_preserved(mode,volume):
    a=BRepPrimAPI_MakeBox(10,10,10).Shape();b=BRepPrimAPI_MakeBox(gp_Pnt(5,0,0),10,10,10).Shape()
    result=op.boolean([a,b],mode)
    assert op.topology_report(result.shape)['signed_volume']==pytest.approx(volume)
    assert op.topology_report(a)['signed_volume']==pytest.approx(1000)


def test_sew_loose_faces_to_closed_solid_and_heal_skip_provenance():
    faces=[BRepBuilderAPI_Copy(face).Shape() for face in op.subshapes(BRepPrimAPI_MakeBox(10,10,10).Shape(),TopAbs_FACE)]
    soup=op.compound(faces);assert op.topology_report(soup)['free_edge_count']==24
    result=op.sew(faces);assert result.metadata['after']['solid_count']==1
    assert result.metadata['after']['free_edge_count']==0
    healed=op.heal(soup);assert healed.metadata['after']['free_edge_count']==0
    assert op.heal(result.shape,provenance='healed').metadata['skipped']


def test_imprint_preserves_bodies_and_shares_common_face():
    a=BRepPrimAPI_MakeBox(10,10,10).Shape();b=BRepPrimAPI_MakeBox(gp_Pnt(10,0,0),10,10,10).Shape();r=op.imprint([a,b])
    assert len(r.subresults)==2 and r.metadata['topology']['solid_count']==2
    fa,fb=[op.subshapes(shape,TopAbs_FACE) for shape in r.subresults]
    assert sum(x.IsSame(y) for x in fa for y in fb)==1


def test_offset_fillet_chamfer_and_plane_trim():
    shape=BRepPrimAPI_MakeBox(10,10,10).Shape()
    assert op.topology_report(op.offset(shape,-1).shape)['signed_volume']==pytest.approx(512)
    assert 990<op.topology_report(op.fillet(shape,[0],1).shape)['signed_volume']<1000
    assert op.topology_report(op.chamfer(shape,[0],1).shape)['signed_volume']==pytest.approx(995)
    assert op.topology_report(op.trim(shape,(5,0,0),(1,0,0)).shape)['signed_volume']==pytest.approx(500)
    assert op.topology_report(op.trim(shape,(5,0,0),(1,0,0),keep='both').shape)['solid_count']==2
    with pytest.raises(ValueError,match='collinear'):op.plane_from_points([(0,0,0),(1,0,0),(2,0,0)])
    with pytest.raises(ValueError,match='nonzero'):op.trim(shape,normal=(0,0,0))
    cylinder=BRepPrimAPI_MakeCylinder(2,5).Shape()
    for face in op.subshapes(cylinder,TopAbs_FACE):
        try:op.plane_from_face(face)
        except ValueError:break
    else:raise AssertionError('cylindrical trim support was accepted')


@pytest.mark.parametrize('solid',[False,True])
def test_scan_washers_remove_exactly_one_hole(solid):
    source=perforated(solid);before=op.topology_report(source);scan=scan_holes(source,3,5)
    assert len(scan.holes)==(4 if solid else 2)
    hole=scan.holes[0];washer=make_washers(source,scan,[hole.id],width=2)
    assert op.topology_report(washer.shape)['face_count']==before['face_count']+1
    assert op.topology_report(washer.shape)['surface_area']==pytest.approx(before['surface_area'])
    removed=remove_holes(source,scan,[hole.id],single=True)
    assert removed.metadata['after_count']==(2 if solid else 1)
    after=op.topology_report(removed.shape)
    if solid:assert after['signed_volume']-before['signed_volume']==pytest.approx(math.pi*2**2*3)
    else:assert after['surface_area']-before['surface_area']==pytest.approx(math.pi*2**2)
    assert after['bounds']==pytest.approx(before['bounds'])
    assert op.topology_report(source)['surface_area']==before['surface_area']


def test_washer_rejects_boundary_overlap_and_stale_scan():
    shape=perforated(False);scan=scan_holes(shape,3,5)
    with pytest.raises(ValueError,match='crosses|overlap'):make_washers(shape,scan,[x.id for x in scan.holes],width=10)
    removed=remove_holes(shape,scan,[scan.holes[0].id])
    with pytest.raises(ValueError,match='changed'):remove_holes(removed.shape,scan,[scan.holes[1].id])
    with pytest.raises(ValueError,match='exactly one'):remove_holes(shape,scan,[x.id for x in scan.holes],single=True)


def test_batch_removal_keeps_outer_boundary():
    shape=perforated(False);scan=scan_holes(shape,3,5)
    result=remove_holes(shape,scan,[hole.id for hole in scan.holes])
    assert not scan_holes(result.shape,3,5).holes
    assert op.topology_report(result.shape)['surface_area']==pytest.approx(1200)


def test_projected_polygon_hole_rebuilt_from_exact_source_bore():
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakePolygon,BRepBuilderAPI_MakeFace
    from caelab_prep.reconstruction.cad.holes import repair_projected_holes,consolidate_holes
    from OCC.Core.gp import gp_Pln
    plane=gp_Pln(gp_Pnt(0,0,1.5),gp_Dir(0,0,1))
    outer=BRepBuilderAPI_MakePolygon()
    for point in [(0,0,1.5),(40,0,1.5),(40,30,1.5),(0,30,1.5)]:outer.Add(gp_Pnt(*point))
    outer.Close();hole=BRepBuilderAPI_MakePolygon()
    for angle in [2*math.pi*i/12 for i in range(11,-1,-1)]:hole.Add(gp_Pnt(10+2.3*math.cos(angle),15+2.3*math.sin(angle),1.5))
    hole.Close();maker=BRepBuilderAPI_MakeFace(plane,outer.Wire());maker.Add(hole.Wire());sheet=maker.Face()
    result=repair_projected_holes(sheet,perforated(True),matching_tolerance=.5)
    assert len(result.metadata['repaired'])==1 and not result.metadata['unresolved']
    exact=scan_holes(result.shape,3,5).holes;assert len(exact)==1 and exact[0].radius==pytest.approx(2)
    assert op.topology_report(result.shape)['surface_area']==pytest.approx(1200-4*math.pi)
    consolidated=consolidate_holes(result.shape)
    assert consolidated.metadata['exact_circular_holes_preserved']


def test_file_worker_import_edit_scan_and_cancel(tmp_path):
    from caelab_prep.reconstruction.cad.operation_worker import run
    from caelab_prep.reconstruction.cad.io import write_brep,read_shape
    source=tmp_path/'source.brep';write_brep(perforated(),source)
    imported=run({'operation':'import','input_files':[str(source)]},tmp_path/'import')
    assert imported['status']=='completed' and imported['adoptable']
    assert imported['bodies'][0]['preview']['display_only']
    scan=run({'operation':'scan_holes','input_files':[str(source)],'parameters':{'minimum_diameter':3,'maximum_diameter':5}},tmp_path/'scan')
    hole=scan['metadata']['holes'][0]
    removed=run({'operation':'remove_holes','input_files':[str(source)],'parameters':{'minimum_diameter':3,'maximum_diameter':5,'hole_ids':[hole['id']],'source_fingerprint':scan['metadata']['source_fingerprint'],'single':True}},tmp_path/'remove')
    assert removed['status']=='completed' and removed['metadata']['after_count']==2
    assert len(scan_holes(read_shape(source),3,5).holes)==4
    cancel=tmp_path/'cancel';cancel.touch()
    cancelled=run({'operation':'offset','input_files':[str(source)],'parameters':{'distance':1}},tmp_path/'cancelled',cancel_file=cancel)
    assert cancelled['status']=='cancelled' and not cancelled['adoptable'] and not cancelled['bodies']


def test_file_worker_applies_trim_to_all_selected_bodies(tmp_path):
    from caelab_prep.reconstruction.cad.operation_worker import run
    from caelab_prep.reconstruction.cad.io import write_brep
    paths=[]
    for index in range(2):
        path=tmp_path/f'source-{index}.brep';write_brep(BRepPrimAPI_MakeBox(10,10,10).Shape(),path);paths.append(str(path))
    result=run({'operation':'trim','input_files':paths,'parameters':{'origin':[5,0,0],'normal':[1,0,0]}},tmp_path/'all')
    assert result['status']=='completed' and len(result['bodies'])==2
    assert all(body['topology']['signed_volume']==pytest.approx(500) for body in result['bodies'])


def test_midsurface_worker_accounts_for_every_solid_in_assembly(tmp_path):
    from caelab_prep.reconstruction.cad.operation_worker import run
    from caelab_prep.reconstruction.cad.io import write_brep
    shape=op.compound([BRepPrimAPI_MakeBox(20,10,2).Shape(),BRepPrimAPI_MakeBox(gp_Pnt(50,0,0),20,10,2).Shape()]);source=tmp_path/'two.brep';write_brep(shape,source)
    result=run({'operation':'midsurface','input_files':[str(source)]},tmp_path/'mid')
    assert result['status']=='completed' and len(result['bodies'])==2
    assert result['metadata']['extractions'][0]['source_solid_count']==2
    assert all(body['metadata']['coverage_verified'] is False for body in result['bodies'])
