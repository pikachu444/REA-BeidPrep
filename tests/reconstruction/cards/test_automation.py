from types import SimpleNamespace
import pytest

from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.cards import CardRegistry, create_card
from caelab_prep.reconstruction.cards.automation import CardsAutomation
from caelab_prep.reconstruction.cards.session import capture


def user(value): return {"value": value, "provenance": {"kind": "user"}}


def request(keyword, identifier, fields=None):
    schema = CardRegistry.builtin().get(keyword, 2024)
    header = {"header." + schema.header_fields[0]: identifier}
    draft = create_card(schema, header, version=2024, use_defaults=False)
    values = {key: user(value) for key, value in header.items()}
    for name, value in (fields or {}).items():
        path = next(field.path for field in draft.fields if field.spec.name == name)
        values[path] = user(value)
    return {"keyword": keyword, "version": 2024, "values": values}


def setup():
    session = PrepSession()
    session.new_document("Automation", {"mass": "kg", "length": "mm", "time": "ms"})
    host = SimpleNamespace(session=session, _busy=False, refresh_document=lambda **kwargs: None)
    return session, CardsAutomation(host, None)


def batch():
    return [request("/PART", 11, {"part_title": "Part", "mat_ID": 7, "prop_ID": 9}),
            request("/MAT/LAW1", 7, {"mat_title": "Material", "rho_i": 1e-6, "E": 100000.}),
            request("/PROP/TYPE1", 9, {"prop_title": "Property", "Thick": 1.})]


def test_out_of_order_references_batch_one_undo_and_no_guessed_defaults():
    session, adapter = setup()
    before = session.document.tokens(); revision = session.document.revision
    result = adapter.dispatch("cards.create_batch", {"cards": batch()})
    assert len(result["cards"]) == 3 and session.document.revision == revision + 1
    material = next(card for card in result["cards"] if card["keyword"].startswith("/MAT"))
    assert material["values"]["r002[0].nu"] is None
    prop = next(card for card in result["cards"] if card["keyword"].startswith("/PROP"))
    assert prop["values"]["r003[0].Ipos"] is None  # schema default is 0, not written
    assert adapter.read(material["card_id"], fields=["r002[0].E"])["fields"][0]["value"] == 100000.
    session.undo(); assert session.document.tokens() == before
    session.redo(); assert len(session.list_cards()) == 5


@pytest.mark.parametrize("bad", ["missing_reference", "duplicate_id", "wrong_type", "missing_provenance", "zero_id", "negative_id"])
def test_invalid_batch_never_partially_mutates_document(bad):
    session, adapter = setup(); cards = batch(); before = session.document.tokens()
    if bad == "missing_reference": cards[0]["values"]["r001[0].mat_ID"] = user(999)
    elif bad == "duplicate_id": cards.append(request("/MAT/LAW1", 7))
    elif bad == "wrong_type": cards[1]["values"]["r002[0].E"] = user("not a number")
    elif bad == "missing_provenance": cards[1]["values"]["r002[0].E"] = {"value": 100000.}
    else: cards[1]["values"]["header.mat_ID"] = user(0 if bad == "zero_id" else -7)
    with pytest.raises(PrepError): adapter.dispatch("cards.create_batch", {"cards": cards})
    assert session.document.tokens() == before


def test_document_value_provenance_is_checked_against_current_source():
    session, adapter = setup()
    source = session.create_material("Source", 1e-6, 123000., .3)["card_id"]
    cards = [request("/MAT/LAW1", 7, {"E": 123000.})]
    cards[0]["values"]["r002[0].E"]["provenance"] = {"kind": "document", "card_id": source, "path": "r002[0].E"}
    result = adapter.dispatch("cards.create_batch", {"cards": cards})
    assert result["cards"][0]["values"]["r002[0].E"] == 123000.
    cards[0]["values"]["header.mat_ID"] = user(8)
    cards[0]["values"]["r002[0].E"]["value"] = 123001.
    before = session.document.tokens()
    with pytest.raises(PrepError, match="source"):
        adapter.dispatch("cards.create_batch", {"cards": cards})
    assert session.document.tokens() == before


def test_search_is_bounded_and_unknown_parameters_rejected():
    session, adapter = setup()
    for i in range(7): session.create_material(str(i), 1e-6, 1., .3)
    assert len(adapter.dispatch("cards.search", {"keyword": "/MAT"})["items"]) == 5
    with pytest.raises(PrepError): adapter.dispatch("cards.search", {"limit": 6})
    with pytest.raises(PrepError): adapter.dispatch("cards.describe_type", {"keyword": "/NODE", "anything": True})


def test_batch_cannot_write_solver_initial_state_include(tmp_path):
    (tmp_path / "model.sta").write_text("/NODE\n" + f"{1:10d}{0.:20g}{0.:20g}{0.:20g}\n")
    main = tmp_path / "model.rad"
    main.write_text("/BEGIN\nreadonly fixture\n      2024\n                  kg                  mm                  ms\n"
                    "                  kg                  mm                  ms\n#include model.sta\n/END\n")
    session, adapter = setup(); session.open_rad(str(main))
    resource = next(resource for resource in session.document.resources.values() if resource.is_include)
    card = request("/MAT/LAW1", 7); card["resource_id"] = resource.id
    before = session.document.tokens()
    with pytest.raises(PrepError, match="read-only"):
        adapter.dispatch("cards.create_batch", {"cards": [card]})
    assert session.document.tokens() == before


def test_engine_creation_uses_engine_graph_and_rejects_starter_destination():
    from caelab_prep.reconstruction.files.native import create_engine
    session, adapter = setup()
    item = {"keyword": "/DT", "values": {"r000[0].Tscale": user(.45), "r000[0].Tmin": user(0.)}}
    with pytest.raises(PrepError, match="Engine file"):
        adapter.dispatch("cards.create_batch", {"cards": [item]})
    engine = create_engine(session, "automation", .01)
    before = session.document.tokens()
    item["resource_id"] = session._root_id
    with pytest.raises(PrepError, match="requires a Engine file"):
        adapter.dispatch("cards.create_batch", {"cards": [item]})
    assert session.document.tokens() == before
    item.pop("resource_id")
    result = adapter.dispatch("cards.create_batch", {"cards": [item]})
    assert result["cards"][0]["resource_id"] == engine["resource_id"]
    assert result["cards"][0]["values"]["r000[0].Tscale"] == .45


def test_huge_numeric_value_is_a_validation_error_without_partial_write():
    session, adapter = setup(); before = session.document.tokens()
    with pytest.raises(PrepError, match="finite"):
        adapter.dispatch("cards.create_batch", {"cards": [request("/MAT/LAW1", 7, {"E": 10 ** 400})]})
    assert session.document.tokens() == before
