import pytest
from PySide6.QtCore import Qt

from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_cards import CardsDialog

pytestmark = pytest.mark.usefixtures('qt_widgets')


def setup():
    s=PrepSession(); s.new_document('Attachments', {'mass':'kg','length':'mm','time':'ms'})
    mat=s.create_material('Steel',1e-6,210000,.3)['card_id']
    host=MainWindow(s,enable_viewport=False); dialog=CardsDialog(host)
    dialog.cards.setCurrentIndex(dialog.cards.findData(mat)); dialog.load_selected()
    return s,host,dialog,mat


def cleanup(dialog, host):
    dialog.close()
    # This suite checks card transactions; explicitly discard its unsaved fixture.
    host._allow_close = True
    host.close()


def test_native_material_attachment_draft_edit_cancel_apply_and_roundtrip(tmp_path):
    s,host,d,mat=setup(); before=s.document.tokens()
    assert d.attach_button.isEnabled() and d.attachment_roots.count()==1
    d.attachment_types.setCurrentText('/FAIL/JOHNSON'); d.attach_button.click()
    assert d.card.schema.keyword=='/FAIL/JOHNSON' and s.document.tokens()==before
    header=next(i for i,f in enumerate(d.model.fields) if f.path.startswith('header.') and f.spec.reference=='MAT')
    assert not d.model.setData(d.model.index(header,1),'42',Qt.ItemDataRole.EditRole)
    assert 'retains' in d.status.text()
    row=next(i for i,f in enumerate(d.model.fields) if f.spec.name=='D1')
    assert d.model.setData(d.model.index(row,1),'.25',Qt.ItemDataRole.EditRole)
    d.preview_button.click(); assert s.document.tokens()==before
    d.reset_button.click(); assert d.card.schema.keyword=='/MAT/LAW1' and s.document.tokens()==before
    d.attach_button.click()
    row=next(i for i,f in enumerate(d.model.fields) if f.spec.name=='D1')
    d.model.setData(d.model.index(row,1),'.25',Qt.ItemDataRole.EditRole)
    result=d.apply(); assert result and '.25' in s.card_text(result['card_id'])
    assert s.list_cards()[s.list_cards().index(next(x for x in s.list_cards() if x['id']==mat))+1]['id']==result['card_id']
    after=s.document.tokens(); p=tmp_path/'attachment.caeprep';s.save_project(p)
    opened=PrepSession();opened.open_project(p);assert opened.document.tokens()==after
    s.undo();assert s.document.tokens()==before
    s.redo();assert s.document.tokens()==after
    cleanup(d,host)


def test_generic_new_attachment_redirects_and_dirty_material_is_not_silently_discarded():
    s,host,d,mat=setup();before=s.document.tokens()
    d.templates.setCurrentText('/FAIL/BIQUAD'); assert d.new_draft() is None
    assert 'Attach to selected material' in d.status.text()
    row=next(i for i,f in enumerate(d.model.fields) if f.spec.name=='E')
    d.model.setData(d.model.index(row,1),'150000',Qt.ItemDataRole.EditRole)
    assert d.new_attachment() is None
    assert 'Apply or discard' in d.status.text() and d.model.changes
    assert s.document.tokens()==before
    cleanup(d,host)


def test_existing_eos_refusal_preserves_current_card_and_revision():
    s,host,d,mat=setup()
    d.attachment_types.setCurrentText('/EOS/LINEAR'); assert d.new_attachment()
    assert d.apply()
    d.cards.setCurrentIndex(d.cards.findData(mat));d.load_selected()
    before=s.document.tokens(); d.attachment_types.setCurrentText('/EOS/POLYNOMIAL')
    assert d.new_attachment() is None and 'already has /EOS' in d.status.text()
    assert s.document.tokens()==before and d.card.schema.keyword=='/MAT/LAW1'
    cleanup(d,host)
