from pathlib import Path
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.radioss.modeling import material_block, shell_block, solid_block
from caelab_prep.reconstruction.equivalence import EquivalenceEdit


def model(tmp_path,*,quad=False,separate_part=False):
    path=tmp_path/'equivalence_0000.rad'
    text='/BEGIN\nEquivalence fixture\n      2026         0\n'+f"{'Mg':>20}{'mm':>20}{'s':>20}\n"*2
    text+=material_block(1,'Elastic',7.8e-9,210000.,.3)+shell_block(1,'Shell',1.)
    text+='/PART/1\nFirst\n'+f'{1:10}{1:10}{0:10}\n'
    if separate_part:text+='/PART/2\nSecond\n'+f'{1:10}{1:10}{0:10}\n'
    points={1:(0.,0.,0.),2:(1.,0.,0.),3:(0.,1.,0.),4:(.005,0.,0.),5:(-1.,0.,0.),6:(0.,-1.,0.)}
    text+='/NODE\n'+''.join(f'{n:10}'+''.join(f'{x:20.12g}' for x in p)+'\n' for n,p in points.items())
    if quad:text+='/SHELL/1\n'+''.join(f'{i:10}' for i in (11,1,4,2,3))+'\n'
    else:
        text+='/SH3N/1\n'+''.join(f'{i:10}' for i in (11,1,2,3))+'\n'
        text+=f'/SH3N/{2 if separate_part else 1}\n'+''.join(f'{i:10}' for i in (12,4,5,6))+'\n'
    text+='/GRNOD/NODE/7\nMerged support\n'+''.join(f'{i:10}' for i in (4,1,2))+'\n/END\n'
    path.write_text(text);session=PrepSession();session.open_rad(path)
    return session,path


def test_actual_native_equivalence_preview_commit_undo_save_export(tmp_path):
    session,source=model(tmp_path);source_bytes=source.read_bytes();revision=session.document.revision
    original={r.id:r.render() for r in session._deck_resources()}
    service=EquivalenceEdit(session);candidate=service.prepare([1],tolerance=.01)
    assert candidate.remap=={4:1} and candidate.admissible and not candidate.blocked
    assert session.document.revision==revision
    assert {r.id:r.render() for r in session._deck_resources()}==original
    answer=service.commit(candidate)
    assert answer['merged_nodes']==1 and session.document.revision==revision+1
    assert 4 not in session.mesh_view()['node_ids']
    group=next(c for c in session.list_cards() if c['keyword']=='/GRNOD/NODE/7')
    group_text=session.card_text(group['id'])
    assert [int(v) for v in group_text.splitlines()[2].split()]==[1,2]
    final={r.id:r.render() for r in session._deck_resources()}
    session.undo();assert {r.id:r.render() for r in session._deck_resources()}==original
    session.redo();assert {r.id:r.render() for r in session._deck_resources()}==final
    work=tmp_path/'edited.caeprep';session.save_project(work)
    reopened=PrepSession();reopened.open_project(work)
    assert reopened.mesh_view()['points']==session.mesh_view()['points']
    exported=tmp_path/'out'/'edited_0000.rad';session.export_rad(exported)
    check=PrepSession();check.open_rad(exported)
    assert 4 not in check.mesh_view()['node_ids']
    assert source.read_bytes()==source_bytes


def test_quad_reduces_to_native_repeated_last_node_without_new_id(tmp_path):
    session,_=model(tmp_path,quad=True)
    edit=EquivalenceEdit(session);candidate=edit.prepare([1],tolerance=.01)
    assert candidate.cells[11]==(1,2,3,3)
    edit.commit(candidate)
    card=next(c for c in session.list_cards() if c['keyword']=='/SHELL/1')
    assert [int(x) for x in session.card_text(card['id']).splitlines()[1].split()]==[11,1,2,3,3]


def test_scope_empty_and_unchecked_part_do_not_merge(tmp_path):
    session,_=model(tmp_path,separate_part=True)
    edit=EquivalenceEdit(session)
    with pytest.raises(PrepError,match='empty scope'):edit.prepare([],tolerance=.01)
    assert not edit.prepare([1],tolerance=.01).remap
    assert edit.prepare([1,2],tolerance=.01).remap=={4:1}


def test_stale_candidate_rejected_after_model_edit(tmp_path):
    session,_=model(tmp_path)
    edit=EquivalenceEdit(session);candidate=edit.prepare([1],tolerance=.01)
    session.create_node_group('Unrelated edit',[2])
    with pytest.raises(PrepError):edit.commit(candidate)
    assert 4 in session.mesh_view()['node_ids']


@pytest.mark.parametrize('midpoint',[False,True])
def test_manual_merge_keeps_target_id_not_lowest_id(tmp_path,midpoint):
    session,_=model(tmp_path)
    edit=EquivalenceEdit(session);candidate=edit.prepare_drag_merge(1,4,midpoint=midpoint)
    assert candidate.remap=={1:4}
    assert candidate.positions[4]==pytest.approx((.0025 if midpoint else .005,0.,0.))
    edit.commit(candidate)
    assert 1 not in session.mesh_view()['node_ids'] and 4 in session.mesh_view()['node_ids']


def test_midpoint_uses_two_original_positions_after_drag(tmp_path):
    session,_=model(tmp_path)
    candidate=EquivalenceEdit(session).prepare_drag_merge(1,4,midpoint=True,release_position=(.0045,0.,0.))
    assert candidate.positions[4]==pytest.approx((.0025,0.,0.))


def solid_model(tmp_path,family='TETRA4'):
    path=tmp_path/'solid_0000.rad'
    text='/BEGIN\nSolid equivalence\n      2026         0\n'+f"{'Mg':>20}{'mm':>20}{'s':>20}\n"*2
    text+=material_block(1,'Elastic',7.8e-9,210000.,.3)+solid_block(1,'Solid')
    text+='/PART/1\nSolid part\n'+f'{1:10}{1:10}{0:10}\n'
    points={1:(0.,0.,0.),2:(1.,0.,0.),3:(0.,1.,0.),4:(0.,0.,1.),5:(.005,0.,0.),6:(-1.,0.,0.),7:(0.,-1.,0.),8:(0.,0.,-1.)}
    text+='/NODE\n'+''.join(f'{n:10}'+''.join(f'{x:20.12g}' for x in p)+'\n' for n,p in points.items())
    text+=f'/{family}/1\n'+''.join(f'{i:10}' for i in (11,1,2,3,4))+'\n'+''.join(f'{i:10}' for i in (12,5,6,8,7))+'\n'
    text+='/GRNOD/NODE/7\nSolid support\n'+''.join(f'{i:10}' for i in (5,1,2))+'\n/END\n'
    path.write_text(text);session=PrepSession();session.open_rad(path);return session,path


def test_native_tetra_equivalence_rewrites_connectivity_group_and_undo(tmp_path):
    session,path=solid_model(tmp_path);before=path.read_bytes()
    edit=EquivalenceEdit(session);candidate=edit.prepare([1],tolerance=.01)
    assert candidate.remap=={5:1} and candidate.admissible,candidate.blocked
    assert len(candidate.other_cells)==2
    edit.commit(candidate)
    assert 5 not in session.mesh_view()['node_ids']
    assert tuple(next(c for c in session.mesh_view()['cells'] if c['id']==12)['nodes'])==(1,6,8,7)
    session.undo();assert 5 in session.mesh_view()['node_ids']
    assert path.read_bytes()==before


def test_solid_collapse_is_visible_blocker_not_deleted_silently(tmp_path):
    session,_=solid_model(tmp_path);edit=EquivalenceEdit(session)
    candidate=edit.prepare_drag_merge(1,2,max_distance=2.)
    assert candidate.blocked and not candidate.admissible
    revision=session.document.revision
    with pytest.raises(PrepError):edit.commit(candidate)
    assert session.document.revision==revision and len(session.mesh_view()['cells'])==2


@pytest.mark.parametrize('kind,prop', [('TRUSS',{'type':2,'area':.2}),('BEAM',{'type':3,'area':.2,'iyy':.01,'izz':.01,'ixx':.02}),('SPRING',{'type':4,'mass':1e-6,'k':100.})])
def test_native_collapsed_line_removed_with_membership_and_one_undo(tmp_path,kind,prop):
    from caelab_prep.reconstruction.connectors.service import line_plan,adopt_plan
    from caelab_prep.reconstruction.adoption import append_generated_cards
    session,_=model(tmp_path)
    material=next(c['id'] for c in session.list_cards() if c['keyword']=='/MAT/LAW1/1')
    line=line_plan(session,1,4,kind=kind,new_property=prop,material_id=material if kind!='SPRING' else None)
    adopt_plan(session,line);eid=line.metadata['element_ids'][0];pid=line.metadata['part_id']
    if kind=='BEAM':
        family='GRBEAM/BEAM'
        append_generated_cards(session,[f'/{family}/19\nLine member\n{eid:10}\n'],label='Fixture membership')
    before=session.document.revision
    edit=EquivalenceEdit(session);candidate=edit.prepare([1,pid],tolerance=.01)
    assert eid in candidate.removed_elements and candidate.admissible,candidate.blocked
    edit.commit(candidate)
    assert all(c['id']!=eid for c in session.mesh_view()['cells'])
    assert session.document.revision==before+1
    if kind=='BEAM':
        card=next(c for c in session.list_cards() if c['keyword']==f'/{family}/19')
        assert session.card_text(card['id']).splitlines()[1]=='Line member'
        assert all(not row.strip() for row in session.card_text(card['id']).splitlines()[2:])
    session.undo();assert any(c['id']==eid for c in session.mesh_view()['cells']) and 4 in session.mesh_view()['node_ids']


def test_selected_part_shared_nodes_update_every_incident_part(tmp_path):
    from caelab_prep.reconstruction.adoption import append_generated_cards
    session,_=model(tmp_path,quad=True,separate_part=True)
    append_generated_cards(session,['/SH3N/2\n'+''.join(f'{n:10}' for n in (12,4,5,6))+'\n'],label='Shared-node fixture')
    edit=EquivalenceEdit(session)
    protected=edit.prepare([1],tolerance=.01,protect_unchecked=True)
    assert protected.excluded_nodes==(4,) and not protected.remap
    candidate=edit.prepare([1],tolerance=.01)
    assert candidate.remap=={4:1} and not candidate.excluded_nodes and candidate.admissible
    before=session.document.revision
    edit.commit(candidate)
    second=next(c for c in session.mesh_view()['cells'] if c['part_id']==2)
    assert tuple(second['nodes'])==(1,5,6) and session.document.revision==before+1
    session.undo();assert tuple(next(c for c in session.mesh_view()['cells'] if c['part_id']==2)['nodes'])==(4,5,6)


def test_short_edge_stage_includes_native_line_connectivity(tmp_path):
    from caelab_prep.reconstruction.connectors.service import line_plan,adopt_plan
    session,_=model(tmp_path)
    material=next(c['id'] for c in session.list_cards() if c['keyword']=='/MAT/LAW1/1')
    line=line_plan(session,1,4,kind='BEAM',new_property={'type':3,'area':.2,'iyy':.01,'izz':.01,'ixx':.02},material_id=material)
    adopt_plan(session,line)
    edit=EquivalenceEdit(session);candidate=edit.prepare([1,line.metadata['part_id']],tolerance=.001,short_threshold=.01)
    assert not candidate.decision.clusters and candidate.decision.collapsed==((1,4),)
    assert candidate.admissible,candidate.blocked
    edit.commit(candidate)
    assert all(c['id']!=line.metadata['element_ids'][0] for c in session.mesh_view()['cells'])
    session.undo();assert 4 in session.mesh_view()['node_ids']


def test_equal_numeric_surface_ids_rewrite_only_own_family_group(tmp_path):
    from caelab_prep.reconstruction.adoption import append_generated_cards
    session,path=model(tmp_path)
    text=path.read_text().replace(''.join(f'{i:10}' for i in (11,1,2,3)),''.join(f'{i:10}' for i in (11,1,4,3)))
    path.write_text(text);session=PrepSession();session.open_rad(path)
    append_generated_cards(session,[
        '/SHELL/1\n'+''.join(f'{n:10}' for n in (11,2,3,5,6))+'\n',
        '/GRSHEL/SHEL/20\nKeep quad\n'+f'{11:10}\n',
        '/GRSH3N/SH3N/21\nRetire triangle\n'+f'{11:10}\n',
    ],label='Cross-family ID fixture')
    edit=EquivalenceEdit(session);candidate=edit.prepare([1],tolerance=.01)
    assert candidate.admissible,candidate.blocked
    edit.commit(candidate)
    cells=session.mesh_view()['cells']
    assert any(c['id']==11 and c['formulation']=='SHELL' for c in cells)
    assert not any(c['id']==11 and c['formulation']=='SH3N' for c in cells)
    keep=next(c for c in session.list_cards() if c['keyword']=='/GRSHEL/SHEL/20')
    gone=next(c for c in session.list_cards() if c['keyword']=='/GRSH3N/SH3N/21')
    assert session.card_text(keep['id']).splitlines()[2].strip()=='11'
    assert not session.card_text(gone['id']).splitlines()[2].strip()
    session.undo();assert sum(c['id']==11 for c in session.mesh_view()['cells'])==2


def test_surface_segment_rows_rewrite_or_retire_and_preserve_card(tmp_path):
    from caelab_prep.reconstruction.adoption import append_generated_cards
    session,_=model(tmp_path)
    text='/SURF/SEG/31\nContact face\n# retained before rows\n'
    text+=''.join(f'{n:10}' for n in (101,1,4,2,3))+'\n'
    text+=''.join(f'{n:10}' for n in (102,1,4,2,2))+'\n# retained after rows\n'
    append_generated_cards(session,[text],label='Surface fixture')
    edit=EquivalenceEdit(session);candidate=edit.prepare([1],tolerance=.01)
    assert candidate.admissible,candidate.blocked
    edit.commit(candidate)
    card=next(c for c in session.list_cards() if c['keyword']=='/SURF/SEG/31')
    actual=session.card_text(card['id'])
    data=[line for line in actual.splitlines()[2:] if line.strip() and not line.startswith('#')]
    assert len(data)==1 and [int(x) for x in data[0].split()]==[101,1,1,2,3]
    assert '# retained before rows' in actual and '# retained after rows' in actual
    session.undo();assert session.card_text(card['id'])==text


def test_scalar_node_definition_reports_duplicate_without_deleting_it(tmp_path):
    from caelab_prep.reconstruction.adoption import append_generated_cards
    session,_=model(tmp_path)
    append_generated_cards(session,['/SKEW/MOV/31\nMoving coordinates\n'+''.join(f'{n:10}' for n in (1,4,2,1))+'\n'],label='Scalar node fixture')
    edit=EquivalenceEdit(session);candidate=edit.prepare([1],tolerance=.01)
    assert candidate.admissible,candidate.blocked
    assert any('/SKEW/MOV/31' in note and 'equal node references' in note for note in candidate.diagnostics)
    edit.commit(candidate)
    card=next(c for c in session.list_cards() if c['keyword']=='/SKEW/MOV/31')
    assert [int(x) for x in session.card_text(card['id']).splitlines()[2].split()]==[1,1,2,1]
    session.undo();assert [int(x) for x in session.card_text(card['id']).splitlines()[2].split()]==[1,4,2,1]


def test_all_native_beam_rows_receive_typed_node_rewrite(tmp_path):
    from caelab_prep.reconstruction.connectors.service import line_plan,adopt_plan
    from caelab_prep.reconstruction.adoption import append_generated_cards
    session,_=model(tmp_path)
    material=next(c['id'] for c in session.list_cards() if c['keyword']=='/MAT/LAW1/1')
    line=line_plan(session,2,3,kind='BEAM',new_property={'type':3,'area':.2,'iyy':.01,'izz':.01,'ixx':.02},material_id=material)
    adopt_plan(session,line);pid=line.metadata['part_id']
    text=f'/BEAM/{pid}\n'+''.join(f'{n:10}' for n in (101,2,3,0))+'\n# between elements\n'+''.join(f'{n:10}' for n in (102,4,5,0))+'\n'
    append_generated_cards(session,[text],label='Multiple beam rows')
    edit=EquivalenceEdit(session);candidate=edit.prepare([1,pid],tolerance=.01)
    assert candidate.admissible,candidate.blocked
    edit.commit(candidate)
    second=next(c for c in session.mesh_view()['cells'] if c['id']==102)
    assert tuple(second['nodes'])==(1,5)
    card=next(c for c in session.list_cards() if c['id']==second['card_id'])
    assert '# between elements' in session.card_text(card['id'])
    # A second preparation sees the complete EOF element array too.
    assert not EquivalenceEdit(session).prepare([1,pid],tolerance=.0001).remap
    session.undo();assert tuple(next(c for c in session.mesh_view()['cells'] if c['id']==102)['nodes'])==(4,5)


def particle_model(tmp_path,version=2026,overrides=False):
    from caelab_prep.reconstruction.sph.model import make_cloud
    from caelab_prep.reconstruction.sph.units import Units
    from caelab_prep.reconstruction.sph.export import build_cards
    cloud=make_cloud([[.005,0,0],[0,0,0]],.01,'cubic',Units())
    ids={'PART':1,'PROP':1,'MAT':1,'NODE':[4,1]}
    cards=build_cards(cloud,ids,version=version)
    if overrides:
        cards=[('/SPHCEL/1\n'+f'{4:10}{1:10}{.125:20.12g}\n# between particle rows\n'+f'{1:10}{2:10}{.375:20.12g}\n') if c.startswith('/SPHCEL/') else c for c in cards]
    text='/BEGIN\nParticle reference fixture\n'+f'{version:10}{0:10}\n'+f"{'kg':>20}{'mm':>20}{'ms':>20}\n"*2
    text+=''.join(cards)+'/TH/SPHCEL/8\nParticle history\nDEF       \n'+f'{4:10}{"":10}first\n'+f'{1:10}{"":10}second\n/END\n'
    path=tmp_path/'particles_0000.rad';path.write_text(text)
    session=PrepSession();session.open_rad(path)
    return session,path


@pytest.mark.parametrize('version,overrides',[(2022,False),(2026,False),(2026,True)])
def test_particle_reference_merge_preserves_duplicate_rows_and_payload(tmp_path,version,overrides):
    session,source=particle_model(tmp_path,version,overrides)
    original={r.id:r.render() for r in session._deck_resources()};source_bytes=source.read_bytes()
    particle=next(c for c in session.list_cards() if c['keyword']=='/SPHCEL/1')
    before=session.card_text(particle['id']);revision=session.document.revision
    edit=EquivalenceEdit(session);candidate=edit.prepare([1],tolerance=.01)
    assert candidate.admissible,candidate.blocked
    assert candidate.remap=={4:1}
    assert [c['id'] for c in candidate.other_cells]==[1,1]
    assert any('2 particle rows remain at node 1' in s for s in candidate.diagnostics)
    edit.commit(candidate)
    assert session.document.revision==revision+1
    after=session.card_text(particle['id'])
    assert after==before.replace(f'{4:10}',f'{1:10}',1)
    cells=[c for c in session.mesh_view()['cells'] if c['formulation']=='SPHCEL']
    assert [(c['id'],tuple(c['nodes'])) for c in cells]==[(1,(1,)),(1,(1,))]
    history=next(c for c in session.list_cards() if c['keyword']=='/TH/SPHCEL/8')
    assert [int(line[:10]) for line in session.card_text(history['id']).splitlines()[3:]]==[1,1]
    export=tmp_path/'export'/'particles_0000.rad';session.export_rad(export)
    reopened=PrepSession();reopened.open_rad(export)
    assert len(reopened.mesh_view()['cells'])==2
    session.undo();assert {r.id:r.render() for r in session._deck_resources()}==original
    session.redo();assert session.card_text(particle['id'])==after
    assert source.read_bytes()==source_bytes


def test_particle_coordinate_move_keeps_identity_and_physical_fields(tmp_path):
    session,_=particle_model(tmp_path,overrides=True)
    particle=next(c for c in session.list_cards() if c['keyword']=='/SPHCEL/1')
    before=session.card_text(particle['id']);edit=EquivalenceEdit(session)
    candidate=edit.prepare_move(4,[.5,1,2])
    assert candidate.admissible,candidate.blocked
    edit.commit(candidate)
    assert session.card_text(particle['id'])==before
    points=dict(zip(session.mesh_view()['node_ids'],session.mesh_view()['points']))
    assert points[4]==pytest.approx([.5,1,2])
    session.undo();assert session.card_text(particle['id'])==before
