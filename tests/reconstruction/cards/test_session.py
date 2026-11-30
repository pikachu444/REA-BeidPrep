import pytest

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.cards import CardDocument, CardRegistry, CardError
from caelab_prep.reconstruction.cards.session import capture, check_references, commit


def material_session():
    session = PrepSession()
    session.new_document("Cards", {"mass": "kg", "length": "mm", "time": "ms"})
    result = session.create_material("Steel", 1e-6, 210000., .3)
    return session, result["card_id"]


def draft(session, card_id):
    target = capture(session, card_id)
    schema = CardRegistry.builtin().get(target.source.splitlines()[0], target.version)
    return target, CardDocument(target.source, schema, target.version)


def test_one_command_edit_undo_redo_and_project_roundtrip(tmp_path):
    session, identity = material_session()
    target, card = draft(session, identity)
    before = session.document.tokens()
    value = next(f for f in card.fields if f.spec.name == "E")
    candidate = card.edit({value.path: 195000.})
    result = commit(session, target, candidate)
    assert result["card_id"] == identity
    assert session.card_text(identity) == candidate.text
    session.undo()
    assert session.document.tokens() == before
    session.redo()
    path = tmp_path / "cards.caeprep"
    session.save_project(path)
    opened = PrepSession(); opened.open_project(path)
    assert opened.card_text(identity) == candidate.text


def test_header_edit_replaces_one_identity_and_is_atomic():
    session, identity = material_session()
    target, card = draft(session, identity)
    before = session.document.tokens()
    field = next(f for f in card.fields if f.spec.role == "identity" and f.spec.reference == "MAT")
    result = commit(session, target, card.edit({field.path: 99}))
    assert result["card_id"] != identity
    assert not any(item["id"] == identity for item in session.list_cards())
    assert session.card_text(result["card_id"]).splitlines()[1:] == target.source.splitlines()[1:]
    session.undo(); assert session.document.tokens() == before
    session.redo(); assert session.card_text(result["card_id"]).startswith("/MAT/LAW1/99")


def test_stale_draft_rejected_without_partial_change():
    session, identity = material_session()
    target, card = draft(session, identity)
    session.create_material("Other", 1e-6, 120000., .3)
    before = session.document.tokens()
    value = next(f for f in card.fields if f.spec.name == "E")
    with pytest.raises(Exception, match="changed"):
        commit(session, target, card.edit({value.path: 1.}))
    assert session.document.tokens() == before


def test_duplicate_native_id_is_reported_without_renumbering():
    session, identity = material_session()
    other = session.create_material("Other", 1e-6, 120000., .3)["card_id"]
    target, card = draft(session, other)
    field = next(f for f in card.fields if f.spec.role == "identity" and f.spec.reference == "MAT")
    commit(session, target, card.edit({field.path: 1}))
    diagnostics = check_references(session)
    duplicate = next(group for group in diagnostics["duplicates"] if group[0]["namespace"] == "MAT")
    assert len(duplicate) == 2 and all(item["native_id"] == 1 for item in duplicate)


def test_header_change_preserves_card_comments_exactly_once(tmp_path):
    path = tmp_path / "source.rad"
    source = ("/BEGIN\r\ncomment fixture\r\n      2026\r\n                  kg                  mm                  ms\r\n"
              "                  kg                  mm                  ms\r\n/MAT/LAW1/1\r\n# material comment\r\nsteel\r\n"
              + f"{1e-6:20g}\r\n{210000.:20g}{.3:20g}\r\n" + "/END\r\n")
    path.write_bytes(source.encode("latin1"))
    session = PrepSession(); session.open_rad(str(path))
    identity = next(item["id"] for item in session.list_cards() if item["keyword"].startswith("/MAT"))
    target, card = draft(session, identity)
    field = next(f for f in card.fields if f.spec.role == "identity" and f.spec.reference == "MAT")
    result = commit(session, target, card.edit({field.path: 2}))
    rendered = session.document.resources[target.resource_id].render().decode("latin1")
    assert rendered.count("# material comment") == 1
    assert rendered == source.replace("/MAT/LAW1/1", "/MAT/LAW1/2")
    session.undo()
    assert session.document.resources[target.resource_id].render() == source.encode("latin1")


def test_engine_edit_preserves_trailing_include_and_project_binding(tmp_path):
    includes = tmp_path / "sub"; includes.mkdir()
    (includes / "engine.inc").write_text("/DT\n0.9 1e-6\n")
    path = tmp_path / "model_0001.rad"
    source = "/RUN/model/1\r\n0.01\r\n#include sub/engine.inc\r\n/END\r\n"
    path.write_bytes(source.encode("latin1"))
    session = PrepSession(); session.open_rad(str(path))
    identity = next(item["id"] for item in session.list_cards() if item["keyword"].startswith("/RUN"))
    target = capture(session, identity, version=2026)
    card = CardDocument(target.source, CardRegistry.builtin().get("/RUN", 2026), 2026)
    assert "#include" not in card.text
    stop = next(field for field in card.fields if field.spec.name == "Tstop")
    commit(session, target, card.edit({stop.path: .02}))
    expected = source.replace("0.01", "0.02").encode("latin1")
    assert session.document.resources[target.resource_id].render() == expected
    saved = tmp_path / "engine.caeprep"; session.save_project(saved)
    reopened = PrepSession(); reopened.open_project(saved)
    assert reopened.document.resources[target.resource_id].render() == expected
    assert len([resource for resource in reopened.document.resources.values()
                if getattr(resource, "is_include", False)]) == 1
    session.undo()
    assert session.document.resources[target.resource_id].render() == source.encode("latin1")


def test_run_file_identity_is_display_only_in_card_editor():
    schema = CardRegistry.builtin().get("/RUN", 2026)
    card = CardDocument("/RUN/model/1\n0.01\n", schema, 2026)
    assert all(field.spec.readonly for field in card.fields if field.path.startswith("header."))
    with pytest.raises(CardError, match="run-file identity"):
        card.edit({"header.run_name": "other"})
    with pytest.raises(CardError, match="run-file identity"):
        card.rebuild({"header.run_number": 2})
