"""Select an audited single-solid hybrid from independent CAD meshing methods."""
from dataclasses import replace
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from ..adapters.gmsh_backend import GmshBackendError
from ..cae_core.errors import PrepError
from .hybrid_hex_core import generate_hybrid_hex_core
from .mesh_candidates import _sha


def generate_adaptive_hybrid_hex(source, output_dir, *, length_unit, core_size,
                                 boundary_size=None, safety_margin=0., min_scaled_jacobian=.025,
                                 min_tet_sicn=.08, relative_volume_tolerance=.03,
                                 allow_tet_fallback=False, timeout=120., cancel_event=None):
    """Compare accepted Hex volume fractions at the requested quality floors.

    A positive Cartesian clearance pins that method. Fixed triangulations
    and assembly interfaces have separate product entry points. Working
    candidates remain private until the selected package has been reopened.
    """
    from .field_hex import generate_field_hex_candidate
    from .generated_mesh_adoption import read_generated_solid_candidate

    source, output = Path(source).expanduser().resolve(), Path(output_dir).expanduser().resolve()
    if not source.is_file() or source.suffix.lower() not in {".step", ".stp", ".brep", ".brp"}:
        raise PrepError("invalid_hybrid_source", "Choose a readable STEP or BREP solid.")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise PrepError("invalid_hybrid_request", "The method comparison needs a positive time limit.")
    digest = _sha(source)
    deadline = monotonic() + timeout
    options = dict(length_unit=length_unit, min_scaled_jacobian=min_scaled_jacobian,
                   min_tet_sicn=min_tet_sicn, relative_volume_tolerance=relative_volume_tolerance,
                   cancel_event=cancel_event)
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".hybrid-selection-", dir=output) as folder:
        work = Path(folder)
        methods = [("cartesian", generate_hybrid_hex_core,
                    dict(core_size=core_size, boundary_size=boundary_size, safety_margin=safety_margin,
                         adaptive_core=True, allow_tet_fallback=allow_tet_fallback))]
        if safety_margin == 0:
            methods.append(("hxt", generate_field_hex_candidate,
                            dict(mesh_size=boundary_size if boundary_size is not None else core_size)))
        attempts, best = [], None

        def check_active():
            if cancel_event is not None and cancel_event.is_set():
                raise PrepError("cancelled", "Hybrid meshing was cancelled.")
            if monotonic() >= deadline:
                raise PrepError("mesh_timeout", "Hybrid method comparison exceeded its time limit.",
                                {"attempts": attempts})

        # Leave time for the independent package review and final source check.
        reserve = min(3., .08 * timeout)
        for index, (name, generate, settings) in enumerate(methods):
            if cancel_event is not None and cancel_event.is_set():
                raise PrepError("cancelled", "Hybrid meshing was cancelled.")
            remaining = deadline - monotonic() - reserve
            if remaining <= 0:
                attempts.append(dict(method=name, status="time_budget_exhausted"))
                break
            start = monotonic()
            row = dict(method=name)
            attempts.append(row)
            try:
                result = generate(source, work, timeout=remaining / (len(methods) - index),
                                  **options, **settings)
                # Both methods must be able to reconstruct every standard cell
                # and every CAD owner through the normal saved-package reader.
                check_active()
                result = read_generated_solid_candidate(result.report_path)
                check_active()
                candidate_source = next((asset for asset in result.native.assets if asset.kind == "source"), None)
                if candidate_source is None or candidate_source.sha256 != digest:
                    raise PrepError("candidate_changed", "The candidate snapshot differs from the input CAD.")
                hex_volume = result.quality.get("hex8", {}).get("volume", 0.)
                fraction = float(hex_volume) / result.mesh_volume
                worst = min(cell["minimum_scaled_jacobian"] for cell in result.quality.values())
                score = (fraction, worst, start - monotonic())
                row.update(status="mixed" if hex_volume else "all_tet", hex_volume_fraction=fraction,
                           minimum_scaled_jacobian=worst, elements=len(result.native.elements))
                if best is None or score > best[0]:
                    best = score, name, result
            except (PrepError, GmshBackendError) as error:
                if (error.code in {"cancelled", "candidate_changed", "unit_mismatch",
                                   "invalid_hybrid_request", "invalid_hybrid_source",
                                   "invalid_cad_ownership", "single_solid_required"}
                        or "one closed occ solid" in str(error).lower()):
                    raise
                row.update(status="rejected", reason=str(error))
            finally:
                row["seconds"] = round(monotonic() - start, 4)
            if name == "hxt" and best is None:
                # Preserve both original candidate budgets. Use only their remaining
                # time for a fresh CAD surface and intermediate interior lattice.
                methods.append(("thin_wall", generate_hybrid_hex_core,
                                dict(core_size=core_size, boundary_size=boundary_size,
                                     adaptive_core=True, thin_wall_retry=True, allow_tet_fallback=False)))
        if cancel_event is not None and cancel_event.is_set():
            raise PrepError("cancelled", "Hybrid meshing was cancelled.")
        check_active()
        if _sha(source) != digest:
            raise PrepError("candidate_changed", "The source CAD changed during method comparison.")
        if best is None:
            reasons = " | ".join(f"{row['method']}: {row.get('reason', row['status'])}" for row in attempts)
            raise PrepError("hybrid_methods_exhausted", reasons, {"attempts": attempts})
        _, selected, winner = best
        report_path = winner.report_path
        report = json.loads(report_path.read_text(encoding="utf8"))
        report["core_audit"]["method_selection"] = dict(
            selected=selected, rule="maximum_hex_volume_fraction_then_minimum_scaled_jacobian",
            attempts=attempts, fixed_cartesian_margin=safety_margin,
            requested=dict(core_size=core_size, boundary_size=boundary_size if boundary_size is not None else core_size,
                           safety_margin=safety_margin, allow_tet_fallback=allow_tet_fallback,
                           timeout=timeout, length_unit=length_unit, min_scaled_jacobian=min_scaled_jacobian,
                           min_tet_sicn=min_tet_sicn, relative_volume_tolerance=relative_volume_tolerance))
        report_path.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf8")
        staged = report_path.parent
        final = output / staged.name
        # The full saved-package reader just verified the winner. Only its
        # report has changed, and all package assets move together by rename.
        report_digest = _sha(report_path)
        assets = tuple(replace(asset, path=str(final / Path(asset.path).name),
                               sha256=report_digest if asset.kind == "report" else asset.sha256)
                       for asset in winner.native.assets)
        candidate = replace(winner, native=replace(winner.native, assets=assets),
                            mesh_path=final / winner.mesh_path.name, report_path=final / report_path.name,
                            core_audit=report["core_audit"])
        check_active()
        staged.rename(final)
        return candidate
