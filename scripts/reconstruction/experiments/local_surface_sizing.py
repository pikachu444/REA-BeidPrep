"""Regenerate a CAD with local size fields at its own failing native tets and quads."""
import argparse
from contextlib import chdir
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

import gmsh
import numpy as np

from caelab_prep.adapters import field_hex_worker as worker
from caelab_prep.adapters.gmsh_quality import FAMILIES, _corner_jacobians
from native_tet_cavities import NativeCaptured


def inspect_cells(nodes, with_centres=False):
    results, centres = {}, []
    for typ, name, floor_sj, floor_sicn in ((4, "tet", .025, .08), (3, "quad", 0., 0.)):
        tags, conn = gmsh.model.mesh.getElementsByType(typ)
        if not len(tags):
            continue
        points = np.asarray([nodes[int(n)] for n in conn]).reshape(-1, 4, 3)
        sj = _corner_jacobians(points, FAMILIES[typ][1])
        sicn = gmsh.model.mesh.getElementQualities(tags, "minSICN")
        bad = (sj < floor_sj) | (sicn < floor_sicn)
        results[name] = dict(count=len(tags), min_sj=float(sj.min()),
                             min_sicn=float(sicn.min()), below=int(bad.sum()))
        if with_centres:
            for cell in points[bad]:
                edge = min(np.linalg.norm(cell[a] - cell[b]) for a in range(4) for b in range(a))
                centres.append((cell.mean(axis=0), edge))
    return results, centres


def set_local_sizes(centres, size, factor):
    fields = gmsh.model.mesh.field
    local_min = .07 * size
    gmsh.option.setNumber("Mesh.MeshSizeMin", local_min)
    tags = []
    for center, edge in centres:
        tag = fields.add("Ball")
        values = dict(VIn=min(size * factor, max(edge, local_min)), VOut=size, Radius=.72 * size,
                      Thickness=size, XCenter=center[0], YCenter=center[1], ZCenter=center[2])
        for name, value in values.items():
            fields.setNumber(tag, name, value)
        tags.append(tag)
    if tags:
        combined = fields.add("Min")
        fields.setNumbers(combined, "FieldsList", tags)
        fields.setAsBackgroundMesh(combined)


def measure(source, folder, size, scale):
    floors = dict(min_scaled_jacobian=.025, min_tet_sicn=.08, relative_volume_tolerance=.03)
    centres = []

    def inspect_original(nodes, *args, **kwargs):
        centres.extend(inspect_cells(nodes, with_centres=True)[1])
        raise NativeCaptured()

    with patch.object(worker, "conform_cells", inspect_original):
        try:
            worker._build(gmsh, source, folder, floors, size)
        except NativeCaptured:
            pass

    generate, conform = gmsh.model.mesh.generate, worker.conform_cells
    variants = []
    for factor in (.5, .28):
        row = dict(base_scale=scale, local_factor=factor, problem_cells=len(centres))
        start = monotonic()

        def local_generate(dim):
            set_local_sizes(centres, size, factor)
            return generate(dim)

        def inspect_result(nodes, *args, **kwargs):
            row.update(inspect_cells(nodes)[0])
            return conform(nodes, *args, **kwargs)

        with patch.object(gmsh.model.mesh, "generate", local_generate), patch.object(worker, "conform_cells", inspect_result):
            try:
                report = worker._build(gmsh, source, folder, floors, size)
                row.update(status="accepted", quality=report["quality"])
            except Exception as error:
                row.update(status="rejected", reason=str(error))
        row["seconds"] = monotonic() - start
        variants.append(row)
    return variants


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("mesh_size", type=float, help="Reference boundary spacing in the CAD coordinate unit")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    source, output = args.source.resolve(), args.output.resolve()
    rows = []
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        with TemporaryDirectory() as temp, chdir(temp):
            for scale in (1., .8):
                rows.extend(measure(source, Path(temp), args.mesh_size * scale, scale))
                output.write_text(json.dumps(rows, indent=2, allow_nan=False) + "\n")
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    main()
