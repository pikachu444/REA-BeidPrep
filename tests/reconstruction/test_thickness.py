"""Explicit native thickness values, reference identities and format edits."""
import numpy as np
import pytest

from caelab_prep.cae_core import PrepError
from caelab_prep.reconstruction.thickness import thickness_cards, apply_shell_thickness
from caelab_prep.reconstruction.cards import CardDocument, CardRegistry


BLOCKS = {"quad": np.array([[0, 1, 2, 3], [4, 5, 6, 7]]), "triangle": np.array([[8, 9, 10]])}


def test_mixed_shell_thickness_native_records_follow_allocated_element_order():
    values = np.array([.125, .25, .5])
    texts = thickness_cards(BLOCKS, [101, 909, 8001], values, property_keyword="/PROP/SHELL/17", newline="\r\n")
    assert [text.splitlines()[0] for text in texts] == ["/INISHE/THICK", "/INISH3/THICK"]
    actual = []
    for text in texts:
        assert text.endswith("\r\n")
        doc = CardDocument(text, CardRegistry.builtin().get(text.splitlines()[0], 2024), 2024)
        assert not doc.errors and not doc.unmodeled_lines
        assert doc.edit({}).text == text
        for row in doc.rows:
            fields = {field.spec.name: field for field in row.fields}
            assert fields["shell_ID"].spec.reference == "ELEM"
            assert fields["shell_ID"].spec.role == "reference"
            actual.append((fields["shell_ID"].value, fields["Thick"].value))
    assert actual == [(101, .125), (909, .25), (8001, .5)]
    np.testing.assert_array_equal(values, [.125, .25, .5])


def test_thickness_mapping_and_optional_native_unit_use_the_same_contract():
    texts = thickness_cards(BLOCKS, [101, 909, 8001], {"triangle": [.5], "quad": [.125, .25]},
                            property_keyword="TYPE1", unit_id=7)
    assert texts[0].startswith("/INISHE/THICK/7\n")
    assert texts[1].startswith("/INISH3/THICK/7\n")
    doc = CardDocument(texts[1], CardRegistry.builtin().get("/INISH3/THICK/7", 2026), 2026)
    thickness = next(field for field in doc.fields if field.spec.name == "Thick")
    changed = doc.edit({thickness.path: .75})
    assert changed.lines[0] == doc.lines[0]
    assert changed.lines[1][:30] == doc.lines[1][:30]
    assert float(changed.lines[1][30:50]) == .75


@pytest.mark.parametrize("family", ["TYPE11", "SH_SANDW", "/PROP/TYPE16/9", "SH_FABR", "SOLID"])
def test_incompatible_property_is_explicitly_rejected(family):
    with pytest.raises(PrepError, match="thickness"):
        thickness_cards(BLOCKS, [1, 2, 3], [.1, .2, .3], property_keyword=family)


@pytest.mark.parametrize("values", [[.1, .2], [.1, .2, 0.], [.1, .2, -.3], [.1, .2, np.nan],
                                    [.1, .2, np.inf], [True, False, True], np.array([1+1j, 2, 3]),
                                    {"quad": [.1, .2]}, "0.1"])
def test_missing_or_nonphysical_thickness_never_gets_a_guessed_default(values):
    with pytest.raises(PrepError):
        thickness_cards(BLOCKS, [1, 2, 3], values, property_keyword="SHELL")


@pytest.mark.parametrize("ids", [[1, 2], [1, 2, 2], [0, 2, 3], [1., 2., 3.], [1, 2, 10000000000]])
def test_invalid_native_element_identity_is_rejected(ids):
    with pytest.raises(PrepError):
        thickness_cards(BLOCKS, ids, [.1, .2, .3], property_keyword="SHELL")


def test_reference_thickness_changes_only_native_thick_columns_and_matches_ids():
    quad = "/SHELL/5\r\n# native comment\r\n" + "".join(f"{value:10d}" for value in (101, 1, 2, 3, 4))
    quad += " "*10 + f"{12.5:20g}" + f"{1.:20g}" + "$ keep tail\r\n"
    quad += "".join(f"{value:10d}" for value in (909, 5, 6, 7, 8)) + "\r\n"
    tri = "/SH3N/5\n" + "".join(f"{value:10d}" for value in (8001, 9, 10, 11))
    texts = ["/PART/5\nunchanged\n         1         1\n", quad, tri]
    output = apply_shell_thickness(texts, BLOCKS, [101, 909, 8001], [.1, .2, .3], property_keyword="/PROP/SHELL/1")
    assert output[0] == texts[0]
    assert output[1].splitlines(keepends=True)[:2] == texts[1].splitlines(keepends=True)[:2]
    first = output[1].splitlines(keepends=True)[2]
    assert first[:80] == texts[1].splitlines(keepends=True)[2][:80]
    assert first[100:] == "$ keep tail\r\n"
    assert float(first[80:100]) == .1
    assert float(output[1].splitlines()[3][80:100]) == .2
    assert float(output[2].splitlines()[1][80:100]) == .3
    assert not output[2].endswith("\n")
    assert texts[2] == tri


@pytest.mark.parametrize("source", ["/SHELL/1\n", "/SH3N/1\n"+f"{1:10d}{2:10d}{3:10d}{4:10d}\n",
                                     "/SHELL/1\n"+("".join(f"{n:10d}" for n in (1, 1, 2, 3, 4))+"\n")*2])
def test_reference_thickness_rejects_missing_wrong_family_or_duplicate_rows(source):
    with pytest.raises(PrepError):
        apply_shell_thickness([source], {"quad": np.array([[0, 1, 2, 3]])}, [1], [.1], property_keyword="SHELL")
