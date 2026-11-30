#!/usr/bin/env python3
"""Render coordinates read back from two saved Prep projects (not a UI mockup)."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import numpy as np

from caelab_prep.application import PrepSession


def read_project(path):
    session = PrepSession()
    session.open_project(path)
    view = session.mesh_view(mutable=True)
    if any(len(resources) != 1 for resources in view["node_resources"].values()):
        raise ValueError("This evidence renderer requires unambiguous node IDs.")
    points = dict(zip(view["node_ids"], view["points"]))
    return view, points


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    before_view, before = read_project(args.before)
    after_view, after = read_project(args.after)
    assert before.keys() == after.keys(), "Node IDs changed"
    connectivity = lambda view: [(c["id"], c["type"], c["nodes"], c["part_id"]) for c in view["cells"]]
    assert connectivity(before_view) == connectivity(after_view), "Connectivity or PART changed"
    offsets = {node: np.asarray(after[node]) - before[node] for node in before}
    amplitudes = {node: float(np.linalg.norm(delta)) for node, delta in offsets.items()}
    peak = max(amplitudes.values())
    assert peak > 0
    if any(c["type"] not in ("quad", "triangle") for c in after_view["cells"]):
        raise ValueError("This evidence renderer supports shells only.")
    norm = Normalize(vmin=0, vmax=peak)
    cmap = plt.get_cmap("viridis")
    fig = plt.figure(figsize=(13, 5.2), facecolor="white")
    fig.suptitle("Shell morph: saved projects reopened", fontsize=18, x=.06, ha="left", weight="bold")
    z_exaggeration = 40.0
    for index, (title, points, displaced) in enumerate((("Before", before, False), ("After", after, True)), start=1):
        ax = fig.add_subplot(1, 2, index, projection="3d")
        polygons, colors = [], []
        for cell in after_view["cells"]:
            polygon = np.asarray([points[node] for node in cell["nodes"]], dtype=float)
            polygon[:, 2] *= z_exaggeration
            polygons.append(polygon)
            colors.append(cmap(norm(np.mean([amplitudes[node] for node in cell["nodes"]]) if displaced else 0)))
        collection = Poly3DCollection(polygons, facecolors=colors, edgecolors="#3d5265", linewidths=.33, alpha=.97)
        ax.add_collection3d(collection)
        ax.set(xlim=(0, 200), ylim=(0, 200), zlim=(-3, 43), xlabel="X (mm)", ylabel="Y (mm)")
        ax.set_zticks([0, 20, 40], ["0", "0.5", "1.0"])
        ax.set_zlabel("Z (mm)")
        ax.set_box_aspect((200, 200, 46))
        ax.view_init(elev=27, azim=-55)
        ax.set_title(title, loc="left", pad=-2, fontsize=14)
        ax.grid(False)
    fig.subplots_adjust(left=.02, right=.87, bottom=.10, top=.85, wspace=.03)
    color_axis = fig.add_axes([.90, .27, .016, .38])
    fig.colorbar(ScalarMappable(norm=norm, cmap=cmap), cax=color_axis, label="Node displacement (mm)")
    moved = sum(value > 0 for value in amplitudes.values())
    fig.text(.06, .06, f"{len(before)} nodes / {len(after_view['cells'])} quads  |  {moved} moved  |  peak {peak:g} mm  |  Z display exaggerated 40×", fontsize=11)
    fig.text(.06, .018, "Own implementation. Geometry read from .caeprep files; this is a numerical result plot, not a product screenshot.", fontsize=9, color="#526174")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output, dpi=160)
    plt.close(fig)
    summary = {"input_hashes": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (args.before, args.after)},
               "nodes": len(before), "elements": len(after_view["cells"]), "moved_nodes": moved,
               "max_displacement_mm": peak, "node_ids_connectivity_parts_preserved": True,
               "plot_z_exaggeration": z_exaggeration, "source": "reopened project coordinates"}
    args.output.with_suffix(".json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
