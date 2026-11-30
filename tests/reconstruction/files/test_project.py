from pathlib import Path
import zipfile, json
import numpy as np
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.reconstruction.files.project import open_beid, save_beid, stage_beid
from caelab_prep.reconstruction.files.beid import read_beid
from caelab_prep.reconstruction.files.native import file_metadata

FIXTURES = Path(__file__).parent / "fixtures"


def test_original_raw_project_reopens_engine_origins_and_exact_include(tmp_path):
    source = FIXTURES / "independent-raw-original-writer.beid"
    s = PrepSession()
    open_beid(s, source)
    assert [r["role"] for r in file_metadata(s)["roots"]] == ["starter", "engine"]
    assert any(c["keyword"] == "/RUN/synthetic/1" for c in s.list_cards())
    np.testing.assert_array_equal(s.mesh_view()["node_ids"], [1])
    project = tmp_path / "working.caeprep"
    s.save_project(project)
    reopened = PrepSession()
    reopened.open_project(project)
    output = tmp_path / "copy.beid"
    save_beid(reopened, output)
    roundtrip = stage_beid(output)
    assert [r["role"] for r in file_metadata(roundtrip)["roots"]] == [
        "starter",
        "engine",
    ]
    native = tmp_path / "native/copy_0000.rad"
    roundtrip.export_rad(native)
    with zipfile.ZipFile(source) as z:
        expected = z.read("rad/sub/nodes.inc")
    assert (native.parent / "sub/nodes.inc").read_bytes() == expected
    assert b"/RUN/synthetic/1" in (native.parent / "copy_0001.rad").read_bytes()
    data = read_beid(output)
    assert data.metadata["rad_card_origins"] == [
        ["/BEGIN", "starter"],
        ["/NODE", "starter"],
        ["/END", "starter"],
        ["/RUN/synthetic", "engine"],
        ["/END", "engine"],
    ]


def test_mesh_only_project_preserves_cached_ids_and_never_invents_units(tmp_path):
    source = FIXTURES / "independent-input-original-writer.beid"
    s = stage_beid(source)
    assert s.mesh_view()["node_ids"] == (1, 2, 4, 8, 16)
    assert len(s.mesh_view()["cells"]) == 2
    assert s.document.resources[s._root_id].unit_context().get("global") is None
    assert any(d["code"] == "units_required" for d in s._diagnostics)
    target = tmp_path / "copy.beid"
    save_beid(s, target)
    restored = read_beid(target)
    np.testing.assert_array_equal(
        restored.elements["TETRA4"].connectivity, [[1, 2, 4, 8], [2, 4, 8, 16]]
    )
    assert restored.metadata["settings"]["custom"] == {"nested": [1, True, "value"]}


def test_corrupt_beid_does_not_replace_current_document(tmp_path):
    s = PrepSession()
    s.new_document("Existing", {"mass": "Mg", "length": "mm", "time": "s"})
    before = s.document.id, s.document.tokens()
    path = tmp_path / "bad.beid"
    path.write_bytes(b"corrupt")
    with pytest.raises(Exception):
        open_beid(s, path)
    assert (s.document.id, s.document.tokens()) == before


def test_same_working_beid_save_and_full_feature_snapshot(tmp_path):
    from caelab_prep.application.feature_archives import store_feature, load_feature

    source = tmp_path / "working.beid"
    source.write_bytes((FIXTURES / "independent-raw-original-writer.beid").read_bytes())
    s = stage_beid(source)
    store_feature(
        s,
        "fibre",
        {"schema": 1, "material": "Independent test"},
        files={"mapping.npz": b"independent opaque test array"},
    )
    document_id = s.document.id
    tokens = s.document.tokens()
    s.save_project(source)
    assert (
        s.document.id == document_id
        and s.document.tokens() == tokens
        and not s.document.dirty
    )
    with zipfile.ZipFile(source) as z:
        assert "project.json" in z.namelist() and "manifest.json" not in z.namelist()
    r = stage_beid(source)
    assert r.document.id == document_id
    assert load_feature(r, "fibre") == load_feature(s, "fibre")
    first = source.stat().st_size
    r.save_project(source)
    second = source.stat().st_size
    assert second < first + 5000
    restored = stage_beid(source)
    assert load_feature(restored, "fibre") == load_feature(s, "fibre")


def test_external_native_edit_discards_stale_snapshot(tmp_path):
    from caelab_prep.application.feature_archives import store_feature, load_feature
    from caelab_prep.reconstruction.files.beid import write_beid

    s = stage_beid(FIXTURES / "independent-raw-original-writer.beid")
    store_feature(s, "fibre", {"schema": 1})
    path = tmp_path / "external.beid"
    save_beid(s, path)
    project = read_beid(path)
    project.members["rad/sub/nodes.inc"] = project.members["rad/sub/nodes.inc"].replace(
        b"                   0", b"                   2", 1
    )
    write_beid(project, path)
    r = stage_beid(path)
    assert load_feature(r, "fibre") is None
    assert r.mesh_view()["points"][0][0] == 2
    assert any(d["code"] == "beid_external_edit" for d in r.diagnostics())


def test_corrupt_snapshot_and_failed_save_do_not_replace_live_state(
    tmp_path, monkeypatch
):
    from caelab_prep.reconstruction.files import project as codec
    from caelab_prep.reconstruction.files.beid import write_beid

    s = stage_beid(FIXTURES / "independent-raw-original-writer.beid")
    path = tmp_path / "corrupt.beid"
    save_beid(s, path)
    project = read_beid(path)
    project.members[codec.SNAPSHOT_MEMBER] = b"corrupt"
    write_beid(project, path)
    before = s.document.id, s.document.tokens(), s.document.save_state.path
    with pytest.raises(ValueError, match="hash"):
        open_beid(s, path)
    assert (s.document.id, s.document.tokens(), s.document.save_state.path) == before
    monkeypatch.setattr(
        codec,
        "write_beid",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("injected failure")),
    )
    with pytest.raises(OSError):
        save_beid(s, tmp_path / "failed.beid")
    assert (s.document.id, s.document.tokens(), s.document.save_state.path) == before


def test_cad_exact_archive_metadata_and_unknown_fields_survive(tmp_path):
    from caelab_prep.application.feature_archives import store_feature, load_feature

    s = stage_beid(FIXTURES / "independent-raw-original-writer.beid")
    data = {
        "schema": 1,
        "bodies": [
            {
                "uid": "own",
                "name": "Body",
                "color": [0.1, 0.2, 0.3],
                "visible": False,
                "style": "wireframe",
                "opacity": 0.35,
                "part_id": 7,
                "source_file": None,
                "provenance": "independent",
                "recipe": {"size": 0.2},
                "metadata": {
                    "units": None,
                    "beid": {"unknown_vendor_field": {"kept": True}},
                },
                "brep": "bodies/body.brep",
                "preview": "preview/body.npz",
            }
        ],
        "parts": {"7": {"name": "Own"}},
        "properties": {},
        "subsets": {"Review": ["own"]},
        "combined_brep": "combined.brep",
    }
    files = {
        "bodies/body.brep": b"opaque exact geometry",
        "preview/body.npz": b"display only",
        "combined.brep": b"opaque combined exact topology",
    }
    store_feature(s, "cad-document", data, files)
    path = tmp_path / "cad.beid"
    save_beid(s, path)
    r = stage_beid(path)
    assert load_feature(r, "cad-document") == {"data": data, "files": files}
    p = read_beid(path)
    assert p.metadata["cad_bodies"][0]["unknown_vendor_field"] == {"kept": True}


def test_beid_public_native_layout_includes_source_assembly_without_private_snapshot(
    tmp_path,
):
    from test_append import make_model
    from caelab_prep.reconstruction.files.beid import write_beid
    from caelab_prep.reconstruction.files.project import SNAPSHOT_MEMBER

    source = make_model("Source")
    native = tmp_path / "source.rad"
    source.export_rad(native)
    s = make_model("Host")
    plan = s.plan_import_source(native)
    s.import_source(plan["plan_id"])
    points = s.mesh_view()["points"]
    cells = s.mesh_view()["cells"]
    output = tmp_path / "assembly.beid"
    save_beid(s, output)
    project = read_beid(output)
    assert any(name.startswith("rad/sources/") for name in project.members)
    project.metadata.pop("caelab_snapshot")
    project.members.pop(SNAPSHOT_MEMBER)
    write_beid(project, output)
    restored = stage_beid(output)
    assert restored.mesh_view()["points"] == points
    assert [
        (c["id"], c["nodes"], c["part_id"]) for c in restored.mesh_view()["cells"]
    ] == [(c["id"], c["nodes"], c["part_id"]) for c in cells]


def test_external_public_cad_edit_supersedes_private_geometry_and_keeps_known_units(
    tmp_path,
):
    from caelab_prep.application.feature_archives import store_feature, load_feature
    from caelab_prep.reconstruction.files.beid import write_beid

    s = stage_beid(FIXTURES / "independent-raw-original-writer.beid")
    data = {
        "schema": 1,
        "bodies": [
            {
                "uid": "body",
                "name": "Original",
                "color": [0.1, 0.2, 0.3],
                "visible": True,
                "style": "wireframe",
                "opacity": 0.4,
                "part_id": None,
                "provenance": "own",
                "recipe": {},
                "metadata": {"units": "mm", "source_units": "cm"},
                "brep": "bodies/shape.brep",
            }
        ],
        "parts": {},
        "properties": {},
        "subsets": {},
    }
    store_feature(
        s, "cad-document", data, {"bodies/shape.brep": b"own geometry version 1"}
    )
    path = tmp_path / "external-cad.beid"
    save_beid(s, path)
    project = read_beid(path)
    project.metadata["cad_bodies"][0]["name"] = "External revision"
    project.members["cad/000000.brep"] = b"own geometry version 2"
    write_beid(project, path)
    archive = load_feature(stage_beid(path), "cad-document")
    body = archive["data"]["bodies"][0]
    assert (
        body["name"] == "External revision"
        and archive["files"][body["brep"]] == b"own geometry version 2"
    )
    assert (
        body["metadata"]["units"] == "mm"
        and body["metadata"]["source_units"] == "cm"
        and body["opacity"] == 0.4
    )


def test_external_canonical_root_edit_cannot_restore_old_private_split_copy(tmp_path):
    from caelab_prep.reconstruction.files.beid import write_beid

    s = stage_beid(FIXTURES / "independent-raw-original-writer.beid")
    path = tmp_path / "external-root.beid"
    save_beid(s, path)
    project = read_beid(path)
    project.members["rad/project.rad"] = project.members["rad/project.rad"].replace(
        b"/RUN/synthetic/1", b"/RUN/external/1"
    )
    write_beid(project, path)
    restored = stage_beid(path)
    assert any(c["keyword"] == "/RUN/external/1" for c in restored.list_cards())
    assert not any(c["keyword"] == "/RUN/synthetic/1" for c in restored.list_cards())
    project = read_beid(path)
    project.members["rad/project.rad"] = (
        project.members["rad/project.rad"].split(b"/END", 1)[0] + b"/END\n"
    )
    write_beid(project, path)
    restored = stage_beid(path)
    assert len(file_metadata(restored)["roots"]) == 1
