"""Independent real menu, pending-draft and card-source lifecycle checks."""
import gc
import weakref
import pytest
from PySide6.QtCore import QCoreApplication,QEvent,QPoint,QTimer,Qt
from PySide6.QtWidgets import QApplication,QMenu
from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow

pytestmark=pytest.mark.usefixtures('qt_widgets')


def flush():
    QApplication.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    QApplication.processEvents();gc.collect()


@pytest.fixture
def context_host():
    session=PrepSession();session.new_document('Own card context',{'mass':'kg','length':'mm','time':'ms'})
    first=session.create_material('First',1e-6,210000,.3)['card_id']
    second=session.create_material('Second',2e-6,100000,.25)['card_id']
    prop=session.create_shell_property('Own property',1.)['card_id']
    host=MainWindow(session,enable_viewport=False);host._allow_close=True;host.show();flush()
    yield session,host,first,second,prop
    host._busy=False;host.close();flush()


def open_card(host,identity):
    assert host.select_card(identity);host.cards_action.trigger();flush()
    assert host.cards_dialog.target.card_id==identity
    return host.cards_dialog


def field_edit(dialog,name,value):
    row=next(i for i,f in enumerate(dialog.model.fields) if f.spec.name==name)
    assert dialog.model.setData(dialog.model.index(row,1),str(value),Qt.ItemDataRole.EditRole)


def index_for(host,identity):
    model=host.model_tree.model()
    def walk(parent):
        for row in range(model.rowCount(parent)):
            index=model.index(row,0,parent);ref=index.data(Qt.ItemDataRole.UserRole)
            if ref is not None and getattr(ref,'object_id',None)==identity:return index
            found=walk(index)
            if found is not None:return found
    from PySide6.QtCore import QModelIndex
    result=walk(QModelIndex());assert result is not None
    host.model_tree.expandAll();host.model_tree.scrollTo(result);flush()
    return result


def real_context(host,index,action=None):
    seen=[]
    def finish_menu():
        for menu in host.model_tree.findChildren(QMenu):
            if not menu.isVisible():continue
            seen.extend(a.objectName() for a in menu.actions())
            chosen=next((a for a in menu.actions() if a.objectName()==action),None)
            if chosen is not None:chosen.trigger()
            menu.close()
    QTimer.singleShot(0,finish_menu)
    # A second actual close keeps a regression from hanging on a missed show.
    QTimer.singleShot(200,finish_menu)
    host._model_context_menu(host.model_tree.visualRect(index).center())
    flush();return seen


def test_real_context_activates_clicked_material_without_mutating_document(context_host):
    s,h,a,b,p=context_host;assert h.select_card(a);before=s.document.tokens()
    seen=real_context(h,index_for(h,b),'reconstruction.cards.type_change')
    assert 'reconstruction.cards.type_change' in seen and h.cards_dialog.target.card_id==b
    assert h._selected_card_id==b and s.document.tokens()==before
    assert not h.model_tree.findChildren(QMenu)


def test_context_open_retains_regular_and_attachment_drafts(context_host):
    s,h,a,b,p=context_host;d=open_card(h,a);field_edit(d,'E',165000);expected=d.prepare().text
    before=s.document.tokens();h.select_card(b);h.cards_action.trigger()
    assert d.target.card_id==a and d.prepare().text==expected and 'retained' in d.status.text()
    assert s.document.tokens()==before
    d.reset_button.click();h.cards_action.trigger();assert d.target.card_id==b
    d.attachment_types.setCurrentText('/FAIL/JOHNSON');assert d.new_attachment();field_edit(d,'D1',.25)
    expected=d.prepare().text;h.select_card(a);h.card_context_actions[0].trigger()
    assert d.attachment_draft is not None and d.prepare().text==expected
    assert s.document.tokens()==before


def test_discard_stale_type_draft_after_document_replacement_allows_current_card(context_host):
    s,h,a,b,p=context_host;d=open_card(h,a);d.change_types.setCurrentText('/MAT/LAW2');assert d.new_type_draft()
    retained=d.prepare().text
    s.new_document('Replacement model',{'mass':'kg','length':'mm','time':'ms'})
    current=s.create_material('Current material',3e-6,80000,.2)['card_id'];h.refresh_document(rebuild_viewport=False)
    assert h.select_card(current);h.cards_action.trigger()
    assert d.type_draft is not None and d.prepare().text==retained
    before=s.document.tokens();assert d.apply() is None and s.document.tokens()==before
    d.reset_button.click();h.cards_action.trigger()
    assert d.type_draft is None and d.target.card_id==current and d.target.document_id==s.document.id
    assert s.document.tokens()==before


def test_context_refused_selection_does_not_offer_old_material_action_for_property(context_host):
    s,h,a,b,p=context_host;assert h.select_card(a);index=index_for(h,p);h._busy=True
    before=s.document.tokens()
    try:seen=real_context(h,index)
    finally:h._busy=False
    assert 'reconstruction.cards.attach' not in seen
    assert h._selected_card_id==a and s.document.tokens()==before


def test_context_dialog_close_releases_refs_and_reopens_current_native_source(context_host):
    s,h,a,b,p=context_host;d=open_card(h,a);old=weakref.ref(d);before=s.document.tokens()
    d.close();del d;flush()
    assert h.cards_dialog is None and old() is None and s.document.tokens()==before
    reopened=open_card(h,b);assert reopened.target.card_id==b
    h.close();flush();assert h.cards_dialog is None


def test_discard_after_loading_empty_document_clears_models_and_allows_later_card(context_host,tmp_path):
    s,h,a,b,p=context_host;d=open_card(h,a)
    d.attachment_types.setCurrentText('/FAIL/JOHNSON');assert d.new_attachment();field_edit(d,'D1',.25)
    empty=tmp_path/'empty_0000.rad';empty.write_text(s.card_text(a))
    s.open_rad(str(empty));s.delete_card(s.list_cards()[0]['id'])
    h.refresh_document(rebuild_viewport=False)
    assert not s.list_cards();before=s.document.tokens()
    d.reset_button.click();flush()
    assert d.target is None and d.card is None and d.model is None and d.proxy is None
    assert d.attachment_draft is None and d.type_draft is None
    assert d.table.model() is None and not d.apply_button.isEnabled()
    assert s.document.tokens()==before and 'no cards' in d.status.text()
    new=s.create_material('After empty document',1e-6,200000,.3)['card_id']
    h.refresh_document(rebuild_viewport=False)
    assert open_card(h,new) is d and d.apply_button.isEnabled()
