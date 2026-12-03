"""Explicit medial patches separated at an original-face distance transition.

These helpers do not change automatic wall recognition. A row bracket and a
four-sided, unpierced original anchor domain are required. Shared seam nodes
give the two fitted patches the same boundary curve without imposing tangent
continuity across a medial crease. Finite output audits remain the caller's
responsibility; interpolation alone does not accept a CAD result.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import time
import numpy as np

from .fit_checkpoint import point_fingerprints_match


@dataclass
class TransitionRows:
    coordinates: np.ndarray
    points: np.ndarray
    source_domain: tuple[float, float, float, float]
    selected_face_index: int
    point_fingerprint: dict | None = None


class MedialTransitionSampler:
    """Normal-constrained points with validated, restartable scattered storage.

    A scattered checkpoint has a separate usage fingerprint, so its union of
    coordinates cannot be mistaken for a tensor fitting plan. Point semantics
    are otherwise the same as the normal fitter and are bound to the original
    geometry, support groups, native solver and trimmed-domain mapping.
    """

    def __init__(self, solid, source_face, opposite_face, support_groups, *,
                 input_sha256=None, checkpoint_directory=None,
                 seed_directories=(), point_tolerance=1e-7, check=None, distance_method='native',
                 solid_classification_method='native'):
        from OCC.Core.BRepClass3d import BRepClass3d_SolidClassifier
        from .normal_medial import NormalMedialSolver
        from .trimmed_grid import OriginalTrimGrid
        from .fit_checkpoint import MedialPointCheckpoint, point_fingerprint
        from .face_groups import FaceGroupProjector, validate_support_groups
        from .midsurface import _faces
        from .freeform import _support_bounds
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.BRepTools import breptools

        self.check = check or (lambda: None)
        self.solid = solid
        self.faces = _faces(solid)
        self.groups = validate_support_groups(solid, support_groups, (source_face, opposite_face))
        self.grid = OriginalTrimGrid(source_face)
        self.projector_type = FaceGroupProjector
        solver_type = NormalMedialSolver
        if distance_method != 'native':
            from .boundary_distance import FaceBoundaryProjector, BoundaryNormalMedialSolver, DISTANCE_METHOD
            if distance_method != DISTANCE_METHOD:
                raise ValueError('Unknown finite-face distance metric')
            self.projector_type = FaceBoundaryProjector
            solver_type = BoundaryNormalMedialSolver
        if solid_classification_method != 'native':
            from .support_classification import CLASSIFICATION_METHOD
            from .boundary_distance import DISTANCE_METHOD
            from .support_normal import SupportRayNormalMedialSolver
            if solid_classification_method != CLASSIFICATION_METHOD or distance_method != DISTANCE_METHOD:
                raise ValueError('The selected solid recheck requires the explicit original-boundary distance metric')
            solver_type = SupportRayNormalMedialSolver
        self.solver = solver_type(solid, source_face, self.groups, point_tolerance, self.check)
        self.projectors = tuple(self.projector_type(group) for group in self.groups)
        self.classifier = BRepClass3d_SolidClassifier()
        self.classifier.Load(solid)
        if solid_classification_method != 'native':
            self.classifier = self.solver.classifier
        a_domain, b_domain = (breptools.UVBounds(face) for face in (source_face, opposite_face))
        support_bounds = (
            _support_bounds(BRep_Tool.Surface(source_face), a_domain, .25),
            _support_bounds(BRep_Tool.Surface(opposite_face), b_domain, .25), a_domain,
        )
        self.signature = point_fingerprint(
            solid, source_face, opposite_face, point_tolerance, support_bounds,
            input_sha256=input_sha256, support_groups=self.groups,
            group_point_method='normal_first_exit', group_distance_method=distance_method,
            solid_classification_method=solid_classification_method,
        )
        self.storage = None
        self.cache = {}
        self.reused = set()
        self.solved_points = 0
        self.saved_at = time.monotonic()
        if checkpoint_directory is not None:
            self.storage = MedialPointCheckpoint(
                Path(checkpoint_directory), dict(self.signature, point_usage='transition_points-v1'),
            )
            if (Path(checkpoint_directory) / 'checkpoint.json').exists():
                loaded = self.storage.load()
                if loaded is None:
                    raise ValueError('Transition checkpoint did not match: ' + self.storage.state)
                self._merge(loaded[2])
        for directory in seed_directories:
            self._load_seed(Path(directory))
        self.initial_keys = set(self.cache)

    def _merge(self, points):
        for key, value in points.items():
            if key in self.cache:
                previous = self.cache[key]
                if not np.array_equal(previous[0], value[0]) or previous[1] != value[1]:
                    raise ValueError('Transition seeds disagree at a solved original parameter point')
            self.cache[key] = value

    def _load_seed(self, directory):
        import json
        from .fit_checkpoint import MedialPointCheckpoint
        manifest = json.loads((directory / 'checkpoint.json').read_text())
        if not isinstance(manifest, dict) or not isinstance(manifest.get('fingerprint'), dict):
            raise ValueError('A transition seed requires a checkpoint fingerprint')
        signature = manifest['fingerprint']
        base = dict(signature)
        usage = base.pop('point_usage', None)
        if usage == 'local_split_diagnostic':
            # Earlier bounded experiments stored extra plan metadata. Those
            # values never change normal-root point coordinates. Load under
            # the full original fingerprint before merging any payload.
            base.pop('split_face', None)
            base.pop('split_domain', None)
        elif usage not in (None, 'transition_points-v1'):
            raise ValueError('Unknown transition seed usage')
        if not point_fingerprints_match(base, self.signature):
            raise ValueError('Transition seed geometry or point algorithm did not match')
        reader = MedialPointCheckpoint(directory, signature)
        loaded = reader.load()
        if loaded is None:
            raise ValueError('Transition seed did not validate: ' + reader.state)
        self._merge(loaded[2])

    def save(self):
        if self.storage is not None and self.cache:
            self.storage.save(
                np.array(sorted({key[0] for key in self.cache} | {0., .25, .5, .75, 1.})),
                np.array(sorted({key[1] for key in self.cache} | {0., .25, .5, .75, 1.})), self.cache,
            )
        self.saved_at = time.monotonic()

    def point(self, s, t):
        try:
            return self._point(s, t)
        except BaseException:
            self.save()
            raise

    def _point(self, s, t):
        from OCC.Core.TopAbs import TopAbs_IN, TopAbs_ON
        from OCC.Core.gp import gp_Pnt
        self.check()
        key = float(s), float(t)
        if not all(np.isfinite(key)) or not all(0. <= value <= 1. for value in key):
            raise ValueError('Transition points must remain in the original parameter square')
        if key in self.cache:
            if key in self.initial_keys:
                self.reused.add(key)
            position, thickness, _ = self.cache[key]
            # The stored classification flag is not a timeless contract.
            self.classifier.Perform(gp_Pnt(*map(float, position)), 1e-7)
            if self.classifier.State() not in (TopAbs_IN, TopAbs_ON):
                raise ValueError('A reused transition point is outside the original solid')
            return position
        position, thickness = self.solver(*self.grid(*key))
        self.cache[key] = position, thickness, True
        self.solved_points += 1
        if time.monotonic() - self.saved_at >= 5.:
            self.save()
        return position

    def trace(self, selected_face_index, source_domain, t_values):
        """Find one selected/rest transition in each supplied original row.

        The bracket must put the remaining opposing faces on its left and the
        selected opposing face on its right. This is an explicit local graph
        assumption, not a claim that arbitrary group boundaries have one root.
        """
        from scipy.optimize import brentq
        from copy import deepcopy
        from .face_groups import FaceGroupProjector
        domain = tuple(map(float, source_domain))
        if len(domain) != 4 or not all(np.isfinite(domain)):
            raise ValueError('A finite source transition domain is required')
        s0, s1, t0, t1 = domain
        if not (0 <= s0 < s1 <= 1 and 0 <= t0 < t1 <= 1):
            raise ValueError('The transition domain must stay inside the original parameter square')
        if type(selected_face_index) is not int or not 0 <= selected_face_index < len(self.faces):
            raise ValueError('The selected transition face index is invalid')
        selected_face = self.faces[selected_face_index]
        if not any(selected_face.IsSame(face) for face in self.groups[1]):
            raise ValueError('The transition face must belong to the original opposing group')
        others = tuple(face for face in self.groups[1] if not face.IsSame(selected_face))
        if not others:
            raise ValueError('A transition needs competing original opposing faces')
        selected, other = self.projector_type((selected_face,)), self.projector_type(others)
        rows = np.asarray(t_values, dtype=float)
        if (rows.ndim != 1 or len(rows) < 4 or not np.isfinite(rows).all()
                or not np.all(np.diff(rows) > 0) or rows[0] != t0 or rows[-1] != t1):
            raise ValueError('Ordered transition rows must include both original domain endpoints')

        def difference(s, t):
            xyz = self.point(s, t)
            return float(np.linalg.norm(xyz-other(xyz))-np.linalg.norm(xyz-selected(xyz)))

        coordinates, positions = [], []
        try:
            for t in rows:
                if difference(s0, t) >= 0 or difference(s1, t) <= 0:
                    raise ValueError('The source row does not bracket the selected original-face transition')
                s = brentq(lambda value: difference(value, t), s0, s1, xtol=1e-10, maxiter=60)
                coordinates.append((s, float(t)))
                positions.append(self.point(s, t))
            return TransitionRows(np.asarray(coordinates), np.asarray(positions), domain, selected_face_index,
                                  deepcopy(self.signature))
        finally:
            self.save()

    def surfaces(self, transition, r_values, *, sides=(0, 1)):
        """Interpolate validated sides; equal rows give an identical seam curve.

        A persisted or other-sampler transition is acceptable only when its
        point fingerprint and sampled seam geometry match the current source.
        The rows are checked again here; the public dataclass is not trusted
        as an opaque token merely because it has the expected Python type.
        """
        try:
            return self._surfaces(transition, r_values, sides=sides)
        finally:
            # Validation itself can solve missing seam points. Preserve those
            # points on cancellation or rejection before interpolation starts.
            self.save()

    def _surfaces(self, transition, r_values, *, sides):
        from .freeform import _tensor_surface
        from .face_groups import FaceGroupProjector
        if not isinstance(transition, TransitionRows) or not point_fingerprints_match(
                transition.point_fingerprint, self.signature):
            raise ValueError('Transition rows do not match the current original geometry and point algorithm')
        domain = tuple(map(float, transition.source_domain))
        if len(domain) != 4 or not np.isfinite(domain).all():
            raise ValueError('Transition rows have an invalid source domain')
        s0, s1, t0, t1 = domain
        if not (0 <= s0 < s1 <= 1 and 0 <= t0 < t1 <= 1):
            raise ValueError('Transition rows have an invalid source domain')
        coordinates = np.asarray(transition.coordinates, dtype=float)
        stored_points = np.asarray(transition.points, dtype=float)
        if (coordinates.ndim != 2 or coordinates.shape[1] != 2 or len(coordinates) < 4
                or not np.isfinite(coordinates).all() or not np.all(np.diff(coordinates[:, 1]) > 0)
                or coordinates[0, 1] != t0 or coordinates[-1, 1] != t1
                or np.any(coordinates[:, 0] <= s0) or np.any(coordinates[:, 0] >= s1)
                or stored_points.shape != (len(coordinates), 3) or not np.isfinite(stored_points).all()):
            raise ValueError('Transition rows must be ordered and remain inside their original source domain')
        index = transition.selected_face_index
        if type(index) is not int or not 0 <= index < len(self.faces):
            raise ValueError('Transition rows have an invalid original selected face')
        selected_face = self.faces[index]
        if not any(selected_face.IsSame(face) for face in self.groups[1]):
            raise ValueError('Transition rows select a face outside the original opposing group')
        others = tuple(face for face in self.groups[1] if not face.IsSame(selected_face))
        if not others:
            raise ValueError('Transition rows require competing original opposing faces')
        selected, other = self.projector_type((selected_face,)), self.projector_type(others)
        def difference(xyz):
            return np.linalg.norm(xyz-other(xyz))-np.linalg.norm(xyz-selected(xyz))
        for (s, t), stored_point in zip(coordinates, stored_points):
            if difference(self.point(s0, t)) >= 0 or difference(self.point(s1, t)) <= 0:
                raise ValueError('Transition rows do not retain the selected original-face bracket direction')
            actual = self.point(s, t)
            if not np.allclose(actual, stored_point, rtol=0., atol=1e-10):
                raise ValueError('Transition row positions disagree with the original normal-root points')
            if abs(difference(actual)) > 1e-7:
                raise ValueError('Transition row is not on the selected original-face distance boundary')
        r = np.asarray(r_values, dtype=float)
        if (r.ndim != 1 or len(r) < 4 or not np.isfinite(r).all()
                or not np.all(np.diff(r) > 0) or r[0] != 0. or r[-1] != 1.):
            raise ValueError('Patch parameters must span zero to one in increasing order')
        if not sides or any(type(side) is not int or side not in (0, 1) for side in sides):
            raise ValueError('Select the left side, right side, or both')
        t_values = (coordinates[:, 1]-t0)/(t1-t0)
        result = []
        for side in sides:
            values = np.asarray([
                [self.point(s0+(s-s0)*fraction if side == 0 else s+(s1-s)*fraction, t)
                 for s, t in coordinates] for fraction in r
            ])
            result.append((_tensor_surface(r, t_values, values), values))
        return result
