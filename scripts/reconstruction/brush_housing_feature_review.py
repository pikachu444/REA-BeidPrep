"""Render preserved brush-housing observations without running a mesher.

The original comparison and each later observation remain separate. Complete
CAD/NPZ packages are inputs, never copied into the repository by this script.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from complex_mesh_comparison import ComparisonRenderer, Model, public_value, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-directory", type=Path, required=True)
    parser.add_argument("--raw-directory", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, required=True)
    args = parser.parse_args()
    key = "oomwoo_brush_housing"
    original = args.original_directory
    raw = args.raw_directory
    before = json.loads((original / f"{key}--tri.json").read_text())
    before["npz_path"] = str(original / f"{key}--tri.npz")
    before.update(method="original_partial_tri", method_title="기존 Tri · 불완전 경계", boundary_warning=True)
    source = json.loads((original / f"{key}--source.json").read_text())
    source["npz_path"] = str(original / f"{key}--source.npz")
    model = Model(json.loads((original / f"{key}--tri.request.json").read_text())["model"])
    records, rows = [], []
    for name, method in (("whole-tri-feature-sizing-v2", "tri"), ("whole-tet-feature-sizing-v1", "tet")):
        record = json.loads((raw / name / "result.json").read_text())
        if record["status"] != "generated" or not record["source_stable"]:
            raise ValueError("Only completed measurements from unchanged product sources can be rendered.")
        row = {"method": method, "status": record["status"], "seconds": record["seconds"],
               "metrics": record["metrics"], "peak_tree_rss_bytes": record["peak_api_tree_rss_bytes"],
               "npz_path": str(raw / name / "package/mesh.npz")}
        row.update(method=f"updated_{method}", method_title=("수정 후 Tri · 완전 경계" if method == "tri" else
                   f"CAD Tet · 낮은 품질 요소 {record['metrics']['quality_below_02']:,}개"))
        rows.append(row)
        records.append({"observation": name, "method": method, "status": record["status"],
                        "api_seconds": record["seconds"], "whole_seconds": record["isolated_process_seconds"],
                        "peak_api_tree_rss_bytes": record["peak_api_tree_rss_bytes"],
                        "source_sha256": record["source_sha256"], "product_source_stable": record["source_stable"],
                        "metrics": record["metrics"],
                        "feature_boundary_sizing": record["report"]["feature_boundary_sizing"]})
    renderer = ComparisonRenderer(args.output_directory)
    renderer.render(model, [source.copy(), before, rows[0]], suffix="feature-boundary",
                    stage="좁은 원형 경계 분할 수정 전후 · 빨강: 기존 경계 결함 · 재메싱 없는 저장 배열 렌더")
    bounds = np.asarray(source["geometry"]["bbox_mm"]).reshape(2, 3)
    cut_axis = int(model.data.get("cut_axis", renderer.default_cut_axis(*bounds)))
    cut_value = float(bounds.mean(axis=0)[cut_axis])
    renderer.render(model, [source.copy(), *rows], suffix="feature-volume",
                    stage=f"동일 원본 1,873면 · 저장 배열 렌더 · Tet 중심 {'xyz'[cut_axis]} ≥ {cut_value:.3f} mm 절단 · 낮은 품질: 정규화 최소높이/최장변 < 0.2")
    context = json.loads((raw / "whole-tri-feature-sizing-v2/measurement-context.json").read_text())
    first = json.loads((raw / "whole-tri-feature-sizing-v1/result.json").read_text())
    diagnostic = json.loads((raw / "recovered-diagnostics-v1/saved-partial-surface.json").read_text())
    payload = {"schema": 1, "product_commit": "0d111f8", "model": model.data,
               "scope": "whole original CAD; no healing, face removal, or source geometry change",
               "settings": {"size_mm": 4., "grading": .3, "segments_per_edge": 1,
                            "curvature_safety": 2, "threads": 1, "structured": False},
               "limits": {"api_seconds": 400, "whole_seconds": 420, "tree_rss_bytes": int(2.5 * 1024**3)},
               "rss_sample_seconds": .05,
               "timing": "CadMeshJob.run including worker, audits and complete package publication; excludes metrics/rendering",
               "execution": context["execution"], "rows": records,
               "preserved_failed_attempt": {"observation": "whole-tri-feature-sizing-v1", "status": first["status"],
                                             "seconds": first["seconds"], "peak_tree_rss_bytes": first["peak_api_tree_rss_bytes"],
                                             "reason": "New edge properties were not captured until rebuilding OCCGeometry from the same original shapes."},
               "old_incomplete_faces": [{k: v for k, v in face.items() if k != "node_ids"}
                                        for face in diagnostic["bad_faces"]],
               "quality_scope": "closed complete positive-element mesh, not solver suitability; low-quality elements remain",
               "rendering": "all saved facets; orthographic centroid-depth painter ordering; actual Tet centroid cut; no GUI claim"}
    write_json(args.output_directory / f"{key}-feature-sizing-measurements.json", public_value(payload))


if __name__ == "__main__":
    main()
