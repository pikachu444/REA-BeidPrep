"""Worker-side CAD topology and shared-edge surface meshing plan.

These objects own the CAD graph and its seed constraints for one job. Netgen is
imported only when a worker creates them; the application can import job/request
contracts without loading the native geometry runtime.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import numpy as np
from .structured_surface import native_edge_index


def generate_native_mesh(geometry, parameters):
    """Record the actual kwargs used by a Netgen worker.

    The upstream 6.2.2602 binding accepts nthreads but rejects facethreads
    while parsing arguments. Only retry that precise pre-meshing error.
    """
    try:
        return geometry.GenerateMesh(**parameters)
    except Exception as error:
        rejected = {"facethreads": parameters.get("facethreads")}
        if "facethreads" not in parameters or str(error).strip() != (
            f"Not all kwargs given to GenerateMesh could be parsed:{rejected}"
        ):
            raise
        parameters.setdefault("nthreads", parameters.pop("facethreads"))
        return geometry.GenerateMesh(**parameters)


class CadTopology:
    """Keep original CAD ownership stable while meshing selected subshapes."""

    def __init__(self, request):
        from netgen.occ import OCCGeometry, Compound

        self._geometry_factory = OCCGeometry
        # dim=2 reflects negative-Z faces; arbitrary CAD surfaces need dim=3.
        self.complete = OCCGeometry(request["path"], dim=3)
        self.face_count, self.solid_count = (len(self.complete.faces), len(self.complete.solids))
        if not self.face_count or (request["dimension"] == 3 and (not self.solid_count)):
            raise ValueError("The CAD source has no faces or no solid for a volume mesh.")
        self.chosen = request.get("face_ids")
        self.chosen = list(range(self.face_count)) if self.chosen is None else self.chosen
        if any((i >= self.face_count for i in self.chosen)):
            raise ValueError("Selected CAD face does not exist.")
        self.geometry = (
            self.complete
            if request.get("face_ids") is None
            else OCCGeometry(Compound([self.complete.faces[i] for i in self.chosen]), dim=3)
        )
        self.original_faces = {face: i for i, face in enumerate(self.complete.faces)}
        self.cad_face_bodies = [[] for _ in range(self.face_count)]
        self.cad_bodies = {}
        for kind, shapes in (("solid", self.complete.solids), ("shell", self.complete.shape.shells)):
            for index, shape in enumerate(shapes):
                members = sorted({self.original_faces[face] for face in shape.faces})
                if kind == "shell":
                    members = [face for face in members if not self.cad_face_bodies[face]]
                if not members:
                    continue
                identity = f"{kind}:{index}"
                self.cad_bodies[identity] = {"kind": kind, "index": index, "face_ids": members}
                for face in members:
                    self.cad_face_bodies[face].append(identity)
        for face, owners in enumerate(self.cad_face_bodies):
            if not owners:
                identity = f"face:{face}"
                owners.append(identity)
                self.cad_bodies[identity] = {"kind": "face", "index": face, "face_ids": [face]}
        self.face_map = [self.original_faces[face] for face in self.geometry.faces]
        self.original_edges = {edge: i for i, edge in enumerate(self.complete.edges)}
        self.edge_map = [self.original_edges[edge] for edge in self.geometry.edges]

    def rebuild(self):
        # OCCGeometry captures edge partitions at construction time.
        self.geometry = self._geometry_factory(self.geometry.shape, dim=3)
        self.face_map = [self.original_faces[face] for face in self.geometry.faces]
        self.edge_map = [self.original_edges[edge] for edge in self.geometry.edges]

    def set_face_sizes(self, sizes):
        for face, size in sizes.items():
            if int(face) not in self.face_map:
                raise ValueError(f"Unknown CAD face {face}.")
            self.geometry.SetFaceMeshsize(self.face_map.index(int(face)), size)


class CadSurfacePlan:
    """Resolve shared edge counts, explicit seeds and locked interfaces together."""

    def __init__(self, request, topology):
        self.request = request
        self.topology = topology
        self.candidates = []
        self.structured_reasons = {}
        self.effective_seeds = dict(request.get("edge_seeds", {}))
        self.locked_partitions = {}
        self.native_minimum_counts = {}
        self.seed_backends = {}

    def apply(self):
        from .structured_surface import classify_faces, assign_intervals, native_interval_minima

        if self.request.get("locked_boundary") is not None:
            from caelab_prep.reconstruction.cad_boundary_constraints import recover_partitions

            self.locked_partitions = recover_partitions(
                self.topology.complete,
                self.request["locked_boundary"],
                source_unit=self.request["coordinate_unit"],
            )
            for edge, values in self.locked_partitions.items():
                self.effective_seeds[str(edge)] = {"n_nodes": len(values) + 2, "bias": 1.0, "preserved": True}
        if (
            self.request.get("structured", True)
            and self.request.get("surface_mode", "tri-only") != "tri-only"
        ):
            self.candidates, self.structured_reasons = classify_faces(
                self.topology.complete, face_ids=self.topology.chosen
            )
            edge_sizes = {}
            for candidate in self.candidates:
                local_size = self.request["face_sizes"].get(str(candidate.face_index), self.request["size"])
                for side in candidate.sides:
                    for edge, _ in side.edges:
                        edge_sizes[edge] = min(edge_sizes.get(edge, local_size), local_size)
            automatic = {
                edge: float(self.topology.complete.edges[edge].mass)
                for edge in edge_sizes if str(edge) not in self.effective_seeds
            }
            if automatic:
                from netgen.meshing import MeshingStep

                # Apply user/locked partitions and local face sizes before the
                # native probe. It stops after 1D edges, before any surface mesh.
                self._apply_partitions()
                self.topology.set_face_sizes(self.request["face_sizes"])
                native_edges = generate_native_mesh(self.topology.geometry, dict(
                    maxh=self.request["size"], grading=self.request["grading"],
                    segmentsperedge=self.request["segmentsperedge"],
                    curvaturesafety=self.request["curvaturesafety"],
                    facethreads=self.request["threads"], perfstepsend=MeshingStep.MESHEDGES,
                ))
                self.native_minimum_counts = native_interval_minima(
                    native_edges, self.topology.edge_map, automatic,
                )
            counts, self.candidates, rejected = assign_intervals(
                self.candidates,
                {i: float(e.mass) for i, e in enumerate(self.topology.complete.edges)},
                self.request["size"],
                fixed={int(key): seed["n_nodes"] - 1 for key, seed in self.effective_seeds.items()},
                edge_sizes=edge_sizes,
                minimum_counts=self.native_minimum_counts,
            )
            self.structured_reasons.update(rejected)
            for edge, count in counts.items():
                self.effective_seeds.setdefault(str(edge), {"n_nodes": count + 1, "bias": 1.0})
        self._apply_partitions()
        self.topology.set_face_sizes(self.request["face_sizes"])

    def _apply_partitions(self):
        from .structured_surface import seed_parameters

        for key, seed in self.effective_seeds.items():
            edge = int(key)
            if edge not in self.topology.edge_map:
                raise ValueError(f"Edge seed {edge} is outside the selected CAD faces.")
            if edge in self.locked_partitions:
                values = self.locked_partitions[edge]
                self.seed_backends[key] = "locked"
            else:
                shape = self.topology.complete.edges[edge]
                method = "UniformParameters" if abs(seed["bias"] - 1.) < 1e-9 else "ArcLengthParameters"
                backend = "occt" if callable(getattr(shape, method, None)) else "quadrature"
                values = seed_parameters(shape, seed["n_nodes"], seed["bias"], backend=backend)
                self.seed_backends[key] = backend
            self.topology.geometry.edges[self.topology.edge_map.index(edge)].partition = values
        if self.effective_seeds:
            self.topology.rebuild()


def read_netgen_mesh(mesh, topology):
    """Translate every kernel cell and boundary entity without dropping families."""
    points = np.asarray([tuple(p.p) for p in mesh.Points()], dtype=float).reshape(-1, 3)
    triangles, faces, tetrahedra, bodies, edges, edge_ids, uv_rows = ([], [], [], [], [], [], [])
    for element in mesh.Elements2D():
        row = [int(v.nr) - 1 for v in element.vertices]
        if len(row) != 3:
            raise ValueError("Unexpected surface element topology; no elements were discarded.")
        triangles.append(row)
        faces.append(topology.face_map[int(mesh.FaceDescriptor(element.index).surfnr) - 1])
        # Older bindings expose (surface number, u, v) per corner.
        uv_rows.append(element.uv if hasattr(element, "uv") else [(u, v) for _, u, v in element.geominfo])
    for element in mesh.Elements3D():
        row = [int(v.nr) - 1 for v in element.vertices]
        if len(row) != 4:
            raise ValueError("Unexpected volume element topology; no elements were discarded.")
        tetrahedra.append([row[0], row[2], row[1], row[3]])
        bodies.append(int(element.index) - 1)
    for element in mesh.Elements1D():
        row = [int(v.nr) - 1 for v in element.vertices]
        if len(row) != 2:
            raise ValueError("Unexpected CAD edge topology.")
        edges.append(row)
        edge_ids.append(topology.edge_map[native_edge_index(mesh, element)])
    arrays = dict(
        points=points,
        triangles=np.asarray(triangles, np.int64).reshape(-1, 3),
        face_ids=np.asarray(faces, np.int64),
        tetrahedra=np.asarray(tetrahedra, np.int64).reshape(-1, 4),
        body_ids=np.asarray(bodies, np.int64),
        boundary_edges=np.asarray(edges, np.int64).reshape(-1, 2),
        boundary_edge_ids=np.asarray(edge_ids, np.int64),
        quads=np.empty((0, 4), np.int64),
        quad_face_ids=np.empty(0, np.int64),
    )
    return arrays, uv_rows


class CadSurfaceConverter:
    """Build mapped/free surface elements against one shared CAD boundary graph."""

    def __init__(self, topology, plan):
        self.topology = topology
        self.plan = plan

    def _validate_face_boundaries(self, arrays, stage):
        """Reject partial kernel output without assuming the whole CAD is closed.

        Netgen can return triangles after reporting a surface meshing error.
        Having at least one triangle on every CAD face is not complete coverage:
        an unfinished patch may have an open front inside that face. Compare
        each face to its own native CAD edge segments, so intentional open
        shells, periodic seams and shared assembly edges remain valid.
        """
        native_edges = defaultdict(set)
        for identity, endpoints in zip(arrays["boundary_edge_ids"], arrays["boundary_edges"]):
            native_edges[int(identity)].add(tuple(sorted(map(int, endpoints))))
        cells_by_face = defaultdict(list)
        for cell_key, face_key in (("triangles", "face_ids"), ("quads", "quad_face_ids")):
            cells = arrays[cell_key]
            if not len(cells):
                continue
            order = np.argsort(arrays[face_key], kind="stable")
            sorted_faces = arrays[face_key][order]
            starts = np.r_[0, np.flatnonzero(np.diff(sorted_faces)) + 1]
            for start, end in zip(starts, np.r_[starts[1:], len(cells)]):
                selected = cells[order[start:end]]
                cells_by_face[int(sorted_faces[start])].extend(
                    selected[:, [column, (column + 1) % selected.shape[1]]]
                    for column in range(selected.shape[1])
                )
        issues = []
        for face_index in self.topology.chosen:
            expected = set()
            # A periodic face uses its seam twice in one wire. It is an
            # interior mesh line, which a valid triangle-to-quad merge may
            # remove; it must not be mistaken for an open CAD boundary.
            uses = Counter(self.topology.complete.faces[face_index].edges)
            for edge, count in uses.items():
                if count == 1:
                    expected.update(native_edges[self.topology.original_edges[edge]])
            pieces = cells_by_face[face_index]
            if not pieces:
                issues.append((face_index, 0, 0, len(expected), "no elements"))
                continue
            edges, counts = np.unique(np.sort(np.concatenate(pieces), axis=1), axis=0, return_counts=True)
            free = {tuple(edge) for edge in edges[counts == 1]}
            interior = len(free - expected)
            nonmanifold = int(np.count_nonzero(counts > 2))
            # True CAD boundaries must be used once. Merely finding their
            # node pairs would also accept a duplicated entire face patch.
            missing = len(expected - free)
            if interior or nonmanifold or missing:
                issues.append((face_index, interior, nonmanifold, missing, ""))
        if issues:
            details = "; ".join(
                f"face {face}: {free} open interior edges, {nonmanifold} nonmanifold edges, "
                f"{missing} CAD boundary mismatches" + (f" ({extra})" if extra else "")
                for face, free, nonmanifold, missing, extra in issues[:20]
            )
            if len(issues) > 20:
                details += f"; {len(issues) - 20} more faces"
            raise ValueError(
                f"Incomplete CAD surface mesh after {stage}: {len(issues)} face(s). {details}. "
                "No partial mesh was published; adjust the boundary seeding or use free surface meshing."
            )

    def _edge_chains(self, points, edges, edge_ids):
        """Recover oriented native boundary chains for mapped face interpolation."""
        by_edge = defaultdict(set)
        for edge, row in zip(edge_ids, edges):
            by_edge[edge].add(tuple(sorted(row)))
        edge_chains = {}
        for edge in {
            item[0] for candidate in self.plan.candidates for side in candidate.sides for item in side.edges
        }:
            adjacency = defaultdict(set)
            for a, b in by_edge[edge]:
                adjacency[a].add(b)
                adjacency[b].add(a)
            ends = [node for node, neighbors in adjacency.items() if len(neighbors) == 1]
            if len(ends) != 2 or any((len(v) > 2 for v in adjacency.values())):
                continue
            start = np.asarray(tuple(self.topology.complete.edges[edge].start))
            first = min(ends, key=lambda n: np.linalg.norm(points[n] - start))
            chain = [first]
            visited = {first}
            previous = None
            while True:
                neighbors = adjacency[chain[-1]] - ({previous} if previous is not None else set())
                if not neighbors:
                    break
                node = next(iter(neighbors))
                if node in visited:
                    break
                previous = chain[-1]
                chain.append(node)
                visited.add(node)
            if len(chain) == len(adjacency):
                edge_chains[edge] = chain
        return edge_chains

    def _mapped_grid(
        self, original_face, candidate, edge_chains, points, node_uv, source_vertices, reference_uv
    ):
        """Map a face while retaining the source shell's normal direction."""
        from .structured_surface import mapped_face

        face = self.topology.complete.faces[original_face]
        grid, bound = mapped_face(
            face,
            candidate,
            edge_chains,
            points,
            node_uv,
        )
        n = face.surf.Normal(float(reference_uv[0]), float(reference_uv[1]))
        normal = np.array([n[0], n[1], n[2]])
        sign = np.dot(
            np.cross(
                source_vertices[1] - source_vertices[0],
                source_vertices[2] - source_vertices[0],
            ),
            normal,
        )
        first = grid.points[grid.quads[0]]
        centre_uv = grid.uv[grid.quads[0]].mean(axis=0)
        n = face.surf.Normal(float(centre_uv[0]), float(centre_uv[1]))
        normal = np.array([n[0], n[1], n[2]])
        grid_sign = np.dot(np.cross(first[1] - first[0], first[3] - first[0]), normal)
        cells = grid.quads if sign * grid_sign > 0 else grid.quads[:, [0, 3, 2, 1]]
        return grid, bound, cells

    def convert(self, arrays, uv_rows):
        from .surface_geometry import convert_face_quads

        self._validate_face_boundaries(arrays, "kernel generation")
        request = self.plan.request
        complete = self.topology.complete
        points = arrays["points"]
        triangles, faces = arrays["triangles"], arrays["face_ids"]
        edges, edge_ids = arrays["boundary_edges"], arrays["boundary_edge_ids"]
        quads, quad_faces, face_diagnostics = [], [], {}
        if request.get("surface_mode", "tri-only") != "tri-only":
            by_face = defaultdict(list)
            for index, face in enumerate(faces):
                by_face[face].append(index)
            boundary_nodes = {node for row in edges for node in row}
            edge_chains = self._edge_chains(points, edges, edge_ids)
            mapped_candidates = {candidate.face_index: candidate for candidate in self.plan.candidates}
            out_points = points.tolist()
            out_triangles = []
            out_faces = []
            for original_face in self.topology.chosen:
                indices = by_face[original_face]
                source_tri = np.asarray([triangles[i] for i in indices], np.int64)
                used = np.unique(source_tri)
                local = {int(n): i for i, n in enumerate(used)}
                compact = np.asarray([[local[n] for n in row] for row in source_tri], np.int32)
                uv = np.zeros((len(used), 2))
                for index in indices:
                    for node, value in zip(triangles[index], uv_rows[index]):
                        uv[local[node]] = value
                if original_face in mapped_candidates:
                    try:
                        grid, bound, cells = self._mapped_grid(
                            original_face,
                            mapped_candidates[original_face],
                            edge_chains,
                            points,
                            {int(node): uv[local[int(node)]] for node in used},
                            points[source_tri[0]],
                            np.mean(uv[compact[0]], axis=0),
                        )
                        global_ids = []
                        for node, position in enumerate(grid.points):
                            if node in bound:
                                global_ids.append(bound[node])
                            else:
                                global_ids.append(len(out_points))
                                out_points.append(position.tolist())
                        quads.extend([[global_ids[n] for n in row] for row in cells])
                        quad_faces.extend([original_face] * len(cells))
                        face_diagnostics[str(original_face)] = {
                            "triangles": 0,
                            "quads": len(cells),
                            "structured": True,
                            "grid_shape": list(grid.shape),
                            "minimum_scaled_jacobian": grid.minimum_scaled_jacobian,
                        }
                        continue
                    except ValueError as exc:
                        self.plan.structured_reasons[original_face] = str(exc)
                boundary = {local[int(n)] for n in used if int(n) in boundary_nodes}
                xyz, new_tri, new_quad, diagnostic = convert_face_quads(
                    points[used],
                    compact,
                    uv,
                    complete.faces[original_face],
                    boundary,
                    target_size=request["face_sizes"].get(str(original_face), request["size"]),
                    mode=request["surface_mode"],
                    adaptive_front=request["surface_mode"] == "quad-only",
                )
                global_ids = used.tolist() + list(
                    range(len(out_points), len(out_points) + len(xyz) - len(used))
                )
                for local_index, node in enumerate(used):
                    out_points[node] = xyz[local_index].tolist()
                out_points.extend(xyz[len(used) :].tolist())
                out_triangles.extend([[global_ids[n] for n in row] for row in new_tri])
                out_faces.extend([original_face] * len(new_tri))
                quads.extend([[global_ids[n] for n in row] for row in new_quad])
                quad_faces.extend([original_face] * len(new_quad))
                face_diagnostics[str(original_face)] = {
                    "triangles": len(new_tri),
                    "quads": len(new_quad),
                    "diagnostic": diagnostic,
                    "structured": False,
                    "structured_reason": self.plan.structured_reasons.get(
                        original_face, "Structured meshing was not requested."
                    ),
                }
            points = np.asarray(out_points)
            triangles = out_triangles
            faces = out_faces
        arrays = dict(
            arrays,
            points=points,
            triangles=np.asarray(triangles, np.int64).reshape(-1, 3),
            face_ids=np.asarray(faces, np.int64),
            quads=np.asarray(quads, np.int64).reshape(-1, 4),
            quad_face_ids=np.asarray(quad_faces, np.int64),
        )
        if request.get("surface_mode", "tri-only") != "tri-only":
            self._validate_face_boundaries(arrays, "surface conversion")
        # Mapped grids, advancing fronts and interior contractions can retire
        # input nodes. Compact all families through the same index map.
        if self.plan.candidates or request.get("surface_mode") == "quad-only":
            active_mask = np.zeros(len(points), bool)
            for key in ("triangles", "quads", "tetrahedra", "boundary_edges"):
                active_mask[arrays[key].ravel()] = True
            active = np.flatnonzero(active_mask)
            remap = np.full(len(points), -1, np.int64)
            remap[active] = np.arange(len(active))
            arrays["points"] = points[active]
            for key in ("triangles", "quads", "tetrahedra", "boundary_edges"):
                arrays[key] = remap[arrays[key]]
        return arrays, face_diagnostics
