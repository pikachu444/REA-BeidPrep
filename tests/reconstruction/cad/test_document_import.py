from dataclasses import replace
import pytest
pytest.importorskip('OCC.Core.BRepPrimAPI',reason='pythonocc-core CAD runtime required')
from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox
from caelab_prep.reconstruction.cad.document import CadBody,CadDocument
from caelab_prep.reconstruction.cad.importer import import_many,export_bodies
from caelab_prep.reconstruction.cad.operations import topology_report
from caelab_prep.reconstruction.cad.io import write_brep
from caelab_prep.reconstruction.cad.preview import write_preview
from caelab_prep.reconstruction.cad.holes import fingerprint
from caelab_prep.reconstruction.cad import extract_midsurface


def test_property_edit_readonly_uid_promote_reuse_and_undo():
    shape=BRepPrimAPI_MakeBox(20,10,2).Shape();doc=CadDocument([CadBody('a','Plate',shape)])
    with pytest.raises(ValueError,match='read-only'):doc.update_properties('a',uid='b')
    doc.update_properties('a',color=(1,0,0),name='Red',visible=False)
    assert doc.bodies['a'].name=='Red';assert doc.undo();assert doc.bodies['a'].name=='Plate';assert doc.redo()
    part=doc.promote('a');assert doc.promote('a')==part and len(doc.parts)==1
    assert doc.undo() and not doc.parts and doc.bodies['a'].part_id is None
    assert CadBody.from_metadata(shape,doc.bodies['a'].to_metadata()).to_metadata()==doc.bodies['a'].to_metadata()


@pytest.mark.parametrize('mode',['new','replace'])
def test_midsurface_body_parts_shell_properties_subset_one_undo(mode):
    shape=BRepPrimAPI_MakeBox(20,10,2).Shape();doc=CadDocument([CadBody('a','Plate',shape)])
    result=extract_midsurface(shape);body=doc.apply_midsurface('a',result,mode=mode,thickness_step=.1)
    assert len(doc.bodies)==(2 if mode=='new' else 1)
    assert len(doc.parts)==len(doc.properties)==len(doc.subsets)==1
    prop=next(iter(doc.properties.values()));assert prop['thickness']==2 and prop['material_id'] is None
    assert body.metadata['thickness_groups_locked'] and not body.metadata['coverage_verified']
    if mode=='new':assert doc.bodies['a'].opacity==.15
    assert doc.undo() and list(doc.bodies)==['a'] and not doc.parts and not doc.properties and not doc.subsets
    assert doc.bodies['a'].shape.IsSame(shape) and doc.bodies['a'].opacity==1
    assert doc.redo() and len(doc.parts)==1


def test_xcaf_export_import_names_colors_and_partial_failure(tmp_path):
    shape=BRepPrimAPI_MakeBox(10,20,30).Shape();body=CadBody('a','Named red body',shape,(.9,.1,.2),metadata={'face_colors':[[0,1,0]]+[None]*5})
    target=tmp_path/'named.step';export_bodies([body],target)
    result=import_many([target,tmp_path/'missing.step'])
    assert len(result.bodies)==1 and len(result.failures)==1
    loaded=result.bodies[0];assert loaded.name=='Named red body'
    assert loaded.color==pytest.approx(body.color)
    assert loaded.metadata['face_colors'][0]==pytest.approx([0,1,0])
    assert loaded.metadata['topology']['signed_volume']==pytest.approx(6000)
    assert loaded.metadata['units']=='mm'
    assert import_many([target],sewing=True).bodies[0].provenance=='healed'


def test_multi_brep_import_imprint_and_stable_uid(tmp_path):
    from OCC.Core.gp import gp_Pnt
    sources=[tmp_path/'a.brep',tmp_path/'b.brep']
    for source,x in zip(sources,[0,10]):write_brep(BRepPrimAPI_MakeBox(gp_Pnt(x,0,0),10,10,10).Shape(),source)
    first=import_many(sources,general_fuse=True);second=import_many(sources,general_fuse=True)
    assert [body.uid for body in first.bodies]==[body.uid for body in second.bodies]
    assert topology_report(first.combined_shape)['face_count']==11
    assert topology_report(first.combined_shape)['solid_count']==2


def test_display_quality_does_not_change_exact_geometry(tmp_path):
    from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeSphere
    shape=BRepPrimAPI_MakeSphere(10).Shape();before=fingerprint(shape);counts=[]
    for label,value in [('Fast',.5),('Balanced',.2),('Fine',.05)]:
        report=write_preview(shape,tmp_path/(label+'.npz'),linear_deflection=value)
        assert report['display_only'] and report['linear_deflection']==value
        counts.append(report['triangle_count']);assert fingerprint(shape)==before
    assert counts==sorted(counts) and counts[-1]>counts[0]


def test_xcaf_repeated_assembly_instances_keep_names_and_transforms(tmp_path):
    from OCC.Core.TDocStd import TDocStd_Document
    from OCC.Core.XCAFDoc import XCAFDoc_DocumentTool
    from OCC.Core.TDataStd import TDataStd_Name
    from OCC.Core.STEPCAFControl import STEPCAFControl_Writer
    from OCC.Core.STEPControl import STEPControl_AsIs
    from OCC.Core.TopLoc import TopLoc_Location
    from OCC.Core.gp import gp_Trsf,gp_Vec
    doc=TDocStd_Document('assembly');tool=XCAFDoc_DocumentTool.ShapeTool(doc.Main());definition=tool.AddShape(BRepPrimAPI_MakeBox(10,20,30).Shape(),False);TDataStd_Name.Set(definition,'Bolt definition');assembly=tool.NewShape();TDataStd_Name.Set(assembly,'Pair')
    for index,x in enumerate((100,200)):
        trsf=gp_Trsf();trsf.SetTranslation(gp_Vec(x,0,0));instance=tool.AddComponent(assembly,definition,TopLoc_Location(trsf));TDataStd_Name.Set(instance,f'Instance {index}')
    tool.UpdateAssemblies();writer=STEPCAFControl_Writer();writer.Transfer(doc,STEPControl_AsIs);path=tmp_path/'assembly.step';writer.Write(str(path))
    result=import_many([path]);assert not result.failures and len(result.bodies)==2
    assert {body.name for body in result.bodies}=={'Instance 0','Instance 1'}
    assert sorted(round(body.metadata['topology']['bounds'][0]) for body in result.bodies)==[100,200]
    assert all(body.metadata['assembly_path'] for body in result.bodies)


def test_step_inch_units_normalize_to_mm(tmp_path):
    from OCC.Core.Interface import Interface_Static
    from OCC.Core.STEPControl import STEPControl_Writer,STEPControl_AsIs
    STEPControl_Writer();prior=Interface_Static.CVal('write.step.unit');Interface_Static.SetCVal('write.step.unit','INCH');writer=STEPControl_Writer()
    try:
        writer.Transfer(BRepPrimAPI_MakeBox(25.4,50.8,76.2).Shape(),STEPControl_AsIs);path=tmp_path/'inch.step';writer.Write(str(path))
    finally:Interface_Static.SetCVal('write.step.unit',prior or 'MM')
    result=import_many([path]);assert not result.failures
    assert result.bodies[0].metadata['units']=='mm'
    assert result.bodies[0].metadata['topology']['signed_volume']==pytest.approx(25.4*50.8*76.2)


def test_brep_declared_unit_normalizes_before_cross_body_geometry(tmp_path):
    source=tmp_path/'meter.brep';write_brep(BRepPrimAPI_MakeBox(.01,.02,.03).Shape(),source)
    result=import_many([source],brep_unit='m');body=result.bodies[0]
    assert body.metadata['units']=='mm' and body.metadata['source_units']=='m'
    assert body.metadata['topology']['signed_volume']==pytest.approx(6000)


def test_iges_roundtrip_exact_geometry(tmp_path):
    body=CadBody('a','IGES body',BRepPrimAPI_MakeBox(10,20,30).Shape(),(.3,.5,.7));path=tmp_path/'body.iges'
    export_bodies([body],path);result=import_many([path],sewing=True)
    assert not result.failures and len(result.bodies)==1
    assert result.bodies[0].metadata['topology']['signed_volume']==pytest.approx(6000)
