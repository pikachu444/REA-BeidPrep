from pathlib import Path
import io, json, zipfile
import numpy as np
import pytest
from caelab_prep.reconstruction.files import (
    BeidProject,
    ElementTable,
    read_beid,
    write_beid,
)

FIXTURE = Path(__file__).parent / "fixtures/independent-input-original-writer.beid"


def test_original_writer_independent_input_roundtrip(tmp_path):
    project = read_beid(FIXTURE)
    assert project.metadata["name"] == "Independent interoperability fixture"
    np.testing.assert_array_equal(project.node_ids, [1, 2, 4, 8, 16])
    np.testing.assert_array_equal(
        project.elements["TETRA4"].connectivity, [[1, 2, 4, 8], [2, 4, 8, 16]]
    )
    assert project.metadata["parts"][0]["color"] == [0.1, 0.2, 0.3]
    assert not project.metadata["parts"][0]["visible"]
    project.members["cad/synthetic.brep"] = (
        b"independent fake geometry bytes: preserved, not interpreted"
    )
    project.metadata["cad_bodies"] = [
        {
            "uid": "synthetic",
            "brep_file": "cad/synthetic.brep",
            "recipe": {"size": 2, "nested": [1, 2]},
        }
    ]
    path = write_beid(project, tmp_path / "roundtrip.beid")
    restored = read_beid(path)
    assert restored.members == project.members
    assert restored.metadata["cad_bodies"] == project.metadata["cad_bodies"]
    np.testing.assert_array_equal(restored.points, project.points)


@pytest.mark.parametrize("name", ["../escape", "/absolute", "C:/drive", "folder\\path"])
def test_unsafe_members_rejected_without_extraction(tmp_path, name):
    path = tmp_path / "bad.beid"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(name, b"x")
    with pytest.raises(ValueError, match="member"):
        read_beid(path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["bad.beid"]


def test_version_and_missing_connectivity_rejected_before_write(tmp_path):
    p = read_beid(FIXTURE)
    p.metadata["version"] = "2.0"
    with pytest.raises(ValueError, match="version"):
        write_beid(p, tmp_path / "bad.beid")
    p.metadata["version"] = "1.0"
    p.elements["TETRA4"].connectivity[0, 0] = 999
    with pytest.raises(ValueError, match="missing node"):
        write_beid(p, tmp_path / "bad.beid")
    assert not (tmp_path / "bad.beid").exists()


def test_atomic_failure_keeps_existing_project(tmp_path, monkeypatch):
    from caelab_prep.reconstruction.files import beid

    path = tmp_path / "existing.beid"
    path.write_bytes(b"previous")

    def fail(*args):
        raise OSError("injected replace failure")

    monkeypatch.setattr(beid.os, "replace", fail)
    with pytest.raises(OSError):
        write_beid(read_beid(FIXTURE), path)
    assert path.read_bytes() == b"previous"
    assert [p.name for p in tmp_path.iterdir()] == ["existing.beid"]


def test_object_numpy_arrays_and_duplicate_members_are_refused(tmp_path):
    path = tmp_path / "object.beid"
    stream = io.BytesIO()
    np.savez_compressed(
        stream, ids=np.array([object()], object), coords=np.zeros((1, 3))
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("project.json", json.dumps({"format": "beid", "version": "1.0"}))
        z.writestr("mesh/nodes.npz", stream.getvalue())
    with pytest.raises(ValueError, match="Object arrays"):
        read_beid(path)
