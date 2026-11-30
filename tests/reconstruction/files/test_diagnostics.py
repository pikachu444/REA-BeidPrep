from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.adoption import append_generated_cards
from caelab_prep.reconstruction.files.diagnostics import (
    export_diagnostics,
    create_missing_parts,
)


def test_missing_part_reference_repaired_by_explicit_assignment_one_undo():
    s = PrepSession()
    s.new_document("Diagnostic model", {"mass": "Mg", "length": "mm", "time": "s"})
    s.create_material("Elastic", 1e-9, 2000, 0.3)
    s.create_shell_property("Shell", 1.0)
    append_generated_cards(
        s,
        [
            "/NODE\n         1                   0                   0                   0\n         2                   1                   0                   0\n         3                   0                   1                   0\n",
            "/SH3N/7\n        11         1         2         3\n",
        ],
    )
    before = s.document.tokens()
    rows = export_diagnostics(s)
    assert any(
        r["code"] == "dangling_reference" and r["namespace"] == "PART" and r["id"] == 7
        for r in rows
    ), rows
    create_missing_parts(s, {7: (1, 1)})
    assert not any(r["code"] == "dangling_reference" for r in export_diagnostics(s))
    s.undo()
    assert s.document.tokens() == before


def test_untouched_unknown_cards_preserved_but_edited_unknown_is_unproven(tmp_path):
    path = tmp_path / "opaque.rad"
    path.write_text(
        "/BEGIN\nOpaque\n      2024\n                  Mg                  mm                   s\n                  Mg                  mm                   s\n/UNVERIFIED/THING/1\noriginal\n/END\n"
    )
    s = PrepSession()
    s.open_rad(path)
    assert not any(r["code"] == "unverified_text_edit" for r in export_diagnostics(s))
    resource = s.document.resources[s._root_id]
    card = next(c for c in resource.cards if c.keyword.startswith("/UNVERIFIED"))
    s.dispatcher.execute(
        resource.id,
        resource.replaced_state(card.id, "/UNVERIFIED/THING/1\nchanged\n"),
        "Edit unknown",
    )
    assert any(r["code"] == "unverified_text_edit" for r in export_diagnostics(s))


def test_missing_begin_created_first_after_comments_before_includes_and_undo(tmp_path):
    from caelab_prep.reconstruction.files.native import open_native
    from caelab_prep.reconstruction.files.diagnostics import create_begin

    (tmp_path / "node.inc").write_text(
        "/NODE\n         1                   0                   0                   0\n"
    )
    path = tmp_path / "fragment.rad"
    path.write_bytes(b"# leading comment\r\n#include node.inc\r\n/END\r\n")
    s = PrepSession()
    open_native(s, path)
    before = s.document.tokens()
    create_begin(
        s, "Repaired", {"mass": "Mg", "length": "mm", "time": "s"}, version=140
    )
    raw = s.document.resources[s._root_id].render()
    assert (
        raw.index(b"# leading comment") < raw.index(b"/BEGIN") < raw.index(b"#include")
    )
    assert not any(r["code"] == "missing_begin" for r in export_diagnostics(s))
    s.export_rad(tmp_path / "out/repair.rad")
    s.undo()
    assert s.document.tokens() == before
