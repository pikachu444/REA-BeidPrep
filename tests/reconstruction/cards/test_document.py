import pytest

from caelab_prep.reconstruction.cards import (CardDocument, CardError, CardSchema, Condition,
    FieldSpec, LayoutChange, RowSpec, VersionRange, create_card)


NODE = CardSchema("/NODE", (RowSpec("nodes", (
    FieldSpec("id", 0, 10, "id"), FieldSpec("x", 10, 20), FieldSpec("y", 30, 20),
    FieldSpec("z", 50, 20)), repeats=None),), header_fields=("unit_id",))


def test_node_roundtrip_and_edit_preserve_every_other_byte():
    source = "/NODE/0002\r\n# arbitrary comment\r\n" + f"{7:10d}{'1.25D+01':>20}{'-.3-2':>20}{'0':>20}" + "  trailing  \r\n"
    card = CardDocument(source, NODE)
    assert card.get("nodes[0].x") == 12.5
    assert card.get("nodes[0].y") == -.003
    assert card.edit({}).text == source
    changed = card.edit({"nodes[0].x": 2.5})
    assert changed.text[:source.index("        7") + 10] == source[:source.index("        7") + 10]
    assert changed.lines[2][:10] == card.lines[2][:10]
    assert changed.lines[2][30:] == card.lines[2][30:]
    assert changed.lines[:2] == card.lines[:2]
    assert card.text == source


def test_header_edit_keeps_alias_and_zero_padded_other_identifier():
    schema = CardSchema("/MAT/LAW1", (RowSpec("title", (FieldSpec("title", 0, 100, "text"),)),),
                        header_fields=("id", "unit"), aliases=("/MAT/ELAST",))
    card = CardDocument("/MAT/ELAST/0007/2  # suffix\nsteel", schema)
    changed = card.edit({"header.unit": 123})
    assert changed.text == "/MAT/ELAST/0007/123  # suffix\nsteel"


def test_invalid_source_is_preserved_and_can_be_repaired_atomically():
    source = "/NODE\n" + f"{1:10d}{'bad':>20}{0:20d}{0:20d}"
    card = CardDocument(source, NODE)
    assert card.errors and card.text == source
    with pytest.raises(CardError):
        card.edit({"nodes[0].x": 1, "nodes[0].id": 10**12})
    assert card.text == source
    changed = card.edit({"nodes[0].x": 1})
    assert not changed.errors
    assert changed.get("nodes[0].x") == 1


def variable_schema():
    return CardSchema("/TEST", (
        RowSpec("control", (FieldSpec("count", 0, 10, "integer"), FieldSpec("flag", 10, 10, "integer"))),
        RowSpec("samples", (FieldSpec("value", 0, 20),), repeats="count"),
        RowSpec("extra", (FieldSpec("factor", 0, 20, default=2.),), condition=Condition("flag", "==", 1)),
    ))


def test_structural_edit_is_explicit_preserves_comments_and_suffixes():
    schema = variable_schema()
    source = "/TEST\r\n# control\r\n" + f"{1:10d}{0:10d}" + "tail\r\n# sample\r\n" + f"{3:20d}"
    card = CardDocument(source, schema)
    with pytest.raises(LayoutChange):
        card.edit({"control[0].count": 2, "control[0].flag": 1})
    changed = card.edit({"control[0].count": 2, "control[0].flag": 1}, allow_layout_change=True)
    assert changed.get("samples[0].value") == 3
    assert changed.get("samples[1].value") is None
    assert changed.get("extra[0].factor") == 2
    assert "tail\r\n" in changed.text
    assert changed.text.count("# control") == changed.text.count("# sample") == 1
    assert not changed.text.endswith(("\n", "\r"))


def test_repeat_array_append_and_remove_retains_remaining_rows():
    card = CardDocument("/NODE\n" + f"{1:10d}{1:20d}{2:20d}{3:20d}\n", NODE)
    changed = card.rebuild({"nodes[1].id": 2, "nodes[1].x": 4., "nodes[1].y": 5., "nodes[1].z": 6.},
                           repeat_counts={"nodes": 2})
    assert changed.lines[1] == card.lines[1]
    assert changed.get("nodes[1].z") == 6.
    removed = changed.rebuild({}, repeat_counts={"nodes": 1})
    assert removed.text == card.text


def test_versioned_columns_and_unknown_edits_are_not_silently_accepted():
    schema = CardSchema("/TEST", (RowSpec("r", (FieldSpec("a", 0, 10, "integer"),
        FieldSpec("b", 10, 10, "integer", version=VersionRange(2025, None)))),))
    with pytest.raises(CardError, match="version"):
        CardDocument("/TEST\n         1         2\n", schema)
    old = CardDocument("/TEST\n         1         2\n", schema, 2024)
    assert len(old.fields) == 1
    with pytest.raises(CardError):
        old.edit({"r[0].b": 3})
    with pytest.raises(CardError):
        create_card(NODE, {"nodes[0].typo": 1}, repeat_counts={"nodes": 1})


def test_blank_default_and_explicit_zero_remain_distinct():
    schema = CardSchema("/TEST", (RowSpec("r", (FieldSpec("flag", 0, 10, "integer", default=1),)),))
    card = CardDocument("/TEST\n          \n", schema)
    assert card.get("r[0].flag") is None
    assert card.get("r[0].flag", effective=True) == 1
    changed = card.edit({"r[0].flag": 0})
    assert changed.get("r[0].flag") == 0


def test_native_utf8_title_measures_bytes_and_preserves_other_fields():
    field = FieldSpec("title", 0, 10, "text")
    native = field.format("재료")
    assert len(native.encode("latin1")) == 10
    assert field.parse(native) == "재료"
    with pytest.raises(CardError, match="fit"):
        field.format("재료 이름")
