"""Independent native identity, ownership and existing-editor integration."""

import hashlib

import pytest

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.cards import CardDocument, CardError, CardRegistry
from caelab_prep.reconstruction.cards.material_attachment import (
    attachments, commit_attachment, prepare_attachment,
)
from caelab_prep.reconstruction.cards.session import capture, commit


def _source(tmp_path, header="/MAT/LAW1/19", *, include="material.inc", extra=""):
    material = header + "\nOwn material\n" + f"{1e-6:20g}\n{210000:20g}{.3:20g}\n"
    target = tmp_path / include
    target.write_bytes(material.encode("latin1"))
    root = tmp_path / "root.rad"
    root.write_text("/BEGIN\nOwn model\n      2026\n#include " + include + "\n" + extra + "/END\n")
    session = PrepSession()
    session.open_rad(root)
    identity = next(c["id"] for c in session.list_cards() if c["keyword"].startswith("/MAT/"))
    return session, identity, target


@pytest.mark.parametrize("header,expected", [
    ("/MAT/LAW1/0000000019/7", 19),
    ("/MAT/ELAST/9999999999/1", 9999999999),
    ("/MAT/LAW1/17/999", 17),
])
def test_exact_native_material_id_is_not_unit_id_or_ui_index(tmp_path, header, expected):
    session, material, path = _source(tmp_path, header)
    before = path.read_bytes()
    draft = prepare_attachment(session, material, "/EOS/LINEAR")
    assert draft.material_id == expected
    assert draft.candidate.text.splitlines()[0] == f"/EOS/LINEAR/{expected}"
    result = commit_attachment(session, draft)
    assert session.card_text(result["card_id"]).splitlines()[0] == f"/EOS/LINEAR/{expected}"
    assert path.read_bytes() == before


def test_readonly_state_material_attaches_to_main_without_rewriting_state(tmp_path):
    session, material, path = _source(tmp_path, include="initial.sta")
    resource = session._find_card(material)
    original = resource.render()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    draft = prepare_attachment(session, material, "/EOS/LINEAR")
    assert draft.material.readonly and not draft.target.readonly
    assert draft.target.resource_id == session._root_id
    result = commit_attachment(session, draft)
    assert resource.render() == original
    assert result["resource_id"] != resource.id
    project = tmp_path / "attached.caeprep"
    session.save_project(project)
    restored = PrepSession()
    restored.open_project(project)
    assert restored.document.resources[resource.id].render() == original
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    assert restored.card_text(result["card_id"]).startswith("/EOS/LINEAR/19\n")


def test_singleton_search_includes_nonadjacent_and_zero_padded_native_header(tmp_path):
    session, material, _ = _source(tmp_path, extra="/FUNCT/1\nOwn curve\n/EOS/LINEAR/0000000019/7\n\n")
    before = session.document.tokens()
    with pytest.raises(CardError, match="already has /EOS"):
        prepare_attachment(session, material, "/EOS/POLYNOMIAL")
    assert session.document.tokens() == before
    assert len(attachments(session, 19, "/EOS")) == 1


def test_prepared_material_cannot_silently_follow_same_revision_source_mutation(tmp_path):
    session, material, _ = _source(tmp_path)
    draft = prepare_attachment(session, material, "/FAIL/JOHNSON")
    source = session._find_card(material)
    source.restore(source.replaced_state(material, session.card_text(material).replace("Own material", "Changed material")))
    before = session.document.tokens()
    with pytest.raises(CardError, match="material changed"):
        commit_attachment(session, draft)
    assert session.document.tokens() == before


@pytest.mark.parametrize("source_kind", ["created", "original"])
def test_existing_header_editor_preserves_attached_subtree_and_position(tmp_path, source_kind):
    session = PrepSession()
    if source_kind == "created":
        session.new_document("Own", {"mass": "kg", "length": "mm", "time": "ms"})
        material = session.create_material("Own material", 1e-6, 210000, .3)["card_id"]
    else:
        path = tmp_path / "root.rad"
        path.write_text("/BEGIN\nOwn\n      2026\n/MAT/LAW1/1\n# source comment\nOwn material\n"
                        + f"{1e-6:20g}\n{210000:20g}{.3:20g}\n/END\n")
        session.open_rad(path)
        material = next(c["id"] for c in session.list_cards() if c["keyword"].startswith("/MAT/"))
    one = commit_attachment(session, prepare_attachment(session, material, "/FAIL/JOHNSON"))["card_id"]
    two = commit_attachment(session, prepare_attachment(session, material, "/EOS/LINEAR"))["card_id"]
    before = session.document.tokens()
    resource = session._find_card(material)
    expected_index = next(i for i, c in enumerate(resource.cards) if c.id == material)
    target = capture(session, material)
    card = CardDocument(target.source, CardRegistry.builtin().get("/MAT/LAW1"), target.version)
    identity = next(f.path for f in card.fields if f.path.startswith("header.") and f.spec.role == "identity" and f.spec.reference == "MAT")
    result = commit(session, target, card.edit({identity: 42}))
    assert [c.id for c in resource.cards][expected_index:expected_index + 3] == [result["card_id"], one, two]
    # A header edit preserves native references; it does not silently renumber them.
    assert session.card_text(one).startswith("/FAIL/JOHNSON/1\n")
    assert session.card_text(two).startswith("/EOS/LINEAR/1\n")
    assert resource.render().count(b"# source comment") == (source_kind == "original")
    session.undo()
    assert session.document.tokens() == before
    session.redo()
    after_first = session.document.tokens()
    created_count = len(resource.snapshot()["created"])
    for native_id in range(43, 48):
        target = capture(session, result["card_id"])
        card = CardDocument(target.source, CardRegistry.builtin().get("/MAT/LAW1"), target.version)
        result = commit(session, target, card.edit({identity: native_id}))
        assert [c.id for c in resource.cards][expected_index:expected_index + 3] == [result["card_id"], one, two]
        assert len(resource.snapshot()["created"]) == created_count
    after_last = session.document.tokens()
    for _ in range(5):
        session.undo()
    assert session.document.tokens() == after_first
    for _ in range(5):
        session.redo()
    assert session.document.tokens() == after_last
    project = tmp_path / (source_kind + ".caeprep")
    session.save_project(project)
    restored = PrepSession()
    restored.open_project(project)
    assert restored.document.resources[resource.id].render() == resource.render()


def test_unknown_or_nonmaterial_types_never_publish_partial_state(tmp_path):
    session, material, _ = _source(tmp_path)
    before = session.document.tokens()
    for keyword in ("/PART", "/MAT/LAW1", "/EOS/NOT_REGISTERED", "/END"):
        with pytest.raises(CardError):
            prepare_attachment(session, material, keyword)
        assert session.document.tokens() == before


def test_actual_qt_readonly_material_draft_cancel_then_main_apply(tmp_path, qt_widgets):
    from PySide6.QtCore import Qt
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_cards import CardsDialog

    session, material, path = _source(tmp_path, include="initial.sta")
    source = session._find_card(material)
    original = source.render()
    before = session.document.tokens()
    host = MainWindow(session, enable_viewport=False)
    host._allow_close = True
    dialog = CardsDialog(host)
    try:
        dialog.cards.setCurrentIndex(dialog.cards.findData(material))
        dialog.load_selected()
        assert not dialog.apply_button.isEnabled() and dialog.attach_button.isEnabled()
        dialog.attachment_types.setCurrentText("/FAIL/JOHNSON")
        dialog.attach_button.click()
        assert dialog.apply_button.isEnabled()
        field = next(i for i, f in enumerate(dialog.model.fields) if f.spec.name == "D1")
        assert dialog.model.setData(dialog.model.index(field, 1), ".375", Qt.ItemDataRole.EditRole)
        dialog.preview_button.click()
        assert session.document.tokens() == before and source.render() == original
        dialog.reset_button.click()
        assert dialog.target.card_id == material and dialog.card.schema.keyword == "/MAT/LAW1"
        dialog.attach_button.click()
        field = next(i for i, f in enumerate(dialog.model.fields) if f.spec.name == "D1")
        assert dialog.model.setData(dialog.model.index(field, 1), ".375", Qt.ItemDataRole.EditRole)
        result = dialog.apply()
        assert result is not None and result["resource_id"] == session._root_id
        assert ".375" in session.card_text(result["card_id"])
        assert source.render() == path.read_bytes() == original
        session.undo()
        assert session.document.tokens() == before
    finally:
        dialog.close()
        host.close()


def test_actual_qt_shared_include_explicit_owning_root_and_project(tmp_path, qt_widgets):
    from caelab_prep.application.feature_archives import store_feature
    from caelab_prep.radioss.deck import DeckResource
    from caelab_prep.ui.main_window import MainWindow
    from caelab_prep.ui.reconstruction_cards import CardsDialog

    session, material, path = _source(tmp_path)
    source = session._find_card(material)
    first = session.document.resources[session._root_id]
    second = DeckResource(b"/BEGIN\nSecond Starter\n      2026\n#include material.inc\n/END\n", name="second.rad")
    session.dispatcher.execute_many({}, "Authored second Starter graph", additions=(second,))
    session._paths[second.id] = second.name
    session._include_bindings[(second.id, 0)] = source.id
    store_feature(session, "files", {"schema": 1, "roots": [
        {"role": "starter", "resource_id": first.id, "resources": [first.id, source.id]},
        {"role": "starter", "resource_id": second.id, "resources": [second.id, source.id]},
    ], "readonly": {}, "logical_paths": dict(session._paths)})
    with pytest.raises(CardError, match="Choose the owning Starter root"):
        prepare_attachment(session, material, "/EOS/LINEAR")
    with pytest.raises(CardError, match="Choose a Starter root"):
        prepare_attachment(session, material, "/EOS/LINEAR", resource_id=source.id)
    before = session.document.tokens()
    first_bytes, material_bytes = first.render(), source.render()
    host = MainWindow(session, enable_viewport=False)
    host._allow_close = True
    dialog = CardsDialog(host)
    try:
        dialog.cards.setCurrentIndex(dialog.cards.findData(material))
        dialog.load_selected()
        assert dialog.attachment_roots.count() == 2
        dialog.attachment_roots.setCurrentIndex(dialog.attachment_roots.findData(second.id))
        dialog.attachment_types.setCurrentText("/EOS/LINEAR")
        dialog.attach_button.click()
        assert dialog.attachment_draft.target.resource_id == second.id
        result = dialog.apply()
        assert result is not None and result["resource_id"] == second.id
        assert first.render() == first_bytes and source.render() == material_bytes == path.read_bytes()
        project = tmp_path / "two-roots.caeprep"
        session.save_project(project)
        reopened = PrepSession()
        reopened.open_project(project)
        assert reopened.document.resources[second.id].render() == second.render()
        assert reopened.document.resources[first.id].render() == first_bytes
        assert reopened.document.resources[source.id].render() == material_bytes
        session.undo()
        assert session.document.tokens() == before
    finally:
        dialog.close()
        host.close()
