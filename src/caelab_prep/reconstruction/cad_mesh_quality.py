"""Surface and volume inspection summaries for generated CAD meshes.

Use the application's existing geometry metrics and inspection bands. These
bands guide cleanup; they are not an adoption rule or an analysis guarantee.
"""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np

from .meshing_process import check_cancelled
from .quality import SURFACE_LIMITS, metric_bands, tri_metrics, quad_metrics


@dataclass(frozen=True)
class SurfaceQualitySummary:
    family: str
    count: int
    band_counts: tuple[int, ...]
    invalid_count: int
    nonpositive_count: int
    minimum_angle: float | None
    minimum_corner_jacobian_ratio: float | None
    face_ids: tuple[int, ...]

    @property
    def warning_count(self):
        return sum(self.band_counts[3:])


@dataclass(frozen=True)
class TetraQualitySummary:
    count: int
    below_threshold: int
    minimum_quality: float
    body_ids: tuple[int, ...]
    threshold: float = .2


@dataclass(frozen=True)
class CadMeshQualitySummary:
    families: tuple[SurfaceQualitySummary, ...]
    volume_boundary: bool = False
    tetrahedra: TetraQualitySummary | None = None

    @property
    def warning_count(self):
        return sum(family.warning_count for family in self.families)

    @property
    def failure_count(self):
        return sum(family.band_counts[5] for family in self.families)

    @property
    def face_ids(self):
        return tuple(sorted({face for family in self.families for face in family.face_ids}))

    def text(self, *, max_faces=16):
        count = sum(family.count for family in self.families)
        scope = "Boundary surface" if self.volume_boundary else "Surface"
        title = f"QUALITY WARNING — {scope}: {self.warning_count:,}/{count:,} elements need inspection." if self.warning_count else (
            f"{scope} quality: 0/{count:,} elements in Warn/Poor/Fail bands.")
        lines = [title]
        for family in self.families:
            warn, poor, fail = family.band_counts[3:]
            angle = "undefined" if family.minimum_angle is None else f"{family.minimum_angle:.6g}°"
            line = (f"{family.family}: Warn {warn:,} · Poor {poor:,} · Fail {fail:,}; "
                    f"minimum angle {angle}; zero edge/nonpositive Jacobian {family.nonpositive_count:,}; "
                    f"undefined metric {family.invalid_count:,}.")
            if family.family == "Quads":
                ratio = family.minimum_corner_jacobian_ratio
                line += f" Minimum corner Jacobian ratio: {ratio:.6g}." if ratio is not None else " Corner Jacobian ratio is undefined."
            lines.append(line)
        if self.warning_count:
            faces = self.face_ids
            visible = faces if max_faces is None else faces[:max_faces]
            face_text = ", ".join(map(str, visible))
            if max_faces is not None and len(faces) > max_faces:
                face_text += f" … (+{len(faces) - max_faces}; full list in tooltip)"
            lines.append("Affected CAD face IDs (zero-based): " + face_text + ".")
            lines.append(
                "Refine the listed boundary faces with Local face sizes and regenerate. Review thin features and edge seeds if poor elements remain."
                if self.volume_boundary else
                "Try Tri-Only or Quad-Dom, or refine the listed faces with Local face sizes and regenerate. Review thin features and edge seeds if poor elements remain.")
        tetrahedra = self.tetrahedra
        if tetrahedra is not None:
            prefix = "TET QUALITY WARNING" if tetrahedra.below_threshold else "Tetrahedron quality"
            lines.append(f"{prefix} — {tetrahedra.below_threshold:,}/{tetrahedra.count:,} tetrahedra below {tetrahedra.threshold:g}. "
                         f"Minimum normalized height/longest edge: {tetrahedra.minimum_quality:.6g}.")
            if tetrahedra.below_threshold:
                bodies = tetrahedra.body_ids
                visible = bodies if max_faces is None else bodies[:max_faces]
                body_text = ", ".join(map(str, visible))
                if max_faces is not None and len(bodies) > max_faces:
                    body_text += f" … (+{len(bodies) - max_faces}; full list in tooltip)"
                lines.append("Affected CAD body IDs (zero-based): " + body_text + ". Review thin features and the volume mesh before analysis.")
        lines.append("These inspection bands and markers are not solver acceptance limits." + (
            " Corner Jacobian ratio is not scaled Jacobian." if any(family.family == "Quads" for family in self.families) else "") + (
            " Interior tetrahedron quality is not assessed here." if self.volume_boundary and tetrahedra is None else "") + (
            " Normalized height/longest edge is not scaled Jacobian." if tetrahedra is not None else ""))
        return "\n".join(lines)


def inspect_cad_surface_quality(mesh, *, cancel=None, chunk_size=4096):
    """Evaluate in bounded batches in a worker; retain original CAD face IDs."""
    if not isinstance(chunk_size, int) or chunk_size < 1:
        raise ValueError("Quality inspection chunk size must be positive")
    check_cancelled(cancel)
    families = []
    for name, cells, face_ids, metric_function, angle_suffix in (
        ("Triangles", mesh.triangles, mesh.face_ids, tri_metrics, "t"),
        ("Quads", mesh.quads, mesh.quad_face_ids, quad_metrics, "q"),
    ):
        if not len(cells):
            continue
        band_counts = np.zeros(6, np.int64)
        invalid_count = nonpositive_count = 0
        angle_values, jac_values, affected = [], [], set()
        for offset in range(0, len(cells), chunk_size):
            check_cancelled(cancel)
            coordinates = mesh.points[cells[offset:offset + chunk_size]]
            with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
                metrics = metric_function(coordinates)
            bands = np.zeros(len(coordinates), np.int8)
            invalid = ~np.isfinite(coordinates).all(axis=(1, 2))
            for key, values in metrics.items():
                criterion = f"min_ang_{angle_suffix}" if key == "min_angle" else (
                    f"max_ang_{angle_suffix}" if key == "max_angle" else key)
                if criterion not in SURFACE_LIMITS:
                    continue
                invalid |= ~np.isfinite(values)
                thresholds, direction = SURFACE_LIMITS[criterion]
                bands = np.maximum(bands, metric_bands(values, thresholds, direction))
            nonpositive = (metrics["min_edge"] <= 0) | (metrics["jac_corner"] <= 0)
            bands[invalid | nonpositive] = 5
            band_counts += np.bincount(bands, minlength=6)
            invalid_count += int(np.count_nonzero(invalid))
            nonpositive_count += int(np.count_nonzero(nonpositive))
            affected.update(map(int, face_ids[offset:offset + chunk_size][bands >= 3]))
            for key, output in (("min_angle", angle_values), ("jac_corner", jac_values)):
                values = metrics[key]
                finite = values[np.isfinite(values)]
                if len(finite):
                    output.append(float(finite.min()))
        families.append(SurfaceQualitySummary(name, len(cells), tuple(map(int, band_counts)),
            invalid_count, nonpositive_count, min(angle_values) if angle_values else None,
            min(jac_values) if jac_values else None, tuple(sorted(affected))))
    check_cancelled(cancel)
    tetrahedra = None
    if len(mesh.tetrahedra):
        from .native.tetra import quality_values

        minimum = float("inf")
        below = 0
        bodies = set()
        for offset in range(0, len(mesh.tetrahedra), chunk_size):
            check_cancelled(cancel)
            values = quality_values(mesh.points, mesh.tetrahedra[offset:offset + chunk_size])
            poor = values < .2
            minimum = min(minimum, float(values.min()))
            below += int(np.count_nonzero(poor))
            bodies.update(map(int, mesh.body_ids[offset:offset + chunk_size][poor]))
        tetrahedra = TetraQualitySummary(len(mesh.tetrahedra), below, minimum, tuple(sorted(bodies)))
    check_cancelled(cancel)
    return CadMeshQualitySummary(tuple(families), volume_boundary=mesh.dimension == 3, tetrahedra=tetrahedra)
