"""Compare independent attachment behavior with isolated original observations."""

import json
from pathlib import Path

import pytest

from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.cards import CardError
from caelab_prep.reconstruction.cards.material_attachment import (
    commit_attachment, prepare_attachment,
)


RECEIPT = json.loads((Path(__file__).parent / "fixtures/material_attachment_oracle.json").read_text())
CASES = RECEIPT["observations"]


def block(header):
    return header + "\n" + ("Own material\n" + f"{1e-6:20g}\n{1000:20g}{.3:20g}\n" if header.startswith("/MAT/") else "")


def model(tmp_path, headers):
    path = tmp_path / "own.rad"
    path.write_text("/BEGIN\nOwn observation\n      2026\n" + "".join(block(h) for h in headers))
    session = PrepSession()
    session.open_rad(path)
    return session


def material(session, suffix="71/9"):
    return next(c["id"] for c in session.list_cards() if c["keyword"] == "/MAT/LAW1/" + suffix)


@pytest.mark.parametrize("case", CASES["blank"])
def test_original_blank_body_native_id_and_no_inherited_unit(tmp_path, case):
    suffix = "/".join(case["material_suffixes"])
    session = model(tmp_path, ["/MAT/LAW1/" + suffix, "/END"])
    before = session.document.tokens()
    draft = prepare_attachment(session, material(session, suffix), case["keyword"])
    assert draft.material_id == case["material_id"]
    assert draft.candidate.text.splitlines()[0] == case["created_header"]
    assert case["body_nonblank"] == {}
    assert all(not field.text.strip() for field in draft.candidate.fields if not field.path.startswith("header."))
    assert session.document.tokens() == before and case["project_unchanged"]


@pytest.mark.parametrize("case", CASES["options"])
def test_original_multiple_failure_and_singleton_eos_after_admission(tmp_path, case):
    headers = ["/MAT/LAW1/71/9"]
    if case["existing"]:
        headers.append(case["existing"] + "/71")
    session = model(tmp_path, headers + ["/END"])
    for family in case["families"]:
        for option in family["types"]:
            if option["creatable"]:
                draft = prepare_attachment(session, material(session), option["keyword"])
                assert len(draft.existing) == family["existing"]
            else:
                with pytest.raises(CardError, match="already has /EOS"):
                    prepare_attachment(session, material(session), option["keyword"])


@pytest.mark.parametrize("case", CASES["placement"])
def test_original_material_placement_and_include_preservation(tmp_path, case):
    headers = list(case["before"])
    included = case["mode"] in ("include", "protected_include")
    expected = list(case["after"])
    if included:
        name = "material.sta" if case["mode"] == "protected_include" else "material.inc"
        original = block(headers.pop(0)).encode()
        (tmp_path / name).write_bytes(original)
        headers.insert(0, "#include " + name)
        expected.pop(0)
    session = model(tmp_path, headers)
    draft = prepare_attachment(session, material(session), "/FAIL/JOHNSON")
    assert (draft.after_id is not None) == case["position"][1]
    commit_attachment(session, draft)
    root = session.document.resources[session._root_id]
    assert [c.keyword for c in root.cards if c.keyword != "/BEGIN"] == expected
    if included:
        assert (tmp_path / name).read_bytes() == original
        assert session._find_card(material(session)).render() == original
    if case["mode"] == "after_end":
        assert "will not be read" in draft.placement


@pytest.mark.parametrize("case", CASES["identity"])
def test_identity_observations_and_explicit_positive_native_id_requirement(tmp_path, case):
    suffix = "/".join(case["suffixes"])
    header = "/MAT/LAW1" + ("/" + suffix if suffix else "")
    session = model(tmp_path, [header, "/END"])
    mat = next(c["id"] for c in session.list_cards() if c["keyword"] == header)
    if case["material_id"] is None or case["material_id"] <= 0:
        # The isolated original helper returns zero; the product deliberately
        # requires a positive solver identity before it can create a card.
        with pytest.raises(CardError):
            prepare_attachment(session, mat, "/FAIL/BIQUAD")
    else:
        assert prepare_attachment(session, mat, "/FAIL/BIQUAD").material_id == case["material_id"]
