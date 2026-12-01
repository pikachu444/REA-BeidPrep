"""Render completed product arrays; never run or alter a mesh generator."""
import argparse
import json
from pathlib import Path

import numpy as np

from complex_mesh_comparison import ComparisonRenderer


def render(raw, output):
    renderer = ComparisonRenderer(output)
    plt = renderer.plt
    audit = json.loads((raw / 'audit.json').read_text())
    resources = json.loads((raw / 'result.json').read_text())
    policy = json.loads((raw / 'package/report.json').read_text())['volume_optimization']
    arrays = [dict(np.load(path, allow_pickle=False)) for path in
              (raw / 'pre-optimization.npz', raw / 'package/mesh.npz')]
    qualities = dict(np.load(raw / 'quality.npz', allow_pickle=False))
    bounds = np.array([arrays[0]['points'].min(axis=0), arrays[0]['points'].max(axis=0)])
    axis = renderer.default_cut_axis(*bounds)
    cut = float(bounds[:, axis].mean())
    frame = renderer.projection_frame(bounds, (24, -55), 1400, 1050, padding=.09)
    for poor_only, name, title in (
        (False, 'brush-tet-ms3-cut.png', '브러시 하우징 · 실제 제품의 내부 Tet 최적화 전후'),
        (True, 'brush-tet-ms3-poor.png', '낮은 품질 Tet만 표시 · 대부분의 경고가 남아 있습니다'),
    ):
        fig, axes = plt.subplots(1, 2, figsize=(15, 7.6), facecolor='#f4f7fb')
        for ax, data, label, heading in zip(axes, arrays, ('before', 'after'), ('추가 최적화 전', '추가 최적화 후')):
            displayed = data
            if poor_only:
                displayed = dict(data, tetrahedra=data['tetrahedra'][qualities[label] < .2])
            triangles, quads = renderer.cut_surface(displayed, axis, cut)
            picture = renderer.rasterize(data['points'], triangles, quads, frame=frame, width=1400, height=1050)
            ax.imshow(picture)
            ax.set_axis_off()
            ax.set_title(heading, fontsize=16, fontweight='bold', pad=12)
            stats = audit[label]
            ax.text(.5, -.025, f"전체 Tet {stats['tetrahedra']:,}개 · q < 0.2: {stats['below_point_two']:,}개\n"
                    f"최소 q {stats['minimum_quality']:.8f}", transform=ax.transAxes,
                    ha='center', va='top', fontsize=12)
        fig.suptitle(title, fontsize=20, fontweight='bold')
        fig.text(.5, .105, '원 native 크기장 유지 · 경고 164개(0.52%) 감소 · 31,630개 경고 잔존',
                 ha='center', fontsize=13, color='#a22e2e')
        fig.text(.5, .055, f"같은 카메라·배율 · 요소 중심 {'xyz'[axis]} ≥ {cut:.3f} mm인 절반만 표시 · "
                 + ('q < 0.2에 해당하는 요소의 경계만 표시합니다.' if poor_only else '모든 해당 Tet의 노출 facet을 표시합니다.'),
                 ha='center', fontsize=10)
        fig.text(.5, .025, '저장된 실제 배열의 정투영 그림입니다. 새 메싱·GUI 캡처·해석 적합성 판정이 아닙니다.',
                 ha='center', fontsize=10)
        fig.subplots_adjust(left=.015, right=.985, top=.88, bottom=.23, wspace=.04)
        fig.savefig(output / name, dpi=140)
        plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(14, 5.4), facecolor='#f4f7fb')
    for ax, maximum, caption in zip(axes, (1., .2), ('전체 품질 분포', '경고 구간 확대')):
        edges = np.linspace(0., maximum, 51)
        for label, color, name in (('before', '#647687', '전'), ('after', '#d36831', '후')):
            counts, _ = np.histogram(qualities[label], bins=edges)
            ax.stairs(counts, edges, label=name, color=color, linewidth=1.6)
        ax.set(xlim=(0, maximum), xlabel='q = √(3/2) × 최소 높이 / 최장변', ylabel='Tet 수', title=caption)
        ax.grid(axis='y', alpha=.2)
        ax.legend()
    fig.suptitle('실제 제품 품질 변화는 작습니다 · 31,794 → 31,630개 경고', fontsize=18, fontweight='bold')
    fig.text(.5, .035, '원래 localH를 유지한 한 번의 제품 실행입니다. 크기장을 재구성한 저장망 진단의 45.16% 감소와 다릅니다.',
             ha='center', fontsize=11)
    fig.subplots_adjust(left=.065, right=.98, top=.83, bottom=.19, wspace=.24)
    fig.savefig(output / 'brush-tet-ms3-quality.png', dpi=140)
    plt.close(fig)
    summary = dict(schema=1, scope='one actual CAD product run; original native localH retained; no solver claim',
        audit=audit, resources=resources, optimization=policy,
        visualization=dict(camera=[24,-55], cut_axis=int(axis), cut_value=cut, all_visible_facets_drawn=True,
                           projection='orthographic centroid-depth painter ordering; not a z-buffer'))
    (output / 'measurements.json').write_text(json.dumps(summary, indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('raw', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    render(args.raw, args.output)
