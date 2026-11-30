"""Actual public OCCT topology and surface checks, run in its separate runtime."""
import json
import numpy as np
from netgen.occ import WorkPlane, OCCGeometry, Cylinder, Pnt, Dir
from caelab_prep.reconstruction.structured_surface import (
    Candidate, Side, classify_faces, mapped_face, surface_grid,
)


def polygon(points):
    plane = WorkPlane().MoveTo(*points[0])
    for point in points[1:]:
        plane.LineTo(*point)
    return plane.Close().Face()


def refused(call, expected):
    try:
        call()
    except ValueError as exc:
        assert expected in str(exc), str(exc)
    else:
        raise AssertionError("Invalid boundary was accepted")


checks = 0
for width in (2., 10.):
    complete = OCCGeometry(WorkPlane().Rectangle(width, 1.).Face())
    candidates, rejected = classify_faces(complete, face_ids=[0])
    assert len(candidates) == 1 and rejected == {}
    assert sorted(side.length for side in candidates[0].sides) == [1., 1., width, width]
    checks += 1

# Collinear edges belong to one side; an elongated face is not rejected merely
# for a large overall aspect ratio. A large opposite-side ratio is rejected.
complete = OCCGeometry(polygon([(0, 0), (1, 0), (2, 0), (2, 1), (0, 1)]))
candidates, rejected = classify_faces(complete)
assert len(candidates) == 1 and rejected == {}
assert sorted(len(side.edges) for side in candidates[0].sides) == [1, 1, 1, 2]
checks += 1
trapezoid = OCCGeometry(polygon([(0, 0), (10, 0), (1, 4), (0, 4)]))
assert classify_faces(trapezoid)[0] == []
checks += 1

# Supply chains in increasing CAD parameter order, not in boundary traversal
# order. Shared endpoints have the very same global node identity.
face = complete.faces[0]
candidate = candidates[0]
all_points, uv, chains, by_point = [], {}, {}, {}
for edge_id, edge in enumerate(complete.edges):
    first, last = edge.parameter_interval
    chain = []
    # Two intervals per unit horizontal side piece; one per vertical piece.
    count = round(edge.mass * 2) if abs(edge.end.x - edge.start.x) > .5 else 1
    for parameter in np.linspace(first, last, count + 1):
        point = tuple(edge.Value(float(parameter)))
        key = tuple(round(value, 12) for value in point)
        if key not in by_point:
            by_point[key] = len(all_points)
            all_points.append(point)
            # WorkPlane constructs the XY plane with matching U/V axes.
            uv[by_point[key]] = point[:2]
        chain.append(by_point[key])
    chains[edge_id] = chain
grid, boundary = mapped_face(face, candidate, chains, all_points, uv)
assert grid.shape == (2, 5) or grid.shape == (5, 2)
assert len(grid.quads) == 4 and len(boundary) == 10
for index, global_node in boundary.items():
    np.testing.assert_array_equal(grid.points[index], all_points[global_node])
assert grid.minimum_scaled_jacobian > .999999999999
assert grid.minimum_memory_bytes > grid.points.nbytes + grid.quads.nbytes
checks += 1

broken = dict(chains)
broken.pop(next(iter(broken)))
refused(lambda: mapped_face(face, candidate, broken, all_points, uv), "no boundary chain")
broken_uv = dict(uv)
broken_uv.pop(next(iter(broken_uv)))
refused(lambda: mapped_face(face, candidate, chains, all_points, broken_uv), "no parameters")
bad_uv = {key: (value[0] + .1, value[1]) for key, value in uv.items()}
refused(lambda: mapped_face(face, candidate, chains, all_points, bad_uv), "do not match")
checks += 3

# The UV interior must be evaluated on the curved CAD face, not interpolated
# through a chord in XYZ. This is an actual OCCT cylindrical surface.
cylinder = Cylinder(Pnt(0, 0, 0), Dir(0, 0, 1), 1., 2.)
curved = cylinder.faces[0]
bottom = np.column_stack((np.linspace(0., 1., 5), np.zeros(5)))
top = bottom + [0., 2.]
left = np.column_stack((np.zeros(4), np.linspace(0., 2., 4)))
right = left + [1., 0.]
mapped = surface_grid(curved, bottom, right, top, left)
np.testing.assert_allclose(np.linalg.norm(mapped.points[:, :2], axis=1), 1., atol=2e-15)
assert len(mapped.points) == 20 and len(mapped.quads) == 12
checks += 1
print(json.dumps({"checks": checks, "curved_nodes": len(mapped.points)}))
