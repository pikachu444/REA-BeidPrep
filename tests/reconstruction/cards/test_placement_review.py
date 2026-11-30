"""Independent placement boundaries, archive compatibility and hostile states."""

from copy import deepcopy
from uuid import uuid4

import pytest

from caelab_prep.application import PrepSession
from caelab_prep.cae_core import PrepError
from caelab_prep.radioss.deck import DeckResource
from caelab_prep.radioss.modeling import material_block, shell_block


@pytest.mark.parametrize("header", ["/begin", "/Begin", "/BEGIN ", "/BEGIN\t"])
def test_normalized_begin_cannot_also_be_an_anchored_child(header):
    resource = DeckResource(b"/MAT/LAW1/1\nsteel\n/END\n")
    before = resource.snapshot()
    with pytest.raises(PrepError):
        resource.inserted_state(header + "\nfixture\n2026\n", after_id=resource.cards[0].id)
    assert resource.snapshot() == before


def test_source_include_comment_bytes_survive_insert_replace_and_project(tmp_path):
    folder = tmp_path / "sub"
    folder.mkdir()
    child = b"# own include\r\n/NODE\r\n" + f"{1:10}{0:20}{0:20}{0:20}\r\n".encode() + b"#enddata\r\n# tail\r\n"
    (folder / "mesh.inc").write_bytes(child)
    source = ("/BEGIN\r\nOwn fixture\r\n      2026\r\n"
              + f"{'kg':>20}{'mm':>20}{'s':>20}\r\n" * 2
              + material_block(1, "Steel", 1e-6, 1000, .3).replace("\n", "\r\n")
              + "# after material  \r\n#include\r\n  'sub/mesh.inc'\r\n# gap  \r\n/END\r\n")
    path = tmp_path / "model_0000.rad"
    path.write_bytes(source.encode("latin1"))
    session = PrepSession()
    session.open_rad(path)
    root = session.document.resources[session._root_id]
    mat = next(card.id for card in root.cards if card.keyword.startswith("/MAT/"))
    inserted = "/FAIL/BIQUAD/1\r\n# own attachment\r\n"
    state, attached = root.inserted_state(inserted, after_id=mat)
    session.dispatcher.execute_many({root.id: state}, "Attach material failure")
    expected = source.replace("#include\r\n", inserted + "#include\r\n").encode("latin1")
    assert root.render() == expected
    assert len(root.includes()) == 1
    project = tmp_path / "placement.caeprep"
    session.save_project(project)
    reopened = PrepSession()
    reopened.open_project(project)
    restored = reopened.document.resources[root.id]
    assert restored.render() == expected and restored.card(attached).keyword == "/FAIL/BIQUAD/1"
    assert restored.snapshot()["state_version"] == 6
    assert (folder / "mesh.inc").read_bytes() == child
    replacement = inserted.replace("own attachment", "changed attachment")
    restored.restore(restored.replaced_state(attached, replacement))
    assert restored.render() == expected.replace(b"own attachment", b"changed attachment")
    session.undo()
    assert root.render() == source.encode("latin1")
    session.redo()
    assert root.render() == expected


def test_deleted_attachment_tree_preserves_source_and_comment_once():
    source = b"/MAT/LAW1/1\nsteel\n/END\n"
    resource = DeckResource(source)
    parent = resource.cards[0].id
    one_state, one = resource.inserted_state("/FAIL/BIQUAD/1\n# owned\n", after_id=parent)
    resource.restore(one_state)
    state, two = resource.inserted_state("/EOS/LINEAR/1\n", after_id=one)
    resource.restore(state)
    state, three = resource.inserted_state("/FUNCT/1\nOwn\n", after_id=parent)
    resource.restore(state)
    resource.restore(resource.deleted_state(one))
    resource.restore(resource.deleted_state(two))
    resource.restore(resource.deleted_state(three))
    assert resource.render() == source.replace(b"/END", b"# owned\n/END")
    copied = DeckResource(source, resource_id=resource.id)
    copied.restore(resource.snapshot())
    assert copied.render() == resource.render()
    assert [c.id for c in copied.cards] == [c.id for c in resource.cards]


def test_disconnected_long_cycle_rejected_without_state_or_bytes_mutation():
    resource = DeckResource(b"/MAT/LAW1/1\nsteel\n/END\n")
    before = deepcopy(resource.snapshot())
    state = deepcopy(before)
    state["state_version"] = 6
    identities = [str(uuid4()) for _ in range(2000)]
    state["created"] = [{"id": identity, "text": "/FAIL/BIQUAD/1\n", "after": identities[(i + 1) % len(identities)]}
                        for i, identity in enumerate(identities)]
    with pytest.raises(PrepError, match="cycle"):
        resource.restore(state)
    assert resource.snapshot() == before
    assert resource.render() == resource.raw


def _source(path):
    path.mkdir()
    starter = path / "model_0000.rad"
    starter.write_text("/BEGIN\nOwn source\n      2026\n" + f"{'kg':>20}{'mm':>20}{'s':>20}\n" * 2
                       + material_block(1, "Steel", 1e-6, 1000, .3) + shell_block(1, "Own shell", 1)
                       + "/PART/1\nOwn part\n" + f"{1:10}{1:10}{0:10}\n"
                       + "#include mesh.inc\n/END\n")
    (path / "mesh.inc").write_text("/NODE\n" + "".join(f"{i:10}{x:20}{y:20}{0:20}\n" for i, x, y in [(1, 0, 0), (2, 1, 0), (3, 0, 1)])
                                   + "/SH3N/1\n" + "".join(f"{i:10}" for i in (1, 1, 2, 3)) + "\n#enddata\n")
    return starter


def test_current_source_archive_mixes_v5_and_anchored_v6_and_reopens(tmp_path):
    first = _source(tmp_path / "first")
    second = _source(tmp_path / "second")
    session = PrepSession()
    session.open_rad(first)
    result = session.import_source(session.plan_import_source(second)["plan_id"])
    archive = session.document.resources[result["source_model_id"]]
    resources = [session.document.resources[item["resource_id"]] for item in archive.metadata["files"]]
    root = next(r for r in resources if any(c.keyword.startswith("/MAT/") for c in r.cards))
    material = next(c for c in root.cards if c.keyword.startswith("/MAT/"))
    native_id = material.keyword.rsplit("/", 1)[1]
    state, attached = root.inserted_state(f"/FAIL/BIQUAD/{native_id}\n# authored attachment\n", after_id=material.id)
    session.dispatcher.execute_many({root.id: state}, "Attach in mapped source")
    assert {r.snapshot()["state_version"] for r in resources} == {5, 6}
    project = tmp_path / "mapped.caeprep"
    session.save_project(project)
    restored = PrepSession()
    restored.open_project(project)
    assert restored.document.resources[root.id].render() == root.render()
    assert restored.document.resources[root.id].card(attached).keyword == f"/FAIL/BIQUAD/{native_id}"
    assert restored.source_models() == session.source_models()


@pytest.mark.parametrize("version", [2, 3, 4, 5, 6])
def test_unanchored_legacy_states_keep_same_render_and_upgrade_only_to_five(version):
    resource = DeckResource(b"/MAT/LAW1/1\nsteel\n/END\n")
    state, identity = resource.inserted_state("/FAIL/BIQUAD/1\n")
    state["state_version"] = version
    for minimum, field in [(3, "replaced"), (4, "node_positions"), (5, "retained_comments")]:
        if version < minimum:
            state.pop(field)
    resource.restore(state)
    assert resource.card(identity).keyword == "/FAIL/BIQUAD/1"
    assert resource.snapshot()["state_version"] == 5
    assert resource._restored_state_version == version
