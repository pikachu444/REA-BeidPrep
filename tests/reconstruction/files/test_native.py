from pathlib import Path
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.files.native import (
    open_native,
    export_native,
    file_metadata,
    validate_readonly,
    stage_native,
)


def fixture(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    (root / "sub").mkdir()
    (root / "case_0000.rad").write_bytes(
        b"#RADIOSS STARTER\r\n/BEGIN\r\nTest\r\n      2026         0\r\n                  Mg                  mm                   s\r\n                  Mg                  mm                   s\r\n#include sub/nodes.inc\r\n#include state.sta\r\n/END\r\n"
    )
    (root / "sub/nodes.inc").write_bytes(
        b"# nodes retain whitespace\r\n/NODE\r\n         1                   0                   0                   0\r\n"
    )
    (root / "state.sta").write_bytes(
        b"# solver-owned state\r\n/INISTA/OPAQUE\r\nraw state values \t\r\n"
    )
    (root / "case_0001.rad").write_bytes(
        b"#RADIOSS ENGINE\n/RUN/case/1\n0.01\n#include sub/engine.inc\n/END\n"
    )
    (root / "sub/engine.inc").write_bytes(b"# engine include\n/PRINT/-1\n")
    return root / "case_0000.rad"


def test_starter_engine_roles_and_raw_include_export(tmp_path):
    path = fixture(tmp_path)
    s = PrepSession()
    open_native(s, path)
    roots = file_metadata(s)["roots"]
    assert [r["role"] for r in roots] == ["starter", "engine"]
    assert len(s._paths) == 5 and len(s.mesh_view()["points"]) == 1
    assert any(c["keyword"] == "/RUN/case/1" for c in s.list_cards())
    target = tmp_path / "output/copy_0000.rad"
    report = export_native(s, target)
    assert len(report["files"]) == 5
    assert target.read_bytes() == path.read_bytes()
    assert (target.parent / "copy_0001.rad").read_bytes() == path.with_name(
        "case_0001.rad"
    ).read_bytes()
    for name in ["sub/nodes.inc", "sub/engine.inc", "state.sta"]:
        assert (target.parent / name).read_bytes() == (path.parent / name).read_bytes()
    assert next(c for c in s.list_cards() if c["keyword"] == "/BEGIN")


def test_initial_state_rewrite_is_refused_before_any_output(tmp_path):
    path = fixture(tmp_path)
    s = PrepSession()
    open_native(s, path)
    rid = next(iter(file_metadata(s)["readonly"]))
    r = s.document.resources[rid]
    card = r.cards[0]
    state = r.replaced_state(card.id, "/INISTA/OPAQUE\nchanged\n")
    with pytest.raises(Exception, match="initial-state"):
        validate_readonly(s, {rid: state})
    r.restore(state)
    with pytest.raises(Exception, match="initial-state"):
        export_native(s, tmp_path / "output/copy_0000.rad")
    assert not (tmp_path / "output").exists()
    assert b"raw state values" in (path.parent / "state.sta").read_bytes()


def test_cancel_and_read_error_preserve_open_model(tmp_path):
    path = fixture(tmp_path)
    s = PrepSession()
    s.new_document("Existing", {"mass": "Mg", "length": "mm", "time": "s"})
    before = s.document.id, s.document.tokens()
    with pytest.raises(InterruptedError):
        open_native(s, path, cancelled=lambda: True)
    assert (s.document.id, s.document.tokens()) == before
    with pytest.raises(Exception):
        open_native(s, tmp_path / "missing.rad")
    assert (s.document.id, s.document.tokens()) == before


def test_no_engine_does_not_generate_one(tmp_path):
    path = fixture(tmp_path)
    path.with_name("case_0001.rad").unlink()
    s = stage_native(path)
    assert len(file_metadata(s)["roots"]) == 1
    report = export_native(s, tmp_path / "out/model.rad")
    assert len(report["files"]) == 3


def test_multi_root_native_project_reopen_edit_undo_and_export(tmp_path):
    path = fixture(tmp_path)
    s = PrepSession()
    open_native(s, path)
    original = s.document.tokens()
    engine = next(c for c in s.list_cards() if c["keyword"] == "/PRINT/-1")
    r = next(r for r in s._deck_resources() if engine["id"] in r._by_id)
    card = r.card(engine["id"])
    state = r.replaced_state(card.id, "/PRINT/-1\n# Engine control reviewed\n")
    s.dispatcher.execute(r.id, state, "Edit Engine time")
    changed = s.document.tokens()
    assert changed != original
    s.undo()
    assert s.document.tokens() == original
    s.redo()
    assert s.document.tokens() == changed
    saved = tmp_path / "bundle.caeprep"
    s.save_project(saved)
    reopened = PrepSession()
    reopened.open_project(saved)
    assert [row["role"] for row in file_metadata(reopened)["roots"]] == [
        "starter",
        "engine",
    ]
    out = tmp_path / "reopened/copy_0000.rad"
    reopened.export_rad(out)
    assert b"Engine control reviewed" in (out.parent / "sub/engine.inc").read_bytes()
    assert (out.parent / "state.sta").read_bytes() == (
        path.parent / "state.sta"
    ).read_bytes()
    assert out.read_bytes() == path.read_bytes()


def test_initial_state_edit_rejected_by_shared_dispatcher(tmp_path):
    path = fixture(tmp_path)
    s = PrepSession()
    open_native(s, path)
    rid = next(iter(file_metadata(s)["readonly"]))
    resource = s.document.resources[rid]
    card = resource.cards[0]
    before = s.document.tokens(), s.document.revision
    with pytest.raises(Exception, match="initial.state|읽기|state"):
        s.dispatcher.execute(
            rid,
            resource.replaced_state(card.id, "/INISTA/OPAQUE\nchanged\n"),
            "Forbidden state edit",
        )
    assert (s.document.tokens(), s.document.revision) == before


def test_create_engine_single_undo_redo_project_and_split_export(tmp_path):
    from caelab_prep.reconstruction.files.native import create_engine

    s = PrepSession()
    s.new_document("Engine model", {"mass": "Mg", "length": "mm", "time": "s"})
    before = s.document.tokens()
    before_paths = dict(s._paths)
    result = create_engine(s, "generated", 0.025)
    rid = result["resource_id"]
    assert s._paths[rid] == "generated_0001.rad"
    assert (
        len(graph := file_metadata(s)["roots"]) == 2 and graph[1]["resource_id"] == rid
    )
    s.undo()
    assert s.document.tokens() == before and s._paths == before_paths
    s.redo()
    assert rid in s._paths and rid in s.document.resources
    project = tmp_path / "working.caeprep"
    s.save_project(project)
    r = PrepSession()
    r.open_project(project)
    r.export_rad(tmp_path / "out/generated_0000.rad")
    assert "/RUN/generated/1" in (tmp_path / "out/generated_0001.rad").read_text()
    with pytest.raises(ValueError, match="already"):
        create_engine(r, "other", 1.0)


def test_plain_rad_name_also_opens_matching_engine_and_preserves_version_bom(tmp_path):
    path = tmp_path / "legacy.rad"
    path.write_bytes(
        b"\xef\xbb\xbf#RADIOSS STARTER\r\n/BEGIN\r\nLegacy\r\n       140         0\r\n                  Mg                  mm                   s\r\n                  Mg                  mm                   s\r\n/END\r\n"
    )
    engine = tmp_path / "legacy_0001.rad"
    engine.write_bytes(b"#RADIOSS ENGINE\r\n/RUN/legacy/1\r\n0.1\r\n/END\r\n")
    s = stage_native(path)
    assert len(file_metadata(s)["roots"]) == 2
    destination = tmp_path / "copy/legacy_0000.rad"
    export_native(s, destination)
    assert destination.read_bytes() == path.read_bytes()
    assert (destination.parent / "legacy_0001.rad").read_bytes() == engine.read_bytes()


def test_native_read_parse_progress_and_cooperative_cancel_preserve_model(tmp_path):
    from threading import Event

    path = fixture(tmp_path)
    session = PrepSession()
    session.new_document("Keep", {"mass": "Mg", "length": "mm", "time": "s"})
    previous = session.document.id, session.document.tokens()
    cancelled = Event()
    reports = []

    def progress(report):
        reports.append(report)
        if report["phase"] == "parsing":
            cancelled.set()

    with pytest.raises(Exception, match="cancelled|cancel"):
        open_native(session, path, progress=progress, cancelled=cancelled.is_set)
    assert {r["phase"] for r in reports} >= {"reading", "parsing"}
    assert (session.document.id, session.document.tokens()) == previous
