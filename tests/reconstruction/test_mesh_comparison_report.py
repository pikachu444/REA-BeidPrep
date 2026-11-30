"""Reporting must preserve observations when re-rendered or outcomes change."""
import copy
import importlib.util
import json
from pathlib import Path
import sys

import numpy as np
import pytest


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "mesh_option_comparison_report", ROOT / "scripts/reconstruction/mesh_option_comparison.py"
)
report = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = report
SPEC.loader.exec_module(report)


def test_render_only_preserves_measuring_environment_and_repetitions(tmp_path, monkeypatch):
    original = {"platform": "original measurement host", "python": "3.12", "repetitions": 7, "engine": "recorded"}
    metadata = tmp_path / "run-metadata.json"
    metadata.write_text(json.dumps(original))
    before = metadata.read_bytes()
    def unexpected_probe():
        raise AssertionError("Rendering must not probe the current measuring host")
    monkeypatch.setattr(report.platform, "platform", unexpected_probe)
    assert report.run_metadata(tmp_path, 999, render_only=True) == original
    assert metadata.read_bytes() == before


def test_render_only_refuses_missing_measurement_metadata(tmp_path):
    with pytest.raises(ValueError, match="Original run-metadata"):
        report.run_metadata(tmp_path, 3, render_only=True)


def test_render_only_entrypoint_does_not_replace_original_metadata(tmp_path, monkeypatch):
    original = json.loads((ROOT / "docs/images/meshing-options/measurements.json").read_text())
    metadata = dict(original["environment"], platform="original measuring machine")
    work, output = tmp_path / "work", tmp_path / "output"
    work.mkdir()
    (work / "run-metadata.json").write_text(json.dumps(metadata))
    (work / "measurements.json").write_text(json.dumps(original["results"]))
    source = tmp_path / "public.step"
    source.touch()
    class NoRendering:
        def __init__(self, *args): pass
        def render(self, *args, **kwargs): pass
        def render_quality(self, *args): pass
    class NoDocumentWrite:
        def __init__(self, *args): pass
        def write(self, rows, observed): assert observed == metadata
    monkeypatch.setattr(report, "MeshFigureRenderer", NoRendering)
    monkeypatch.setattr(report, "ComparisonDocument", NoDocumentWrite)
    monkeypatch.setattr(sys, "argv", ["comparison", "--public-part", str(source),
        "--work-directory", str(work), "--output-directory", str(output),
        "--render-only", "--repetitions", "999"])
    report.main()
    saved = json.loads((output / "measurements.json").read_text())
    assert saved["environment"] == metadata


def test_changed_results_do_not_retain_old_conclusions(tmp_path):
    data = json.loads((ROOT / "docs/images/meshing-options/measurements.json").read_text())
    rows = copy.deepcopy(data["results"])
    for row in rows:
        metrics = row["metrics"]
        if row["option"] == "fill-auto":
            row["diagnostics"] = {"engine": "independent_fast", "fallback": False}
            metrics["tetrahedra"] = 1234
        if row["option"] == "fill-unimproved":
            metrics.update(quality_below_02=0, minimum_quality=.9)
        if row["option"] == "fill-standard":
            metrics.update(quality_below_02=2, minimum_quality=.3)
        if row["option"] in {"quad-only", "quad-dom-structured"}:
            metrics.update(quad_percent=100, quad_min_scaled_jacobian=1., triangles=0, triangle_min_angle_degrees=None)
    output = tmp_path / "report.md"
    report.ComparisonDocument(output).write(rows, data["environment"])
    text = output.read_text()
    assert "Fast가 체적 메시를 생성했습니다" in text
    assert "322개" not in text
    assert "Fast가 거절되어" not in text
    assert "개선 10회가 유리합니다" not in text
    assert "구조화 우선을 끄는 편이 낫습니다" not in text
    assert "이 평판은 Quad-Dom을 권장합니다" not in text
    assert "거의 퇴화한 삼각형" not in text


def test_all_panels_use_reference_bounds(tmp_path):
    np.savez(tmp_path / "part--tri.npz", points=np.array([[0., -2., 0.], [10., 4., 5.]]))
    renderer = object.__new__(report.MeshFigureRenderer)
    renderer.work_directory = tmp_path
    model = report.ModelCase("part", "Part", tmp_path / "unused.step", 1.)
    center, span, cut_y = renderer.reference_frame(model, [{"status": "ok", "key": "different-bounds"}])
    np.testing.assert_array_equal(center, [5., 1., 2.5])
    assert span == 5.5 and cut_y == 1.
