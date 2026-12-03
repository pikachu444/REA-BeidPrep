"""Render the measured before/after CAD comparison without re-running extraction."""
import argparse
import json
from pathlib import Path

import numpy as np


def render(folder, original_preview, output):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib import pyplot as plt, colors, font_manager
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection, Line3DCollection
    from caelab_prep.reconstruction.cad.adaptive_medial_patches import monomials
    if 'Noto Sans CJK JP' in {f.name for f in font_manager.fontManager.ttflist}:
        plt.rcParams['font.family'] = 'Noto Sans CJK JP'
    plt.rcParams.update({'font.size': 10, 'axes.unicode_minus': False})
    report = json.loads((folder/'result.json').read_text())
    verification = json.loads((folder/'saved-brep-verification.json').read_text())
    data = np.load(folder/'midmesh.npz')
    original = np.load(original_preview)
    old = json.loads((folder/'independent-probes.json').read_text())
    fig = plt.figure(figsize=(14, 10), facecolor='white')
    fig.subplots_adjust(left=.05, right=.94, bottom=.12, top=.87, wspace=.28, hspace=.32)
    full = fig.add_subplot(221, projection='3d')
    cells = original['positions'][original['triangles']]
    tags = original['face_ids']
    full.add_collection3d(Poly3DCollection(cells, facecolor='#bcc6ce', edgecolor='none', alpha=.2))
    full.add_collection3d(Poly3DCollection(cells[tags == report['source_face']], facecolor='#e87324', edgecolor='none'))
    xyz = original['positions']
    lo, hi = xyz.min(axis=0), xyz.max(axis=0)
    full.set(xlim=(lo[0], hi[0]), ylim=(lo[1], hi[1]), zlim=(lo[2], hi[2]))
    full.set_box_aspect(hi-lo)
    full.view_init(25, -55)
    full.set_title('원본 덕트 · 이번에 계산한 벽면은 주황색', fontweight='bold')
    full.set_axis_off()
    detail = fig.add_subplot(222, projection='3d')
    patch_triangles, lines = [], []
    divisions = 4
    for coefficient in data['coefficients']:
        points = {}
        for i in range(divisions+1):
            for j in range(divisions+1-i):
                points[i, j] = monomials((1-(i+j)/divisions, i/divisions, j/divisions)) @ coefficient
        for i in range(divisions):
            for j in range(divisions-i):
                patch_triangles.append([points[i, j], points[i+1, j], points[i, j+1]])
                if i+j+1 < divisions:
                    patch_triangles.append([points[i+1, j], points[i+1, j+1], points[i, j+1]])
        for a, b in ((0, 1), (1, 2), (2, 0)):
            weights = np.zeros((9, 3))
            weights[:, a] = np.linspace(0, 1, 9)
            weights[:, b] = 1-weights[:, a]
            lines.append(monomials(weights) @ coefficient)
    detail.add_collection3d(Poly3DCollection(patch_triangles, facecolor='#4fc7bb', edgecolor='none', alpha=.95))
    detail.add_collection3d(Line3DCollection(lines, colors='#256760', linewidths=.3, alpha=.65))
    xyz = data['points']
    lo, hi = xyz.min(axis=0), xyz.max(axis=0)
    detail.set(xlim=(lo[0], hi[0]), ylim=(lo[1], hi[1]), zlim=(lo[2], hi[2]))
    detail.set_box_aspect(np.maximum(hi-lo, .01))
    detail.view_init(25, -55)
    detail.set_title(f"생성된 곡면 · {report['triangles']:,}개 연결 패치", fontweight='bold')
    detail.set_axis_off()
    uv = np.array([p['uv'] for p in old])
    norm = colors.LogNorm(1e-7, .03)
    for position, key, title in ((223, 'baseline_error', '이전: 한 장의 스플라인 보간'),
                                  (224, 'error', '수정: 오차 기반 국부 곡면 분할')):
        ax = fig.add_subplot(position)
        errors = np.array([p[key] for p in old])
        artist = ax.scatter(uv[:, 0], uv[:, 1], c=np.maximum(errors, 1e-7), s=18, cmap='viridis', norm=norm, linewidths=0)
        ax.set(xlim=(0, 1), ylim=(0, 1), xlabel='벽면의 가로 위치', ylabel='벽면의 세로 위치')
        ax.set_aspect('equal')
        ax.set_title(f'{title}\n최대 {errors.max():.6g} mm · 기준 초과 {(errors>report["tolerance"]).sum()} / {len(errors)}', fontsize=11)
    bar = fig.colorbar(artist, ax=fig.axes[-2:], fraction=.025, pad=.035)
    bar.set_label('양쪽 원형 벽면까지 거리의 차 [mm] · 같은 색상 범위')
    fig.suptitle('Framework PSU duct · 실패했던 벽면의 중립면 개선', fontsize=18, fontweight='bold', y=.965)
    fig.text(.5, .915, f"기준 {report['tolerance']:.4f} mm 유지 · 원본 형상 보존 · 저장 BREP 독립 검증 {'통과' if verification['passed'] else '미통과'}", ha='center', fontsize=12)
    fig.text(.5, .045, '원본 115면 중 선택한 벽면 전체의 결과입니다. 전체 덕트 자동 추출 완료를 뜻하지 않습니다.\n'
             '위쪽 선은 곡면 패치 경계이며, 해석용 유한요소 메시가 아닙니다.', ha='center', fontsize=10, color='#444')
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=170, bbox_inches='tight', facecolor='white')
    plt.close(fig)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--original-preview', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    render(args.folder, args.original_preview, args.output)
