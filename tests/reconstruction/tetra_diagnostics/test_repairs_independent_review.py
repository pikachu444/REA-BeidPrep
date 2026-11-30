"""Native repair workflow review with real selection, dependencies and persistence."""
import json
from pathlib import Path
import time

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.reconstruction.tetra_diagnostic_session import element_key, element_reference
from caelab_prep.reconstruction.shell_targets import resolve_surface
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_meshing import MeshingDialog

pytestmark = pytest.mark.usefixtures('qt_widgets')
ORACLE = json.loads((Path(__file__).parent / 'repair_plan_oracle.json').read_text())


def node_block(ids, points):
    return '/NODE\n' + ''.join(f'{n:10d}' + ''.join(f'{v:20.12g}' for v in xyz) + '\n' for n, xyz in zip(ids, points))


def row(*values): return ''.join(f'{n:10d}' for n in values) + '\n'


def model(blocks):
    s = PrepSession(); s.new_document('Independent native repairs', {'mass': 'Mg', 'length': 'mm', 'time': 's'})
    append_generated_cards(s, blocks)
    return s


def panel_for(s, selected=None, preview=True):
    if selected is not None: s.select_references('element', [element_reference(element_key(c)) for c in selected])
    host = MainWindow(s, enable_viewport=False); host._allow_close = True
    dialog = MeshingDialog(host, enable_preview=preview)
    dialog.mode.setCurrentIndex(dialog.mode.findData('tetra'))
    if selected is not None: dialog.source.setCurrentIndex(dialog.source.findData('selection'))
    dialog.show(); QApplication.processEvents(); dialog.diagnostics.recheck_sync()
    return host, dialog, dialog.diagnostics


def choose(panel, kind):
    index = next(i for i, issue in enumerate(panel.report.issues) if issue.kind == kind)
    panel.issue_table.selectRow(index); QApplication.processEvents()


def drain(panel, timeout=5):
    deadline = time.monotonic() + timeout
    while panel._job is not None and time.monotonic() < deadline:
        QApplication.processEvents(); QTest.qWait(10)
    QApplication.processEvents(); assert panel._job is None


def close(host, dialog):
    dialog.close(); host.close(); QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def add_contact(s, family, element, secondary_nodes):
    group = 'GRSHEL/SHEL' if family == 'SHELL' else 'GRSH3N/SH3N'
    derived = 'GRSHEL' if family == 'SHELL' else 'GRSH3N'
    append_generated_cards(s, [f'/{group}/31\nSelected surface\n' + row(element),
        f'/SURF/{derived}/32\nContact owner\n' + row(31),
        '/GRNOD/NODE/33\nSecondary\n' + row(*secondary_nodes)])
    surface = next(c for c in s.list_cards() if c['keyword'] == f'/SURF/{derived}/32')
    secondary = next(c for c in s.list_cards() if c['keyword'] == '/GRNOD/NODE/33')
    return s.create_contact('Retained contact', secondary['id'], surface['id'], .15)['card_id']


def contact_surface(s, contact):
    current = s.condition_values(contact)['main_surface_id']
    result = resolve_surface(s, current)
    assert result['native_id'] == 32
    return result


def test_quad_button_preserves_other_family_same_id_contact_and_exact_child_selection(tmp_path):
    points = [(0,0,0),(6,0,0),(6,1,0),(0,1,0),(10,0,0),(11,0,0),(10,1,0)]
    s = model([node_block(range(1,8), points), '/SHELL/1\n# own quad\n'+row(17,1,2,3,4),
        '/SH3N/2\n# independent triangle, same native number\n'+row(17,5,6,7),
        '/GRSH3N/SH3N/30\nKeep independent triangle\n'+row(17)])
    contact = add_contact(s, 'SHELL', 17, [5,6])
    contact_text = s.card_text(contact)
    untouched = next(c for c in s.list_cards() if c['keyword'] == '/SH3N/2')
    untouched_text = s.card_text(untouched['id'])
    selected = [c for c in s.mesh_view()['cells'] if c['formulation'] == 'SHELL']
    before = s.document.tokens(); host, dialog, panel = panel_for(s, selected)
    try:
        choose(panel, 'poor_quad'); assert panel.split_button.isEnabled()
        result = panel.split(); assert result, dialog.status.text(); drain(panel)
        assert panel.current()
        assert s.card_text(contact) == contact_text and s.card_text(untouched['id']) == untouched_text
        actual = s.mesh_view(); children = [c for c in actual['cells'] if c['id'] in result['new_ids']]
        assert len(children) == 2 and {c['formulation'] for c in children} == {'SH3N'}
        assert {(c['id'],c['formulation']) for c in actual['cells'] if c['id']==17} == {(17,'SH3N')}
        assert set(s.selection()['ids']) == set(result['new_ids'])
        target = contact_surface(s, contact)
        assert {r.local_id for r in target['refs']} == set(result['new_ids'])
        xyz = dict(zip(actual['node_ids'], np.asarray(actual['points'])))
        normals = [np.cross(xyz[c['nodes'][1]]-xyz[c['nodes'][0]], xyz[c['nodes'][2]]-xyz[c['nodes'][0]]) for c in children]
        assert all(n[2]>0 for n in normals) and sum(n[2] for n in normals) == pytest.approx(12)
        after = s.document.tokens(); path = tmp_path/'quad-contact.caeprep'; s.save_project(path)
        reopened = PrepSession(); reopened.open_project(path)
        assert reopened.document.tokens() == after and reopened.card_text(contact) == contact_text
        assert len(contact_surface(reopened, contact)['segments']) == 2
        s.undo(); assert s.document.tokens() == before
        s.redo(); assert s.document.tokens() == after
    finally: close(host, dialog)


def test_at_node_button_preserves_shell_family_winding_contact_and_unaffected_faces(tmp_path):
    case = next(c for c in ORACLE['cases'] if c['kind']=='node' and c['family']=='/SHELL')
    ids, points = case['node_ids'], case['points']
    shell = '/SHELL/1\n# independent shell source\n'
    for eid, corners in enumerate(case['triangles'],101):
        nodes = [ids[i] for i in corners]; shell += row(eid,*nodes,nodes[-1])
    s = model([node_block(ids,points),shell]); contact = add_contact(s,'SHELL',101,[ids[2],ids[3]])
    view = s.mesh_view(); old_cells = {element_key(c):tuple(c['nodes']) for c in view['cells']}
    before = s.document.tokens(); contact_text = s.card_text(contact)
    host, dialog, panel = panel_for(s,view['cells'])
    try:
        choose(panel,'t_junction'); assert panel.split_node_button.isEnabled()
        result = panel.split(at_node=True); assert result,dialog.status.text(); drain(panel)
        assert panel.current() and not any(i.kind=='t_junction' for i in panel.report.issues)
        current = s.mesh_view(); cells = current['cells']; parent = result['source_element']
        xyz = dict(zip(view['node_ids'],np.asarray(view['points']))); p = old_cells[parent]
        normal = np.cross(xyz[p[1]]-xyz[p[0]],xyz[p[2]]-xyz[p[0]])
        children = [c for c in cells if c['id'] in result['new_ids']]
        assert len(children)==2 and all(c['formulation']=='SHELL' and c['resource_id']==parent[0] for c in children)
        assert all(np.dot(np.cross(xyz[c['nodes'][1]]-xyz[c['nodes'][0]],xyz[c['nodes'][2]]-xyz[c['nodes'][0]]),normal)>0 for c in children)
        assert {element_key(c):tuple(c['nodes']) for c in cells if c['id'] not in result['new_ids']} == {k:v for k,v in old_cells.items() if k!=parent}
        assert set(s.selection()['ids']) == {c['id'] for c in cells}
        assert s.card_text(contact) == contact_text
        assert {r.local_id for r in contact_surface(s,contact)['refs']} == set(result['new_ids'])
        after = s.document.tokens(); path=tmp_path/'node-contact.caeprep';s.save_project(path)
        reopened=PrepSession();reopened.open_project(path);assert reopened.document.tokens()==after
        assert len(contact_surface(reopened,contact)['segments'])==2
        s.undo();assert s.document.tokens()==before
        s.redo();assert s.document.tokens()==after
    finally: close(host,dialog)


def test_readonly_initial_state_split_reports_reason_and_preserves_every_source_byte(tmp_path):
    source = node_block([1,2,3,4],[(0,0,0),(6,0,0),(6,1,0),(0,1,0)]) + '/SHELL/1\n'+row(17,1,2,3,4)
    included=tmp_path/'mesh.sta';included.write_text(source)
    root=tmp_path/'model.rad';root.write_text('/BEGIN\nOwn readonly repair\n      2026\n#include mesh.sta\n/END\n')
    s=PrepSession();s.open_rad(root);before=s.document.tokens()
    host,dialog,panel=panel_for(s)
    try:
        choose(panel,'poor_quad');assert panel.split_button.isEnabled()
        assert panel.split() is None
        assert 'read-only' in dialog.status.text()
        assert s.document.tokens()==before and included.read_text()==source
        assert panel.current()
    finally:close(host,dialog)


def test_busy_and_stale_splits_do_not_mutate_then_queued_recheck_closes_safely():
    s=model([node_block([1,2,3,4],[(0,0,0),(6,0,0),(6,1,0),(0,1,0)]),'/SHELL/1\n'+row(17,1,2,3,4)])
    host,dialog,panel=panel_for(s,preview=True)
    choose(panel,'poor_quad');before=s.document.tokens();host._busy=True
    assert panel.split() is None and s.document.tokens()==before
    host._busy=False;s.create_material('New material',1e-9,100000,.3);before=s.document.tokens()
    assert panel.split() is None and s.document.tokens()==before
    panel.recheck_sync();choose(panel,'poor_quad')
    assert panel.split() is not None
    after=s.document.tokens();assert after!=before
    dialog.close();host.close()
    deadline=time.monotonic()+5
    while dialog._jobs and time.monotonic()<deadline:QApplication.processEvents();QTest.qWait(10)
    assert not dialog._jobs and s.document.tokens()==after
    QApplication.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
