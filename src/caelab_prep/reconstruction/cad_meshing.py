"""CAD analysis meshes from a separately installed public Netgen/OCCT runtime.

This worker retains geometric face and volume region identities. Display
tessellation is never accepted as an analysis mesh. The subprocess boundary
also permits cancellation while OCCT or the mesher is executing native code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from copy import deepcopy
import json
from pathlib import Path
import re
import sys
import numpy as np


class CadMeshingError(RuntimeError):
    """A failed native operation tied to the exact input and original face IDs."""

    def __init__(self, diagnostics, *, worker_output=""):
        self.diagnostics = deepcopy(diagnostics)
        self.worker_output = worker_output
        faces = ", ".join(map(str, diagnostics["failed_face_ids"]))
        reasons = diagnostics.get("occt_reasons", [])
        if "SelfIntersectingWire" in reasons:
            cause = "OCCT detected an intersecting trimming-wire discretization."
        elif "OpenWire" in reasons:
            cause = "OCCT detected an open trimming wire."
        else:
            cause = "OCCT could not triangulate the CAD boundary for curvature sizing."
        super().__init__(
            f"CAD meshing stopped at original face ID {faces} (zero-based). {cause} "
            "Inspect the boundary curves in the source CAD before an explicit repair. "
            "No face was omitted and no geometry or tolerance was changed."
        )


def _triangulation_failure(error, topology):
    """Translate Netgen's current one-based face through the actual subshape map."""
    message = str(error)
    match = re.search(r"OCC-Triangulation could not be built for face ([1-9]\d*)\b", message)
    if match is None:
        return None
    native_face = int(match.group(1))
    if native_face > len(topology.face_map):
        return None  # Never guess an original face from an unfamiliar native error.
    status = re.search(r"\[occt_status=(\d+); occt_reasons=([A-Za-z|]+)\]", message)
    return {
        "schema_version": 1,
        "kind": "cad_triangulation_failed",
        "stage": "curvature_sizing",
        "native_face_id": native_face,
        "native_face_id_base": 1,
        "failed_face_ids": [int(topology.face_map[native_face - 1])],
        "face_id_base": 0,
        "face_count": topology.face_count,
        "selected_face_ids": [int(i) for i in topology.chosen],
        "occt_status": int(status.group(1)) if status else None,
        "occt_reasons": status.group(2).split("|") if status else [],
        "native_message": message,
        "geometry_changed": False,
        "tolerance_changed": False,
    }


def _failure_face_bounds(topology, face_ids):
    """Original CAD bounds can locate a face even without display triangles."""
    bounds = {}
    for face_id in face_ids:
        try:
            low, high = topology.complete.faces[face_id].bounding_box
            values = np.asarray([[point.x, point.y, point.z] for point in (low, high)], float)
            if np.isfinite(values).all() and np.all(values[0] <= values[1]) and np.any(values[0] < values[1]):
                bounds[str(face_id)] = values.tolist()
        except Exception:
            # A diagnostic failure must not replace the original native error.
            continue
    return bounds


@dataclass(frozen=True)
class CadMesh:
    points: np.ndarray
    triangles: np.ndarray
    face_ids: np.ndarray
    tetrahedra: np.ndarray
    body_ids: np.ndarray
    boundary_edges: np.ndarray
    report: dict
    quads: np.ndarray = field(default_factory=lambda: np.empty((0, 4), np.int64))
    quad_face_ids: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))
    boundary_edge_ids: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))
    triangle_thickness: np.ndarray = field(default_factory=lambda: np.empty(0, float))
    quad_thickness: np.ndarray = field(default_factory=lambda: np.empty(0, float))

    @property
    def dimension(self):
        return self.report["dimension"]

    def blocks(self):
        return (
            {"tetra": self.tetrahedra}
            if self.dimension == 3
            else {"triangle": self.triangles, "quad": self.quads}
        )


def _digest(path):
    from caelab_prep.reconstruction.cad_mesh_job import source_digest

    return source_digest(path)


def mesh_cad(
    path,
    *,
    size,
    dimension=2,
    grading=0.3,
    segments_per_edge=1,
    curvature_safety=2,
    wall_layers=0,
    face_sizes=None,
    threads=1,
    timeout=None,
    cancel=None,
    output=None,
    brep_unit="mm",
    face_ids=None,
    edge_seeds=None,
    surface_mode="tri-only",
    structured=True,
    thickness_field=None,
    locked_boundary=None,
):
    """Generate and audit every imported face, with no automatic entity cap."""
    from .cad_mesh_job import CadMeshJob, CadMeshRequest

    request = CadMeshRequest.create(
        path,
        size=size,
        dimension=dimension,
        grading=grading,
        segments_per_edge=segments_per_edge,
        curvature_safety=curvature_safety,
        wall_layers=wall_layers,
        face_sizes=face_sizes,
        threads=threads,
        timeout=timeout,
        brep_unit=brep_unit,
        face_ids=face_ids,
        edge_seeds=edge_seeds,
        surface_mode=surface_mode,
        structured=structured,
        thickness_field=thickness_field,
        locked_boundary=locked_boundary,
    )
    return CadMeshJob(request).run(cancel=cancel, output=output)


def _audit(mesh):
    p = mesh.points
    if p.ndim != 2 or p.shape[1] != 3 or not len(p) or not np.isfinite(p).all():
        raise RuntimeError("The mesher returned invalid coordinates.")
    for cells, arity, tags in (
        (mesh.triangles, 3, mesh.face_ids),
        (mesh.quads, 4, mesh.quad_face_ids),
        (mesh.tetrahedra, 4, mesh.body_ids),
    ):
        if (
            cells.ndim != 2
            or cells.shape[1] != arity
            or cells.dtype.kind not in "iu"
            or len(cells) != len(tags)
        ):
            raise RuntimeError("The mesher returned invalid topology or region coverage.")
        if len(cells) and (cells.min() < 0 or cells.max() >= len(p)):
            raise RuntimeError("The mesher returned an out-of-range node index.")
    if not len(mesh.triangles) + len(mesh.quads):
        raise RuntimeError("No analysis surface elements were generated.")
    if mesh.report.get("thickness_mapping") is not None:
        for values, cells in ((mesh.triangle_thickness, mesh.triangles), (mesh.quad_thickness, mesh.quads)):
            if (
                values.shape != (len(cells),)
                or np.isinf(values).any()
                or np.any(values[np.isfinite(values)] <= 0)
            ):
                raise RuntimeError("Invalid per-element CAD thickness field.")
            if mesh.report["thickness_mapping"]["adoptable"] and not np.isfinite(values).all():
                raise RuntimeError("An adoptable CAD thickness field must cover every element.")
    tri = p[np.vstack((mesh.triangles, mesh.quads[:, [0, 1, 2]], mesh.quads[:, [0, 2, 3]]))]
    areas = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
    if np.any(areas <= 0) or not np.isfinite(areas).all():
        raise RuntimeError("The mesher returned degenerate surface elements.")
    expected = set(mesh.report.get("selected_face_ids", range(mesh.report["face_count"])))
    actual = set(map(int, np.r_[mesh.face_ids, mesh.quad_face_ids]))
    if actual != expected:
        raise RuntimeError(
            f"Incomplete CAD face coverage: missing {sorted(expected - actual)}; unexpected {sorted(actual-expected)}."
        )
    if mesh.dimension == 3:
        if not len(mesh.tetrahedra):
            raise RuntimeError("No analysis volume elements were generated.")
        q = p[mesh.tetrahedra]
        volumes = (
            np.linalg.det(np.stack((q[:, 1] - q[:, 0], q[:, 2] - q[:, 0], q[:, 3] - q[:, 0]), axis=1)) / 6
        )
        if np.any(volumes <= 0) or not np.isfinite(volumes).all():
            raise RuntimeError("The mesher returned inverted or degenerate tetrahedra.")
        if set(map(int, mesh.body_ids)) != set(range(mesh.report["solid_count"])):
            raise RuntimeError("The mesher omitted or added a CAD body.")
        mesh.report["mesh_volume"] = float(volumes.sum())
    mesh.report["mesh_area"] = float(areas.sum())


def _worker(folder):
    # Running as a script preserves the separately installed Netgen interpreter.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import netgen
    from netgen.meshing import MeshingStep
    from caelab_prep.reconstruction.cad_mesh_pipeline import (
        CadTopology,
        CadSurfacePlan,
        CadSurfaceConverter,
        generate_native_mesh,
        read_netgen_mesh,
    )
    from caelab_prep.reconstruction.cad_feature_sizing import preserve_trimmed_features

    request = json.loads((folder / "request.json").read_text())
    checkpoint = request.pop("optimizer_checkpoint", None)
    pending = None
    if checkpoint is not None:
        from caelab_prep.reconstruction.native_volume_checkpoint import (
            VolumeOptimizerRecipe, load_volume_checkpoint, runtime_binding, save_volume_checkpoint,
        )

        if request["dimension"] != 3 or request["threads"] != 1 or checkpoint["action"] not in {"pause", "resume"}:
            raise ValueError("Exact CAD recovery supports the original single-threaded Tet optimization call.")
        provenance = {"operation": "cad-interior-ms3-v1", "source_sha256": _digest(request["path"]),
                      "original_source": checkpoint["original_source"],
                      "settings": {key: value for key, value in request.items() if key != "path"}}
        if checkpoint["action"] == "resume":
            pending = load_volume_checkpoint(checkpoint["file"], expected_recipe=VolumeOptimizerRecipe(),
                                             expected_phase="before_call", expected_provenance=provenance)
        else:
            # Check the chosen native runtime before starting an expensive CAD generation.
            runtime_binding()
    topology = CadTopology(request)
    plan = CadSurfacePlan(request, topology)
    parameters = dict(
        maxh=request["size"],
        grading=request["grading"],
        segmentsperedge=request["segmentsperedge"],
        curvaturesafety=request["curvaturesafety"],
        facethreads=request["threads"],
        nthreads=request["threads"],
    )
    if request["dimension"] == 2:
        parameters["perfstepsend"] = MeshingStep.MESHSURFACE
    try:
        feature_sizing = preserve_trimmed_features(topology, request["size"])
        # Structured planning may itself call Netgen for boundary interval sizes.
        plan.apply()
        wall_sizing = None
        if request.get("wall_layers", 0):
            from caelab_prep.reconstruction.cad_wall_sizing import apply_wall_sizes

            wall_sizing = apply_wall_sizes(topology, request["size"], request["wall_layers"], request["face_sizes"])
        generated = pending.mesh if pending is not None else generate_native_mesh(topology.geometry, parameters)
    except Exception as exc:
        failure = _triangulation_failure(exc, topology)
        if failure is not None:
            failure["source_sha256"] = _digest(request["path"])
            failure["failed_face_bounds"] = _failure_face_bounds(topology, failure["failed_face_ids"])
            failure["coordinate_unit"] = request["coordinate_unit"]
            (folder / "failure.json").write_text(json.dumps(failure, indent=2), encoding="utf8")
        raise
    reference, uv_rows = read_netgen_mesh(generated, topology)
    volume_optimization = None
    if request["dimension"] == 3:
        from caelab_prep.reconstruction.cad_volume_quality import _metrics, improve_volume_mesh

        if checkpoint is not None and checkpoint["action"] == "pause":
            if any(body["below_threshold"] for body in _metrics(reference).values()):
                save_volume_checkpoint(checkpoint["file"], generated, provenance=provenance)
                return

        reference, uv_rows, volume_optimization = improve_volume_mesh(
            generated, topology, reference, uv_rows, parameters, pending=pending)
        if pending is not None:
            volume_optimization["resumed_call_id"] = pending.call_id
    arrays, face_diagnostics = CadSurfaceConverter(topology, plan).convert(reference, uv_rows)
    thickness_report = None
    if request.get("thickness_field") is not None:
        from caelab_prep.reconstruction.cad_thickness import map_mesh_thickness

        values, thickness_report = map_mesh_thickness(
            topology.complete,
            request["thickness_field"],
            arrays["points"],
            arrays["triangles"],
            arrays["face_ids"],
            arrays["quads"],
            arrays["quad_face_ids"],
            reference["points"],
            reference["triangles"],
            reference["face_ids"],
            uv_rows,
        )
        arrays.update(triangle_thickness=values["triangle"], quad_thickness=values["quad"])
    report = {
        "schema_version": 1,
        "dimension": request["dimension"],
        "face_count": topology.face_count,
        "solid_count": topology.solid_count,
        "netgen_version": netgen.config.version,
        "parameters": parameters,
        "face_sizes": request["face_sizes"],
        "cad_face_areas": [float(face.mass) for face in topology.complete.faces],
        "cad_face_bodies": topology.cad_face_bodies,
        "cad_bodies": topology.cad_bodies,
        "cad_body_volumes": [float(solid.mass) for solid in topology.geometry.solids],
        "native_tetra_to_positive_determinant": [0, 2, 1, 3],
        "display_only": False,
        "selected_face_ids": topology.chosen,
        "edge_count": len(topology.complete.edges),
        "edge_seeds": request.get("edge_seeds", {}),
        "effective_edge_seeds": plan.effective_seeds,
        "edge_seed_backends": plan.seed_backends,
        "structured_requested": request.get("structured", True),
        "preserved_edge_partitions": {
            str(edge): values.tolist() for edge, values in plan.locked_partitions.items()
        },
        "surface_mode": request.get("surface_mode", "tri-only"),
        "face_diagnostics": face_diagnostics,
        "feature_boundary_sizing": feature_sizing,
        "wall_sizing": wall_sizing,
        "volume_optimization": volume_optimization,
        "thickness_mapping": thickness_report,
        "remaining_triangle_count": len(arrays["triangles"]),
    }
    report["parameters"].pop("perfstepsend", None)
    result = CadMesh(**arrays, report=report)
    _audit(result)
    np.savez_compressed(folder / "mesh.npz", **arrays)
    (folder / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--worker":
        raise SystemExit("This module is an isolated CAD mesh worker.")
    _worker(Path(sys.argv[2]))
