"""Plot measured original-face transitions and interpolation errors; no remeshing."""
import argparse
import json
from pathlib import Path
import numpy as np


def render(folder,output):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib import pyplot as plt,colors,font_manager
    from matplotlib.collections import PatchCollection
    from matplotlib.patches import Rectangle,Patch
    names={font.name for font in font_manager.fontManager.ttflist}
    if 'Noto Sans CJK JP' in names:plt.rcParams['font.family']='Noto Sans CJK JP'
    plt.rcParams.update({'font.size':10,'axes.unicode_minus':False})
    data=np.load(folder/'node-audit.npz');u,v=data['u_values'],data['v_values']
    labels=json.loads((folder/'node-labels.json').read_text());probes=json.loads((folder/'fit-probes.json').read_text())
    summary=json.loads((folder/'fit-audit-result.json').read_text())
    figure,axes=plt.subplots(1,3,figsize=(17.2,7.5),gridspec_kw={'width_ratios':[1,1,1.15]})
    figure.subplots_adjust(left=.055,right=.94,bottom=.33,top=.82,wspace=.28)
    for side,axis in enumerate(axes[:2]):
        keys=sorted(set(tuple(node[side]) for column in labels for node in column));lookup={key:i for i,key in enumerate(keys)}
        values=np.array([[lookup[tuple(node[side])] for node in column] for column in labels])
        cmap=plt.get_cmap('tab20',len(keys))
        axis.pcolormesh(u,v,values.T,cmap=cmap,norm=colors.BoundaryNorm(np.arange(len(keys)+1)-.5,len(keys)),shading='nearest',rasterized=True)
        axis.legend(handles=[Patch(color=cmap(i),label='/'.join(map(str,key))) for i,key in enumerate(keys)],
                    loc='upper center',bbox_to_anchor=(.5,-.15),ncol=4,frameon=False,fontsize=9,title='원형 면 ID (0부터)')
        axis.set_title(('바깥 면 그룹의 최근접 면','안쪽 면 그룹의 최근접 면')[side],fontweight='bold')
    axis=axes[2]
    boxes=[Rectangle((u[i],v[j]),u[i+1]-u[i],v[j+1]-v[j]) for i,j in np.argwhere(data['transition_cells'])]
    axis.add_collection(PatchCollection(boxes,facecolor='#d3ccd7',edgecolor='#a392af',alpha=.32,linewidth=.35))
    xy=np.array([row['uv'] for row in probes]);errors=np.array([row['balance_error'] for row in probes])
    artist=axis.scatter(xy[:,0],xy[:,1],c=np.maximum(errors,1e-8),s=10,cmap='magma',norm=colors.LogNorm(1e-7,.03),linewidths=0)
    worst=probes[int(np.argmax(errors))]
    axis.scatter(*worst['uv'],marker='x',s=60,c='cyan',linewidths=1.7)
    axis.annotate(f"최대 {worst['balance_error']:.5f} mm",xy=worst['uv'],xytext=(.3,.3),
                  arrowprops={'arrowstyle':'->','color':'#18576b'},color='#18576b',fontsize=10)
    axis.set_title('저장된 bicubic의 표본 거리 오차',fontweight='bold')
    bar=figure.colorbar(artist,ax=axis,pad=.025,fraction=.05)
    bar.set_label('양쪽 최소거리 차 [mm]')
    for axis in axes:
        axis.set(xlim=(0,1),ylim=(0,1),xlabel='원형 경계 매핑 좌표 s',ylabel='원형 경계 매핑 좌표 t')
        axis.set_aspect('equal')
    figure.suptitle('Framework PSU duct · 실제 원형 면 82의 중립면 보간 진단',fontsize=16,fontweight='bold',y=.965)
    figure.text(.5,.885,f"저장점 {summary['node_count']:,}개: 최대 {summary['maximum_node_balance_error']:.2e} mm / "
                f"보간 표본 {summary['probe_count']:,}개 중 {summary['failed_inside_probes']}개가 0.0001 mm 초과",ha='center',fontsize=11)
    figure.text(.5,.035,'연한 보라 셀: 모서리 저장점 사이에서 최근접 원형 면이 바뀐 구간. 정확한 전환 곡선이 아님.\n'
                '원형·저장점 유지 / 유한 표본 진단 / 이 표면은 정확도 미달이며 전체 덕트 중립면이 아님.',ha='center',fontsize=10,color='#454545')
    output.parent.mkdir(parents=True,exist_ok=True);figure.savefig(output,dpi=180,facecolor='white',bbox_inches='tight');plt.close(figure)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--audit',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();render(args.audit,args.output)
