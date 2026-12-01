"""Directional calibration from stated constituent data and measured curves.

Constituent values and specimen profiles are explicit inputs. This module does
not contain a vendor material database or an inferred specimen lookup table.
"""

from dataclasses import dataclass, field, replace
import numpy as np
from scipy.optimize import least_squares, minimize_scalar, brentq
from .curves import StressStrain, HardeningCurve, check_elastic_line
from .mechanics import Orthotropy, HillYield
from .micromechanics import (
    volume_fraction,
    unidirectional,
    oriented_stiffness,
    directional_modulus,
    laminate_modulus,
    constants_from_stiffness,
)
from .tensors import validate_orientation, principal_axes

MATRICES = (
    "PA66",
    "PA6",
    "PP",
    "PBT",
    "PPS",
    "POM",
    "PC",
    "PPA",
    "PET",
    "PA12",
    "PA46",
    "PEEK",
)
WEIGHT_PERCENT = (10, 15, 20, 25, 30, 35, 40, 50)


def _reference_reasons(request):
    reasons = []
    if request.profile:
        reasons.append("Specimen profile is user-supplied; no vendor specimen lookup was used.")
    elif request.failure_reference_spectrum is None:
        reasons.append(
            "Alignment cap and failure-reference orientation use the fitted state; no specimen profile was supplied."
        )
    else:
        reasons.append("Alignment cap uses the fitted state; no specimen profile was supplied.")
    if request.failure_reference_spectrum is not None:
        reasons.append(
            "Failure conversion uses a separately supplied principal orientation spectrum; the elastic fit and mapped orientations are unchanged."
        )
    return reasons


@dataclass(frozen=True)
class CalibrationRequest:
    name: str
    matrix_name: str
    fibre_kind: str
    weight_fraction: float
    moisture: str
    temperature_c: float
    specimen: str
    strain_method: str
    curves: dict[int, StressStrain]
    matrix: Orthotropy
    reinforcement: Orthotropy
    constituent_source: str
    profile: tuple = ()  # fractions and global orientation matrices
    profile_source: str = ""
    reference_modulus: float | None = None
    reference_source: str = ""
    recycled: bool = False
    curve_source: str = "measured"
    fit_matrix_modulus: bool = False
    thickness_alignment: float = 0.03
    offaxis_yield_factor: float = 1.0
    # Optional independently sourced reference state for total-to-plastic
    # failure-strain conversion. The ordered principal values do not replace
    # the specimen layers used by the elastic fit, its cap, or mapped tensors.
    failure_reference_spectrum: tuple[float, float, float] | None = None
    failure_reference_source: str = ""

    def _failure_reference_values(self):
        if not isinstance(self.failure_reference_source, str):
            raise ValueError("Failure reference source must be text")
        if self.failure_reference_spectrum is None:
            if self.failure_reference_source.strip():
                raise ValueError("A failure reference source needs its orientation spectrum")
            return None
        values = np.asarray(self.failure_reference_spectrum, dtype=float)
        if (values.shape != (3,) or not np.isfinite(values).all()
                or np.any(values < 0) or np.any(np.diff(values) > 0)
                or not np.isclose(values.sum(), 1., rtol=0., atol=1e-10)):
            raise ValueError(
                "Failure reference needs three descending, nonnegative, finite principal values summing to one"
            )
        if not self.failure_reference_source.strip():
            raise ValueError("An explicit failure reference needs its source")
        return values.copy()

    def validate(self):
        self._failure_reference_values()
        if not self.name.strip():
            raise ValueError("material name is required")
        if self.matrix_name not in MATRICES:
            raise ValueError("select one of the supported matrix families")
        if self.fibre_kind not in ("glass", "carbon"):
            raise ValueError(
                "short glass or short carbon fibre is required; long fibre is not modeled"
            )
        if not 0.1 <= self.weight_fraction <= 0.5:
            raise ValueError("fibre weight fraction must be between 10 and 50 percent")
        if self.moisture not in ("dry", "conditioned"):
            raise ValueError("moisture state must be explicitly selected")
        if self.temperature_c is None or not np.isfinite(self.temperature_c):
            raise ValueError("test temperature is required")
        if self.specimen not in ("plate", "dogbone"):
            raise ValueError("specimen must be plate or dogbone")
        if self.strain_method not in ("extensometer", "crosshead", "unknown"):
            raise ValueError("strain measurement must be stated")
        if set(self.curves) not in ({0}, {0, 90}, {0, 45, 90}):
            raise ValueError(
                "curve sets are 0, 0/90 or 0/45/90; the 0-degree curve is required"
            )
        if self.curve_source not in ("measured", "datasheet"):
            raise ValueError("curve source must be measured or datasheet")
        if not self.constituent_source.strip():
            raise ValueError("constituent property provenance is required")
        if self.reference_modulus is not None and (
            not np.isfinite(self.reference_modulus)
            or self.reference_modulus <= 0
            or not self.reference_source.strip()
        ):
            raise ValueError("reference modulus must be positive and have a source")
        if not 0 < self.thickness_alignment < 1 / 3:
            raise ValueError("thickness alignment must lie in (0,1/3)")
        if not 0 < self.offaxis_yield_factor <= 1:
            raise ValueError("predicted off-axis yield factor must lie in (0,1]")
        if self.fit_matrix_modulus and len(self.curves) != 3:
            raise ValueError(
                "fitting the matrix modulus needs all three directional curves"
            )
        if len(self.curves) == 1 and not self.profile:
            raise ValueError(
                "one-curve calibration requires an explicit specimen orientation profile"
            )
        if self.profile:
            weights = np.array([w for w, _ in self.profile])
            if (
                np.any(weights <= 0)
                or not np.isclose(weights.sum(), 1)
                or not self.profile_source.strip()
            ):
                raise ValueError(
                    "specimen profile needs positive fractions summing to one and a source"
                )
            if not all(
                validate_orientation(np.asarray(a)[None])[0][0] for _, a in self.profile
            ):
                raise ValueError("specimen profile has an invalid orientation tensor")


@dataclass(frozen=True)
class FitCandidate:
    model: str
    alignment: float | None
    aspect_ratio: float
    shear_factor: float
    matrix_modulus: float
    core_fraction: float
    predicted: dict[int, float]
    worst_relative_error: float
    plausible: bool


@dataclass(frozen=True)
class CalibratedMaterial:
    request: CalibrationRequest
    candidate: FitCandidate
    candidates: tuple[FitCandidate, ...]
    ud_stiffness: np.ndarray
    master: HardeningCurve
    measured: dict[int, StressStrain]
    moduli: dict[int, float]
    yield_ratios: dict[int, float]
    confidence: str
    reasons: tuple[str, ...]
    machine_compliance: float
    density: float
    alignment_cap: float
    specimen_anisotropy: float

    def with_failure_reference(self, spectrum=None, *, source=""):
        """Change only the explicit failure reference, retaining the fitted law.

        Passing no spectrum restores the existing specimen-profile/fitted-state
        convention. This operation performs no fitting or orientation mapping.
        """
        request = replace(self.request,
                          failure_reference_spectrum=None if spectrum is None else tuple(spectrum),
                          failure_reference_source=source)
        request._failure_reference_values()
        previous = _reference_reasons(self.request)
        reasons = tuple(r for r in self.reasons if r not in previous)
        return replace(self, request=request,
                       reasons=reasons + tuple(_reference_reasons(request)))

    def predicted_curve(self, angle):
        if angle not in (0, 45, 90):
            raise ValueError("direction must be 0,45 or 90 degrees")
        return self.master.directional_curve(
            self.candidate.predicted[angle], self.yield_ratios[angle]
        )

    def directional_hardening(self):
        """Return an optional law from three supplied curves, never predictions."""
        if set(self.measured) != {0, 45, 90}:
            return None
        from .directional_hardening import DirectionalHardening

        return DirectionalHardening.from_measured(
            self.measured,
            self.moduli,
            self.yield_ratios,
            source=self.request.curve_source + " 0/45/90 curves",
        )

    def element_properties(self, tensors, *, cap_alignment=True, check_cancelled=None, progress=None):
        a = np.array(tensors, float, copy=True)
        axes = principal_axes(a)
        if not axes.valid.all():
            raise ValueError("all material tensors must be valid before assignment")
        materials = []
        hills = []
        capped = []
        anisotropy_weights = []
        spectra = []
        from .element_rules import transfer_yield, equivalent_failure_curve

        factor = (
            1.0
            if set(self.measured) == {0, 45, 90}
            else self.request.offaxis_yield_factor
        )

        def yield_for(material, lam):
            return transfer_yield(
                material,
                lam,
                predicted_moduli=self.candidate.predicted,
                yield_ratios=self.yield_ratios,
                specimen_anisotropy=self.specimen_anisotropy,
                offaxis_factor=factor,
            )

        for i, lam in enumerate(axes.values):
            if check_cancelled:
                check_cancelled()
            if progress and i % 64 == 0:
                progress(i, len(axes.values))
            if cap_alignment and lam[0] > self.alignment_cap:
                cap_scale = (self.alignment_cap - 1 / 3) / (lam[0] - 1 / 3)
                lam = 1 / 3 + cap_scale * (lam - 1 / 3)
                capped.append(i)
            spectra.append(lam.copy())
            # The local orientation eigenbasis is the material frame. The
            # global basis is exported separately, without embedding it in C.
            c = oriented_stiffness(self.ud_stiffness, np.diag(lam))
            material = constants_from_stiffness(c, self.density)
            materials.append(material)
            hill, anisot = yield_for(material, lam)
            anisotropy_weights.append(anisot)
            hills.append(hill)
        if progress:
            progress(len(axes.values), len(axes.values))
        if check_cancelled:
            check_cancelled()
        reference_lam = self.request._failure_reference_values()
        if reference_lam is not None:
            reference_basis = "explicit_principal_spectrum"
            reference_source = self.request.failure_reference_source
        elif self.request.profile:
            # Profiles share the specimen coordinate frame used in calibration.
            # Average tensors before finding principal values: averaging each
            # layer's ordered values would erase transverse layers (equal 0/90
            # layers would incorrectly look like one fully aligned layer).
            reference_tensor = sum(w * np.asarray(tensor, float) for w, tensor in self.request.profile)
            reference_lam = np.linalg.eigvalsh(reference_tensor)[::-1]
            reference_basis = "mean_global_specimen_tensor"
            reference_source = self.request.profile_source
        else:
            core = self.candidate.core_fraction
            reference_a11 = (1 - core) * self.candidate.alignment + core * 0.15
            reference_tensor = np.diag(
                [reference_a11,
                 1 - reference_a11 - self.request.thickness_alignment,
                 self.request.thickness_alignment]
            )
            reference_lam = np.linalg.eigvalsh(reference_tensor)[::-1]
            reference_basis = "fitted_skin_core_mean_tensor"
            reference_source = "Fitted specimen state; no measured specimen profile was supplied."
        reference_a11 = float(reference_lam[0])
        reference_material = constants_from_stiffness(
            oriented_stiffness(self.ud_stiffness, np.diag(reference_lam)), self.density
        )
        reference_hill, _ = yield_for(reference_material, reference_lam)
        reference_failure = equivalent_failure_curve(
            {angle: float(curve.strain[-1]) for angle, curve in self.measured.items()},
            reference_material,
            reference_hill,
            master_peak_stress=float(self.master.curve.stress[-1]),
            master_modulus=self.master.modulus,
        )
        weights = np.asarray(anisotropy_weights)[:, None]
        breaks = (1 - weights) * reference_failure[0] + weights * reference_failure
        return {
            "materials": tuple(materials),
            "hill": tuple(hills),
            "break_strains": breaks,
            "eigenvalues": np.asarray(spectra),
            "hardening_scale": np.array(
                [m.young[0] / self.master.modulus for m in materials]
            ),
            "failure_model": "Seven 15-degree samples; measured 45-degree total strain multiplied by 0.696, otherwise smaller-endpoint fallback; Hill-equivalent plastic strain floor 0.001; anisotropy-weighted transfer. No family database used.",
            "failure_reference_alignment": float(reference_a11),
            "failure_reference_spectrum": reference_lam.tolist(),
            "failure_reference_basis": reference_basis,
            "failure_reference_source": reference_source,
            "axes": axes.axes,
            "capped_indices": tuple(capped),
            "anisotropy_weights": np.array(anisotropy_weights),
        }


def _correct_curves(request):
    curves = dict(request.curves)
    k = 0.0
    if request.reference_modulus is not None:
        current = curves[0].modulus()
        target = request.reference_modulus
        k = 1 / current - 1 / target

        def error(value):
            return curves[0].compliance_corrected(value).modulus() - target

        try:
            lo, hi = sorted((0.0, 1.2 * k))
            if lo != hi and error(lo) * error(hi) < 0:
                k = brentq(error, lo, hi, xtol=1e-12)
        except ValueError:
            pass
        curves = {
            angle: curve.compliance_corrected(k) for angle, curve in curves.items()
        }
    return curves, k


def calibrate(request):
    request.validate()
    curves, compliance = _correct_curves(request)
    observed = {angle: curve.modulus() for angle, curve in curves.items()}
    if min(observed.values()) <= 0:
        raise ValueError("all directional chord moduli must be positive")
    curve_checks = {
        angle: check_elastic_line(curve, observed[angle])
        for angle, curve in curves.items()
    }
    curves = {angle: check.curve for angle, check in curve_checks.items()}
    vf = volume_fraction(
        request.weight_fraction, request.reinforcement.density, request.matrix.density
    )
    a33 = request.thickness_alignment
    density = vf * request.reinforcement.density + (1 - vf) * request.matrix.density
    angles = tuple(sorted(observed))
    candidates = []

    def evaluate(alignment, aspect, shear, em, core=0):
        matrix = Orthotropy.isotropic(
            em, request.matrix.poisson[0], request.matrix.density
        )
        ud = unidirectional(matrix, request.reinforcement, vf, aspect)
        ud[3, 3] *= shear
        ud[5, 5] *= shear
        if alignment is None:
            layers = [(w, oriented_stiffness(ud, a)) for w, a in request.profile]
        else:
            skin = oriented_stiffness(
                ud, np.diag([alignment, 1 - alignment - a33, a33])
            )
            layers = [(1 - core, skin)]
            if core:
                layers.append(
                    (core, oriented_stiffness(ud, np.diag([0.15, 1 - 0.15 - a33, a33])))
                )
        prediction = {angle: laminate_modulus(layers, angle) for angle in (0, 45, 90)}
        return ud, prediction

    ar_band = (3, 30) if request.recycled else (8, 60)

    def add(model, alignment, aspect, shear, em, core):
        _, pred = evaluate(alignment, aspect, shear, em, core)
        error = max(abs(pred[a] / observed[a] - 1) for a in angles)
        plausible = (
            error <= 0.03
            and ar_band[0] <= aspect <= ar_band[1]
            and 0.5 <= shear <= 2
            and (not core or 0.02 <= core <= 0.6)
        )
        candidate = FitCandidate(
            model,
            alignment,
            float(aspect),
            float(shear),
            float(em),
            float(core),
            pred,
            float(error),
            bool(plausible),
        )
        candidates.append(candidate)

    if request.profile:
        # A supplied profile remains the specimen model for every curve set.
        # Additional measured directions constrain the same constituent fit;
        # they must not silently replace the profile with fitted skin/core layers.
        def profile_parameters(log_value):
            value = np.exp(log_value)
            if request.fit_matrix_modulus:
                return (8.0 if request.recycled else 15.0), value
            return value, request.matrix.young[0]

        def profile_error(log_value):
            aspect, em = profile_parameters(log_value)
            prediction = evaluate(None, aspect, 1, em)[1]
            residual = np.log([prediction[angle] / observed[angle] for angle in angles])
            return float(residual @ residual)

        fit = minimize_scalar(
            profile_error,
            bounds=(np.log(20), np.log(20000)) if request.fit_matrix_modulus
                   else (np.log(1.5), np.log(500)),
            method="bounded",
            options={"xatol": 1e-9},
        )
        aspect, em = profile_parameters(fit.x)
        add(
            "explicit specimen profile",
            None,
            aspect,
            1,
            em,
            0,
        )
    else:
        for model in (
            ("single orientation", "skin/core")
            if len(angles) == 3
            else ("single orientation",)
        ):
            core_mode = model == "skin/core"
            fit_em = request.fit_matrix_modulus
            lower_a = 0.5 if core_mode else (1 - a33) / 2 + 0.001
            upper_a = 1 - 2 * a33 - 0.001

            def decode(x):
                alignment = x[0]
                aspect = (8.0 if request.recycled else 15.0) if fit_em else np.exp(x[1])
                em = np.exp(x[1]) if fit_em else request.matrix.young[0]
                third = x[2] if len(x) == 3 else 0.0
                return (
                    alignment,
                    aspect,
                    (1.0 if core_mode or len(angles) == 2 else np.exp(third)),
                    em,
                    (third if core_mode else 0.0),
                )

            lb = [lower_a, np.log(20 if fit_em else 1.5)]
            ub = [upper_a, np.log(20000 if fit_em else 500)]
            if len(angles) == 3:
                lb.append(0.0001 if core_mode else np.log(0.05))
                ub.append(0.9999 if core_mode else np.log(20))

            def residual(x):
                _, pred = evaluate(*decode(x))
                return np.log([pred[a] / observed[a] for a in angles])

            best = None
            for alignment in (0.55, 0.72, 0.9):
                guess = [
                    np.clip(alignment, lower_a + 0.001, upper_a - 0.001),
                    np.log(1500 if fit_em else 15),
                ]
                if len(angles) == 3:
                    guess.append(0.2 if core_mode else 0.0)
                fit = least_squares(
                    residual,
                    guess,
                    bounds=(lb, ub),
                    xtol=1e-9,
                    ftol=1e-9,
                    gtol=1e-9,
                    max_nfev=120,
                )
                if best is None or fit.cost < best.cost:
                    best = fit
            add(model, *decode(best.x))
    plausible = [c for c in candidates if c.plausible]
    chosen = (plausible or sorted(candidates, key=lambda c: c.worst_relative_error))[0]
    ud, _ = evaluate(
        chosen.alignment,
        chosen.aspect_ratio,
        chosen.shear_factor,
        chosen.matrix_modulus,
        chosen.core_fraction,
    )
    reasons = [
        check.reason(angle, observed[angle])
        for angle, check in curve_checks.items()
        if check.points_above
    ]
    major = len(reasons)
    minor = 0
    if not chosen.plausible:
        reasons.append(
            "No plausible microstructure fits all supplied directional moduli within 3%."
        )
        major += 1
    if len(angles) < 3:
        reasons.append(
            "Unmeasured off-axis stiffness, yield and hardening are predictions; they may overpredict strength."
        )
        major += 1
    if len(angles) == 1 and chosen.aspect_ratio < 15:
        reasons.append(
            "The one-curve fit requires short fibres; a softer matrix can make off-axis predictions too stiff and too strong."
        )
        major += 1
    if request.strain_method != "extensometer":
        reasons.append(
            "Strain was corrected to a sourced reference modulus."
            if request.reference_modulus
            else "Machine compliance is unresolved; measured stiffness may be underestimated."
        )
        if request.reference_modulus:
            minor += 1
        else:
            major += 1
    if request.curve_source == "datasheet":
        reasons.append(
            "The nonlinear curve was derived from a datasheet, not measured."
        )
        major += 1
    if request.fit_matrix_modulus:
        reasons.append(
            "Matrix modulus was fitted; all three directions constrain the fit and none is a holdout."
        )
        minor += 1
    if request.recycled:
        reasons.append(
            "Recycled fibre variability remains outside the deterministic fit."
        )
        minor += 1
    reasons.extend(_reference_reasons(request))
    from .directional_hardening import trimmed_master

    master = trimmed_master(curves[0], observed[0])
    ratios = {0: 1.0}
    for angle in (45, 90):
        if angle in curves:
            curve = curves[angle]
            target = curve.offset_yield(observed[angle])
            if not np.isfinite(target):
                raise ValueError(
                    f"{angle}-degree curve does not reach its 0.2% offset yield"
                )

            def yield_error(ratio):
                return (
                    master.directional_curve(
                        chosen.predicted[angle], ratio
                    ).offset_yield(chosen.predicted[angle])
                    - target
                )

            grid = np.linspace(0.05, 3, 119)
            values = np.array([yield_error(r) for r in grid])
            roots = []
            for i in range(len(grid) - 1):
                if (
                    np.isfinite(values[i : i + 2]).all()
                    and values[i] * values[i + 1] <= 0
                ):
                    roots.append(brentq(yield_error, grid[i], grid[i + 1], xtol=1e-8))
            ratios[angle] = float(
                roots[0] if roots else target / curves[0].offset_yield(observed[0])
            )
        else:
            ratios[angle] = (
                chosen.predicted[angle]
                / chosen.predicted[0]
                * request.offaxis_yield_factor
            )
    # Reject inconsistent directional strength before it reaches an export.
    HillYield.from_directional_yields(1.0, ratios[90], ratios[45])
    if request.profile:
        spectra = [np.linalg.eigvalsh(a)[::-1] for _, a in request.profile]
        cap = max(v[0] for v in spectra)
        anisot = sum(w * (v[0] - v[1]) for (w, _), v in zip(request.profile, spectra))
    else:
        cap = chosen.alignment
        anisot = 2 * chosen.alignment + a33 - 1
    confidence = (
        "high"
        if major + minor // 3 == 0
        else "medium" if major + minor // 3 == 1 else "low"
    )
    return CalibratedMaterial(
        request,
        chosen,
        tuple(candidates),
        ud,
        master,
        curves,
        observed,
        ratios,
        confidence,
        tuple(reasons),
        float(compliance),
        density,
        float(cap),
        float(anisot),
    )
