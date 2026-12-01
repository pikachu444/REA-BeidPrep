"""Keep session measurement readback strict without conflating import IDs."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("complex_mesh_session_check",
    ROOT / "scripts/reconstruction/complex_mesh_session_check.py")
check = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = check
SPEC.loader.exec_module(check)


def snapshot():
    return {"nodes": 4, "elements": 1, "card_keywords": {"/TETRA4/1": 1},
            "native_content_sha256": "same native bytes",
            "cad_bindings": [{"resource_id": "project-resource", "body_id": "solid:0",
                              "face_ids": [0, 1, 2, 3], "shape_sha256": "same CAD"}]}


def test_new_native_import_can_allocate_a_new_resource_identity():
    expected = snapshot()
    actual = deepcopy(expected)
    actual["cad_bindings"][0]["resource_id"] = "new-native-import"
    check.verify_native_readback(actual, expected)


def test_project_reopen_accepts_new_source_location_only_with_same_bytes(tmp_path):
    expected = snapshot()
    actual = deepcopy(expected)
    restored = tmp_path / "restored-source.step"
    restored.write_bytes(b"preserved CAD bytes")
    for value in (expected, actual):
        value["cad_bindings"][0]["shape_sha256"] = check.digest(restored)
    expected["cad_bindings"][0]["shape_path"] = str(tmp_path / "removed-package" / "source.step")
    actual["cad_bindings"][0]["shape_path"] = str(restored)
    assert check.verify_project_reopen(actual, expected)["rebound_source_paths"] == 1
    check.verify_native_readback(actual, expected)
    restored.write_bytes(b"different CAD")
    with pytest.raises(ValueError, match="source bytes"):
        check.verify_project_reopen(actual, expected)
    # The native deck does not embed the project's original CAD file.
    check.verify_native_readback(actual, expected)


def test_project_path_rebinding_does_not_allow_changed_ownership(tmp_path):
    expected = snapshot()
    actual = deepcopy(expected)
    actual["cad_bindings"][0]["face_ids"] = [0]
    with pytest.raises(ValueError, match="binding"):
        check.verify_project_reopen(actual, expected)


@pytest.mark.parametrize("changed", ["body", "face", "native", "count"])
def test_new_import_identity_does_not_allow_physical_data_loss(changed):
    expected = snapshot()
    actual = deepcopy(expected)
    actual["cad_bindings"][0]["resource_id"] = "new-native-import"
    if changed == "body":
        actual["cad_bindings"][0]["body_id"] = "solid:1"
    elif changed == "face":
        actual["cad_bindings"][0]["face_ids"].pop()
    elif changed == "native":
        actual["native_content_sha256"] = "changed connectivity or coordinates"
    else:
        actual["elements"] = 0
    with pytest.raises(ValueError):
        check.verify_native_readback(actual, expected)


def test_multibody_replay_checks_ownership_after_expected_part_grouping():
    points = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 0., 1.], [1., 1., 1.]])
    mesh = SimpleNamespace(points=points, tetrahedra=np.array([[0, 1, 2, 3], [1, 2, 3, 4]]),
                           body_ids=np.array([1, 0]))
    view = {"node_ids": [1, 2, 3, 4, 5], "points": points,
            "cells": [{"type": "tetra", "nodes": [2, 3, 4, 5], "part_id": 7},
                      {"type": "tetra", "nodes": [1, 2, 3, 4], "part_id": 8}]}
    session = SimpleNamespace(mesh_view=lambda: view)
    parts = [{"part_id": 7}, {"part_id": 8}]
    result = check.verify_mesh(session, mesh, parts)
    assert result["body_to_part"] == [{"cad_body": 0, "native_part": 7, "tetrahedra": 1},
                                      {"cad_body": 1, "native_part": 8, "tetrahedra": 1}]
    view["cells"][0]["part_id"], view["cells"][1]["part_id"] = 8, 7
    with pytest.raises(ValueError, match="ownership changed"):
        check.verify_mesh(session, mesh, parts)
