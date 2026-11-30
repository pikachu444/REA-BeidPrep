"""Independent public-format examples: actual records, not generated self-checks.

Format facts: Altair 2026 keyword pages and OpenCourant public CFG/reader
commit b86362f3e70a24fd6bc0d7b0cfdfaf8dd810d592. No vendor source is bundled.
"""
import pytest

from caelab_prep.reconstruction.cards import CardDocument, CardError, CardRegistry, LayoutChange


def read(source, version=2026):
    return CardDocument(source, CardRegistry.builtin().get(source.splitlines()[0], version), version)


def field(card, name):
    found = [value for value in card.fields if value.spec.name == name]
    assert len(found) == 1, (name, [value.path for value in found])
    return found[0]


def ints(values):
    return "".join(f"{value:10d}" for value in values)


@pytest.mark.parametrize("keyword,element,rows", [
    ("/BEAM", "beam_ID", [[101, 1, 2, 3], [102, 4, 5, 6]]),
    ("/TRUSS", "truss_ID", [[101, 1, 2], [102, 4, 5]]),
    ("/SPRING", "sprg_ID", [[101, 1, 2], [102, 4, 5]]),
    ("/SPHCEL", "node_ID", [[101], [102]]),
])
def test_public_native_element_arrays_continue_to_keyword_end(keyword, element, rows):
    source = f"{keyword}/7\n# first\n{ints(rows[0])}\n# second\n{ints(rows[1])}\n"
    card = read(source)
    assert not card.errors and not card.unmodeled_lines
    identifiers = [value for value in card.fields if value.spec.name == element]
    assert [value.value for value in identifiers] == [101, 102]
    changed = card.edit({identifiers[1].path: 109})
    assert changed.lines[:-1] == card.lines[:-1]
    assert changed.lines[-1][10:] == card.lines[-1][10:]
    assert changed.lines[-1][:10] == f"{109:10d}"


def test_public_sphcel_optional_mass_and_volume_are_versioned_and_lossless():
    source = "/SPHCEL/7\n" + ints([101, 1]) + f"{.25:20.12g}\n" + ints([102, 2]) + f"{.0125:20.12g}\n"
    card = read(source, 2026)
    assert not card.errors and not card.unmodeled_lines
    masses = [value for value in card.fields if value.spec.name == "Mass"]
    assert [value.value for value in masses] == [.25, .0125]
    changed = card.edit({masses[1].path: .02})
    assert changed.lines[:2] == card.lines[:2]
    assert changed.lines[2][:20] == card.lines[2][:20]
    assert float(changed.lines[2][20:40]) == .02
    assert not any(value.spec.name in ("Type", "Mass") for value in read("/SPHCEL/7\n" + ints([101]) + "\n", 2022).fields)


@pytest.mark.parametrize("family,member", [("GRQUAD", "QUAD"), ("GRTRIA", "TRIA")])
def test_public_2d_solid_groups_have_exact_family_identity_and_eof_members(family, member):
    source = f"/{family}/{member}/7/2\r\n2D solid group\r\n" + ints(range(101, 111)) + "\r\n" + ints([111, -101]) + "\r\n"
    card = read(source)
    assert not card.errors and not card.unmodeled_lines
    name = family.lower() + "_ID"
    assert card.schema.header_references[name] == family
    assert card.schema.header_roles[name] == "identity"
    values = [value for value in card.fields if value.spec.reference == "ELEM"]
    assert [value.value for value in values if value.value is not None] == list(range(101, 112)) + [-101]
    assert all(value.spec.negative_semantics == "subtract" for value in values)
    assert card.edit({}).text == source


def reals(values):
    return "".join(f"{value:20.10g}" for value in values)


@pytest.mark.parametrize("keyword,element,nodes", [
    ("/TETRA4","tetra_ID",4), ("/QUAD","quad_ID",4), ("/PENTA6","penta_ID",6),
])
def test_public_first_element_record_is_not_a_duplicate_part_header(keyword, element, nodes):
    source = f"{keyword}/7\r\n# first element\r\n" + ints([101,*range(1,nodes+1)]) + "\r\n"
    card = read(source)
    assert not card.errors and not card.unmodeled_lines
    assert card.get("header.part_id") == 7
    assert field(card,element).value == 101
    assert [field(card,f"node_ID{i}").value for i in range(1,nodes+1)] == list(range(1,nodes+1))
    changed = card.edit({field(card,"node_ID1").path:99})
    assert changed.lines[:2] == card.lines[:2]
    assert changed.lines[2][:10] == card.lines[2][:10]
    assert changed.lines[2][20:] == card.lines[2][20:]


def test_public_tetra10_two_line_element_groups():
    source = "/TETRA10/7\n" + ints([101])+"\n"+ints(range(1,11))+"\n"+ints([102])+"\n"+ints(range(11,21))+"\n"
    card = read(source)
    assert not card.errors and not card.unmodeled_lines
    assert [f.value for f in card.fields if f.spec.name == "tetra_ID"] == [101,102]
    assert [f.value for f in card.fields if f.spec.name == "node_ID10"] == [10,20]


@pytest.mark.parametrize("keyword", ["/GRNOD/NODE","/GRNOD/GENE","/GRNOD/GRNOD","/GRNOD/PART","/GRNOD/SURF","/GRBEAM/BEAM","/GRBRIC/BRIC","/GRPART/PART","/GRSH3N/SH3N","/GRSHEL/SHEL"])
def test_public_group_list_continues_beyond_one_record(keyword):
    # GENE represents six pairs; the others represent twelve identifiers.
    source = f"{keyword}/7\npublic group\n" + ints(range(1,11))+"\n"+ints([11,12])+"\n"
    card = read(source)
    assert not card.errors and not card.unmodeled_lines
    values = [f.value for row in card.rows[1:] for f in row.fields if f.value is not None]
    assert values == list(range(1,13))
    assert card.edit({}).text == source


@pytest.mark.parametrize("keyword,node_count",[("/SURF/SEG",4),("/LINE/SEG",2)])
def test_public_segment_cards_model_every_segment_record(keyword,node_count):
    source=f"{keyword}/7\nsegments\n"+ints([101,*range(1,node_count+1)])+"\n"+ints([102,*range(5,node_count+5)])+"\n"
    card=read(source)
    assert not card.errors and not card.unmodeled_lines
    assert [f.value for f in card.fields if f.spec.name=='seg_id']==[101,102]
    assert card.edit({}).text==source


def test_public_gruneisen_initial_pressure_and_shift_are_real_fields():
    source = "/EOS/GRUNEISEN/3\nEOS\n" + reals([4000,1.5,.1,0])+"\n"+reals([1.9,.5,2])+"\n"+reals([120000,-10000])+"\n"
    card = read(source)
    assert not card.errors and not card.unmodeled_lines
    assert field(card,"P0").value == 120000
    assert field(card,"PSH").value == -10000
    changed = card.edit({field(card,"P0").path:130000.})
    assert changed.lines[:-1] == card.lines[:-1]
    assert changed.lines[-1][20:] == card.lines[-1][20:]


def test_public_failure_identifier_is_optional_and_editable():
    source = "/FAIL/FABRIC/3\n" + reals([.1,.01,.2,.02]) + " "*10+ints([2])+"\n"+f"{7:20d}\n"
    absent = read(source)
    assert not absent.errors and not absent.unmodeled_lines
    assert not any(f.spec.name == "fail_ID" for f in absent.fields)
    present = read(source + ints([23])+"\n")
    assert field(present,"fail_ID").value == 23
    changed = present.edit({field(present,"fail_ID").path:24})
    assert changed.lines[:-1] == present.lines[:-1]
    assert field(changed,"fail_ID").value == 24


def test_public_engine_free_data_tokens_preserve_unedited_spelling():
    source = "/DT\r\n# source spelling\r\n\t0.900000  1.0D-6\r\n"
    card = read(source)
    assert not card.errors
    assert field(card,"Tscale").value == .9
    assert field(card,"Tmin").value == 1e-6
    changed = card.edit({field(card,"Tmin").path:2e-6})
    assert changed.lines[:2] == card.lines[:2]
    assert changed.lines[2].startswith("\t0.900000  ")
    assert changed.lines[2].endswith("\r\n")
    assert field(changed,"Tmin").value == 2e-6


def test_public_ams_flag_additional_records_and_structural_change():
    source = "/DT/AMS/2\n0.67 1.0e-6\n0.001\n1000 10\n"
    card = read(source)
    assert not card.errors and not card.unmodeled_lines
    assert field(card,"Tol_AMS").value == .001
    assert field(card,"Niter").value == 1000
    assert field(card,"Nprint").value == 10
    with pytest.raises(LayoutChange):
        card.edit({"header.Iflag":1})
    changed = card.edit({"header.Iflag":1}, allow_layout_change=True)
    assert changed.lines[1:3] == card.lines[1:3]
    assert len(changed.lines) == 3
    assert not any(f.spec.name == "Niter" for f in changed.fields)


def test_public_tshell_direction_code_rejects_words():
    schema = CardRegistry.builtin().get("/PROP/TYPE20",2026)
    direction = next(f for row in schema.rows for f in row.fields if f.name == "I_cstr")
    assert direction.format("001").strip() == "001"
    with pytest.raises(CardError):
        direction.format("banana")


def test_public_function_header_registers_defined_curve_identity():
    from caelab_prep.application import PrepSession
    from caelab_prep.reconstruction.cards.session import check_references
    session = PrepSession()
    session.new_document("public function identity", {"mass":"Mg","length":"mm","time":"s"})
    session.create_curve("load ramp", [(0.,0.),(1.,1.)], native_id=17)
    assert any(card["keyword"] == "/FUNCT/17" for card in session.list_cards())
    result = check_references(session, version=2026)
    assert not result["parse_errors"]
    assert result["identity_count"] == 1
