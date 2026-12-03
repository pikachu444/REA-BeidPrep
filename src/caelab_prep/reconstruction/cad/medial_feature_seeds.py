"""Detect narrow native edge/vertex-to-face layers before cubic approximation."""
from __future__ import annotations

import numpy as np


def feature_seed_axes(oracle, point_function, divisions=4):
    from .face_groups import FaceGroupProjector
    from OCC.Core.BRepExtrema import BRepExtrema_IsInFace
    probes = tuple(FaceGroupProjector(group) for group in oracle.solver.groups)
    axes = [set(np.linspace(0., 1., divisions+1)), set(np.linspace(0., 1., divisions+1))]
    records = []
    for axis in (0, 1):
        for side in (0, 1):
            for row in (.125, .375, .625, .875):
                def regular(distance):
                    value = distance if side == 0 else 1-distance
                    uv = (value, row) if axis == 0 else (row, value)
                    point, _ = point_function(*uv)
                    types = []
                    for projector in probes:
                        projector(point)
                        types.append(projector.query.SupportTypeShape2(1))
                    return all(kind == BRepExtrema_IsInFace for kind in types)
                if regular(0.):
                    continue
                previous = 0.
                bracket = None
                for distance in (.25/64, .25/32, .25/16, .25/8, .25/4, .25/2, .25):
                    if regular(distance):
                        bracket = previous, distance
                        break
                    previous = distance
                if bracket is None:
                    continue
                lo, hi = bracket
                # A finite native-type bracket selects resolution, not a
                # claim of an exactly traced Voronoi edge.
                for _ in range(4):
                    middle = (lo+hi)/2
                    if regular(middle):
                        hi = middle
                    else:
                        lo = middle
                records.append(dict(axis=axis, side=side, row=row, bracket=[lo, hi]))
            bounds = [record['bracket'] for record in records if record['axis'] == axis and record['side'] == side]
            if bounds:
                lo, hi = min(pair[0] for pair in bounds), max(pair[1] for pair in bounds)
                for distance in (lo/2, lo, (lo+hi)/2, hi, min(.25, 2*hi)):
                    if distance > 0:
                        axes[axis].add(distance if side == 0 else 1-distance)
    # The original left/right pcurve chain changes at fixed t even when s is
    # warped to follow a nearest-face seam. Preserve these exact break rows.
    for chain in (oracle.grid.left, oracle.grid.right):
        axes[1].update(map(float, chain.lines))
    return tuple(np.array(sorted(values)) for values in axes), records
