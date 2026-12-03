"""Plot the two measured distance failures and their actual repaired queries."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt, font_manager
import numpy as np


def render(records, output):
    if 'Noto Sans CJK JP' in {font.name for font in font_manager.fontManager.ttflist}:
        plt.rcParams['font.family'] = 'Noto Sans CJK JP'
    plt.rcParams.update({'font.size': 11, 'axes.unicode_minus': False})
    native = json.loads((records/'native-distance-jump.json').read_text())['native']['samples']
    repaired = json.loads((records/'parametric-distance-jump-fix.json').read_text())
    check = json.loads((records/'surface-minimum-independent.json').read_text())
    trace = json.loads((records/'parametric-second-root-trace.json').read_text())
    missed = next(row for row in reversed(trace) if row['d0'] < row['d1'])['d1']
    fig, axes = plt.subplots(1, 2, figsize=(12, 6), gridspec_kw={'width_ratios': (1.4, 1)})
    fig.subplots_adjust(top=.76, bottom=.24, left=.09, right=.96, wspace=.34)
    ax = axes[0]
    ax.plot([r['depth'] for r in native], [r['error'] for r in native], '.-', color='#cd5939',
            label='기존 native 경계 거리', markersize=4, linewidth=1.6)
    ax.plot([r['depth'] for r in repaired['rows']], [r['error'] for r in repaired['rows']],
            color='#078276', linewidth=2.4, label='원래 곡면 + pcurve 경계')
    ax.axhline(0, color='#243241', linewidth=.9)
    ax.set(xlabel='원래 벽면 법선을 따라 들어간 거리 [mm]', ylabel='양쪽 벽면까지 거리의 차 [mm]')
    ax.ticklabel_format(useOffset=False, axis='x')
    ax.set_xticks(np.linspace(.5985, .6005, 5))
    ax.grid(alpha=.2)
    ax.legend(loc='upper left', fontsize=10)
    ax.set_title('① 모서리 → 면 전환에서 튀던 거리\n수정 후 영점 잔차 2.92e-10 mm', fontsize=13, pad=14)
    y = np.array((abs(missed-check['independent_minimum'][0]), check['difference']))
    ax = axes[1]
    ax.bar((0, 1), y, color=('#cd5939', '#078276'), width=.55, bottom=1e-16)
    ax.set_yscale('log')
    ax.set_ylim(1e-16, .02)
    ax.set_xticks((0, 1), ('기존 Grad\n최소 후보 누락', 'Grad + Tree\n후보 합집합'))
    ax.set_ylabel('독립 UV 탐색 거리와의 차이 [mm]')
    ax.set_title('② 곡면의 최단거리 후보 누락\n별도 격자 + 다중 시작점 탐색으로 비교', fontsize=13, pad=14)
    ax.grid(axis='y', alpha=.2)
    for i, value in enumerate(y):
        ax.text(i, value*4, f'{value:.3g}', ha='center', fontsize=12, fontweight='bold')
    fig.suptitle('중립면 계산을 끊던 CAD 거리 오류 두 곳 수정', fontsize=19, fontweight='bold', y=.96)
    fig.text(.5, .865, '같은 Framework PSU duct 원형에서 측정한 결과', ha='center', color='#4a5563', fontsize=12)
    fig.text(.5, .08, '원형 유지 · surface+pcurve 거리 모드의 국소 개선 결과입니다.\n'
             '기존 native 값은 별도로 기록하며, 전체 덕트 추출 완료를 뜻하지 않습니다.', ha='center', fontsize=10, color='#4a5563')
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=180, facecolor='white')
    plt.close(fig)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--records', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    render(args.records, args.output)
