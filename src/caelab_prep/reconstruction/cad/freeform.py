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
    balance_tolerance: float = 1e-4
    checkpoint_reused_points: int = 0
    checkpoint_reclassified_points: int = 0
    solved_points: int = 0
    coverage_verified: bool = False
    junctions_verified: bool = False
    source_parameter_bounds: tuple[float, float, float, float] | None = None
    support_groups: tuple | None = None
    source_parameterization: str = 'affine_original_uv'
    group_point_method: str | None = None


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
    """Closest point on a rectangular support, including its boundary.

    Surface-normal projections alone miss minima on the four boundary curves
    and corners.  Omitting them makes the distance jump at a finite patch edge.
    All native projectors are initialized once and reused for point queries.
    """

    def __init__(self, surface, bounds):
        from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf,GeomAPI_ProjectPointOnCurve
        from OCC.Core.Bnd import Bnd_Box
        from OCC.Core.BndLib import BndLib_Add3dCurve
        from OCC.Core.GeomAdaptor import GeomAdaptor_Curve
        from OCC.Core.GeomAbs import (GeomAbs_Line,GeomAbs_Circle,GeomAbs_Ellipse,
            GeomAbs_Parabola,GeomAbs_Hyperbola,GeomAbs_BezierCurve,GeomAbs_BSplineCurve)
        self.query = GeomAPI_ProjectPointOnSurf()
        self.query.Init(surface, *bounds, 1e-9)
        u0,u1,v0,v1=bounds
        self.corners=tuple(surface.Value(u,v) for u in (u0,u1) for v in (v0,v1))
        self.boundaries=[]
        for curve,first,last in ((surface.UIso(u0),v0,v1),(surface.UIso(u1),v0,v1),
                                 (surface.VIso(v0),u0,u1),(surface.VIso(v1),u0,u1)):
            query=GeomAPI_ProjectPointOnCurve();query.Init(curve,first,last)
            adaptor=GeomAdaptor_Curve(curve);curve_bounds=None
            if adaptor.GetType() in (GeomAbs_Line,GeomAbs_Circle,GeomAbs_Ellipse,GeomAbs_Parabola,
                                      GeomAbs_Hyperbola,GeomAbs_BezierCurve,GeomAbs_BSplineCurve):
                box=Bnd_Box();BndLib_Add3dCurve.Add(adaptor,first,last,1e-9,box)
                curve_bounds=box.Get()
            # Unknown curve types use sampled native boxes, which are not
            # conservative bounds; retain their exact projection every time.
            self.boundaries.append((query,curve_bounds))

    def __call__(self, point):
        from OCC.Core.gp import gp_Pnt
        target=gp_Pnt(*map(float,point))
        self.query.Perform(target)
        nearest=min(self.corners,key=target.SquareDistance)
        best=target.SquareDistance(nearest)
        if self.query.NbPoints():
            candidate=self.query.NearestPoint();distance=target.SquareDistance(candidate)
            if distance<best:nearest,best=candidate,distance
        for query,bounds in self.boundaries:
            # The conservative native curve box supplies only a lower bound.
            # Skip a boundary projection only when it cannot beat an already
            # observed point; no closest point or support domain is changed.
            if bounds is not None:
                lower=sum(max(low-value,0.,value-high)**2
                          for value,low,high in zip(point,bounds[:3],bounds[3:]))
                if lower>best:continue
            query.Perform(target)
            if query.NbPoints():
                candidate=query.NearestPoint();distance=target.SquareDistance(candidate)
                if distance<best:nearest,best=candidate,distance
        return _xyz(nearest)


def _expanded(bounds, margin):
    u0, u1, v0, v1 = bounds
    du, dv = u1-u0, v1-v0
    if not all(math.isfinite(x) for x in bounds) or min(du, dv) <= 0:
        raise ValueError('A finite, nondegenerate face domain is required')
    return u0-margin*du, u1+margin*du, v0-margin*dv, v1+margin*dv


def _support_bounds(surface, bounds, margin):
    """Extend a face domain only where its underlying surface is defined."""
    u0,u1,v0,v1=_expanded(bounds,margin)
    su0,su1,sv0,sv1=surface.Bounds()
    result=max(u0,su0),min(u1,su1),max(v0,sv0),min(v1,sv1)
    if result[0]>=result[1] or result[2]>=result[3]:
        raise ValueError('The face domain does not overlap its surface support')
    return result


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


def _tensor_surface(u_values, v_values, values, *, v_derivatives=None):
    """Cubic tensor interpolation, optionally retaining both V-end tangents.

    Endpoint derivatives are XYZ derivatives in the supplied V coordinate at
    each U node. Interpolating them in the same U basis retains a shared
    boundary's full tangent curve, including locations between U nodes.
    """
    from scipy.interpolate import make_interp_spline
    from OCC.Core.Geom import Geom_BSplineSurface
    from OCC.Core.TColgp import TColgp_Array2OfPnt
    from OCC.Core.TColStd import TColStd_Array1OfReal,TColStd_Array1OfInteger
    from OCC.Core.gp import gp_Pnt
    along_u=make_interp_spline(u_values,values,k=3,axis=0)
    conditions=None
    if v_derivatives is not None:
        derivatives=np.asarray(v_derivatives,dtype=float)
        if derivatives.shape!=(2,len(u_values),3) or not np.isfinite(derivatives).all():
            raise ValueError('V-end tangents must contain two finite XYZ arrays at the U nodes')
        lower,upper=(make_interp_spline(u_values,value,k=3,axis=0).c for value in derivatives)
        conditions=([(1,lower)],[(1,upper)])
    along_v=make_interp_spline(v_values,np.moveaxis(along_u.c,1,0),k=3,axis=0,bc_type=conditions)
    coefficients=np.moveaxis(along_v.c,0,1)
    poles=TColgp_Array2OfPnt(1,coefficients.shape[0],1,coefficients.shape[1])
    for i,row in enumerate(coefficients,1):
        for j,value in enumerate(row,1):poles.SetValue(i,j,gp_Pnt(*map(float,value)))
    arrays=[]
    for knots in (along_u.t,along_v.t):
        distinct,counts=np.unique(knots,return_counts=True)
        positions=TColStd_Array1OfReal(1,len(distinct));multiplicities=TColStd_Array1OfInteger(1,len(distinct))
        for i,(value,count) in enumerate(zip(distinct,counts),1):
            positions.SetValue(i,float(value));multiplicities.SetValue(i,int(count))
        arrays.append((positions,multiplicities))
    return Geom_BSplineSurface(poles,arrays[0][0],arrays[1][0],arrays[0][1],arrays[1][1],3,3,False,False)


def _trim_medial_surface(surface, solid):
    """Intersect once, preserving the input topology and using tight bounds."""
    from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCC.Core.TopTools import TopTools_ListOfShape
    extended=BRepBuilderAPI_MakeFace(surface,1e-7).Face()
    arguments=TopTools_ListOfShape();arguments.Append(extended)
    tools=TopTools_ListOfShape();tools.Append(solid)
    trim=BRepAlgoAPI_Common()
    trim.SetArguments(arguments);trim.SetTools(tools)
    trim.SetNonDestructive(True);trim.SetUseOBB(True);trim.SetRunParallel(False)
    trim.Build()
    if not trim.IsDone() or trim.Shape().IsNull():
        raise ValueError('Medial surface could not be trimmed against the solid')
    return trim.Shape()


def _boundary_samples(shape, count):
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
    from OCC.Core.TopExp import TopExp_Explorer
    from OCC.Core.TopAbs import TopAbs_EDGE
    from OCC.Core.TopoDS import topods
    iterator=TopExp_Explorer(shape,TopAbs_EDGE)
    while iterator.More():
        edge=topods.Edge(iterator.Current());iterator.Next()
        if BRep_Tool.Degenerated(edge):continue
        curve=BRepAdaptor_Curve(edge);first,last=curve.FirstParameter(),curve.LastParameter()
        if not all(math.isfinite(x) for x in (first,last)):
            raise ValueError('A fitted boundary has an unbounded curve')
        for value in np.linspace(first,last,count):yield curve.Value(float(value))


def fit_medial_surface(source_face, opposite_face, solid, *, balance_tolerance=1e-4,
                       grids=(13, 21, 33, 49), max_grid_size=129,
                       initial_grid=None, checkpoint_directory=None,input_sha256=None,observer=None,
                       time_limit_seconds=300., cancel=None,support_groups=None,group_point_method='newton'):
    """Fit and trim an equidistant surface between two nonperiodic face supports.

    Input geometry remains unchanged. Native kernel calls cannot be interrupted
    inside this function, so callers also need a process deadline. Periodic
    variable-thickness walls require seam-aware fitting and are rejected here.
    ``grids`` retains the initial sampling preference; adaptive refinement may
    use up to ``max_grid_size`` nodes per direction without changing tolerance.
    An explicitly larger requested grid is retained.
    ``initial_grid`` can reuse saved nonuniform parameter lines after an
    interrupted job. Medial points are always solved again on the current
    original geometry; cached coordinates are not trusted as geometric input.
    ``checkpoint_directory`` enables hash-checked reuse of solved points on
    identical input geometry and point algorithms. Fit and final boundary
    checks always run again. ``observer`` receives explicit stage events.
    ``support_groups`` selects two groups of original trimmed faces instead
    of the two rectangular supports. The anchor face still supplies the
    fitting coordinates; group membership and distance algorithm are bound
    separately in its checkpoint fingerprint.
    ``group_point_method='normal_first_exit'`` instead restricts each solve to
    an inward original normal before the first solid exit. It samples exact
    original pcurve boundary chains through a four-sided UV map. Holes and
    unsupported source parameterizations raise rather than changing geometry.
    """
    from OCC.Core.BRep import BRep_Tool
    from OCC.Core.BRepTools import breptools
    from OCC.Core.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCC.Core.BRepCheck import BRepCheck_Analyzer
    from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
    from OCC.Core.TopAbs import TopAbs_IN, TopAbs_ON
    from OCC.Core.gp import gp_Pnt
    from .midsurface import _check_deadline
    from .audit import surface_samples, surface_area
    from itertools import chain

    if not math.isfinite(balance_tolerance) or balance_tolerance <= 0:
        raise ValueError('A positive finite distance-balance tolerance is required')
    if time_limit_seconds is not None and (not math.isfinite(time_limit_seconds) or time_limit_seconds <= 0):
        raise ValueError('A positive finite time limit or None is required')
    if not grids or any(type(n) is not int or n < 5 for n in grids):
        raise ValueError('Fitting grid sizes must be integers of at least 5')
    if type(max_grid_size) is not int or max_grid_size<5:
        raise ValueError('The adaptive grid limit must be an integer of at least 5')
    if observer is not None and not callable(observer):raise ValueError('The fit observer must be callable')
    if group_point_method not in {'newton','normal_first_exit'}:raise ValueError('Unknown medial group point method')
    if group_point_method!='newton' and support_groups is None:
        raise ValueError('A constrained group point method requires original support groups')
    if initial_grid is None:
        u_values=np.linspace(0.,1.,grids[0]);v_values=np.linspace(0.,1.,grids[0])
    else:
        if len(initial_grid)!=2:raise ValueError('An initial grid requires two parameter arrays')
        u_values,v_values=(np.asarray(values,dtype=float).copy() for values in initial_grid)
        for values in (u_values,v_values):
            if (values.ndim!=1 or len(values)<5 or not np.isfinite(values).all()
                    or values[0]!=0. or values[-1]!=1. or np.any(np.diff(values)<=0)):
                raise ValueError('Initial grid arrays must increase strictly from zero to one with at least five entries')
    if solid is None or solid.IsNull() or not BRepCheck_Analyzer(solid).IsValid():
        raise ValueError('A valid trimming solid is required')
    started = time.monotonic()
    deadline = math.inf if time_limit_seconds is None else started+time_limit_seconds
    a, b = BRep_Tool.Surface(source_face), BRep_Tool.Surface(opposite_face)
    if support_groups is not None:
        from .face_groups import validate_support_groups
        support_groups=validate_support_groups(solid,support_groups,(source_face,opposite_face))
    if any(s.IsUPeriodic() or s.IsVPeriodic() for s in ((a,) if support_groups else (a,b))):
        raise NotImplementedError('Periodic variable-thickness fitting requires seam constraints')
    a_domain, b_domain = breptools.UVBounds(source_face), breptools.UVBounds(opposite_face)
    a_bounds = _support_bounds(a,a_domain,.25)
    b_bounds = _support_bounds(b,b_domain,.25)
    if support_groups:
        from .face_groups import FaceGroupProjector
        project_a,project_b=(FaceGroupProjector(group) for group in support_groups)
    else:
        project_a = _SupportProjector(a, a_bounds)
        project_b = _SupportProjector(b, b_bounds)
    classifier = BRepClass3d_SolidClassifier()
    classifier.Load(solid)
    # Finite-group distances already include true trim boundaries. Expanding
    # anchor coordinates outside that source creates clamped nearest points
    # and unnecessary interpolation kinks (even for a rectangular plate).
    u0, u1, v0, v1 = a_domain if support_groups else _support_bounds(a,a_domain,.1)
    # Refine the actual error instead of raising the polynomial degree. Reuse
    # already solved medial points when adding parameter lines.
    cache={};checkpoint=None;reused_points=0;solved_points=0
    point_tolerance=min(1e-7,balance_tolerance/100)
    normal_solver=None
    if support_groups and group_point_method=='normal_first_exit':
        from .normal_medial import NormalMedialSolver
        from .trimmed_grid import OriginalTrimGrid
        source_grid=OriginalTrimGrid(source_face)
        normal_solver=NormalMedialSolver(solid,source_face,support_groups,point_tolerance,
                                         check=lambda:_check_deadline(deadline,cancel))
    if checkpoint_directory is not None:
        from .fit_checkpoint import MedialPointCheckpoint,point_fingerprint
        signature=point_fingerprint(solid,source_face,opposite_face,point_tolerance,
                                    (a_bounds,b_bounds,(u0,u1,v0,v1)),input_sha256=input_sha256,support_groups=support_groups,
                                    group_point_method=group_point_method)
        checkpoint=MedialPointCheckpoint(checkpoint_directory,signature)
        saved=checkpoint.load()
        if saved is not None:
            u_values,v_values,cache=saved;reused_points=len(cache)
            # Solid classification is a current extraction policy, distinct
            # from the fingerprinted point solver. Reuse the expensive coordinates
            # and thickness, but never trust a cached inside/outside decision.
            for key,(centre,thickness,_) in cache.items():
                _check_deadline(deadline,cancel)
                classifier.Perform(gp_Pnt(*centre),1e-7)
                cache[key]=centre,thickness,classifier.State() in (TopAbs_IN,TopAbs_ON)
        if observer:observer('checkpoint_loaded',state=checkpoint.state,reused_points=reused_points,
                             reclassified_points=reused_points)
    maximum_grid=max(max_grid_size,max(grids),len(u_values),len(v_values))
    last_error = math.inf
    checkpoint_saved_at=time.monotonic();unsaved_points=0
    def save_progress():
        nonlocal checkpoint_saved_at,unsaved_points
        checkpoint.save(u_values,v_values,cache)
        checkpoint_saved_at=time.monotonic();unsaved_points=0
        if observer:observer('checkpoint_saved',grid_shape=[len(u_values),len(v_values)],cached_points=len(cache))
    while True:
        _check_deadline(deadline, cancel)
        grid=max(len(u_values),len(v_values))
        points=np.empty((len(u_values),len(v_values),3))
        samples=[]
        try:
            for i, u in enumerate(u_values):
                for j, v in enumerate(v_values):
                    _check_deadline(deadline, cancel)
                    key=float(u),float(v)
                    if key not in cache:
                        if observer:observer('point_solve_enter',uv=list(key),solved_points=solved_points,cached_points=len(cache))
                        if normal_solver is not None:
                            try:centre,thickness=normal_solver(*source_grid(float(u),float(v)))
                            except ValueError as exc:raise ValueError(f'Normal medial anchor ({u:g}, {v:g}): {exc}') from exc
                        else:
                            centre,thickness=_middle(_xyz(a.Value(float(u0+u*(u1-u0)),float(v0+v*(v1-v0)))),a,b,
                                a_bounds,b_bounds,point_tolerance,(project_a,project_b))
                        classifier.Perform(gp_Pnt(*centre),1e-7)
                        cache[key]=centre,thickness,classifier.State() in (TopAbs_IN,TopAbs_ON)
                        solved_points+=1;unsaved_points+=1
                        if observer:observer('point_solved',uv=list(key),solved_points=solved_points,cached_points=len(cache))
                        if checkpoint is not None and time.monotonic()-checkpoint_saved_at>=5.:save_progress()
                    centre,thickness,inside=cache[key];points[i,j]=centre
                    if inside:samples.append({'position':centre.tolist(),'thickness':thickness,'uv':[float(u),float(v)]})
        except BaseException:
            if checkpoint is not None and unsaved_points:save_progress()
            raise
        if checkpoint is not None:save_progress()
        if observer:observer('fit_enter',grid=grid,u_values=u_values,v_values=v_values,points=points,
                             reused_points=reused_points,solved_points=solved_points)
        surface = _tensor_surface(u_values,v_values,points)
        if observer:observer('fit_exit',grid=grid,u_values=u_values,v_values=v_values,surface=surface)
        bad_u={};bad_v={};errors=[];preflight_max=0.
        def record_error(u,v,error):
            i=int(np.clip(np.searchsorted(u_values,u)-1,0,len(u_values)-2))
            j=int(np.clip(np.searchsorted(v_values,v)-1,0,len(v_values)-2))
            bad_u[i]=max(bad_u.get(i,0.),error);bad_v[j]=max(bad_v.get(j,0.),error)
        def inside_error(u,v):
            nonlocal preflight_max
            _check_deadline(deadline,cancel)
            point=surface.Value(float(u),float(v));p=_xyz(point)
            error=abs(float(np.linalg.norm(p-project_a(p)))-float(np.linalg.norm(p-project_b(p))))
            if error>preflight_max:
                classifier.Perform(point,1e-7)
                if classifier.State() in (TopAbs_IN,TopAbs_ON):
                    preflight_max=max(preflight_max,error)
                    if error>balance_tolerance:
                        errors.append(error)
                        return error
            elif error>balance_tolerance:
                classifier.Perform(point,1e-7)
                if classifier.State() in (TopAbs_IN,TopAbs_ON):
                    errors.append(error);return error
            return 0.
        # Do not intersect a surface already known to violate distance balance.
        # Probe each axis along existing node lines first. A narrow bad strip
        # in V must not consume the entire U refinement budget, and vice versa.
        # Cell centres then catch mixed errors; the independent trimmed-face
        # audit below remains the final acceptance check.
        u_mid=(u_values[:-1]+u_values[1:])/2;v_mid=(v_values[:-1]+v_values[1:])/2
        v_probes=v_values[np.unique(np.linspace(0,len(v_values)-1,min(7,len(v_values))).astype(int))]
        u_probes=u_values[np.unique(np.linspace(0,len(u_values)-1,min(7,len(u_values))).astype(int))]
        for i,u in enumerate(u_mid):
            for v in v_probes:
                error=inside_error(u,v)
                if error:bad_u[i]=max(bad_u.get(i,0.),error)
        for j,v in enumerate(v_mid):
            for u in u_probes:
                error=inside_error(u,v)
                if error:bad_v[j]=max(bad_v.get(j,0.),error)
        for u in (np.arange(19)+.5)/19:
            for v in (np.arange(19)+.5)/19:
                i=int(np.clip(np.searchsorted(u_values,u)-1,0,len(u_values)-2))
                j=int(np.clip(np.searchsorted(v_values,v)-1,0,len(v_values)-2))
                error=inside_error(u,v)
                if error and i not in bad_u and j not in bad_v:record_error(u,v,error)
        if not bad_u and not bad_v:
            # A fixed global grid can miss a short high-curvature interval as
            # adaptive knot lines accumulate. Check inside *every* local cell,
            # away from the interpolation nodes and the interval midpoint.
            # Two Gauss locations per axis detect mixed U/V deviations; the
            # observed error drives the same local refinement as above.
            fractions=(.5-math.sqrt(3.)/6,.5+math.sqrt(3.)/6)
            probes=[(fraction_u,fraction_v) for fraction_u in fractions for fraction_v in fractions]+[(.5,.5)]
            for i,(left,right) in enumerate(zip(u_values[:-1],u_values[1:])):
                for j,(bottom,top) in enumerate(zip(v_values[:-1],v_values[1:])):
                    for fraction_u,fraction_v in probes:
                        u=left+fraction_u*(right-left);v=bottom+fraction_v*(top-bottom)
                        error=inside_error(u,v)
                        if error:
                            # Distinguish a one-direction interpolation
                            # error from a mixed error. Refining both axes
                            # for a purely U-dependent bend needlessly
                            # doubles the straight V direction each time.
                            error_u=max(inside_error(u,bottom),inside_error(u,top))
                            error_v=max(inside_error(left,v),inside_error(right,v))
                            if error_u:bad_u[i]=max(bad_u.get(i,0.),error,error_u)
                            if error_v:bad_v[j]=max(bad_v.get(j,0.),error,error_v)
                            if not error_u and not error_v:record_error(u,v,error)
        if not bad_u and not bad_v:
            if observer:observer('common_enter',grid=grid,u_values=u_values,v_values=v_values,
                                 surface=surface,points=points,preflight_max=preflight_max)
            shape = _trim_medial_surface(surface,solid)
            if observer:observer('common_exit',grid=grid,u_values=u_values,v_values=v_values,shape=shape)
            if not BRepCheck_Analyzer(shape).IsValid() or surface_area(shape)<=1e-12:
                raise ValueError('Trimmed medial surface has invalid or empty topology')
            uv_query=GeomAPI_ProjectPointOnSurf()
            uv_query.Init(surface,0.,1.,0.,1.,1e-9)
            for point in chain(surface_samples(shape,19),_boundary_samples(shape,max(17,2*grid+1))):
                _check_deadline(deadline,cancel)
                p=_xyz(point)
                error=abs(float(np.linalg.norm(p-project_a(p)))-float(np.linalg.norm(p-project_b(p))))
                errors.append(error)
                if error>balance_tolerance:
                    uv_query.Perform(point)
                    if not uv_query.NbPoints():raise ValueError('Cannot locate a failing medial-surface sample')
                    u,v=uv_query.LowerDistanceParameters();record_error(u,v,error)
            if not errors:raise ValueError('No interior points are available to verify the fitted surface')
            if not bad_u and not bad_v and max(errors)<=balance_tolerance:
                return FittedMedialSurface(shape,samples,max(max(errors),preflight_max),grid,time.monotonic()-started,
                                          balance_tolerance=balance_tolerance,
                                          checkpoint_reused_points=reused_points,
                                          checkpoint_reclassified_points=reused_points,solved_points=solved_points,
                                          source_parameter_bounds=None if normal_solver is not None else (u0,u1,v0,v1),
                                          support_groups=support_groups,
                                          source_parameterization='original_trim_coons' if normal_solver is not None else 'affine_original_uv',
                                          group_point_method=group_point_method if support_groups else None)
        last_error=max(errors)
        if observer:observer('balance_result',grid=grid,u_values=u_values,v_values=v_values,
                             maximum_balance_error=last_error,bad_u_intervals=len(bad_u),bad_v_intervals=len(bad_v))
        def refined(values,failures):
            available=maximum_grid-len(values)
            selected=sorted(failures,key=failures.get,reverse=True)[:available]
            return np.sort(np.concatenate((values,[(values[i]+values[i+1])/2 for i in selected])))
        new_u,new_v=refined(u_values,bad_u),refined(v_values,bad_v)
        if len(new_u)==len(u_values) and len(new_v)==len(v_values):break
        u_values,v_values=new_u,new_v
    raise ValueError(f'Fitted distance balance {last_error:g} exceeds tolerance {balance_tolerance:g}')
