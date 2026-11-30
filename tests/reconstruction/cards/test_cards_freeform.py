import pytest

from caelab_prep.reconstruction.cards import CardDocument, CardRegistry, LayoutChange

REGISTRY = CardRegistry.builtin()


def read(text):
    return CardDocument(text, REGISTRY.get(text.splitlines()[0], 2026), 2026)


def test_dt_free_tokens_edit_only_the_requested_span():
    source = "/DT\r\n  0.9, 1.0D-6  ! keep this tail\r\n"
    card = read(source)
    assert not card.errors
    assert card.get("r000[0].Tscale") == .9
    assert card.get("r000[0].Tmin") == 1e-6
    changed = card.edit({"r000[0].Tscale": .8})
    assert changed.text == source.replace("0.9", "0.8")


def test_null_repetition_and_one_repeated_value_edit():
    card = read("/DT\n2*0.5 ! tail\n")
    assert [f.value for f in card.fields] == [.5, .5]
    changed = card.edit({"r000[0].Tmin": .25})
    assert changed.text == "/DT\n0.5 0.25 ! tail\n"
    cleared = changed.edit({"r000[0].Tscale": None})
    assert cleared.text == "/DT\n1* 0.25 ! tail\n"
    assert [f.value for f in cleared.fields] == [None, .25]


def test_missing_null_and_comma_fields_keep_positions():
    card = read("/DT\n0.5 ! tail\n")
    changed = card.edit({"r000[0].Tmin": .25})
    assert changed.text == "/DT\n0.5 0.25 ! tail\n"
    card = read("/DT\n,0.25\n")
    assert [f.value for f in card.fields] == [None, .25]
    assert card.edit({"r000[0].Tscale": .5}).text == "/DT\n0.5,0.25\n"


def test_ams_header_condition_and_structural_edit():
    card = read("/DT/AMS/0001 # header\n0.9 1e-6\n.002\n")
    assert card.get("r001[0].Tol_AMS") == .002
    with pytest.raises(LayoutChange):
        card.edit({"header.Iflag": 2})
    changed = card.edit({"header.Iflag": 2}, allow_layout_change=True)
    assert changed.lines[0] == "/DT/AMS/2 # header\n"
    assert changed.get("r002[0].Niter") == 1000
    assert changed.get("r002[0].Nprint") == 0
    assert changed.lines[1:3] == card.lines[1:3]


def test_optional_failure_identifier_can_be_absent_then_added():
    source = "/FAIL/FABRIC/7\n" + f"{.2:20g}{.3:20g}{.4:20g}" + "\n" + f"{1:20d}\n"
    card = read(source)
    assert not card.errors
    assert "r002[0].fail_ID" not in card.values()
    changed = card.rebuild({"r002[0].fail_ID": 9})
    assert changed.get("r002[0].fail_ID") == 9
    assert changed.lines[:3] == card.lines
