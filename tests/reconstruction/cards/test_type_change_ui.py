import pytest
from PySide6.QtCore import Qt

from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_cards import CardsDialog
from caelab_prep.reconstruction.cards.material_attachment import prepare_attachment, commit_attachment
from caelab_prep.reconstruction.cards.session import capture, commit_type_change

pytestmark = pytest.mark.usefixtures('qt_widgets')


def setup():
    s=PrepSession();s.new_document('Type change',{'mass':'kg','length':'mm','time':'ms'})
    mat=s.create_material('Steel fixture',1e-6,210000,.3)['card_id']
    attached=commit_attachment(s,prepare_attachment(s,mat,'/FAIL/JOHNSON'))['card_id']
    host=MainWindow(s,enable_viewport=False);d=CardsDialog(host)
    d.cards.setCurrentIndex(d.cards.findData(mat));assert d.load_selected()
    return s,host,d,mat,attached


def cleanup(host,d):
    d.close();host._allow_close=True;host.close()


def test_real_type_decisions_cancel_apply_attachment_order_and_byte_undo(tmp_path):
    s,host,d,mat,attached=setup();before=s.document.tokens()
    old_text=s.card_text(mat)
    assert d.change_type_button.isEnabled()
    d.change_types.setCurrentText('/MAT/LAW6');d.change_type_button.click()
    assert d.type_draft and d.card.schema.keyword=='/MAT/LAW6'
    assert d.tabs.currentWidget() is d.type_decisions
    assert any(item.source_path.endswith('.nu') for item in d.type_draft.dropped)
    assert d.type_decisions.model().rowCount()>0 and s.document.tokens()==before
    d.reset_button.click();assert d.card.schema.keyword=='/MAT/LAW1' and s.document.tokens()==before
    d.change_types.setCurrentText('/MAT/LAW6');d.change_type_button.click()
    row=next(i for i,f in enumerate(d.model.fields) if f.path.startswith('header.') and f.spec.role=='identity')
    assert not d.model.setData(d.model.index(row,1),'27',Qt.ItemDataRole.EditRole)
    result=d.apply();assert result
    text=s.card_text(result['card_id']);assert text.startswith('/MAT/LAW6/1') and 'Steel fixture' in text
    cards=s._find_card(attached).cards;index=next(i for i,c in enumerate(cards) if c.id==result['card_id'])
    assert cards[index+1].id==attached
    after=s.document.tokens();path=tmp_path/'types.caeprep';s.save_project(path)
    opened=PrepSession();opened.open_project(path);assert opened.document.tokens()==after
    s.undo();assert s.document.tokens()==before and s.card_text(mat)==old_text
    s.redo();assert s.document.tokens()==after
    cleanup(host,d)


def test_pending_values_are_the_source_for_carry_and_stale_apply_is_atomic():
    s,host,d,mat,attached=setup()
    row=next(i for i,f in enumerate(d.model.fields) if f.spec.name=='E')
    assert d.model.setData(d.model.index(row,1),'165000',Qt.ItemDataRole.EditRole)
    d.change_types.setCurrentText('/MAT/LAW2');draft=d.new_type_draft();assert draft
    assert any(item.value==165000 for item in draft.carried)
    s.create_material('Changed',1e-6,100,.2);before=s.document.tokens()
    assert d.apply() is None and 'changed' in d.status.text().lower()
    assert s.document.tokens()==before
    cleanup(host,d)


def test_type_transaction_cannot_change_native_identity_or_family():
    from caelab_prep.reconstruction.cards.type_change import prepare_type_change
    s,host,d,mat,attached=setup();target=capture(s,mat)
    draft=prepare_type_change(d.card,'/MAT/LAW2');f=next(x for x in draft.candidate.fields if x.spec.role=='identity')
    before=s.document.tokens()
    with pytest.raises(Exception,match='retain the native ID'):
        commit_type_change(s,target,draft.candidate.edit({f.path:22}))
    with pytest.raises(Exception,match='family'):
        prepare_type_change(d.card,'/PROP/TYPE1')
    assert s.document.tokens()==before
    cleanup(host,d)


def test_review_table_tracks_target_edits_instead_of_claiming_old_values_were_retained():
    s,host,d,mat,attached=setup()
    d.change_types.setCurrentText('/MAT/LAW2'); assert d.new_type_draft()
    row=next(i for i,f in enumerate(d.model.fields) if f.spec.name=='E')
    path=d.model.fields[row].path
    d.model.setData(d.model.index(row,1),'180000',Qt.ItemDataRole.EditRole)
    assert d.preview()
    kind, decision=next((kind,value) for kind,value in d.type_decisions.model().rows if value.target_path==path)
    assert kind=='Edited' and decision.value==180000 and '210000' in decision.reason
    cleanup(host,d)


def test_optional_unit_reference_cannot_be_invented_or_changed_by_type_transaction():
    from caelab_prep.reconstruction.cards.type_change import prepare_type_change
    from caelab_prep.reconstruction.cards import CardDocument
    from caelab_prep.reconstruction.cards.session import commit
    s,host,d,mat,attached=setup();target=capture(s,mat)
    draft=prepare_type_change(d.card,'/MAT/LAW2')
    header=draft.candidate.lines[0].rstrip('\r\n')
    invented=CardDocument(draft.candidate.text.replace(header,header+'/3',1),
                         draft.candidate.schema,draft.candidate.version,preserve_blank_rows=True)
    before=s.document.tokens()
    with pytest.raises(Exception,match='UNIT'):
        commit_type_change(s,target,invented)
    assert s.document.tokens()==before
    source_header=d.card.lines[0].rstrip('\r\n')
    source_with_unit=CardDocument(d.card.text.replace(source_header,source_header+'/3',1),d.card.schema,d.card.version)
    new_id=commit(s,target,source_with_unit)['card_id']
    d.refresh_cards(new_id);assert d.load_selected()
    d.change_types.setCurrentText('/MAT/LAW2');assert d.new_type_draft()
    row=next(i for i,f in enumerate(d.model.fields) if f.spec.reference=='UNIT')
    assert not d.model.setData(d.model.index(row,1),'7',Qt.ItemDataRole.EditRole)
    with pytest.raises(Exception,match='UNIT'):
        commit_type_change(s,d.target,d.card.edit({d.model.fields[row].path:7}))
    old_header=d.card.lines[0].rstrip('\r\n')
    stripped=CardDocument(d.card.text.replace(old_header,old_header.rsplit('/',1)[0],1),d.card.schema,d.card.version,preserve_blank_rows=True)
    with pytest.raises(Exception,match='UNIT'):
        commit_type_change(s,d.target,stripped,allow_unit_loss=True)
    cleanup(host,d)


def test_model_tree_material_actions_open_selected_card_and_keep_existing_drafts():
    from PySide6.QtCore import QPoint, QTimer
    from PySide6.QtWidgets import QMenu
    s,host,unused,mat,attached=setup(); unused.close()
    host.select_card(mat);host.refresh_native_card_actions()
    assert all(action.isEnabled() for action in host.card_context_actions)
    shown=[]
    def close_menu():
        for menu in host.model_tree.findChildren(QMenu):
            shown.extend(action.objectName() for action in menu.actions())
            menu.close()
    QTimer.singleShot(0,close_menu)
    host._model_context_menu(QPoint(-1,-1))
    assert 'reconstruction.cards.type_change' in shown and 'reconstruction.cards.attach' in shown
    host.card_context_actions[0].trigger();d=host.cards_dialog
    assert d.target.card_id==mat and d.change_type_button.isEnabled()
    d.change_types.setCurrentText('/MAT/LAW2');assert d.new_type_draft()
    other=s.create_material('Other',2e-6,150000,.2)['card_id']
    host.refresh_document(rebuild_viewport=False);host.select_card(other)
    host.cards_action.trigger()
    assert d.target.card_id==mat and d.type_draft is not None and 'draft is retained' in d.status.text()
    d.reset_button.click();host.cards_action.trigger()
    assert d.target.card_id==other and d.type_draft is None
    cleanup(host,d)
