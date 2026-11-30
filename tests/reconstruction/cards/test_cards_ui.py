import pytest
from PySide6.QtCore import Qt

from caelab_prep.application import PrepSession
from caelab_prep.ui.main_window import MainWindow
from caelab_prep.ui.reconstruction_cards import CardsDialog, install_cards_action

pytestmark = pytest.mark.usefixtures("qt_widgets")


def setup():
    session = PrepSession()
    session.new_document("Card UI", {"mass": "kg", "length": "mm", "time": "ms"})
    card_id = session.create_material("Steel", 1e-6, 210000., .3)["card_id"]
    host = MainWindow(session, enable_viewport=False)
    dialog = CardsDialog(host)
    dialog.cards.setCurrentIndex(dialog.cards.findData(card_id))
    assert dialog.load_selected() is not None
    return session, host, dialog, card_id


def test_form_preview_apply_undo_and_stale_guard():
    session, host, dialog, identity = setup()
    before = session.document.tokens()
    row = next(i for i, field in enumerate(dialog.model.fields) if field.spec.name == "E")
    assert dialog.model.setData(dialog.model.index(row, 1), "123000", Qt.ItemDataRole.EditRole)
    assert dialog.preview() is not None and session.document.tokens() == before
    assert dialog.apply() is not None
    assert "123000" in session.card_text(identity)
    session.undo(); assert session.document.tokens() == before
    row = next(i for i, field in enumerate(dialog.model.fields) if field.spec.name == "E")
    dialog.model.setData(dialog.model.index(row, 1), "222000", Qt.ItemDataRole.EditRole)
    assert dialog.apply() is None
    assert "changed" in dialog.status.text().lower()
    dialog.close()


def test_create_engine_conditional_draft_and_installer(tmp_path):
    from caelab_prep.reconstruction.files.native import open_native
    session, host, dialog, _ = setup()
    main = tmp_path / "model_0000.rad"
    main.write_bytes(session.document.resources[session._root_id].render())
    (tmp_path / "model_0001.rad").write_text("/RUN/model/1\n0.01\n/END\n")
    open_native(session, main)
    dialog.refresh_cards()
    before = session.document.tokens()
    dialog.templates.setCurrentText("/DT/AMS")
    dialog.suffix.setText("2")
    card = dialog.new_draft()
    assert card is not None
    assert card.get("r002[0].Niter") == 1000
    assert session.document.tokens() == before
    result = dialog.apply()
    assert result is not None
    assert session.card_text(result["card_id"]).startswith("/DT/AMS/2")
    assert result["resource_id"] != session._root_id
    install_cards_action(host)
    assert host.cards_action.objectName() == "reconstruction.cards"
    dialog.close()


def test_engine_draft_requires_engine_file():
    session, host, dialog, _ = setup()
    dialog.templates.setCurrentText("/DT/AMS")
    assert dialog.new_draft() is None
    assert "Engine file" in dialog.status.text()
    dialog.close()
