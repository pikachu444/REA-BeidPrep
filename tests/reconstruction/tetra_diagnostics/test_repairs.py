import json
from pathlib import Path
import numpy as np
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.reconstruction.tetra_diagnostics import collect_surface_diagnostics, SurfaceIssue, IssueLocation
from caelab_prep.reconstruction.tetra_diagnostic_session import (capture_surface, prepare_topology_repair,
    apply_topology_repair, element_key, element_reference)

ORACLE = json.loads((Path(__file__).parent/'repair_plan_oracle.json').read_text())


def make_model(case, *, suffix=''):
    session = PrepSession();session.new_document('Own diagnostic repair', {'mass':'Mg','length':'mm','time':'s'})
    node_ids = case['node_ids']
    nodes = '/NODE\n' + ''.join(f'{n:10d}' + ''.join(f'{v:20.12g}' for v in xyz) + '\n'
                               for n,xyz in zip(node_ids,case['points']))
    family = case.get('family','/SHELL')
    rows = [case['order']] if case['kind']=='quad' else case['triangles']
    ids = [17] if case['kind']=='quad' else list(range(101,101+len(rows)))
    text = family+'/1\n# own row comment\n'
    for eid, row in zip(ids,rows):
        native = [node_ids[n] for n in row]
        if family=='/SHELL' and len(native)==3:native.append(native[-1])
        text += (f'{eid:10d}'+''.join(f'{n:10d}' for n in native)).ljust(60 if suffix else 0)+suffix+'\n'
    append_generated_cards(session,[nodes,text])
    return session


def choose(snapshot, case):
    if case['kind']=='quad':
        body=snapshot.bodies[0]
        return SurfaceIssue('poor_quad',(body.name,),1,(IssueLocation(tuple(np.mean(snapshot.points,axis=0)),element_ids=(body.element_ids[0],)),))
    report=collect_surface_diagnostics(snapshot.points,snapshot.bodies,node_ids=snapshot.node_keys)
    return next(issue for issue in report.issues if issue.kind=='t_junction')


@pytest.mark.parametrize('case',ORACLE['cases'])
def test_original_ordered_native_repair_rows_and_unchanged_preview(case,tmp_path):
    session=make_model(case);snapshot=capture_surface(session);issue=choose(snapshot,case);before=session.document.tokens()
    editor,candidate,key=prepare_topology_repair(session,snapshot,issue,0,at_node=case['kind']=='node')
    assert session.document.tokens()==before and candidate.admissible and case['unchanged']
    result=apply_topology_repair(session,snapshot,issue,0,at_node=case['kind']=='node')
    rows=[]
    for cell in session.mesh_view()['cells']:
        if cell['id'] in result['new_ids']:
            nodes=list(cell['nodes'])
            if cell['formulation']=='SHELL' and len(nodes)==3:nodes.append(nodes[-1])
            rows.append(['/'+cell['formulation'],nodes])
    expected=case['output'] if case['kind']=='quad' else case['output'][1]
    assert rows==expected
    after=session.document.tokens();assert after!=before
    output=tmp_path/'repair.caeprep';session.save_project(output)
    reopened=PrepSession();reopened.open_project(output);assert reopened.document.tokens()==after
    session.undo();assert session.document.tokens()==before
    session.redo();assert session.document.tokens()==after


def test_stale_source_and_wrong_action_do_not_mutate():
    case=next(c for c in ORACLE['cases'] if c['kind']=='node')
    s=make_model(case);snapshot=capture_surface(s);issue=choose(snapshot,case);before=s.document.tokens()
    with pytest.raises(ValueError,match='not a quad'):apply_topology_repair(s,snapshot,issue,0)
    assert s.document.tokens()==before
    s.create_material('Other',1e-9,200000,.3);before=s.document.tokens()
    with pytest.raises(ValueError,match='source changed'):apply_topology_repair(s,snapshot,issue,0,at_node=True)
    assert s.document.tokens()==before


def test_shell_triangle_keeps_native_tail_and_same_family_group_mapping():
    case=next(c for c in ORACLE['cases'] if c['kind']=='node' and c['family']=='/SHELL')
    suffix=f'{23.5:20.12g}{.3:20.12g}'
    s=make_model(case,suffix=suffix)
    append_generated_cards(s,['/GRSHEL/SHEL/9\nOwn group\n'+f'{101:10d}\n'])
    snapshot=capture_surface(s);issue=choose(snapshot,case);before=s.document.tokens()
    result=apply_topology_repair(s,snapshot,issue,0,at_node=True)
    text=s._model_resource(None).render().decode('latin1')
    assert text.count(suffix)==6 and '# own row comment' in text
    group=next(c for c in s.list_cards() if c['keyword']=='/GRSHEL/SHEL/9')
    source=s.card_text(group['id'])
    assert all(str(eid) in source for eid in result['new_ids'])
    assert '       101' not in source
    s.undo();assert s.document.tokens()==before


def test_t_junction_quad_requires_explicit_quad_split_then_node_split():
    case={'kind':'quad','points':[[0,0,0],[1,0,0],[1,1,0],[0,1,0],[.5,0,0],[.5,-1,0]],
          'node_ids':[1,2,3,4,5,6],'order':[0,1,2,3]}
    s=make_model(case)
    append_generated_cards(s,['/SH3N/1\n'+''.join(''.join(f'{n:10d}' for n in row)+'\n' for row in [(101,1,5,6),(102,5,2,6)])])
    snapshot=capture_surface(s);report=collect_surface_diagnostics(snapshot.points,snapshot.bodies,node_ids=snapshot.node_keys)
    issue=next(i for i in report.issues if i.kind=='t_junction');before=s.document.tokens()
    with pytest.raises(ValueError,match='quad'):apply_topology_repair(s,snapshot,issue,0,at_node=True)
    assert s.document.tokens()==before
    apply_topology_repair(s,snapshot,issue,0)
    snapshot=capture_surface(s);report=collect_surface_diagnostics(snapshot.points,snapshot.bodies,node_ids=snapshot.node_keys)
    issue=next(i for i in report.issues if i.kind=='t_junction')
    apply_topology_repair(s,snapshot,issue,0,at_node=True)
    snapshot=capture_surface(s);report=collect_surface_diagnostics(snapshot.points,snapshot.bodies,node_ids=snapshot.node_keys)
    assert not any(i.kind=='t_junction' for i in report.issues)
    s.undo();s.undo();assert s.document.tokens()==before


@pytest.mark.usefixtures('qt_widgets')
def test_native_qt_split_at_node_preserves_selected_source_and_rechecks(tmp_path):
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_meshing import MeshingDialog
    case=next(c for c in ORACLE['cases'] if c['kind']=='node')
    s=make_model(case);before=s.document.tokens()
    s.select_references('element',[element_reference(element_key(c)) for c in s.mesh_view()['cells']])
    host=MainWindow(s,enable_viewport=False);dialog=MeshingDialog(host,enable_preview=True)
    dialog.mode.setCurrentIndex(dialog.mode.findData('tetra'))
    dialog.source.setCurrentIndex(dialog.source.findData('selection'));dialog.show();QApplication.processEvents()
    panel=dialog.diagnostics;panel.recheck_sync()
    row=next(i for i,issue in enumerate(panel.report.issues) if issue.kind=='t_junction')
    panel.issue_table.selectRow(row);assert panel.split_node_button.isEnabled() and not panel.split_button.isEnabled()
    assert dialog.viewport.height() >= 160
    for control in (panel.zoom_button,panel.split_node_button):
        dialog.diagnostic_scroll.ensureWidgetVisible(control);QApplication.processEvents()
        position=control.mapTo(dialog.diagnostic_scroll.viewport(),control.rect().center())
        assert dialog.diagnostic_scroll.viewport().rect().contains(position)
    assert s.document.tokens()==before
    panel.split_node_button.click()
    assert QThreadPool.globalInstance().waitForDone(5000);QApplication.processEvents()
    assert panel.current() and not any(i.kind=='t_junction' for i in panel.report.issues),dialog.status.text()
    assert len(s.selection()['refs'])==6
    assert len({(r['resource_id'],r['local_id'],r.get('formulation')) for r in s.selection()['refs']})==6
    assert {(r['resource_id'],r['local_id']) for r in s.selection()['refs']} == {
        (c['resource_id'],c['id']) for c in s.mesh_view()['cells']}
    assert len(panel.snapshot.view['cells'])==6 and not panel.split_node_button.isEnabled()
    saved=tmp_path/'native-repair.caeprep';s.save_project(saved);after=s.document.tokens()
    opened=PrepSession();opened.open_project(saved);assert opened.document.tokens()==after
    s.undo();assert s.document.tokens()==before
    QApplication.processEvents();assert not panel.current() and not panel.split_button.isEnabled()
    s.redo();assert s.document.tokens()==after
    dialog.close();host._allow_close=True;host.close();QApplication.processEvents()


@pytest.mark.usefixtures('qt_widgets')
def test_native_qt_poor_quad_split_is_explicit_and_current_location_only():
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_meshing import MeshingDialog
    case={'kind':'quad','points':[[0,0,0],[6,0,0],[6,1,0],[0,1,0]],'node_ids':[1,2,3,4],'order':[0,1,2,3]}
    s=make_model(case);before=s.document.tokens();host=MainWindow(s,enable_viewport=False);dialog=MeshingDialog(host,enable_preview=False)
    dialog.mode.setCurrentIndex(dialog.mode.findData('tetra'));panel=dialog.diagnostics;panel.recheck_sync()
    row=next(i for i,issue in enumerate(panel.report.issues) if issue.kind=='poor_quad');panel.issue_table.selectRow(row)
    assert panel.split_button.isEnabled() and not panel.split_node_button.isEnabled()
    assert s.document.tokens()==before
    panel.split_button.click();assert QThreadPool.globalInstance().waitForDone(5000);QApplication.processEvents()
    assert panel.current() and not any(i.kind=='poor_quad' for i in panel.report.issues)
    assert len(s.mesh_view()['cells'])==2 and {c['formulation'] for c in s.mesh_view()['cells']}=={'SH3N'}
    assert not panel.report.ready  # Explicit split does not silently close an open skin.
    s.undo();assert s.document.tokens()==before
    dialog.close();host._allow_close=True;host.close();QApplication.processEvents()
