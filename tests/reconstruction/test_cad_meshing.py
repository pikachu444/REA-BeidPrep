from pathlib import Path
import os
import subprocess
import sys
import threading
import time
import numpy as np
import pytest

from caelab_prep.reconstruction.cad_meshing import mesh_cad
from caelab_prep.reconstruction.adoption import adopt_generated_parts
from caelab_prep.reconstruction.cad_bindings import model_bindings, validate_binding
from caelab_prep.application import PrepSession

sys.path.insert(0,str(Path(__file__).parents[1]))
from test_node_morph import opened_grid


@pytest.fixture
def cad_sources(tmp_path):
    if not os.environ.get('CAELAB_NETGEN_ROOT'):
        pytest.skip('Configure a public Netgen/OCCT runtime for real CAD integration.')
    from caelab_prep.reconstruction.netgen_fill import _runtime
    python,env,_=_runtime()
    code='''from netgen.occ import Box, Compound, Pnt, WorkPlane, Cylinder, Dir
from pathlib import Path
import sys
p=Path(sys.argv[1])
(WorkPlane().Rectangle(20,10).Face()-WorkPlane().MoveTo(10,5).Circle(2).Face()).WriteStep(str(p/'plate.step'))
Compound([Box(Pnt(0,0,0),Pnt(3,2,1)),Box(Pnt(5,0,0),Pnt(7,2,1))]).WriteStep(str(p/'bodies.step'))
WorkPlane().Rectangle(20,10).Face().WriteStep(str(p/'rectangle.step'))
Cylinder(Pnt(0,0,0),Dir(0,0,1),5,10).WriteStep(str(p/'cylinder.step'))
'''
    subprocess.run([python,'-c',code,str(tmp_path)],env=env,check=True,capture_output=True)
    return tmp_path


def test_surface_hole_and_full_face_tags(cad_sources):
    mesh=mesh_cad(cad_sources/'plate.step',size=.8,dimension=2)
    assert set(mesh.face_ids)=={0} and not len(mesh.tetrahedra)
    assert len(mesh.points)>100 and np.all(np.linalg.norm(mesh.points[:,:2]-[10,5],axis=1)>=2-1e-8)
    assert mesh.report['display_only'] is False
    assert abs(mesh.report['mesh_area']/(200-4*np.pi)-1)<.004


def test_multiple_solid_regions_and_positive_volume(cad_sources):
    mesh=mesh_cad(cad_sources/'bodies.step',size=.6,dimension=3)
    assert mesh.report['parameters']['nthreads'] == 1
    assert mesh.report['solid_count']==2 and set(mesh.body_ids)=={0,1}
    assert mesh.report['face_count']==12 and set(mesh.face_ids)==set(range(12))
    assert mesh.report['mesh_volume']==pytest.approx(10,abs=1e-10)
    q=mesh.points[mesh.tetrahedra]
    volumes=np.linalg.det(np.stack((q[:,1]-q[:,0],q[:,2]-q[:,0],q[:,3]-q[:,0]),axis=1))/6
    assert np.all(volumes>0)
    assert sorted(volumes[mesh.body_ids==i].sum() for i in (0,1))==pytest.approx([4,6])
    assert set(mesh.report['cad_bodies'])=={'solid:0','solid:1'}
    assert [len(body['face_ids']) for body in mesh.report['cad_bodies'].values()]==[6,6]
    assert all(len(owners)==1 for owners in mesh.report['cad_face_bodies'])


def test_cancellation_is_not_an_empty_success(cad_sources):
    cancelled=threading.Event();cancelled.set()
    with pytest.raises(InterruptedError):mesh_cad(cad_sources/'plate.step',size=.01,cancel=cancelled)
    with pytest.raises(ValueError):mesh_cad(cad_sources/'plate.step',size=0)


@pytest.mark.parametrize('mode',['quad-dom','quad-only'])
def test_exact_cad_quad_faces_hole_and_boundary_seeds(cad_sources,mode):
    mesh=mesh_cad(cad_sources/'plate.step',size=1,surface_mode=mode,edge_seeds={0:{'n_nodes':11,'bias':1.05}})
    assert len(mesh.quads)>0 and set(np.r_[mesh.face_ids,mesh.quad_face_ids])=={0}
    assert mesh.report['remaining_triangle_count']==len(mesh.triangles)
    segments=mesh.boundary_edges[mesh.boundary_edge_ids==0]
    assert len({tuple(sorted(row)) for row in segments})==10
    assert len(np.unique(segments))==11
    assert np.max(np.abs(mesh.points[:,2]))<1e-10
    assert np.all(np.linalg.norm(mesh.points[:,:2]-[10,5],axis=1)>=2-1e-8)
    assert abs(mesh.report['mesh_area']/(200-4*np.pi)-1)<.01


def test_selected_faces_retain_original_geometry_ids(cad_sources):
    mesh=mesh_cad(cad_sources/'bodies.step',size=.6,face_ids=[7,2],surface_mode='quad-dom')
    assert set(np.r_[mesh.face_ids,mesh.quad_face_ids])=={2,7}
    assert mesh.report['face_count']==12 and mesh.report['selected_face_ids']==[7,2]
    assert mesh.report['cad_face_bodies'][2]==['solid:0']
    assert mesh.report['cad_face_bodies'][7]==['solid:1']
    expected=sum(mesh.report['cad_face_areas'][i] for i in [2,7])
    assert mesh.report['mesh_area']==pytest.approx(expected,rel=1e-8)
    with pytest.raises(RuntimeError,match='outside the selected'):
        mesh_cad(cad_sources/'bodies.step',size=1,face_ids=[7],edge_seeds={0:{'n_nodes':5}})


def test_curved_quad_nodes_remain_on_exact_cylindrical_face(cad_sources):
    mesh=mesh_cad(cad_sources/'cylinder.step',size=.9,surface_mode='quad-dom')
    mantle=int(np.argmax(mesh.report['cad_face_areas']))
    ids=np.unique(np.r_[mesh.triangles[mesh.face_ids==mantle].ravel(),mesh.quads[mesh.quad_face_ids==mantle].ravel()])
    assert len(mesh.quads[mesh.quad_face_ids==mantle])>0
    assert np.linalg.norm(mesh.points[ids,:2],axis=1)==pytest.approx(np.full(len(ids),5.),abs=1e-8)
    assert set(np.r_[mesh.face_ids,mesh.quad_face_ids])=={0,1,2}
    assert abs(mesh.report['mesh_area']/(150*np.pi)-1)<.015


def test_structured_cad_grid_exact_counts_and_shared_boundary(cad_sources):
    # The fixed ten intervals must also meet the original native size minimum.
    mesh=mesh_cad(cad_sources/'rectangle.step',size=2.5,surface_mode='quad-dom',edge_seeds={0:{'n_nodes':11,'bias':1.05}})
    assert mesh.report['face_diagnostics']['0']['structured'],mesh.report['face_diagnostics']
    assert len(mesh.quads)==50 and len(mesh.triangles)==0 and len(mesh.points)==66
    assert mesh.report['mesh_area']==pytest.approx(200,abs=1e-8)
    nodes=np.unique(mesh.quads)
    assert len(nodes)==len(mesh.points)
    assert all(len(np.unique(mesh.boundary_edges[mesh.boundary_edge_ids==edge]))==seed['n_nodes']
               for edge,seed in ((int(key),value) for key,value in mesh.report['effective_edge_seeds'].items()))


def test_structured_incompatible_fixed_count_uses_free_mesh_without_changing_seed(cad_sources):
    mesh=mesh_cad(cad_sources/'rectangle.step',size=1.1,surface_mode='quad-dom',edge_seeds={0:{'n_nodes':11,'bias':1.05}})
    diagnostic=mesh.report['face_diagnostics']['0']
    assert not diagnostic['structured']
    assert 'Opposite side interval totals differ' in diagnostic['structured_reason']
    assert 'Fixed edge counts are retained' in diagnostic['structured_reason']
    segments=mesh.boundary_edges[mesh.boundary_edge_ids==0]
    assert len(segments)==10 and len(np.unique(segments))==11
    assert mesh.report['mesh_area']==pytest.approx(200,abs=1e-8)


def test_local_face_size_controls_structured_counts(cad_sources):
    coarse=mesh_cad(cad_sources/'rectangle.step',size=5,surface_mode='quad-dom')
    fine=mesh_cad(cad_sources/'rectangle.step',size=5,surface_mode='quad-dom',face_sizes={0:1.})
    # The native minimum can raise the nominal 4x2 coarse grid (for example,
    # ceil(20 / 4.999999999999998) is 5). Local sizing must still give the
    # intended 20x10 unit grid without weakening that native lower bound.
    assert 8 <= len(coarse.quads) < len(fine.quads) == 200
    for mesh,target in ((coarse,5.),(fine,1.)):
        assert mesh.report['face_diagnostics']['0']['structured']
        assert len(mesh.triangles)==0
        assert mesh.report['mesh_area']==pytest.approx(200,abs=1e-8)
        assert np.ptp(mesh.points,axis=0)==pytest.approx([20,10,0])
        points=mesh.points[mesh.quads]
        edges=np.linalg.norm(np.roll(points,-1,axis=1)-points,axis=2)
        assert edges.max() <= target+1e-8
        if mesh is fine:
            assert edges==pytest.approx(np.ones_like(edges),abs=1e-8)
        else:
            assert edges.max()>1.


def _linear_thickness_field(source):
    from caelab_prep.reconstruction.cad_meshing import _digest
    return {'schema':1,'state':'current','geometry_sha256':_digest(source),'coordinate_space':'cad','length_unit':'mm',
        'samples':[{'face_id':0,'position':[x,y,0.],'thickness':1+.1*x+.02*y} for x in (0.,10.,20.) for y in (0.,5.,10.)],
        'coverage_verified':False}


def test_fitted_variable_curved_wall_reaches_actual_analysis_mesh():
    import json
    if not os.environ.get('CAELAB_NETGEN_ROOT'):pytest.skip('Configure the public CAD mesher.')
    fixture=Path(__file__).parent/'fixtures'
    field=json.loads((fixture/'variable_thickness.json').read_text())
    for mode in ('tri-only','quad-dom'):
        mesh=mesh_cad(fixture/'variable_thickness.brep',size=2,surface_mode=mode,thickness_field=field)
        mapping=mesh.report['thickness_mapping']
        assert mapping['adoptable'] and mapping['faces']['0']['missing_elements']==0
        values=np.r_[mesh.triangle_thickness,mesh.quad_thickness]
        assert len(values)==len(mesh.triangles)+len(mesh.quads)
        assert values.min()>1.85 and values.max()<5.48 and np.ptp(values)>3.5
        assert mapping['source_coverage_verified'] is False


@pytest.mark.parametrize('mode',['tri-only','quad-dom'])
def test_variable_thickness_is_mapped_on_actual_cad(cad_sources,mode):
    source=cad_sources/'rectangle.step';field=_linear_thickness_field(source)
    mesh=mesh_cad(source,size=2,surface_mode=mode,thickness_field=field)
    assert mesh.report['thickness_mapping']['adoptable']
    assert mesh.report['thickness_mapping']['extrapolation'] is False
    for cells,values in ((mesh.triangles,mesh.triangle_thickness),(mesh.quads,mesh.quad_thickness)):
        centre=mesh.points[cells].mean(axis=1)
        assert values==pytest.approx(1+.1*centre[:,0]+.02*centre[:,1],abs=1e-10)
    assert np.ptp(np.r_[mesh.triangle_thickness,mesh.quad_thickness])>1


def test_thickness_coverage_and_geometry_mismatch_never_filled(cad_sources):
    source=cad_sources/'rectangle.step';field=_linear_thickness_field(source)
    field['samples']=[row for row in field['samples'] if row['position'][0]<=10]
    mesh=mesh_cad(source,size=1,surface_mode='quad-dom',thickness_field=field)
    assert not mesh.report['thickness_mapping']['adoptable']
    assert np.isnan(mesh.quad_thickness).any() and np.isfinite(mesh.quad_thickness).any()
    field['geometry_sha256']='0'*64
    with pytest.raises(ValueError,match='edited geometry'):mesh_cad(source,size=1,thickness_field=field)


def test_exact_constant_thickness_by_face_uses_declared_geometry_values(cad_sources):
    from caelab_prep.reconstruction.cad_meshing import _digest
    source=cad_sources/'bodies.step'
    field={'schema':1,'state':'current','geometry_sha256':_digest(source),'coordinate_space':'cad','length_unit':'mm','samples':[],
        'faces':[{'face_id':face,'value_kind':'constant','thickness':1+.1*face,'value_method':'explicit own-input fixture'} for face in range(12)]}
    mesh=mesh_cad(source,size=1,surface_mode='quad-dom',thickness_field=field)
    assert mesh.report['thickness_mapping']['adoptable']
    assert mesh.triangle_thickness==pytest.approx(1+.1*mesh.face_ids)
    assert mesh.quad_thickness==pytest.approx(1+.1*mesh.quad_face_ids)


@pytest.mark.parametrize('mode',['tri-only','quad-dom'])
@pytest.mark.parametrize('name',['mixed','variable_plate','drafted_rib'])
def test_mixed_and_tapered_support_fields_reach_all_analysis_elements(name,mode):
    if not os.environ.get('CAELAB_NETGEN_ROOT'):
        pytest.skip('Configure a public Netgen/OCCT runtime for real CAD integration.')
    import json
    folder=Path(__file__).parent/'fixtures'/'thickness_fields'
    field=json.loads((folder/(name+'.json')).read_text())
    mesh=mesh_cad(folder/(name+'.brep'),size=2,surface_mode=mode,thickness_field=field)
    assert mesh.report['thickness_mapping']['adoptable'],mesh.report['thickness_mapping']
    assert mesh.report['thickness_mapping']['extrapolation'] is False
    constants={row['face_id']:row['thickness'] for row in field['faces'] if row['value_kind']=='constant'}
    for cells,faces,values in ((mesh.triangles,mesh.face_ids,mesh.triangle_thickness),
                              (mesh.quads,mesh.quad_face_ids,mesh.quad_thickness)):
        assert len(values)==len(cells)
        assert np.isfinite(values).all() and np.all(values>0)
        for face,value in constants.items():
            assert np.all(values[faces==face]==value)
        if not len(cells):continue
        centres=mesh.points[cells].mean(axis=1)
        if name=='variable_plate':
            expected=2*(2+centres[:,0]/40)/(1+np.sqrt(1+(1/40)**2))
            assert values==pytest.approx(expected,abs=2e-10)
        elif name=='drafted_rib':
            mask=faces==2
            expected=(2-.04*(centres[mask,2]-3))/np.sqrt(1+.02**2)
            assert values[mask]==pytest.approx(expected,abs=2e-10)
    actual=set(np.r_[mesh.face_ids,mesh.quad_face_ids].tolist())
    assert actual=={row['face_id'] for row in field['faces']}


@pytest.mark.parametrize('unit',['mm','m'])
def test_native_variable_thickness_adoption_and_remesh(cad_sources,qt_widgets,unit):
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
    window=MainWindow(enable_viewport=False);opened_grid(cad_sources/'model')
    path=cad_sources/'model'/'model'/'morph_0000.rad'
    if unit=='m':path.write_bytes(path.read_bytes().replace(b'                  mm',b'                   m'))
    window.session.open_rad(path);source=cad_sources/'rectangle.step'
    dialog=CadMeshingDialog(window,source=source,enable_preview=False,cad_metadata={'thickness_field':_linear_thickness_field(source)})
    dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData('quad-dom'));dialog.size.setValue(2)
    before=window.session.document.tokens()
    for operation in ('append','replace'):
        dialog.operation.setCurrentIndex(dialog.operation.findData(operation));dialog.start()
        if operation=='replace':
            assert dialog._pending_replacement is not None and dialog.task is None
            dialog.replace_confirm.click()
        deadline=time.monotonic()+30
        while dialog.task is not None and time.monotonic()<deadline:QApplication.processEvents();time.sleep(.01)
        assert dialog.mesh is not None,dialog.status.text()
        expected=dialog.mesh.quad_thickness.copy()*(.001 if unit=='m' else 1)
        result=dialog.adopt();assert result,dialog.status.text()
        part_id=result['parts'][0]['part_id'];actual=[]
        for resource in window.session._deck_resources():
            for card in resource.cards:
                if card.keyword==f'/SHELL/{part_id}':
                    for index in card.data:actual.append(float(resource.lines[index][80:100]))
        assert actual==pytest.approx(expected,rel=1e-10)
        assert not any(c['keyword'].startswith(('/INISHE/THICK','/INISH3/THICK')) for c in window.session.list_cards())
        if operation=='append':adopted=window.session.document.tokens()
    window.session.undo();assert window.session.document.tokens()==adopted
    window.session.undo();assert window.session.document.tokens()==before
    dialog.close();window._allow_close=True;window.close()


def test_native_multibody_ownership_and_remesh_preserve_part_identity(cad_sources,qt_widgets):
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
    window=MainWindow(enable_viewport=False);opened_grid(cad_sources/'model')
    window.session.open_rad(cad_sources/'model'/'model'/'morph_0000.rad')
    dialog=CadMeshingDialog(window,source=cad_sources/'bodies.step',enable_preview=True)
    dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData('quad-dom'));dialog.size.setValue(.8);dialog.start()
    deadline=time.monotonic()+30
    while dialog.task is not None and time.monotonic()<deadline:QApplication.processEvents();time.sleep(.01)
    assert dialog.mesh is not None,dialog.status.text()
    assert dialog.regions.rowCount()==2
    added=dialog.adopt();assert added,dialog.status.text()
    part_ids=[part['part_id'] for part in added['parts']]
    before=window.session.document.tokens()
    assert {b['body_id'] for b in model_bindings(window.session)}=={'solid:0','solid:1'}
    dialog.operation.setCurrentIndex(dialog.operation.findData('replace'));dialog.size.setValue(.5);dialog.start()
    assert dialog._pending_replacement is not None and dialog.task is None
    dialog.replace_confirm.click()
    deadline=time.monotonic()+30
    while dialog.task is not None and time.monotonic()<deadline:QApplication.processEvents();time.sleep(.01)
    assert dialog.mesh is not None,dialog.status.text()
    assert [dialog.regions.cellWidget(row,4).currentData() for row in range(2)]==part_ids
    replaced=dialog.adopt();assert replaced,dialog.status.text()
    assert [part['part_id'] for part in replaced['parts']]==part_ids
    assert len(model_bindings(window.session))==2
    assert sum(len(part['element_ids']) for part in replaced['parts'])>sum(len(part['element_ids']) for part in added['parts'])
    window.session.undo();assert window.session.document.tokens()==before
    dialog.close();window._allow_close=True;window.close()


def test_native_assigned_cad_parts_reuse_exact_properties_and_recipe(cad_sources,qt_widgets):
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
    from caelab_prep.reconstruction.cad.archive import store_worker_result,materialize,load_document
    window=MainWindow(enable_viewport=False)
    window.session.new_document('CAD groups',{'mass':'kg','length':'mm','time':'s'})
    material=window.session.create_material('Steel',7.8e-6,210000,.3)['card_id']
    # Own two-solid source and explicit constant shell property groups exercise
    # face routing here; midsurface extraction has its separate OCCT tests.
    body={'uid':'own-groups','name':'Own CAD groups','brep':'bodies.step','topology':{'face_count':12},
        'metadata':{'units':'mm','face_properties':[{'index':face,'thickness':1 if face<6 else 2} for face in range(12)]}}
    store_worker_result(window.session,{'status':'completed','adoptable':True,'operation':'midsurface','bodies':[body]},cad_sources)
    current,path=materialize(window.session,cad_sources/'materialized','own-groups')[0]
    part_ids=sorted(set(current['metadata']['face_part_ids'].values()))
    properties={card['id']:window.session.card_text(card['id']) for card in window.session.list_cards() if card['keyword'].startswith('/PROP/')}
    dialog=CadMeshingDialog(window,source=path,cad_metadata=current['metadata'],cad_uid=current['uid'],enable_preview=True)
    assert dialog.operation.currentData()=='fill' and not dialog.grouping.isEnabled()
    dialog.surface_mode.setCurrentIndex(dialog.surface_mode.findData('quad-dom'));dialog.size.setValue(.8);dialog.start()
    deadline=time.monotonic()+30
    while dialog.task is not None and time.monotonic()<deadline:QApplication.processEvents();time.sleep(.01)
    assert dialog.mesh is not None,dialog.status.text()
    assert dialog.regions.rowCount()==2
    for row in range(2):
        mat=dialog.regions.cellWidget(row,2);assert mat.currentData() is None
        mat.setCurrentIndex(mat.findData(material));assert not dialog.regions.cellWidget(row,3).isEnabled()
    before=window.session.document.tokens();result=dialog.adopt();assert result,dialog.status.text()
    assert sorted(part['part_id'] for part in result['parts'])==part_ids
    assert len([card for card in window.session.list_cards() if card['keyword'].startswith('/PART/')])==2
    assert {card['id']:window.session.card_text(card['id']) for card in window.session.list_cards() if card['keyword'].startswith('/PROP/')}==properties
    assert all(value['material_id'] for value in load_document(window.session)['data']['parts'].values())
    after=window.session.document.tokens();window.session.undo();assert window.session.document.tokens()==before
    window.session.redo();assert window.session.document.tokens()==after
    project=cad_sources/'cad-filled.caeprep';window.session.save_project(project);window.session.open_project(project)
    restored=CadMeshingDialog(window,enable_preview=False);restored.recipes.setCurrentIndex(1)
    assert restored.cad_uid==current['uid'] and restored.operation.currentData()=='fill'
    restored.start();assert restored._pending_replacement is not None and restored.task is None
    restored.replace_confirm.click();deadline=time.monotonic()+30
    while restored.task is not None and time.monotonic()<deadline:QApplication.processEvents();time.sleep(.01)
    assert restored.mesh is not None,restored.status.text()
    replaced=restored.adopt();assert replaced,restored.status.text()
    assert sorted(part['part_id'] for part in replaced['parts'])==part_ids
    dialog.close();restored.close();window._allow_close=True;window.close()


def test_region_adoption_shares_nodes_and_preserves_binding_on_roundtrip(tmp_path):
    session=opened_grid(tmp_path);before=session.document.tokens();cards={c['keyword']:c['id'] for c in session.list_cards()}
    source=tmp_path/'source.brep';source.write_text('own geometry fixture')
    from caelab_prep.reconstruction.cad_meshing import _digest
    binding={'body_id':'surface','shape_path':str(source),'shape_sha256':_digest(source),'face_ids':[0]}
    parts=[{'blocks':{'triangle':[cell]},'material_id':cards['/MAT/LAW1/41'],'property_id':cards['/PROP/SHELL/21'],
            'cad_binding':dict(binding,face_ids=[i])} for i,cell in enumerate([[0,1,2],[0,2,3]])]
    events=[];session.subscribe(events.append)
    result=adopt_generated_parts(session,[(0,0,5),(1,0,5),(1,1,5),(0,1,5)],parts,length_unit='mm')
    assert len(events)==1 and len(result['node_ids'])==4
    bindings=model_bindings(session,check_files=True);assert len(bindings)==2
    cells=[c for c in session.mesh_view()['cells'] if c['part_id'] in {p['part_id'] for p in result['parts']}]
    assert len(set(cells[0]['nodes'])&set(cells[1]['nodes']))==2
    after=session.document.tokens();session.undo();assert session.document.tokens()==before and model_bindings(session)==[]
    session.redo();assert session.document.tokens()==after
    project=tmp_path/'cad.caeprep';session.save_project(project)
    reopened=PrepSession();reopened.open_project(project);assert len(model_bindings(reopened,check_files=True))==2
    target=tmp_path/'native'/'cad_0000.rad';reopened.export_rad(target)
    reread=PrepSession();reread.open_rad(target);assert len(model_bindings(reread,check_files=True))==2
    source.write_text('changed')
    with pytest.raises(ValueError,match='changed'):model_bindings(reread,check_files=True)
    source.unlink()
    tokens=reopened.document.tokens()
    recovered=model_bindings(reopened,check_files=True)
    assert len(recovered)==2
    assert Path(recovered[0]['shape_path']).read_bytes()==b'own geometry fixture'
    assert reopened.document.tokens()==tokens


@pytest.mark.parametrize('model_unit', ['mm','m'])
def test_native_cad_mesh_dialog_generate_adopt_undo(cad_sources,qt_widgets,model_unit):
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
    window=MainWindow(enable_viewport=False);session=opened_grid(cad_sources/'model')
    path=cad_sources/'model'/'model'/'morph_0000.rad'
    if model_unit=='m':path.write_bytes(path.read_bytes().replace(b'                  mm',b'                   m'))
    window.session.open_rad(path)
    dialog=CadMeshingDialog(window,source=cad_sources/'plate.step',enable_preview=True)
    before=window.session.document.tokens();dialog.size.setValue(1);dialog.start()
    deadline=time.monotonic()+30
    while dialog.task is not None and time.monotonic()<deadline:
        QApplication.processEvents();time.sleep(.01)
    assert dialog.mesh is not None,dialog.status.text()
    assert dialog.viewport._grid.GetNumberOfCells()==len(dialog.mesh.triangles)
    source=cad_sources/'plate.step';raw=source.read_bytes();source.write_bytes(raw+b'\nchanged')
    assert dialog.adopt() is None and 'changed' in dialog.status.text()
    assert window.session.document.tokens()==before
    source.write_bytes(raw)
    expected=dialog.mesh.points.copy()*(.001 if model_unit=='m' else 1)
    result=dialog.adopt();assert result,dialog.status.text()
    bindings=model_bindings(window.session,check_files=True)
    assert len(bindings)==1 and bindings[0]['length_unit']=='mm'
    view=window.session.mesh_view();points=dict(zip(view['node_ids'],view['points']))
    np.testing.assert_allclose([points[i] for i in result['node_ids']],expected,rtol=1e-8,atol=1e-10)
    window.session.undo();assert window.session.document.tokens()==before
    dialog.close();dialog.deleteLater()


def test_native_quad_recipe_roundtrip_and_actual_viewport(cad_sources,qt_widgets):
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_cad_mesh import CadMeshingDialog
    from caelab_prep.application.feature_archives import load_feature
    window=MainWindow(enable_viewport=False);session=opened_grid(cad_sources/'model')
    window.session.open_rad(cad_sources/'model'/'model'/'morph_0000.rad')
    dialog=CadMeshingDialog(window,source=cad_sources/'rectangle.step',enable_preview=True)
    dialog.surface_mode.setCurrentIndex(1);dialog.faces.setText('0');dialog.seeds.setText('0:11:1.05')
    dialog.grouping.setCurrentIndex(dialog.grouping.findData('face'));dialog.size.setValue(1.1);dialog.start()
    deadline=time.monotonic()+30
    while dialog.task is not None and time.monotonic()<deadline:QApplication.processEvents();time.sleep(.01)
    assert dialog.mesh is not None,dialog.status.text()
    assert len(dialog.mesh.quads)>0
    assert dialog.viewport._grid.GetNumberOfCells()==len(dialog.mesh.triangles)+len(dialog.mesh.quads)
    result=dialog.adopt();assert result,dialog.status.text()
    archive=load_feature(window.session,'cad-mesh-sources')
    assert len(archive['data']['recipes'])==1
    path=cad_sources/'recipe.caeprep';window.session.save_project(path);window.session.open_project(path)
    restored=CadMeshingDialog(window,enable_preview=False);restored.recipes.setCurrentIndex(1)
    options=restored._options()
    assert options['size']==1.1 and options['surface_mode']=='quad-dom'
    assert options['face_ids']==[0] and options['edge_seeds']=={0:{'n_nodes':11,'bias':1.05}}
    assert restored.grouping.currentData()=='face'
    dialog.close();restored.close();window.close()
