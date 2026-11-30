import pytest

from caelab_prep.reconstruction.cards import CardDocument, CardError, CardRegistry, create_card


REGISTRY = CardRegistry.builtin()


def field_path(card, name):
    return next(f.path for f in card.fields if f.spec.name == name)


@pytest.mark.parametrize("keyword", REGISTRY.keywords())
def test_every_native_template_constructs_and_roundtrips(keyword):
    schema = REGISTRY.get(keyword, 2026)
    header = {"header." + name: "X" if schema.header_kinds.get(name) == "text" else 1
              for name in schema.header_fields}
    counts = {row.key: 2 for row in schema.rows if row.repeats is None}
    card = create_card(schema, header, version=2026, repeat_counts=counts)
    if schema.skip_blank_lines:
        # Empty array records are drafts, not entities in a native source file.
        values = {}
        for index, row in enumerate(card.rows):
            if row.fields and all(value.value in (None, "") for value in row.fields):
                first = row.fields[0]
                values[first.path] = "Example" if first.spec.kind == "text" else index + 1
        card = card.edit(values, allow_layout_change=True)
    assert not card.errors
    assert not card.unmodeled_lines
    assert CardDocument(card.text, schema, 2026).values() == card.values()
    assert card.edit({}).text == card.text


def test_node_native_layout_and_part_header_reference():
    node = REGISTRY.get("/NODE", 2026)
    source = "/NODE\n" + f"{71:10d}{1.2:20.9E}{-3.4:20.9E}{5.6:20.9E}\n"
    card = CardDocument(source, node, 2026)
    actual = [(f.spec.start, f.spec.width, f.value) for f in card.fields]
    assert actual == [(0, 10, 71), (10, 20, 1.2), (30, 20, -3.4), (50, 20, 5.6)]
    shell = REGISTRY.get("/SHELL/90", 2026)
    card = CardDocument("/SHELL/90\n" + "".join(f"{v:10d}" for v in (7, 1, 2, 3, 4)) + "\n", shell, 2026)
    header = card.fields[0]
    assert header.spec.reference == "PART" and header.spec.role == "reference"
    assert card.edit({header.path: 91}).lines[1:] == card.lines[1:]


def test_bcs_native_dof_positions_and_rejection():
    schema = REGISTRY.get("/BCS/1", 2026)
    source = "/BCS/1\nconstraints\n" + "   101 111" + f"{0:10d}{40:10d}\n"
    card = CardDocument(source, schema, 2026)
    path = field_path(card, "Trarot")
    assert card.get(path) == "101111"
    changed = card.edit({path: "001010"})
    assert changed.lines[2][:10] == "   001 010"
    assert changed.lines[2][10:] == card.lines[2][10:]
    with pytest.raises(CardError, match="six"):
        card.edit({path: "123456"})


def test_mpc_has_no_fictitious_count_field():
    schema = REGISTRY.get("/MPC/12", 2026)
    source = "/MPC/12\nrelation\n" + "".join(
        f"{node:10d}{dof:10d}{0:10d}{weight:20.8E}\n"
        for node, dof, weight in [(1, 1, 1.), (2, 1, -1.), (3, 2, .5)])
    card = CardDocument(source, schema, 2026)
    assert len(card.rows) == 4
    assert not card.errors and not card.unmodeled_lines
    assert card.text == source


def test_material_name_and_history_name_public_column_limits():
    material = REGISTRY.get("/MAT/PLAS_PREDEF/1", 2026)
    named = next(f for r in material.rows for f in r.fields if f.name == "Material_name")
    assert named.width == 20
    for keyword, name in [("/TH/NODE", "node_name"), ("/TH/BRIC", "elem_name")]:
        schema = REGISTRY.get(keyword, 2026)
        named = next(f for r in schema.rows for f in r.fields if f.name == name)
        assert (named.start, named.width) == (20, 50)


def test_solid_property_optional_last_row_changes_in_2025():
    schema = REGISTRY.get("/PROP/TYPE14", 2024)
    source = create_card(schema, {"header.prop_ID": 1}, version=2024,
                         optional_rows={"r004": False}).text
    legacy = CardDocument(source, schema, 2024)
    assert not legacy.errors and all(row.path != "r004[0]" for row in legacy.rows)
    with pytest.raises(CardError, match="missing row r004"):
        CardDocument(source, REGISTRY.get("/PROP/TYPE14", 2026), 2026)


@pytest.mark.parametrize("version", [41, 42, 44])
def test_legacy_node_native_widths_and_lossless_edit(version):
    source = "/NODE\r\n" + f"{71:8d}{1.2:16.9E}{-3.4:16.9E}{5.6:16.9E}\r\n"
    card = CardDocument(source, REGISTRY.get("/NODE", version), version)
    assert [(f.spec.start, f.spec.width) for f in card.fields] == [(0, 8), (8, 16), (24, 16), (40, 16)]
    assert card.get("r000[0].Xc") == 1.2
    changed = card.edit({"r000[0].Yc": 9.5})
    assert changed.lines[1][:24] == card.lines[1][:24]
    assert changed.lines[1][40:] == card.lines[1][40:]
    assert changed.get("r000[0].Yc") == 9.5


def test_legacy_bcs_title_is_a_header_tail_and_numeric_row_is_not_lost():
    schema = REGISTRY.get("/BCS/5/Fixed edge", 41)
    source = "/BCS/5/Fixed edge\n" + f"{'101 111':>8}{2:8d}{3:8d}\n"
    card = CardDocument(source, schema, 41)
    assert card.get("header.bcs_title") == "Fixed edge"
    assert card.get("r001[0].Trarot") == "101111"
    assert card.get("r001[0].grnd_ID") == 3
    changed = card.edit({"header.bcs_title": "Pinned edge"})
    assert changed.lines[1:] == card.lines[1:] and changed.get("header.bcs_title") == "Pinned edge"
    with pytest.raises(CardError, match="40-character"):
        card.edit({"header.bcs_title": "x" * 41})
    created = create_card(schema, {"header.bcs_ID": 8, "header.bcs_title": "New edge",
                                  "r001[0].Trarot": "101111", "r001[0].grnd_ID": 3}, version=41)
    assert len(created.lines) == 2 and created.get("header.bcs_title") == "New edge"


@pytest.mark.parametrize("keyword,namespace", [("/GRSH3N/SH3N", "GRSH3N"), ("/GRSHEL/SHEL", "GRSHEL"),
                                              ("/GRBEAM/BEAM", "GRBEAM"), ("/GRBRIC/BRIC", "GRBRIC")])
def test_element_group_headers_define_exact_family_namespace(keyword, namespace):
    card = CardDocument(keyword + "/7\ngroup\n", REGISTRY.get(keyword, 2026), 2026)
    header = next(field for field in card.fields if field.path.startswith("header."))
    assert (header.spec.role, header.spec.reference) == ("identity", namespace)


@pytest.mark.parametrize("keyword,namespace,negative", [("/SURF/GRSHEL", "GRSHEL", "reverse"),
    ("/SURF/GRSH3N", "GRSH3N", "reverse"), ("/GRNOD/GRSH3N", "GRSH3N", "subtract"),
    ("/GRNOD/GRSHEL", "GRSHEL", "subtract")])
def test_shell_group_reference_sign_and_repeated_list(keyword, namespace, negative):
    source = keyword + "/9\ngroup\n" + f"{-7:10d}\n{8:10d}\n"
    card = CardDocument(source, REGISTRY.get(keyword, 2026), 2026)
    fields = [field for field in card.fields if field.spec.reference == namespace]
    assert [(field.value, field.spec.negative_semantics) for field in fields if field.value is not None] == [(-7, negative), (8, negative)]
    assert card.text == source and not card.unmodeled_lines
