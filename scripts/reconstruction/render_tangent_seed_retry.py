"""Render preserved boundary seeds and a true section of the accepted mixed mesh."""

import argparse
import json
from pathlib import Path

import gmsh
import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.collections import PolyCollection
from matplotlib.patches import Patch
import numpy as np

from caelab_prep.reconstruction.tet_seed_repair import diagnose_seed_boundary, fixed_facet_sicn_bounds


EDGES = {
    4: ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)),
    5: ((0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4),
        (0, 4), (1, 5), (2, 6), (3, 7)),
    6: ((0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3), (0, 3), (1, 4), (2, 5)),
}
COLORS = {4: "#d9e1e6", 5: "#197d85", 6: "#e5b15c"}


def arrays(path):
    with np.load(path, allow_pickle=False) as archive:
        return {key: archive[key] for key in ("points", "triangles", "face_ids", "boundary_edges", "boundary_edge_ids")}


def boundary(ax, data, face, origin, basis, center, halfwidth, title):
    triangles = data["triangles"][data["face_ids"] == face]
    coordinates = (data["points"] - origin) @ basis.T
    polygons = coordinates[triangles]
    visible = ((polygons.max(axis=1) > center - halfwidth) &
               (polygons.min(axis=1) < center + halfwidth)).all(axis=1)
    bounds = fixed_facet_sicn_bounds(data["points"], triangles)
    colors = np.where(bounds[visible] < .08, "#d9645f", "#d6e6ef")
    ax.add_collection(PolyCollection(polygons[visible], facecolors=colors,
                                     edgecolors="#46606e", linewidths=.65))
    if np.any(bounds[visible] < .08):
        marks = polygons[visible][bounds[visible] < .08].mean(axis=1)
        ax.scatter(*marks.T, c="#c63e38", marker="x", s=45, linewidths=1.5, zorder=3)
    ax.set(xlim=(center[0] - halfwidth * .16, center[0] + halfwidth * .16),
           ylim=(center[1] - halfwidth, center[1] + halfwidth),
           xlabel="Local u (mm, expanded scale)", ylabel="Local v (mm)", title=title)
    ax.grid(alpha=.12)


def section(ax, path):
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.open(str(path))
        tags, flat, _ = gmsh.model.mesh.getNodes()
        order = np.argsort(tags)
        tags, xyz = np.asarray(tags)[order], np.asarray(flat).reshape(-1, 3)[order]
        # A cross-section normal to the longest model extent shows internal
        # structure without depending on a model-specific hardcoded plane.
        normal = int(np.argmax(np.ptp(xyz, axis=0)))
        axes = [i for i in range(3) if i != normal]
        xyz = xyz[:, [*axes, normal]]
        level = float((xyz[:, 2].min() + xyz[:, 2].max()) / 2)
        for kind, width in ((4, 4), (6, 6), (5, 8)):
            _, raw = gmsh.model.mesh.getElementsByType(kind)
            cells = np.searchsorted(tags, raw).reshape(-1, width)
            polygons = []
            for start in range(0, len(cells), 16384):
                points = xyz[cells[start:start + 16384]]
                mask = (points[:, :, 2].min(axis=1) < level) & (points[:, :, 2].max(axis=1) > level)
                for cell in points[mask]:
                    intersections = []
                    for a, b in EDGES[kind]:
                        p, q = cell[a], cell[b]
                        if (p[2] < level) != (q[2] < level):
                            intersections.append((p + (q - p) * (level - p[2]) / (q[2] - p[2]))[:2])
                    polygon = np.unique(intersections, axis=0)
                    if len(polygon) >= 3:
                        delta = polygon - polygon.mean(axis=0)
                        polygons.append(polygon[np.argsort(np.arctan2(delta[:, 1], delta[:, 0]))])
            ax.add_collection(PolyCollection(polygons, facecolors=COLORS[kind],
                                             edgecolors="#46545a", linewidths=.15))
        ax.autoscale()
        ax.set(aspect="equal", xlabel=f"{'XYZ'[axes[0]]} (mm)", ylabel=f"{'XYZ'[axes[1]]} (mm)",
               title=f"Saved mixed mesh / actual section\n{'XYZ'[normal]} = {level:.2f} mm")
    finally:
        gmsh.finalize()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path, help="Complete output folder with stock/tangent seeds and mesh.msh")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = json.loads((args.result / "report.json").read_text())
    before = arrays(args.result / "seed-stock.npz")
    after = arrays(args.result / report["seed_checkpoint"])
    diagnosis = diagnose_seed_boundary(before)
    worst = min(diagnosis["facets"], key=lambda item: item["sicn_upper_bound"])
    face = worst["face_id"]
    p = before["points"][np.unique(before["triangles"][before["face_ids"] == face])]
    origin = p.mean(axis=0)
    _, _, axes = np.linalg.svd(p - origin, full_matrices=False)
    basis = axes[:2]
    center = ((before["points"][worst["nodes"]] - origin) @ basis.T).mean(axis=0)
    halfwidth = report["netgen_size_mm"] * 1.1
    fig, ax = plt.subplots(1, 3, figsize=(17, 6), facecolor="#f5f8fa")
    old_quality = report["seed_attempts"][0]["quality"]
    new_quality = report["seed_quality"]
    boundary(ax[0], before, face, origin, basis, center, halfwidth,
             f"Original CAD boundary seed\nTet SICN min {old_quality['min_abs_sicn']:.4f}; {old_quality['below_sicn_floor']} below 0.08")
    boundary(ax[1], after, face, origin, basis, center, halfwidth,
             f"Automatic tangent-curve retry\nTet SICN min {new_quality['min_abs_sicn']:.4f}; {new_quality['below_sicn_floor']} below 0.08")
    section(ax[2], args.result / "mesh.msh")
    total = sum(v["count"] for v in report["quality"].values())
    fig.suptitle(f"V6 engine block / unchanged original CAD / {total:,} accepted mixed cells", fontsize=17, weight="bold")
    fig.legend([Patch(facecolor="#d9645f")] + [Patch(facecolor=COLORS[k]) for k in (5, 6, 4)],
               ["Boundary facet cannot reach Tet SICN 0.08", "Hex8", "Wedge6", "Tet4"],
               loc="lower center", ncol=4, frameon=False)
    fig.text(.5, .09, "Boundary panels share the same axes; horizontal scale is expanded. Red: facets that cannot attain the unchanged quality floor.",
             ha="center", fontsize=10)
    fig.tight_layout(rect=(0, .18, 1, .93))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
