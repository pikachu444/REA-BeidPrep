"""Plot true plane intersections of the saved Hex8/Pyramid5/Tet4 cells."""
import argparse
import json
from pathlib import Path
import numpy as np
from matplotlib import pyplot as plt
from matplotlib.collections import PolyCollection
from matplotlib.patches import Patch
from caelab_prep.adapters.msh_worker import read_msh


_EDGES = {
    4: ((0,1),(0,2),(0,3),(1,2),(1,3),(2,3)),
    5: ((0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7)),
    7: ((0,1),(1,2),(2,3),(3,0),(0,4),(1,4),(2,4),(3,4))}
_COLOR = {4:"#e0e5e6", 7:"#f2b35d", 5:"#207d7a"}


def draw(ax, report_path):
    report = json.loads(report_path.read_text())
    raw = read_msh(report_path.parent/report['assets']['msh']['name'])
    ids, xyz = raw['nodes']['ids'], np.asarray(raw['nodes']['coordinates'], float)
    ids = {tag: i for i, tag in enumerate(ids)}
    # A section through the mid-thickness of the PCA bounding box in model space.
    _, _, axes = np.linalg.svd(xyz-xyz.mean(axis=0), full_matrices=False)
    plane = xyz @ axes.T
    plane[:, 2] -= .5 * (plane[:,2].min()+plane[:,2].max())
    for blk in raw['blocks']:
        family = blk['element_type']
        if blk['dimension'] != 3 or family not in _EDGES:
            continue
        nodes = np.array([[ids[i] for i in cell] for cell in blk['connectivity']])
        coords = plane[nodes]
        mask = (coords[:,:,2].min(axis=1)<0) & (coords[:,:,2].max(axis=1)>0)
        polygons = []
        for cell in coords[mask]:
            pts = []
            for a,b in _EDGES[family]:
                x,y=cell[a],cell[b]
                if (x[2] < 0) != (y[2] < 0):
                    pts.append((x+(y-x)*x[2]/(x[2]-y[2]))[:2])
            p=np.unique(np.array(pts),axis=0)
            if len(p)>=3:
                mid = p.mean(axis=0)
                order=np.argsort(np.arctan2(p[:,1]-mid[1],p[:,0]-mid[0]))
                polygons.append(p[order])
        ax.add_collection(PolyCollection(polygons,facecolor=_COLOR[family],edgecolor="#566568",linewidth=.23))
    ax.autoscale();ax.set_aspect("equal");ax.set_axis_off()
    method=report['core_audit']['method_selection']['selected']
    frac=report['quality'].get('hex8',{}).get('volume',0)/report['mesh_volume']
    ax.set_title(f"{Path(report['source_original_path']).stem}\n{method.upper()}   |   Hex volume {frac:.1%}",fontsize=11,loc="left")


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output",type=Path)
    cli.add_argument("reports",type=Path,nargs="+")
    args=cli.parse_args()
    fig,axes=plt.subplots(1,len(args.reports),figsize=(4.1*len(args.reports),3.4),squeeze=False)
    for ax,report in zip(axes[0],args.reports):draw(ax,report)
    fig.legend([Patch(facecolor=_COLOR[i]) for i in (5,7,4)],["Hex8","Pyramid5","Tet4"],
               ncol=3,loc="lower center",frameon=False)
    fig.tight_layout(rect=(0,.08,1,1));fig.savefig(args.output,dpi=145,bbox_inches="tight")
    plt.close(fig)


if __name__=="__main__":
    main()
