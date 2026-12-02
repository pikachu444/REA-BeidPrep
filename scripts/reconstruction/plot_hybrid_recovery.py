"""Plot the saved volume elements on a plane through a representative Hex8."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from matplotlib.patches import Patch, Rectangle
import numpy as np

from caelab_prep.adapters.msh_worker import read_msh
from hexme_gallery_section import save_section

COLORS = {4: ("Tet4", "#d7e1ea", "#71869a"), 5: ("Hex8", "#45b7a4", "#115e56"),
          7: ("Pyramid5", "#edb95e", "#95671c")}


def draw(axes, path, label, scratch, *, shared=None):
    report = json.loads(path.read_text(encoding="utf8"))
    mesh = path.parent / report["assets"]["msh"]["name"]
    if sha256(mesh.read_bytes()).hexdigest() != report["assets"]["msh"]["sha256"]:
        raise ValueError("Saved mesh differs from its report")
    raw = read_msh(mesh)
    order = np.argsort(raw["nodes"]["ids"])
    tags = np.asarray(raw["nodes"]["ids"])[order]
    xyz = np.asarray(raw["nodes"]["coordinates"])[order]
    blocks = {}
    for block in raw["blocks"]:
        if block["dimension"] == 3:
            indices = np.searchsorted(tags, block["connectivity"])
            if not np.array_equal(tags[indices], block["connectivity"]):
                raise ValueError("Invalid mesh connectivity")
            blocks.setdefault(block["element_type"], []).append(indices)
    blocks = {t: np.concatenate(rows) for t, rows in blocks.items()}
    hexa = xyz[blocks[5]]
    centers = hexa.mean(axis=1)
    centre = centers[np.argmin(np.linalg.norm(centers - centers.mean(axis=0), axis=1))]
    _, _, directions = np.linalg.svd(xyz - xyz.mean(axis=0), full_matrices=False)
    frame = dict(origin=centre.tolist(), axes=directions.tolist())
    half = 2.7 * np.median(np.linalg.norm(hexa[:, 1] - hexa[:, 0], axis=1))
    if shared is not None:
        frame, half = shared["plane"], shared["zoom_half_width"]
    cut = scratch / "cut.npz"
    save_section(xyz, blocks, frame, cut)
    with np.load(cut) as data:
        polygons = np.split(data["vertices"], data["offsets"][1:-1])
        family = data["family"]
    for ax in axes:
        for typ, (name, fill, edge) in COLORS.items():
            cells = [polygons[i] for i in np.flatnonzero(family == typ)]
            if cells:
                ax.add_collection(PolyCollection(cells, facecolors=fill, edgecolors=edge, linewidth=.38))
        ax.autoscale()
        ax.set_aspect("equal")
        ax.set_axis_off()
    axes[0].add_patch(Rectangle((-half, -half), 2*half, 2*half, fill=False, ec="#3e4759", lw=1.5, ls="--"))
    axes[1].set_xlim(-half, half)
    axes[1].set_ylim(-half, half)
    fraction = report["quality"]["hex8"]["volume"] / report["mesh_volume"]
    axes[0].set_title(f"{label}  |  Whole section", loc="left", weight="bold", fontsize=13)
    axes[1].set_title(f"Box enlarged  |  {len(hexa):,} Hex8 in 3D, {fraction:.2%} by volume",
                      loc="left", fontsize=11)
    return dict(model=label, plane=frame, zoom_half_width=float(half),
                section_counts={COLORS[k][0]: int(v) for k, v in Counter(family).items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", nargs=2, metavar=("LABEL", "REPORT"), action="append", required=True)
    parser.add_argument("--shared-plane", action="store_true",
                        help="Use the first mesh's plane and zoom window for variants of the same CAD")
    args = parser.parse_args()
    fig, axs = plt.subplots(len(args.model), 2, figsize=(10, 3.55*len(args.model)), squeeze=False)
    with TemporaryDirectory() as temp:
        rows = []
        for axes, (label, path) in zip(axs, args.model):
            shared = rows[0] if args.shared_plane and rows else None
            rows.append(draw(axes, Path(path), label, Path(temp), shared=shared))
    fig.legend([Patch(facecolor=v[1], edgecolor=v[2]) for v in COLORS.values()],
               [v[0] for v in COLORS.values()], loc="lower center", ncol=3, frameon=False)
    fig.tight_layout(rect=(0,.055,1,1))
    fig.savefig(args.output, dpi=130, bbox_inches="tight")
    plt.close(fig)
    args.output.with_suffix(".json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
