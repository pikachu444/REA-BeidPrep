"""Published connectivity and real subprocess failures stay visible in comparisons."""

from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import signal
import sys
import time

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts/reconstruction"
SPEC = importlib.util.spec_from_file_location("complex_hex_comparison", SCRIPTS / "complex_hex_comparison.py")
comparison = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(comparison)


@pytest.fixture(autouse=True)
def _script_imports(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))


@pytest.fixture
def published():
    ids = [90, 10, 60, 20, 80, 30, 70, 40, 500, 410, 600, 430, 999]
    points = [
        (0, 0, 0),
        (1, 0, 0),
        (1, 1, 0),
        (0, 1, 0),
        (0, 0, 1),
        (1, 0, 1),
        (1, 1, 1),
        (0, 1, 1),
        (2, 0, 0),
        (2, 1, 0),
        (2, 0, 1),
        (2, 1, 1),
        (99, 99, 99),
    ]

    def block(dimension, family, identifier, entity, physical, indices):
        return {
            "dimension": dimension,
            "element_type": family,
            "ids": [identifier],
            "entity_tag": entity,
            "physical_tags": physical,
            "connectivity": [[ids[i] for i in indices]],
        }

    return {
        "nodes": {"ids": ids, "coordinates": points},
        "blocks": [
            block(3, 5, 101, 11, [901, 902], range(8)),
            block(3, 5, 305, 12, [], [1, 8, 9, 2, 5, 10, 11, 6]),
            block(2, 2, 700, 111, [501], [0, 1, 2]),
            block(2, 2, 701, 112, [502, 503], [8, 9, 10]),
        ],
        "physical_groups": [{"dimension": 3, "tag": 901, "name": "left block"}],
        "entities": [{"dimension": 3, "tag": 11}, {"dimension": 3, "tag": 12}],
    }


def test_archive_preserves_sparse_identity_owners_and_ragged_physical_tags(published, tmp_path):
    original = deepcopy(published)
    path = tmp_path / "mesh.npz"
    metrics = comparison.PublishedMeshArchive(published, path).save()
    assert published == original
    with np.load(path, allow_pickle=False) as arrays:
        np.testing.assert_array_equal(arrays["original_node_ids"], published["nodes"]["ids"])
        np.testing.assert_array_equal(arrays["points"], published["nodes"]["coordinates"])
        np.testing.assert_array_equal(arrays["hexahedra"], [list(range(8)), [1, 8, 9, 2, 5, 10, 11, 6]])
        np.testing.assert_array_equal(arrays["hexahedra_element_ids"], [101, 305])
        np.testing.assert_array_equal(arrays["hexahedra_entity_tags"], [11, 12])
        np.testing.assert_array_equal(arrays["hexahedra_physical_tag_offsets"], [0, 2, 2])
        np.testing.assert_array_equal(arrays["hexahedra_physical_tags"], [901, 902])
        np.testing.assert_array_equal(arrays["triangles"], [[0, 1, 2], [8, 9, 10]])
        np.testing.assert_array_equal(arrays["triangles_entity_tags"], [111, 112])
        np.testing.assert_array_equal(arrays["triangles_physical_tag_offsets"], [0, 1, 3])
        np.testing.assert_array_equal(arrays["triangles_physical_tags"], [501, 502, 503])
        for family, width in (("quads", 4), ("tetrahedra", 4), ("wedges", 6), ("pyramids", 5)):
            assert arrays[family].shape == (0, width)
            assert arrays[family + "_element_ids"].shape == (0,)
            assert arrays[family + "_entity_tags"].shape == (0,)
            assert arrays[family + "_physical_tags"].shape == (0,)
            np.testing.assert_array_equal(arrays[family + "_physical_tag_offsets"], [0])
            assert metrics[family] == 0
    assert metrics["stored_points"] == 13 and metrics["active_volume_nodes"] == 12
    assert metrics["volume_elements"] == 2 and metrics["actual_family"] == "pure_hex"
    assert metrics["physical_groups"] == original["physical_groups"]
    assert metrics["mesh_entities"] == original["entities"]
    assert metrics["volume_entities_with_no_cells"] == []
    assert metrics["sampled_hex_geometry"]["integrated_signed_volume"] == pytest.approx(2)


def test_unmeshed_volume_owner_remains_visible_beside_valid_hex_cells(published, tmp_path):
    published["entities"].extend([{"dimension": 3, "tag": 77}, {"dimension": 2, "tag": 88}])
    metrics = comparison.PublishedMeshArchive(published, tmp_path / "mesh.npz").save()
    assert metrics["hexahedra"] == 2
    assert metrics["volume_entities_with_no_cells"] == [77]


@pytest.mark.parametrize("include_hex", [False, True])
def test_unsupported_volume_inventory_cannot_disappear_into_pure_hex(published, tmp_path, include_hex):
    if not include_hex:
        published["blocks"] = []
    published["blocks"].append(
        {
            "dimension": 3,
            "element_type": 11,
            "ids": [9999],
            "entity_tag": 50,
            "physical_tags": [],
            "connectivity": [published["nodes"]["ids"][:10]],
        }
    )
    metrics = comparison.PublishedMeshArchive(published, tmp_path / "mesh.npz").save()
    assert metrics["unsupported_type_counts"] == {11: 1}
    assert metrics["gmsh_volume_type_counts"][11] == 1
    assert metrics["volume_elements"] == (3 if include_hex else 1)
    assert metrics["actual_family"] != "pure_hex"
    assert metrics["hexahedra"] == (2 if include_hex else 0)
    assert metrics["hex_element_fraction"] == pytest.approx(2 / 3 if include_hex else 0)


@pytest.mark.parametrize("with_tet", [False, True])
def test_empty_hex_block_does_not_claim_hex_or_hybrid_output(published, tmp_path, with_tet):
    published["blocks"] = [
        {
            "dimension": 3,
            "element_type": 5,
            "ids": [],
            "entity_tag": 11,
            "physical_tags": [],
            "connectivity": [],
        }
    ]
    if with_tet:
        published["blocks"].append(
            {
                "dimension": 3,
                "element_type": 4,
                "ids": [88],
                "entity_tag": 12,
                "physical_tags": [],
                "connectivity": [[90, 10, 60, 80]],
            }
        )
    metrics = comparison.PublishedMeshArchive(published, tmp_path / "mesh.npz").save()
    assert metrics["actual_family"] == ("tet_only" if with_tet else "no_volume")
    assert metrics["volume_elements"] == int(with_tet)
    assert metrics["hexahedra"] == 0 and metrics["hex_element_fraction"] == 0
    assert metrics["sampled_hex_geometry"]["min_sampled_scaled_jacobian"] is None


@pytest.fixture
def worker_script(tmp_path):
    script = tmp_path / "isolated_stub.py"
    script.write_text(
        """import json, os, pathlib, subprocess, sys, time
request_path = pathlib.Path(sys.argv[sys.argv.index("--worker") + 1])
directory = pathlib.Path(sys.argv[sys.argv.index("--out") + 1])
request = json.loads(request_path.read_text())
mode = request["stub_mode"]
if mode in ("timeout", "resource_limit", "early_parent_exit"):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    (directory / "pids.json").write_text(json.dumps([os.getpid(), child.pid]))
    if mode == "early_parent_exit":
        sys.exit(3)
    if mode == "resource_limit":
        allocation = bytearray(64 * 1024 * 1024)
    time.sleep(60)
elif mode == "failure_after_result":
    (directory / "result.json").write_text(json.dumps({"model": request["model"]["id"],
        "method": request["method"], "status": "generated", "metrics": {"volume_elements": 2}}))
sys.exit(7)
""",
        encoding="utf-8",
    )
    return script


def _request(tmp_path, mode):
    source = tmp_path / "unused-source.step"
    source.touch()
    return {
        "model": {"id": "subprocess-control", "path": str(source)},
        "method": "prepared_hex",
        "stub_mode": mode,
    }


def _assert_stopped(identifier):
    import psutil

    # A reparented grandchild can briefly be a zombie under a container init;
    # that process is already dead and cannot keep computing or allocating.
    for _ in range(30):
        try:
            if psutil.Process(identifier).status() == psutil.STATUS_ZOMBIE:
                return
        except psutil.NoSuchProcess:
            return
        time.sleep(0.02)
    pytest.fail(f"Isolated meshing descendant {identifier} is still running")


@pytest.mark.skipif(os.name != "posix", reason="Process-group kill control is POSIX-specific")
@pytest.mark.parametrize("mode", ["timeout", "resource_limit"])
def test_actual_subprocess_limits_kill_descendants_and_publish_failure(worker_script, tmp_path, mode):
    directory = tmp_path / mode
    runner = comparison.IsolatedHexRunner(
        wall_timeout=0.6 if mode == "timeout" else 5,
        rss_limit_gib=1 if mode == "timeout" else 0.03,
        worker_script=worker_script,
    )
    identifiers = []
    try:
        result = runner.execute(_request(tmp_path, mode), directory)
        identifiers = json.loads((directory / "pids.json").read_text())
        assert len(identifiers) == 2
        assert result["status"] == mode
        assert result["returncode"] == -signal.SIGKILL
        assert result["metrics"] == {} and result["npz_path"] is None
        assert result["reason"]
        assert result["sampled_process_tree_rss_bytes"] > 0
        assert result["wall_seconds"] > 0
        assert json.loads((directory / "result.json").read_text()) == result
        assert "100 ms" in result["memory_measurement"]
        if mode == "resource_limit":
            assert result["sampled_process_tree_rss_bytes"] > 0.03 * 1024**3
        for identifier in identifiers:
            _assert_stopped(identifier)
    finally:
        pid_file = directory / "pids.json"
        if not identifiers and pid_file.exists():
            identifiers = json.loads(pid_file.read_text())
        for identifier in identifiers:
            try:
                os.kill(identifier, signal.SIGKILL)
            except ProcessLookupError:
                pass


@pytest.mark.parametrize("mode", ["failure", "failure_after_result"])
def test_nonzero_worker_exit_is_never_a_generated_comparison(worker_script, tmp_path, mode):
    directory = tmp_path / mode
    result = comparison.IsolatedHexRunner(wall_timeout=5, worker_script=worker_script).execute(
        _request(tmp_path, mode), directory
    )
    assert result["returncode"] == 7
    assert result["status"] == "failed"
    assert result["reason"]
    if mode == "failure_after_result":
        assert result["worker_result_status"] == "generated"
    assert json.loads((directory / "result.json").read_text()) == result


@pytest.mark.skipif(os.name != "posix", reason="Process-group cleanup control is POSIX-specific")
def test_child_is_reaped_when_worker_parent_has_already_exited(worker_script, tmp_path):
    directory = tmp_path / "early_parent_exit"
    try:
        result = comparison.IsolatedHexRunner(wall_timeout=5, worker_script=worker_script).execute(
            _request(tmp_path, "early_parent_exit"), directory
        )
        assert result["returncode"] == 3
        assert result["status"] == "failed"
        identifiers = json.loads((directory / "pids.json").read_text())
        assert len(identifiers) == 2
        for identifier in identifiers:
            _assert_stopped(identifier)
        assert json.loads((directory / "result.json").read_text()) == result
    finally:
        pid_file = directory / "pids.json"
        if pid_file.exists():
            for identifier in json.loads(pid_file.read_text()):
                try:
                    os.kill(identifier, signal.SIGKILL)
                except ProcessLookupError:
                    pass


@pytest.mark.parametrize("changed", ["wall_timeout", "rss_limit", "python", "script", "backend"])
def test_cached_result_refuses_changed_execution_settings(worker_script, tmp_path, monkeypatch, changed):
    code_root = tmp_path / "product-code"
    backend = code_root / "src/caelab_prep/adapters/gmsh_backend.py"
    backend.parent.mkdir(parents=True)
    backend.write_text("QUALITY_FLOOR = 0.025\n", encoding="utf-8")
    helpers = code_root / "scripts/reconstruction"
    helpers.mkdir(parents=True)
    for name in ("complex_mesh_geometry_metrics.py", "complex_mesh_comparison.py"):
        (helpers / name).write_text("# Unchanged comparison helper\n", encoding="utf-8")
    monkeypatch.setattr(comparison, "REPO", code_root)
    source = tmp_path / "unchanged.step"
    source.write_text("Same input for each execution policy", encoding="utf-8")
    model = {"id": "unchanged", "path": str(source)}
    real_runner = comparison.IsolatedHexRunner
    baseline_runner = real_runner(6, 1, python_executable=sys.executable, worker_script=worker_script)
    original_request = {
        "model": model,
        "method": "prepared_hex",
        "api_timeout": 5.0,
        "input_identity": comparison.input_identity(source),
        "execution_settings": baseline_runner.execution_settings,
    }
    root = tmp_path / "cached"
    directory = root / model["id"] / "prepared_hex"
    directory.mkdir(parents=True)
    request_path, result_path = directory / "request.json", directory / "result.json"
    comparison.write_json(request_path, original_request)
    comparison.write_json(result_path, {"model": model["id"], "method": "prepared_hex", "status": "failed"})
    request_before, result_before = request_path.read_bytes(), result_path.read_bytes()

    def unexpected_execution(*args, **kwargs):
        raise AssertionError("Cache checks must finish without launching a CAD worker")

    monkeypatch.setattr(real_runner, "execute", unexpected_execution)
    monkeypatch.setattr(
        comparison,
        "IsolatedHexRunner",
        lambda *args, **kwargs: real_runner(*args, worker_script=worker_script, **kwargs),
    )
    monkeypatch.setattr(comparison, "read_models", lambda paths: [model])
    argv = [
        "comparison",
        "--manifest",
        str(tmp_path / "unused.json"),
        "--work-directory",
        str(root),
        "--methods",
        "prepared_hex",
        "--api-timeout",
        "5",
        "--timeout",
        "6",
        "--memory-gib",
        "1",
        "--python",
        sys.executable,
    ]
    monkeypatch.setattr(sys, "argv", argv)
    assert comparison.main() == 0
    if changed == "script":
        worker_script.write_text(
            worker_script.read_text() + "\n# Changed worker implementation\n", encoding="utf-8"
        )
    elif changed == "backend":
        runner_before = worker_script.read_bytes()
        backend.write_text("QUALITY_FLOOR = 0.15\n", encoding="utf-8")
        assert worker_script.read_bytes() == runner_before
    else:
        option, replacement = {
            "wall_timeout": ("--timeout", "7"),
            "rss_limit": ("--memory-gib", "2"),
            "python": ("--python", "another-python-executable"),
        }[changed]
        argv[argv.index(option) + 1] = replacement
    with pytest.raises(ValueError, match="Input/settings changed"):
        comparison.main()
    assert request_path.read_bytes() == request_before
    assert result_path.read_bytes() == result_before


def test_source_changed_before_worker_start_is_rejected_without_calling_cad_api(tmp_path, monkeypatch):
    from caelab_prep.adapters.gmsh_backend import GmshBackend

    source = tmp_path / "original.step"
    source.write_text("Original captured request source", encoding="utf-8")
    directory = tmp_path / "worker"
    directory.mkdir()
    request_path = directory / "request.json"
    comparison.write_json(
        request_path,
        {
            "model": {"id": "changed-source", "path": str(source), "size_mm": 1.0},
            "method": "prepared_hex",
            "input_identity": comparison.input_identity(source),
        },
    )
    source.write_text("Source replaced after the request was recorded", encoding="utf-8")
    changed_bytes = source.read_bytes()
    calls = []

    def unexpected_generation(*args, **kwargs):
        calls.append(True)
        raise AssertionError("Changed input must be rejected before calling the CAD API")

    monkeypatch.setattr(GmshBackend, "generate", unexpected_generation)
    monkeypatch.setenv("PYTHONFAULTHANDLER", "0")
    assert comparison.HexComparisonWorker(request_path, directory).execute() == 0
    row = json.loads((directory / "result.json").read_text())
    assert not calls
    assert row["status"] == "failed" and row["error_type"] == "ValueError"
    assert "source CAD changed before" in row["reason"]
    assert row["metrics"] == {} and row["npz_path"] is None
    assert not (directory / "assets").exists()
    assert source.read_bytes() == changed_bytes
