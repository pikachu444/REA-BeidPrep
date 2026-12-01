"""Independent equidistant-point fitting for a paired freeform wall.

This API is separate from automatic wall recognition. It returns a trimmed
NURBS surface only after a sampled distance-balance check. It does not certify
junction coverage or a continuous error bound.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import time
import numpy as np


@dataclass
class FittedMedialSurface:
    shape: object
    thickness_samples: list[dict]
    maximum_sampled_balance_error: float
    sampling_grid: int
    elapsed_seconds: float
    coverage_verified: bool = False
    junctions_verified: bool = False


def _xyz(point):
    return np.array([point.X(), point.Y(), point.Z()], dtype=float)


def _project(point, surface, bounds):
    from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCC.Core.gp import gp_Pnt
    query = GeomAPI_ProjectPointOnSurf(gp_Pnt(*point), surface, *bounds, 1e-9)
    if query.NbPoints() == 0:
        raise ValueError('No nearest point on the paired surface support')
    return _xyz(query.NearestPoint())


class _SupportProjector:
    """Reuse the kernel's surface initialization across many point queries."""

    def __init__(self, surface, bounds):
        from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
        self.query = GeomAPI_ProjectPointOnSurf()
        self.query.Init(surface, *bounds, 1e-9)

    def __call__(self, point):
        from OCC.Core.gp import gp_Pnt
        self.query.Perform(gp_Pnt(*point))
        if not self.query.NbPoints():
            raise ValueError('No nearest point on the paired surface support')
        return _xyz(self.query.NearestPoint())


def _expanded(bounds, margin):
    u0, u1, v0, v1 = bounds
    du, dv = u1-u0, v1-v0
    if not all(math.isfinite(x) for x in bounds) or min(du, dv) <= 0:
        raise ValueError('A finite, nondegenerate face domain is required')
    return u0-margin*du, u1+margin*du, v0-margin*dv, v1+margin*dv


def _middle(point, a, b, a_bounds, b_bounds, tolerance, projectors=None):
    project_a, project_b = projectors or (
        lambda p: _project(p, a, a_bounds), lambda p: _project(p, b, b_bounds),
    )
    opposite = project_b(point)
    centre = (point+opposite)/2
    initial_distance = float(np.linalg.norm(point-opposite))
    if initial_distance <= tolerance:
        raise ValueError('Paired wall skins are coincident')
    for _ in range(40):
        pa, pb = project_a(centre), project_b(centre)
        da, db = float(np.linalg.norm(centre-pa)), float(np.linalg.norm(centre-pb))
        if min(da, db) <= 1e-12:
            raise ValueError('The medial iteration reached a wall skin')
        if abs(da-db) <= tolerance:
            return centre, da+db
        gradient = (centre-pa)/da-(centre-pb)/db
        squared = float(np.dot(gradient, gradient))
        if squared < 1e-10:
            raise ValueError('Nearest-point gradients do not define a medial branch')
        step = -(da-db)*gradient/squared
        length = float(np.linalg.norm(step))
        if length > initial_distance/2:
            step *= initial_distance/(2*length)
        centre += step
    raise ValueError('Equidistant-point iteration did not converge')


def fit_medial_surface(source_face, opposite_face, solid, *, balance_tolerance=1e-4,
                       grids=(13, 21, 33, 49), time_limit_seconds=300., cancel=None):
    """Fit and trim an equidistant surface between two nonperiodic face supports.

    Input geometry remains unchanged. Native kernel calls cannot be interrupted
    inside this function, so callers also need a process deadline. Periodic
    variable-thickness walls require seam-aware fitting and are rejected here.
    """
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools
    from OCC.Core.GeomAPI import GeomAPI_PointsToBSplineSurface
    from OCC.Core.GeomAbs import GeomAbs_C2
    from OCC.Core.TColgp import TColgp_Array2OfPnt
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
    from OCC.Core.TopAbs import TopAbs_IN, TopAbs_ON
    from OCC.Core.gp import gp_Pnt
    from .midsurface import _check_deadline
    from .audit import surface_samples, surface_area

    if not math.isfinite(balance_tolerance) or balance_tolerance <= 0:
        raise ValueError('A positive finite distance-balance tolerance is required')
    if time_limit_seconds is not None and (not math.isfinite(time_limit_seconds) or time_limit_seconds <= 0):
        raise ValueError('A positive finite time limit or None is required')
    if not grids or any(type(n) is not int or n < 5 for n in grids):
        raise ValueError('Fitting grid sizes must be integers of at least 5')
    if solid is None or solid.IsNull() or not BRepCheck_Analyzer(solid).IsValid():
        raise ValueError('A valid trimming solid is required')
    started = time.monotonic()
    deadline = math.inf if time_limit_seconds is None else started+time_limit_seconds
    a, b = BRep_Tool.Surface(source_face), BRep_Tool.Surface(opposite_face)
    if any(s.IsUPeriodic() or s.IsVPeriodic() for s in (a, b)):
        raise NotImplementedError('Periodic variable-thickness fitting requires seam constraints')
    a_domain, b_domain = breptools.UVBounds(source_face), breptools.UVBounds(opposite_face)
    a_bounds, b_bounds = _expanded(a_domain, .25), _expanded(b_domain, .25)
    project_a = _SupportProjector(a, a_bounds)
    project_b = _SupportProjector(b, b_bounds)
    classifier = BRepClass3d_SolidClassifier()
    classifier.Load(solid)
    u0, u1, v0, v1 = _expanded(a_domain, .1)
    last_error = math.inf
    for grid in grids:
        _check_deadline(deadline, cancel)
        points = TColgp_Array2OfPnt(1, grid, 1, grid)
        samples = []
        for i, u in enumerate(np.linspace(u0, u1, grid), 1):
            for j, v in enumerate(np.linspace(v0, v1, grid), 1):
                _check_deadline(deadline, cancel)
                centre, thickness = _middle(_xyz(a.Value(float(u), float(v))), a, b,
                                            a_bounds, b_bounds, min(1e-7, balance_tolerance/100),
                                            (project_a, project_b))
                point = gp_Pnt(*centre)
                points.SetValue(i, j, point)
                classifier.Perform(point, 1e-7)
                if classifier.State() in (TopAbs_IN, TopAbs_ON):
                    samples.append({'position': centre.tolist(), 'thickness': thickness})
        fit = GeomAPI_PointsToBSplineSurface(points, 3, 8, GeomAbs_C2,
                                            min(1e-5, balance_tolerance/10))
        if not fit.IsDone():
            raise ValueError('NURBS medial-surface fit failed')
        extended = BRepBuilderAPI_MakeFace(fit.Surface(), 1e-7).Face()
        # The two-shape constructor already builds the Boolean result.
        trim = BRepAlgoAPI_Common(extended, solid)
        if not trim.IsDone() or trim.Shape().IsNull():
            raise ValueError('Medial surface could not be trimmed against the solid')
        shape = trim.Shape()
        if not BRepCheck_Analyzer(shape).IsValid() or surface_area(shape) <= 1e-12:
            raise ValueError('Trimmed medial surface has invalid or empty topology')
        errors = []
        for point in surface_samples(shape, 19):
            _check_deadline(deadline, cancel)
            p = _xyz(point)
            da = float(np.linalg.norm(p-project_a(p)))
            db = float(np.linalg.norm(p-project_b(p)))
            errors.append(abs(da-db))
        if not errors:
            raise ValueError('No interior points are available to verify the fitted surface')
        last_error = max(errors)
        if last_error <= balance_tolerance:
            return FittedMedialSurface(shape, samples, last_error, grid, time.monotonic()-started)
    raise ValueError(f'Fitted distance balance {last_error:g} exceeds tolerance {balance_tolerance:g}')
