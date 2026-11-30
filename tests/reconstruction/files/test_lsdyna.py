from pathlib import Path
import json
import pytest
from caelab_prep.application import PrepSession
from caelab_prep.radioss import DeckResource
from caelab_prep.reconstruction.files.lsdyna import convert_lsdyna, import_lsdyna
from caelab_prep.reconstruction.files.native import export_native, declare_units

REFERENCE = json.loads(
    (
        Path(__file__).parent / "fixtures/independent-dyna-original-results.json"
    ).read_text()
)


@pytest.mark.parametrize("case", REFERENCE["cases"], ids=lambda c: c["name"])
def test_original_converter_mesh_observations_match(tmp_path, case):
    source = tmp_path / (case["name"] + ".k")
    source.write_text(case["input"])
    result = convert_lsdyna(source)
    native = DeckResource(result.text.encode())
    original = DeckResource(case["output"].encode())
    a, b = native.mesh_projection(), original.mesh_projection()
    assert a["node_ids"] == b["node_ids"] and a["points"] == b["points"]
    assert [(c["type"], c["id"], c["nodes"], c["part_id"]) for c in a["cells"]] == [
        (c["type"], c["id"], c["nodes"], c["part_id"]) for c in b["cells"]
    ]
    assert native.unit_context().get("global") is None
    assert "2026" in result.text and result.requires_units


def test_unit_gate_declaration_undo_and_native_export(tmp_path):
    source = tmp_path / "mesh.k"
    source.write_text(REFERENCE["cases"][0]["input"])
    s = PrepSession()
    import_lsdyna(s, source)
    assert source.with_suffix(".rad").exists()
    with pytest.raises(Exception, match="mass, length and time"):
        export_native(s, tmp_path / "out/model.rad")
    declare_units(s, "Mg", "mm", "s")
    export_native(s, tmp_path / "out/model.rad")
    s.undo()
    with pytest.raises(Exception, match="mass, length and time"):
        export_native(s, tmp_path / "blocked/model.rad")
    assert not (tmp_path / "blocked").exists()


def test_unknown_keyword_requires_explicit_partial_conversion_and_lists_source(
    tmp_path,
):
    source = tmp_path / "unknown.key"
    source.write_text(
        REFERENCE["cases"][0]["input"].replace("*END", "*MAT_UNKNOWN\n1,2,3\n*END")
    )
    with pytest.raises(ValueError, match="MAT_UNKNOWN"):
        convert_lsdyna(source)
    result = convert_lsdyna(source, allow_unsupported=True)
    assert result.unsupported[0]["keyword"] == "*MAT_UNKNOWN"


def test_invalid_connectivity_has_no_output_or_model_mutation(tmp_path):
    source = tmp_path / "broken.k"
    source.write_text(
        REFERENCE["cases"][0]["input"].replace(
            "      11       7       1", "      11       7     999"
        )
    )
    s = PrepSession()
    s.new_document("Existing", {"mass": "Mg", "length": "mm", "time": "s"})
    identity = s.document.id
    with pytest.raises(ValueError, match="missing nodes"):
        import_lsdyna(s, source)
    assert s.document.id == identity and not source.with_suffix(".rad").exists()


def test_conversion_install_failure_restores_previous_output_and_archives_source(
    tmp_path, monkeypatch
):
    from caelab_prep.reconstruction.files import lsdyna
    from caelab_prep.application.feature_archives import load_feature

    source = tmp_path / "mesh.k"
    source.write_text(REFERENCE["cases"][0]["input"])
    target = source.with_suffix(".rad")
    target.write_bytes(b"previous conversion")
    s = PrepSession()
    s.new_document("Keep", {"mass": "Mg", "length": "mm", "time": "s"})
    before = s.document.tokens()
    original = lsdyna.install_staged

    def fail(*args, **kwargs):
        raise ValueError("injected install failure")

    monkeypatch.setattr(lsdyna, "install_staged", fail)
    with pytest.raises(ValueError, match="injected"):
        import_lsdyna(s, source)
    assert (
        target.read_bytes() == b"previous conversion" and s.document.tokens() == before
    )
    monkeypatch.setattr(lsdyna, "install_staged", original)
    import_lsdyna(s, source)
    assert load_feature(s, "files")["files"]["conversion/mesh.k"] == source.read_bytes()


@pytest.mark.parametrize(
    "extra",
    [
        ("*MAT_ELASTIC\n1,1e-9,2000,.3\n" * 2),
        ("*SECTION_SOLID\n1,1\n" * 2),
        "*SECTION_SOLID\n1,1,5\n",
    ],
)
def test_unsupported_or_duplicate_material_sections_never_silently_overwrite(
    tmp_path, extra
):
    source = tmp_path / "strict.k"
    source.write_text(REFERENCE["cases"][0]["input"].replace("*END", extra + "*END"))
    with pytest.raises(ValueError, match="duplicate|Optional"):
        convert_lsdyna(source)
