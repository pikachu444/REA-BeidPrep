"""Measure pre-transition Tet/Quad defects and strictly improving two-to-three flips."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import combinations
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from caelab_prep.adapters import field_hex_worker as worker
from caelab_prep.adapters.gmsh_quality import FAMILIES, _corner_jacobians
from caelab_prep.adapters.tet_cavity_repair import tet_quality


class NativeCaptured(Exception):
    """Native arrays captured immediately before conforming hex transitions."""


def faces(tet):
    return [tuple(sorted(f)) for f in combinations(tet, 3)]


def boundary(tets):
    counts = Counter(f for t in tets for f in faces(t))
    return {f for f, n in counts.items() if n == 1}


def oriented(tets, xyz):
    tets = np.array(tets, dtype=int)
    p = xyz[tets]
    det = np.linalg.det(p[:, 1:] - p[:, :1])
    tets[det < 0, :2] = tets[det < 0, 1::-1]
    return tets, float(np.abs(det).sum() / 6)


def flip_study(tets, xyz, bad, floors):
    """Independent single flips on the original mesh. Do not sum overlapping wins."""
    shared = defaultdict(list)
    by_node = defaultdict(set)
    for index, tet in enumerate(tets):
        for f in faces(tet):
            shared[f].append(index)
        for n in tet:
            by_node[n].add(index)
    possible, rescued = set(), set()
    tested = set()
    for i in bad:
        for face in faces(tets[i]):
            if len(shared[face]) != 2:
                continue
            pair = tuple(sorted(shared[face]))
            if pair in tested:
                continue
            tested.add(pair)
            old = tets[list(pair)]
            a, b = (next(n for n in t if n not in face) for t in old)
            if by_node[a] & by_node[b]:
                continue
            u, v, w = face
            new, new_volume = oriented([(a, b, u, v), (a, b, v, w), (a, b, w, u)], xyz)
            _, old_volume = oriented(old, xyz)
            if not np.isclose(old_volume, new_volume, rtol=1e-10, atol=0) or boundary(new) != boundary(old):
                continue
            possible.add(pair)
            if np.all(tet_quality(xyz[new]) > floors):
                rescued.update(int(j) for j in pair if j in bad)
    return dict(neighbor_pairs=len(tested), geometrically_admissible=len(possible),
                deficient_tets_with_a_single_passing_flip=len(rescued))


def inspect_current(gmsh, index, size):
    model, mesh = gmsh.model, gmsh.model.mesh
    n, xyz, _ = mesh.getNodes()
    order = np.argsort(n)
    ids = n[order]
    xyz = xyz.reshape(-1, 3)[order]
    tet_ids, conn = mesh.getElementsByType(4)
    tets = np.searchsorted(ids, conn).reshape(-1, 4)
    floors = np.array((.025, .08))
    q = tet_quality(xyz[tets])
    bad = np.flatnonzero(np.any(q < floors, axis=1))
    worst = int(np.argmin(q[:, 1]))
    owners = {int(n): [int(dim), int(tag)] for dim, tag in model.getEntities()
              for n in mesh.getNodes(dim, tag)[0]}
    incident = [tet for tet in tets if len(set(tet) & set(tets[worst])) >= 3]
    row = dict(attempt=index, mesh_size=size, tet_count=len(tets), below_either_floor=len(bad),
               min_sj=float(q[:, 0].min()), min_sicn=float(q[:, 1].min()),
               worst_tet_id=int(tet_ids[worst]), worst_xyz=xyz[tets[worst]].tolist(),
               worst_node_owners=[owners[int(n)] for n in ids[tets[worst]]],
               worst_node_tags=ids[tets[worst]].tolist(),
               tet_face_neighbors_including_self=ids[np.asarray(incident)].tolist(),
               flips=flip_study(tets, xyz, set(bad), floors))
    quad_ids, flat = mesh.getElementsByType(3)
    if len(quad_ids):
        quad = np.searchsorted(ids, flat).reshape(-1, 4)
        sj = _corner_jacobians(xyz[quad], FAMILIES[3][1])
        sicn = mesh.getElementQualities(quad_ids, "minSICN")
        invalid = ((sj <= 0) | (sicn <= 0) | (mesh.getElementQualities(quad_ids, "minDetJac") <= 0)
                   | (mesh.getElementQualities(quad_ids, "minSJ") <= 0))
        face_owners = {int(e): int(tag) for _, tag in model.getEntities(2) for e in mesh.getElementsByType(3, tag)[0]}
        row["cad_quad"] = dict(count=len(quad), invalid=int(invalid.sum()), min_sj=float(sj.min()),
                               min_sicn=float(sicn.min()), affected_faces=sorted({face_owners[int(e)] for e in quad_ids[invalid]}))
    return row


def run(source, size):
    import gmsh
    source = source.resolve()
    rows = []
    previous = Path.cwd()
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        with TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                for i, scale in enumerate((1., .8, .64, .5)):
                    def capture(*args, **kwargs):
                        rows.append(inspect_current(gmsh, i, size * scale))
                        raise NativeCaptured()
                    with patch.object(worker, "conform_cells", capture):
                        try:
                            worker._build(gmsh, source, Path(tmp), dict(min_scaled_jacobian=.025,
                                          min_tet_sicn=.08, relative_volume_tolerance=.03), size * scale)
                        except NativeCaptured:
                            pass
            finally:
                os.chdir(previous)
    finally:
        gmsh.finalize()
    return dict(source=source.name, sha256=sha256(source.read_bytes()).hexdigest(), gmsh=gmsh.__version__, attempts=rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("mesh_size", type=float)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    args.output.write_text(json.dumps(run(args.source, args.mesh_size), indent=2, allow_nan=False) + "\n")
