"""Render preserved Tet4/Hex8 arrays without converting or remeshing them."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from complex_mesh_comparison import ComparisonRenderer


def render(args):
    renderer = ComparisonRenderer(args.output)
    plt = renderer.plt
    report = json.loads(args.measurements.read_text())
    resources = json.loads(args.supervisor.read_text())
    with np.load(args.source_tet, allow_pickle=False) as saved:
        points = saved['points']
        bounds = np.array([points.min(axis=0), points.max(axis=0)])
        assert len(saved['tetrahedra']) == report['source_tetrahedra']
    with np.load(args.converted, allow_pickle=False) as saved:
        quality = saved['quality_minimum_scaled_jacobian']
        assert len(saved['hexahedra']) == report['hex8'] == len(quality)
        assert np.array_equal(saved['points'][:len(points)], points)
    cut_axis = renderer.default_cut_axis(*bounds)
    cut_value = bounds[:, cut_axis].mean()
    frame = renderer.projection_frame(bounds, (24, -55), 1500, 1125, padding=.08)
    fig, axes = plt.subplots(1, 2, figsize=(15, 7.6), facecolor='#f4f7fb')
    rows = [
        (args.source_tet, '원래 저장된 Tet4 메시',
         f"Tet4 {report['source_tetrahedra']:,}개 · 절점 {report['source_stored_nodes']:,}개\n기존 결과 재사용 · 새 CAD 메시 계산 없음"),
        (args.converted, '명시적 Tet4 → Hex8 변환',
         f"Hex8 {report['hex8']:,}개 · 절점 {report['stored_nodes']:,}개\n변환·기본검사 {report['conversion_seconds']:.2f}초 · 저장/독립검사 별도"),
    ]
    for ax, (path, title, caption) in zip(axes, rows):
        picture, _ = renderer.panel_image({'npz_path': str(path), 'method': 'volume'},
                                          frame, 1500, 1125, cut_axis, cut_value)
        ax.imshow(picture)
        ax.set_axis_off()
        ax.set_title(title, fontsize=16, fontweight='bold', pad=12)
        ax.text(.5, -.06, caption, transform=ax.transAxes, ha='center', va='top', fontsize=12)
    fig.suptitle('V6 엔진 블록 · 같은 선형 FE 외피를 유지한 변환', fontsize=20, fontweight='bold')
    fig.text(.5, .08,
             f"전체 면{report['covered_faces']}개·부품{report['covered_bodies']}개·체적 유지 / 뒤집힘0 · 최소 scaled J {quality.min():.4f}\n"
             f"품질하한0.1 미달 {int(np.count_nonzero(quality < .1)):,}개: 기본 채택 기준 미충족",
             color='#ab2525', fontsize=12, ha='center')
    fig.text(.5, .025,
             '같은 카메라·배율. 요소 중심이 절단면 한쪽에 있는 실제 요소의 외피 표시. '
             '파랑: Tet 삼각면 / 금색: Hex 사각면. CAD 재투영·품질 개선 아님.',
             fontsize=9, ha='center')
    fig.subplots_adjust(left=.01, right=.99, top=.88, bottom=.24, wspace=.04)
    fig.savefig(args.output/'v6-tet-to-hex.png', dpi=145)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 4.5), facecolor='#f4f7fb')
    bins = np.linspace(0, 1, 51)
    counts, edges = np.histogram(quality, bins=bins)
    colors = ['#c64543' if x < .1 else '#d7aa55' if x < .2 else '#598799' for x in edges[:-1]]
    ax.bar(edges[:-1], counts, width=np.diff(edges), align='edge', color=colors, edgecolor='white', linewidth=.3)
    ax.axvline(.1, color='#9c2525', linestyle='--', linewidth=1)
    ax.set(xlabel='각 Hex8의 코너8개·Gauss8개 중 최소 scaled Jacobian', ylabel='요소 수', xlim=(0,1))
    ax.set_title(f"{report['hex8']:,} Hex8의 실제 품질 분포 · 0.1 미만 {report['scaled_jacobian_below_01']:,}개", fontsize=15)
    ax.grid(axis='y', alpha=.2)
    ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(args.output/'v6-hex-quality.png', dpi=145)
    plt.close(fig)
    summary = {
        'scope': report['scope'],
        'conversion': {k:v for k,v in report.items() if k not in ('per_face_area','original_quality','output_npz_sha256')},
        'resources': resources,
        'visualization': {'cut_axis': int(cut_axis), 'cut_value': float(cut_value),
                          'camera': [24,-55], 'all_visible_facets_drawn': True,
                          'projection': 'orthographic; centroid-depth painter ordering'},
    }
    (args.output/'measurements.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({'status':'rendered_from_existing_arrays','output':str(args.output)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-tet', type=Path, required=True)
    parser.add_argument('--converted', type=Path, required=True)
    parser.add_argument('--measurements', type=Path, required=True)
    parser.add_argument('--supervisor', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    render(parser.parse_args())
