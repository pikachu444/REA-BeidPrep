#!/usr/bin/env python3
"""Render a saved local CAD split; never refit or modify the source BREP."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def export(args):
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (2560*1024**2, 2560*1024**2))
    sys.path.insert(0, str(ROOT/'src'))
    import numpy as np
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools
    from OCC.Core.BRepClass import BRepClass_FaceClassifier
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopAbs import TopAbs_EDGE, TopAbs_IN, TopAbs_ON
    from OCC.Core.TopoDS import topods
    from OCC.Core.gp import gp_Pnt2d
    from caelab_prep.reconstruction.cad.io import read_shape
    from caelab_prep.reconstruction.cad.midsurface import _faces
    from caelab_prep.reconstruction.cad.trimmed_grid import OriginalTrimGrid

    source = _faces(read_shape(args.source))[args.face]
    grid = OriginalTrimGrid(source)
    surface = BRep_Tool.Surface(source)
    result = json.loads((args.split_work/args.result_file).read_text())
    s0, s1, t0, t1 = result.get('source_parameter_domain',result.get('source_domain'))
    arrays = {}
    for name, domain in (('original_face', (0, 1, 0, 1)), ('original_region', (s0, s1, t0, t1))):
        a, b, c, d = domain
        arrays[name] = np.array([[surface.Value(*grid(float(s), float(t))).Coord()
                                 for t in np.linspace(c, d, 41)] for s in np.linspace(a, b, 41)])
    shape = read_shape(args.split_work/args.brep_file)
    edges, owners = [], []
    for i, face in enumerate(_faces(shape)):
        a, b, c, d = breptools.UVBounds(face)
        support = BRep_Tool.Surface(face)
        values = []
        for u in np.linspace(a, b, 41):
            row = []
            for v in np.linspace(c, d, 41):
                inside = BRepClass_FaceClassifier(face, gp_Pnt2d(float(u), float(v)), 1e-7).State() in (TopAbs_IN, TopAbs_ON)
                row.append(support.Value(float(u), float(v)).Coord() if inside else (float('nan'),)*3)
            values.append(row)
        arrays[f'patch_{i}'] = np.asarray(values)
        iterator = TopExp_Explorer(face, TopAbs_EDGE)
        while iterator.More():
            edge = topods.Edge(iterator.Current())
            iterator.Next()
            existing = next((j for j, previous in enumerate(edges) if previous.IsSame(edge)), None)
            if existing is None:
                edges.append(edge)
                owners.append([i])
            elif i not in owners[existing]:
                owners[existing].append(i)
    for i, edge in enumerate(edges):
        curve = BRepAdaptor_Curve(edge)
        arrays[f'edge_{i}'] = np.array([curve.Value(float(t)).Coord() for t in np.linspace(curve.FirstParameter(), curve.LastParameter(), 201)])
    arrays['edge_owner_counts'] = np.array([len(value) for value in owners])
    np.savez_compressed(args.output/f'{args.stem}-native-display-samples.npz', **arrays)


def render(args):
    import numpy as np
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.ticker import MaxNLocator
    candidates = [font.fname for font in font_manager.fontManager.ttflist if 'Noto Sans CJK' in font.name]
    if candidates:
        plt.rcParams['font.family'] = font_manager.FontProperties(fname=candidates[0]).get_name()
    plt.rcParams.update({'axes.unicode_minus': False, 'font.size': 11})
    args.output.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', PYTHONNOUSERSITE='1')
    subprocess.run([str(args.cad_python), __file__, '--source', str(args.source), '--split-work', str(args.split_work),
                    '--output', str(args.output), '--face', str(args.face), '--stem',args.stem,
                    '--brep-file',args.brep_file,'--result-file',args.result_file,'--export'], check=True, timeout=30, env=env)
    data = np.load(args.output/f'{args.stem}-native-display-samples.npz')
    result = json.loads((args.split_work/args.result_file).read_text())
    whole_right = result.get('side') == 'right'
    figure = plt.figure(figsize=(13.5, 7.2), facecolor='white')
    axes = [figure.add_subplot(1, 2, i+1, projection='3d', computed_zorder=False) for i in range(2)]
    def draw(axis, values, color, alpha=1., zorder=1):
        axis.plot_surface(*np.moveaxis(values, -1, 0), color=color, rcount=41, ccount=41,
                          linewidth=0, antialiased=False, alpha=alpha, shade=False, zorder=zorder)
    draw(axes[0], data['original_face'], '#bfcbd5', alpha=.3)
    if whole_right:
        for i,color in enumerate(('#378db7','#e49743')):
            draw(axes[0],data[f'patch_{i}'],color,zorder=2)
        axes[0].set_title('원형 벽면과 오른쪽 중립면의 실제 위치\n회색: 원형 면 82 / 색상: 저장 후보',pad=15)
    else:
        draw(axes[0], data['original_region'], '#e37c2f', zorder=2)
        region = data['original_region']
        for values in (region[0], region[-1], region[:, 0], region[:, -1]):
            axes[0].plot(*values.T, color='#bf4c0c', lw=1.2, zorder=3)
        axes[0].set_title('원형 벽면과 검사한 국소 범위\n주황색 부분만 아래 국소 결과에 해당', pad=15)
    for i, color in enumerate(('#378db7', '#e49743')):
        draw(axes[1], data[f'patch_{i}'], color)
    for i, count in enumerate(data['edge_owner_counts']):
        values = data[f'edge_{i}']
        axes[1].plot(*values.T, color='#16313f' if count == 2 else '#52616a', lw=2.5 if count == 2 else .7, zorder=4)
    axes[1].set_title(('오른쪽 전체 영역과 좁은 끝단 패치' if whole_right else '저장 BREP에서 읽은 두 중립면 패치')+
                     '\n진한 선: 실제 공유 모서리 1개', pad=15)
    left_values=np.concatenate([data['original_face'].reshape(-1,3),data['patch_0'].reshape(-1,3),data['patch_1'].reshape(-1,3)]) if whole_right else data['original_face']
    for axis, values in zip(axes, (left_values, np.stack((data['patch_0'], data['patch_1'])))):
        points = values.reshape(-1, 3)
        low, high = np.nanmin(points, axis=0), np.nanmax(points, axis=0)
        extent = np.maximum(high-low, 1e-3)
        for name, minimum, maximum, span in zip(('x', 'y', 'z'), low, high, extent):
            getattr(axis, f'set_{name}lim')(minimum-.08*span, maximum+.08*span)
            getattr(axis, f'set_{name}label')(name.upper()+' [mm]', labelpad=8)
        axis.set_box_aspect(extent)
        axis.view_init(elev=24, azim=-57)
        axis.tick_params(labelsize=8)
        for component in (axis.xaxis, axis.yaxis, axis.zaxis):
            component.set_major_locator(MaxNLocator(3))
    patch = data['patch_0']
    normal = np.cross(patch[22, 20]-patch[18, 20], patch[20, 22]-patch[20, 18])
    normal /= np.linalg.norm(normal)
    if normal[0] < 0:
        normal = -normal
    axes[1].view_init(elev=float(np.degrees(np.arcsin(normal[2])))+10.,
                      azim=float(np.degrees(np.arctan2(normal[1], normal[0])))-20.)
    axes[1].set_xticks([float(np.nanmean(np.stack((data['patch_0'], data['patch_1']))[..., 0]))])
    if whole_right:
        # The near-normal camera places the Y axis above this thin patch.
        # Keep coordinates in the original-view panel and the Z scale here.
        axes[1].set_yticks([])
        axes[1].set_ylabel('')
    figure.suptitle('Framework PSU duct · '+('원형 면 82 오른쪽 영역의 중립면' if whole_right else '전환선을 나눈 실제 국소 중립면'),
                   fontsize=18, fontweight='bold', y=.98)
    boundary_error=result['final_audit']['boundary']['maximum_balance_error']
    figure.text(.5, .10, f'2면 · 1개 연결 성분 · 면적 {result["area"]:.5f} mm²  |  실제 3D 경계의 거리차 최대 {boundary_error:.7f} mm', ha='center', fontsize=12)
    figure.text(.5, .045, '원형 변경 없음 · 저장 CAD의 표시용 표본 · 유한 표본 검사만 통과 · '+
                ('왼쪽 영역과 전체 덕트는 미완성' if whole_right else '전체 면 82와 전체 덕트는 미완성'),
                ha='center', fontsize=10, color='#555555')
    figure.subplots_adjust(left=.025, right=.94, top=.79, bottom=.25, wspace=.17)
    figure.savefig(args.output/f'{args.stem}.png', dpi=170, facecolor='white')
    plt.close(figure)
    summary = dict(scope=result['scope'], source_face=args.face,
                   source_sha256=hashlib.sha256(args.source.read_bytes()).hexdigest(),
                   saved_brep_sha256=hashlib.sha256((args.split_work/args.brep_file).read_bytes()).hexdigest(),
                   local_result=result, display='Native saved BREP surface/edge samples, no refitting or CAD changes')
    (args.output/f'{args.stem}-measurements.json').write_text(json.dumps(summary, indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--split-work', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cad-python', type=Path)
    parser.add_argument('--face', type=int, default=82)
    parser.add_argument('--stem',default='local-split')
    parser.add_argument('--brep-file',default='joined-local-patches.brep')
    parser.add_argument('--result-file',default='split-result.json')
    parser.add_argument('--export', action='store_true')
    arguments = parser.parse_args()
    export(arguments) if arguments.export else render(arguments)
