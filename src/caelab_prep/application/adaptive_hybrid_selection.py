"""Select audited single-solid hybrid mesh packages without a GUI or solver session."""
from __future__ import annotations

from dataclasses import asdict, replace
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Sequence
from uuid import uuid4

from ..adapters.gmsh_backend import GmshBackendError, cad_coordinate_length_unit
from ..cae_core.errors import PrepError
from .generated_mesh_adoption import _reopen_with_quality
from .hybrid_hex_core import HybridHexCoreCandidate
from .hybrid_meshing_strategies import (
    CartesianHybridStrategy, HxtHybridStrategy, HybridMeshingRequest, HybridMeshingStrategy,
)
from .mesh_candidates import _sha


def _owned_report(report_path, work):
    path = Path(report_path).absolute()
    if (path.parent.parent != work or path.name != "report.json" or path != path.resolve()
            or not path.is_file() or not all(p.is_file() and not p.is_symlink() and p.stat().st_nlink == 1
                                             for p in path.parent.iterdir())):
        raise PrepError("invalid_candidate", "A strategy must return its own complete local package.")
    return path


def _review(path, source, digest, unit, request):
    candidate, measured = _reopen_with_quality(path, reference_cad=source)
    if not isinstance(candidate, HybridHexCoreCandidate):
        raise PrepError("invalid_candidate", "A strategy must produce a single-solid hybrid package.")
    assets = {asset.kind: asset for asset in candidate.native.assets}
    if assets["source"].sha256 != digest:
        raise PrepError("candidate_changed", "The candidate snapshot differs from the input CAD.")
    if candidate.native.length_unit != unit:
        raise PrepError("unit_mismatch", "The mesh coordinate unit differs from the input CAD.")
    settings = json.loads(Path(assets["request"].path).read_text(encoding="utf8"))
    if "mesh_size" in settings:
        sizes_match = settings["mesh_size"] == request.surface_size
    else:
        sizes_match = settings.get("core_size") == request.core_size and settings.get("boundary_size") == request.surface_size
    if not sizes_match or (request.safety_margin > 0 and settings.get("safety_margin") != request.safety_margin):
        raise PrepError("hybrid_quality", "The saved generation sizes or clearance differ from the request.")
    if not isinstance(candidate.core_audit, dict) or not isinstance(candidate.quality, dict):
        raise PrepError("invalid_candidate", "A hybrid package requires element quality and core audit records.")

    solids = {family: measured["by_type"][family] for family in ("tet4", "pyramid5", "hex8")
              if family in measured["by_type"]}
    mesh_volume = sum(cell["measure"] for cell in solids.values())
    cad_volume = measured["reference_volume"]
    if (not math.isfinite(cad_volume) or cad_volume <= 0
            or not math.isclose(candidate.cad_volume, cad_volume, rel_tol=1e-9)
            or not math.isclose(candidate.mesh_volume, mesh_volume, rel_tol=1e-9)
            or abs(mesh_volume - cad_volume) / cad_volume > request.relative_volume_tolerance):
        raise PrepError("hybrid_quality", "The independently measured volume fails the requested CAD tolerance.")
    if set(candidate.quality) != set(solids):
        raise PrepError("invalid_candidate", "Reported element families differ from the mesh.")
    metrics = {"volume": "measure", "minimum_scaled_jacobian": "min_scaled_jacobian",
               "minimum_sdk_scaled_jacobian": "min_sdk_scaled_jacobian", "minimum_sicn": "min_sicn",
               "minimum_determinant": "min_det_jacobian", "max_edge_aspect_ratio": "max_edge_aspect_ratio",
               "max_face_skewness": "max_face_skewness", "min_dihedral_degrees": "min_dihedral_degrees"}
    for name, cell in solids.items():
        stored = candidate.quality[name]
        if (type(stored["count"]) is not int or stored["count"] != cell["count"]
                or any(type(stored[key]) not in (int, float) or not math.isclose(
                    stored[key], cell[actual], rel_tol=1e-7, abs_tol=1e-12) for key, actual in metrics.items())):
            raise PrepError("invalid_candidate", "Reported quality differs from the reopened mesh.")
    worst = min(c["min_scaled_jacobian"] for c in solids.values())
    if worst < request.min_scaled_jacobian or ("tet4" in solids and solids["tet4"]["min_sicn"] < request.min_tet_sicn):
        raise PrepError("hybrid_quality", "The reopened mesh fails the caller's element quality floors.")
    if "hex8" not in solids and not request.allow_tet_fallback:
        raise PrepError("hybrid_quality", "The request requires Hex8 cells.")
    return candidate, solids.get("hex8", {}).get("measure", 0.) / mesh_volume, worst


def _publish(winner, output, selection, source, check_active):
    staged = winner.report_path.parent
    final = output / staged.name
    if final.exists() or final.is_symlink():
        final = output / f"{staged.name}-{uuid4()}"
    report = json.loads(winner.report_path.read_text(encoding="utf8"))
    previous_sources = report.get("selection_source_paths", [])
    report["selection_source_paths"] = list(dict.fromkeys([*previous_sources, str(source)]))
    if report.get("source_original_path") is None:
        report["source_original_path"] = str(source)
    report["core_audit"]["method_selection"] = selection
    winner.report_path.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf8")
    report_digest = _sha(winner.report_path)
    assets = tuple(replace(a, path=str(final / Path(a.path).name),
                           sha256=report_digest if a.kind == "report" else a.sha256) for a in winner.native.assets)
    published = replace(winner, native=replace(winner.native, assets=assets),
                        mesh_path=final / winner.mesh_path.name, report_path=final / winner.report_path.name,
                        core_audit=report["core_audit"])
    check_active()
    staged.rename(final)
    return published


class HybridMeshPortfolio:
    """Compare eligible primary strategies, then try recovery strategies if none qualify."""

    def __init__(self, primary: Sequence[HybridMeshingStrategy] = (CartesianHybridStrategy(), HxtHybridStrategy()),
                 recovery: Sequence[HybridMeshingStrategy] = (CartesianHybridStrategy(thin_wall_retry=True),)):
        self.primary, self.recovery = tuple(primary), tuple(recovery)
        names = [s.name for s in (*self.primary, *self.recovery)]
        if not names or any(not isinstance(n, str) or not n.strip() for n in names) or len(set(names)) != len(names):
            raise ValueError("A portfolio requires uniquely named strategies.")

    def generate(self, source, output_dir, request: HybridMeshingRequest, *, cancel_event=None) -> HybridHexCoreCandidate:
        source, output = Path(source).expanduser().resolve(), Path(output_dir).expanduser().resolve()
        if not source.is_file() or source.suffix.lower() not in {".step", ".stp", ".brep", ".brp"}:
            raise PrepError("invalid_hybrid_source", "Choose a readable STEP or BREP solid.")
        unit = cad_coordinate_length_unit(source, request.length_unit)
        attempts = []
        deadline = monotonic() + request.timeout
        reserve = min(3., .08 * request.timeout)

        def check_active():
            if cancel_event is not None and cancel_event.is_set():
                raise PrepError("cancelled", "Hybrid meshing was cancelled.")
            if monotonic() >= deadline:
                raise PrepError("mesh_timeout", "Hybrid method comparison exceeded its time limit.", {"attempts": attempts})

        check_active()
        digest = _sha(source)
        output.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".hybrid-selection-", dir=output) as folder:
            best = None
            for phase in (self.primary, self.recovery):
                methods = [method for method in phase if method.supports(request)]
                for index, method in enumerate(methods):
                    check_active()
                    remaining = deadline - monotonic() - reserve
                    row = {"method": method.name}
                    attempts.append(row)
                    if remaining <= 0:
                        row["status"] = "time_budget_exhausted"
                        break
                    directory = Path(folder) / str(len(attempts))
                    directory.mkdir()
                    start = monotonic()
                    try:
                        path = method.generate(source, directory, request, timeout=remaining / (len(methods) - index),
                                               cancel_event=cancel_event)
                        check_active()
                        result, fraction, worst = _review(_owned_report(path, directory), source, digest, unit, request)
                        check_active()
                        score = (fraction, worst, start - monotonic())
                        row.update(status="mixed" if fraction else "all_tet", hex_volume_fraction=fraction,
                                   minimum_scaled_jacobian=worst, elements=len(result.native.elements))
                        if best is None or score > best[0]:
                            best = score, method.name, result
                    except (PrepError, GmshBackendError) as error:
                        if (error.code in {"cancelled", "candidate_changed", "unit_mismatch", "invalid_hybrid_request",
                                           "invalid_hybrid_source", "invalid_cad_ownership", "single_solid_required"}
                                or "one closed occ solid" in str(error).lower()):
                            raise
                        row.update(status="rejected", reason=str(error))
                    except (KeyError, TypeError, ValueError, OverflowError, OSError) as error:
                        row.update(status="rejected", reason=f"Invalid strategy result: {error}")
                    finally:
                        row["seconds"] = round(monotonic() - start, 4)
                if best is not None:
                    break
            check_active()
            if _sha(source) != digest:
                raise PrepError("candidate_changed", "The source CAD changed during method comparison.")
            if best is None:
                reasons = " | ".join(f"{r['method']}: {r.get('reason', r['status'])}" for r in attempts)
                raise PrepError("hybrid_methods_exhausted", reasons or "No strategy supports this request.", {"attempts": attempts})
            _, selected, winner = best
            selection = dict(selected=selected, rule="maximum_hex_volume_fraction_then_minimum_scaled_jacobian",
                             attempts=attempts, fixed_cartesian_margin=request.safety_margin,
                             requested=dict(asdict(request), boundary_size=request.surface_size))
            return _publish(winner, output, selection, source, check_active)


def generate_adaptive_hybrid_hex(source, output_dir, *, length_unit, core_size,
                                 boundary_size=None, safety_margin=0., min_scaled_jacobian=.025,
                                 min_tet_sicn=.08, relative_volume_tolerance=.03,
                                 allow_tet_fallback=False, timeout=120., cancel_event=None):
    """Generate a candidate using the desktop application's default portfolio."""
    request = HybridMeshingRequest(length_unit=length_unit, core_size=core_size, boundary_size=boundary_size,
        safety_margin=safety_margin, min_scaled_jacobian=min_scaled_jacobian, min_tet_sicn=min_tet_sicn,
        relative_volume_tolerance=relative_volume_tolerance, allow_tet_fallback=allow_tet_fallback, timeout=timeout)
    return HybridMeshPortfolio().generate(source, output_dir, request, cancel_event=cancel_event)
