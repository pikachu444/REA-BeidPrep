"""Render four saved HexMe mixed meshes without modifying their source files.

Run with the repository's src directory on PYTHONPATH, for example::

    PYTHONPATH=src python scripts/reconstruction/render_hexme_pyramid_free_evidence.py \
        /path/to/result-root /path/to/sections.png

The input root contains the four result directories listed in CASES. Each
directory supplies mesh.msh and its accepted report.json. Cell counts and Hex
volume fractions come from that saved audit; polygons and section coordinates
come from intersections of the saved MSH cells with the model's midpoint plane.
"""

import argparse
import json
import math
from pathlib import Path

from render_tangent_seed_retry import COLORS, section
from matplotlib import pyplot as plt
from matplotlib.patches import Patch


CASES = (
    ("M7", "m7-production-auto"),
    ("S5", "hexme-pyramid-free-dec07/i12o_s5"),
    ("Bracket", "hexme-pyramid-free-dec07/i29o_bracket"),
    ("Screw / finer target", "hexme-screw-finer"),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("input_root", type=Path, help="Root containing the four completed result directories")
    parser.add_argument("output", type=Path, help="Output figure path, normally a PNG")
    args = parser.parse_args()
    sources = []
    for label, relative in CASES:
        directory = args.input_root / relative
        mesh = directory / "mesh.msh"
        report = json.loads((directory / "report.json").read_text(encoding="utf8"))
        if not mesh.is_file() or report.get("accepted") is not True:
            raise ValueError(f"Expected a saved accepted mixed mesh in {directory}")
        quality = report["quality"]
        if set(quality) != {"hex8", "wedge6", "tet4"}:
            raise ValueError(f"Unexpected volume cell types in {directory}")
        count = sum(item["count"] for item in quality.values())
        fraction = report["hex_volume_fraction"]
        if not math.isfinite(fraction) or not 0 < fraction < 1:
            raise ValueError(f"Invalid Hex volume fraction in {directory}")
        sources.append((label, mesh, count, fraction))

    with plt.rc_context({"font.family": "DejaVu Sans", "font.size": 11,
                         "axes.labelsize": 11, "xtick.labelsize": 10, "ytick.labelsize": 10}):
        fig, axes = plt.subplots(2, 2, figsize=(14, 12), facecolor="#f5f8fa")
        try:
            for ax, (label, mesh, count, fraction) in zip(axes.flat, sources):
                section(ax, mesh)
                # The shared section renderer creates a center title. Clear
                # every title slot before adding this figure's single title.
                coordinate = ax.get_title(loc="center").rsplit("\n", 1)[-1]
                for location in ("left", "center", "right"):
                    ax.set_title("", loc=location)
                ax.set_title(f"{label} | {count:,} mixed cells\n"
                             f"{coordinate} | Hex volume {100*fraction:.2f}%",
                             loc="left", fontsize=12, linespacing=1.45, pad=13)
                print(f"{label}: {count:,} cells; {coordinate}; Hex volume {100*fraction:.2f}%", flush=True)

            fig.suptitle("HexMe CAD / saved mixed mesh sections", y=.974, fontsize=21, weight="bold")
            fig.text(.5, .938, "Hex8, Wedge6 and Tet4 cells from four accepted mesh outputs",
                     ha="center", fontsize=12, color="#3f505b")
            fig.legend([Patch(facecolor=COLORS[k], edgecolor="#46545a", linewidth=.4) for k in (5, 6, 4)],
                       ["Hex8", "Wedge6", "Tet4"], loc="lower center", bbox_to_anchor=(.5, .031),
                       ncol=3, frameon=False, fontsize=12)
            fig.text(.5, .091, "Actual saved-cell intersections; each panel has its own coordinate system and scale.",
                     ha="center", fontsize=10, color="#3f505b")
            fig.subplots_adjust(left=.075, right=.965, bottom=.16, top=.845, wspace=.29, hspace=.44)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            fig.savefig(args.output, dpi=160, facecolor=fig.get_facecolor())
        finally:
            plt.close(fig)


if __name__ == "__main__":
    main()
