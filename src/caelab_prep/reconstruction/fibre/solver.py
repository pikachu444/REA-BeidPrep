"""Independent small-strain Tet4/Hex8 design check in mm, N and MPa.

The nonlinear relation is a total-strain, associated Hill secant law. It is
appropriate for proportional monotonic loading, not cyclic plasticity, contact,
large deformation or dynamic analysis. This is not an OptiStruct replacement.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import itertools
import warnings
import numpy as np
from scipy.optimize import brentq
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve, MatrixRankWarning
from .mechanics import Orthotropy, HillYield, basis_matrix, rotate_stiffness, rotate_stress, stress_tensor, tensor_stress
from .curves import HardeningCurve
from .failure import BiquadraticFailure


def _readonly(value, dtype=float):
    a = np.array(value, dtype=dtype, copy=True)
    a.flags.writeable = False
    return a


def _ids(value, count, label):
    a = np.arange(1, count + 1) if value is None else np.asarray(value)
    if a.shape != (count,) or a.dtype.kind not in 'iu' or np.any(a < 1) or len(np.unique(a)) != count:
        raise ValueError(f'{label} must contain unique positive integers')
    return _readonly(a, np.int64)


@dataclass(frozen=True)
class FEMMesh:
    points: np.ndarray
    tetra: np.ndarray | None = None
    hexa: np.ndarray | None = None
    node_ids: np.ndarray | None = None
    element_ids: np.ndarray | None = None

    def __post_init__(self):
        p = np.asarray(self.points, float)
        if p.ndim != 2 or p.shape[1] != 3 or len(p) < 4 or not np.isfinite(p).all():
            raise ValueError('Mesh points must be finite Nx3 coordinates in mm')
        object.__setattr__(self, 'points', _readonly(p))
        for name, width in (('tetra', 4), ('hexa', 8)):
            raw = getattr(self, name)
            a = np.empty((0, width), np.int64) if raw is None else np.asarray(raw)
            if a.ndim != 2 or a.shape[1] != width or a.dtype.kind not in 'iu' or np.any(a < 0) or np.any(a >= len(p)):
                raise ValueError(f'{name} connectivity must be integer Mx{width} point indices')
            if any(len(set(row)) != width for row in a):
                raise ValueError('An element cannot repeat nodes')
            object.__setattr__(self, name, _readonly(a, np.int64))
        if not self.count:
            raise ValueError('At least one Tet4 or Hex8 element is required')
        object.__setattr__(self, 'node_ids', _ids(self.node_ids, len(p), 'Node IDs'))
        object.__setattr__(self, 'element_ids', _ids(self.element_ids, self.count, 'Element IDs'))

    @property
    def count(self):
        return len(self.tetra) + len(self.hexa)

    @property
    def cells(self):
        return [*self.tetra, *self.hexa]


@dataclass
class MaterialField:
    materials: Orthotropy | tuple
    hardening: HardeningCurve | tuple | None = None
    hill: HillYield | tuple | None = None
    axes: np.ndarray | None = None
    break_strains: np.ndarray | None = None
    directional_hardening: object | None = None
    anisotropy_weights: np.ndarray | None = None

    def directional_weights(self,count):
        if self.directional_hardening is None:return np.zeros(count)
        if self.anisotropy_weights is None:raise ValueError('Directional hardening requires explicit element anisotropy weights')
        w=np.broadcast_to(np.asarray(self.anisotropy_weights,float),(count,))
        if not np.isfinite(w).all() or np.any((w<0)|(w>1)):raise ValueError('Anisotropy weights must lie in [0,1]')
        return w

    def resolved(self, count):
        def expand(value, cls, default=None):
            if value is None:
                if cls is Orthotropy:raise ValueError('At least one elastic material is required')
                return (default,) * count
            values = (value,) * count if isinstance(value, cls) else tuple(value)
            if len(values) != count or any(not isinstance(v, cls) for v in values):
                raise ValueError(f'Provide one {cls.__name__} or one per element')
            return values
        materials = expand(self.materials, Orthotropy)
        curves = expand(self.hardening, HardeningCurve)
        if self.directional_hardening is not None:
            from .directional_hardening import DirectionalHardening
            if not isinstance(self.directional_hardening,DirectionalHardening):raise ValueError('Invalid directional hardening law')
            self.directional_weights(count)
            if any(c is not None and not np.isclose(c.modulus,self.directional_hardening.modulus) for c in curves):raise ValueError('Directional and master elastic moduli must agree')
            curves=(self.directional_hardening.master_curve(),)*count
        hills = expand(self.hill, HillYield, HillYield())
        axes = np.repeat(np.eye(3)[None], count, axis=0) if self.axes is None else np.asarray(self.axes, float)
        if axes.shape == (3, 3):
            axes = np.repeat(axes[None], count, axis=0)
        if axes.shape != (count, 3, 3):
            raise ValueError('Axes must contain one right-handed 3x3 frame per element')
        for q in axes:
            basis_matrix(q)
        breaks = None
        failure_strains=self.break_strains
        if failure_strains is None and self.directional_hardening is not None:
            failure_strains=self.directional_hardening.failure_strains(self.directional_weights(count))
        if failure_strains is not None:
            b = np.asarray(failure_strains, float)
            if b.ndim == 1:
                b = np.repeat(b[None], count, axis=0)
            if len(b) != count:
                raise ValueError('Failure strains must match the element count')
            breaks = tuple(BiquadraticFailure(row) for row in b)
        return materials, curves, hills, axes, breaks


@dataclass(frozen=True)
class StepResult:
    """Element stress/strain are volume means; failure is an integration-point OR.

    strain_energy is the secant estimate 0.5*integral(strain:stress), not the
    accumulated path-dependent work of nonlinear deformation.
    """
    level: float
    displacement: np.ndarray
    reaction: np.ndarray
    strain: np.ndarray
    stress: np.ndarray
    equivalent_stress: np.ndarray
    plastic_strain: np.ndarray
    failed: np.ndarray
    outside_curve: np.ndarray
    residual: float
    iterations: int
    converged: bool
    strain_energy: float


@dataclass
class SolverResult:
    status: str
    steps: list[StepResult] = field(default_factory=list)
    message: str = ''
    node_ids: np.ndarray | None = None
    element_ids: np.ndarray | None = None
    backend: str = 'independent-small-strain-fem'

    @property
    def last(self):
        return self.steps[-1] if self.steps else None


def strain_matrix(gradient):
    """Engineering-shear B from nodal shape-function gradients (nodes x 3)."""
    g = np.asarray(gradient)
    b = np.zeros((6, 3 * len(g)))
    for n, (x, y, z) in enumerate(g):
        b[:, 3*n:3*n+3] = [[x, 0, 0], [0, y, 0], [0, 0, z], [y, x, 0], [0, z, y], [z, 0, x]]
    return b


_HEX_SIGNS = np.array([[-1,-1,-1], [1,-1,-1], [1,1,-1], [-1,1,-1],
                       [-1,-1,1], [1,-1,1], [1,1,1], [-1,1,1]])


def integration_points(points):
    """Return (B, integration-volume) pairs; refuse inverted/degenerate cells."""
    p = np.asarray(points, float)
    scale = np.linalg.norm(p.max(0) - p.min(0))
    floor = max(scale**3 * 1e-12, np.finfo(float).tiny)
    if len(p) == 4:
        j = (p[1:] - p[0]).T
        determinant = np.linalg.det(j)
        if determinant <= floor:
            raise ValueError('Inverted or degenerate Tet4 element')
        natural = np.array([[-1,-1,-1], [1,0,0], [0,1,0], [0,0,1]])
        return [(strain_matrix(natural @ np.linalg.inv(j)), determinant / 6)]
    if len(p) != 8:
        raise ValueError('Only Tet4 and Hex8 elements are supported')
    result = []
    for q in itertools.product((-1/np.sqrt(3), 1/np.sqrt(3)), repeat=3):
        terms = 1 + _HEX_SIGNS * q
        grad = np.array([_HEX_SIGNS[:,d] * terms[:,(d+1)%3] * terms[:,(d+2)%3] / 8 for d in range(3)]).T
        j = p.T @ grad
        determinant = np.linalg.det(j)
        if determinant <= floor:
            raise ValueError('Inverted or degenerate Hex8 integration point')
        result.append((strain_matrix(grad @ np.linalg.inv(j)), determinant))
    return result


def local_strain(strain, axes):
    value = np.array(strain, float, copy=True)
    value[3:] *= .5
    out = tensor_stress(axes.T @ stress_tensor(value) @ axes)
    out[3:] *= 2
    return out


def _constitutive_local(e, material, curve, hill):
    compliance = material.compliance()
    elastic = material.stiffness()
    flow = (hill or HillYield()).flow_matrix()
    trial = elastic @ e
    trial_q = float(np.sqrt(max(trial @ flow @ trial, 0)))
    plastic = 0.
    q = trial_q
    stress = trial
    secant = tangent = elastic
    outside = False
    if curve is not None and trial_q > 0:
        table = curve.plastic_table()
        pgrid = table[:,0]
        levels = table[:,1] * (material.young[0]/curve.modulus)
        if trial_q > levels[0]:
            def at_plastic(p):
                target = float(np.interp(p,pgrid,levels))
                c = np.linalg.inv(compliance + p/target*flow)
                s = c @ e
                return float(np.sqrt(max(s@flow@s,0))-target)
            if at_plastic(pgrid[-1]) <= 0:
                plastic = brentq(at_plastic,0.,pgrid[-1],xtol=1e-14,rtol=1e-13)
                q = float(np.interp(plastic,pgrid,levels))
                secant = np.linalg.inv(compliance + plastic/q*flow)
                stress = secant @ e
                j = int(np.clip(np.searchsorted(pgrid,plastic,side='right')-1,0,len(pgrid)-2))
                hardening = (levels[j+1]-levels[j])/(pgrid[j+1]-pgrid[j])
                v = flow @ stress
                cv = secant @ v
                numerator = q-plastic*hardening
                denominator = hardening*q**3+numerator*(v@cv)
                tangent = secant-numerator/denominator*np.outer(cv,cv) if denominator>1e-100 else secant
            else:
                # The measured plastic domain is exhausted. A capped endpoint
                # gives a finite diagnostic state, explicitly marked invalid.
                plastic = float(pgrid[-1])
                def at_stress(value):
                    c=np.linalg.inv(compliance+plastic/value*flow);s=c@e
                    return float(np.sqrt(max(s@flow@s,0))-value)
                q = brentq(at_stress,float(levels[-1]),trial_q,xtol=max(1e-12,trial_q*1e-13),rtol=1e-13)
                secant = np.linalg.inv(compliance+plastic/q*flow)
                stress = secant @ e
                v = flow @ stress
                tangent = np.linalg.inv(compliance+plastic/q*flow-plastic/q**3*np.outer(v,v))
                outside = True
    return {'stress':stress,'tangent':tangent,'secant':secant,'equivalent_stress':q,
            'plastic_strain':plastic,'outside_curve':outside}


def constitutive(strain, material, curve=None, hill=None, axes=None, *,
                 directional_hardening=None, anisotropy_weight=1.):
    """Associated Hill secant response, with an optional measured directional law.

    The scalar plastic-strain solve handles flat hardening segments. Directional
    hardening additionally converges the current stress direction; its full
    tangent is numerically differentiated because the direction also changes.
    """
    frame = np.eye(3) if axes is None else basis_matrix(axes)
    strain = np.asarray(strain,float)
    if strain.shape!=(6,) or not np.isfinite(strain).all():
        raise ValueError('Strain must be a finite six-component engineering vector')
    e = local_strain(strain,frame)
    if directional_hardening is None:
        state = _constitutive_local(e,material,curve,hill)
    else:
        from .directional_hardening import direction_measure
        law = directional_hardening
        def response(local):
            direction = float(direction_measure(material.stiffness()@local))
            for _ in range(80):
                coefficients=law.coefficients(direction,anisotropy_weight)
                state=_constitutive_local(local,material,law.curve_at(coefficients),hill)
                new=float(direction_measure(state['stress']))
                if abs(new-direction)<1e-11 or state['plastic_strain']==0:
                    return state
                direction=.5*(direction+new)
            raise ValueError('Directional hardening did not reach a consistent stress direction')
        state=response(e)
        if state['plastic_strain']>0:
            delta=max(1e-8,np.linalg.norm(e)*1e-6)
            state['tangent']=np.column_stack([(response(e+np.eye(6)[j]*delta)['stress']-response(e-np.eye(6)[j]*delta)['stress'])/(2*delta) for j in range(6)])
    local_stress=state['stress'].copy()
    return dict(state,stress=rotate_stress(local_stress,frame,to_local=False),
                tangent=rotate_stiffness(state['tangent'],frame),secant=rotate_stiffness(state['secant'],frame),
                local_stress=local_stress,local_strain=e)


def _boundary(mesh, constraints, loads):
    n = len(mesh.points)
    f = np.asarray(loads, float)
    if f.shape != (n,3) or not np.isfinite(f).all():
        raise ValueError('Loads must be finite Nx3 nodal forces in N')
    values = {}
    for (node, axis), value in constraints.items():
        if not isinstance(node, (int,np.integer)) or not 0 <= node < n or not isinstance(axis,(int,np.integer)) or axis not in (0,1,2) or not np.isfinite(value):
            raise ValueError('Constraints map (point index, axis 0..2) to finite displacement in mm')
        values[3*node+axis] = float(value)
    # Each disconnected solid component needs its own six rigid modes removed.
    parent = list(range(n))
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    used = set()
    for cell in mesh.cells:
        used.update(map(int,cell))
        for node in cell[1:]:
            parent[find(int(node))] = find(int(cell[0]))
    if len(used) != n:
        raise ValueError('Mesh contains unused nodes with no stiffness')
    components = {}
    for node in range(n):
        components.setdefault(find(node),[]).append(node)
    for nodes in components.values():
        origin = mesh.points[nodes].mean(0)
        length = max(np.linalg.norm(np.ptp(mesh.points[nodes],axis=0)),1e-30)
        rigid = []
        for node in nodes:
            x,y,z = (mesh.points[node]-origin)/length
            rotation = np.array([[0,z,-y],[-z,0,x],[y,-x,0]])
            modes = np.c_[np.eye(3),rotation]
            rigid.extend(modes[axis] for axis in range(3) if 3*node+axis in values)
        if len(rigid)<6 or np.linalg.matrix_rank(rigid,tol=1e-10)<6:
            raise ValueError('Constraints do not remove all six rigid-body modes of every connected component')
    fixed = np.array(sorted(values), int)
    if len(fixed) < 6:
        raise ValueError('Constraints do not remove all six rigid-body modes')
    return f.ravel(), fixed, np.array([values[k] for k in fixed]), np.setdiff1d(np.arange(3*n), fixed)


def solve(mesh, material, constraints, loads, *, steps=10, tolerance=1e-7,
          max_iterations=60, stop_at_failure=True, progress=None, cancelled=None):
    """Solve proportional monotonic loads; return only measured convergence.

    ``constraints[(point_index, axis)] = final displacement``. Zero means fixed.
    Cell results follow mesh.element_ids (Tet4 then Hex8). Failed integration
    points are never hidden by averaging the element stress.
    """
    if type(steps) is not int or steps < 1 or type(max_iterations) is not int or max_iterations < 1 or not 0 < tolerance < .1:
        raise ValueError('Invalid solve step count, tolerance or iteration limit')
    mats, curves, hills, axes, breaks = material.resolved(mesh.count)
    directional_weights = material.directional_weights(mesh.count)
    force, fixed, prescribed, free = _boundary(mesh, constraints, loads)
    cells = mesh.cells
    gps = [integration_points(mesh.points[c]) for c in cells]
    dofs = [np.array([3*n+d for n in c for d in range(3)]) for c in cells]
    volumes = np.array([sum(w for _,w in points) for points in gps])
    rows = np.concatenate([np.repeat(d,len(d)) for d in dofs])
    columns = np.concatenate([np.tile(d,len(d)) for d in dofs])
    ndof = len(force)
    result = SolverResult('nonconverged', node_ids=mesh.node_ids, element_ids=mesh.element_ids)
    u = np.zeros(ndof)

    def evaluate(displacement):
        stiffness = []; internal = np.zeros(ndof); records = []
        for index,(d,points) in enumerate(zip(dofs,gps)):
            if cancelled and cancelled():
                raise InterruptedError('Design check cancelled')
            ke = np.zeros((len(d),len(d))); fe = np.zeros(len(d)); record = []
            for b,w in points:
                strain = b @ displacement[d]
                state = constitutive(strain,mats[index],curves[index],hills[index],axes[index],directional_hardening=material.directional_hardening,anisotropy_weight=directional_weights[index])
                stress = state['stress']
                ke += b.T @ state['tangent'] @ b*w
                fe += b.T @ stress*w
                failed = state['outside_curve']
                if curves[index] is not None:
                    end = float(curves[index].plastic_table()[-1,0])
                    if breaks is not None:
                        end = float(breaks[index].strain(state['local_stress'])[0])
                    plastic = state['plastic_strain']
                    q = state['equivalent_stress']
                    elastic_work = state['local_stress'] @ mats[index].compliance() @ state['local_stress'] / max(q,1e-30)
                    failed |= plastic >= end*(1-1e-12) or (plastic>0 and elastic_work/max(elastic_work+plastic,1e-30)<.05)
                record.append((strain,state,w,bool(failed)))
            stiffness.append(ke.ravel());np.add.at(internal,d,fe);records.append(record)
        k = coo_matrix((np.concatenate(stiffness),(rows,columns)),shape=(ndof,ndof)).tocsr()
        return k, internal, records

    try:
        for step in range(1,steps+1):
            level = step/steps
            u[fixed] = prescribed*level
            target = force*level
            converged = False
            for iteration in range(1,max_iterations+1):
                k, internal, records = evaluate(u)
                residual = target-internal
                norm = np.linalg.norm(residual[free]) / max(np.linalg.norm(target[free]),np.linalg.norm(internal[fixed]),1.)
                if norm <= tolerance:
                    converged = True
                    break
                with warnings.catch_warnings():
                    warnings.simplefilter('error',MatrixRankWarning)
                    try:
                        delta = spsolve(k[free][:,free],residual[free])
                    except (MatrixRankWarning,RuntimeError) as exc:
                        raise ValueError('Singular stiffness: disconnected mesh or insufficient constraints') from exc
                if not np.isfinite(delta).all():
                    raise ValueError('Singular or nonfinite stiffness solution')
                # A backtracking Newton step controls jumps across curve knots.
                old_norm = np.linalg.norm(residual[free])
                for power in range(12):
                    candidate = u.copy();candidate[free] += delta*(.5**power)
                    _,candidate_internal,_ = evaluate(candidate)
                    if np.linalg.norm((target-candidate_internal)[free]) < old_norm or power==11:
                        u = candidate
                        break
                if progress:
                    progress({'step':step,'steps':steps,'iteration':iteration,'residual':norm,'level':level})
            k, internal, records = evaluate(u)
            residual = float(np.linalg.norm((target-internal)[free]) / max(np.linalg.norm(target[free]),np.linalg.norm(internal[fixed]),1.))
            converged = residual <= tolerance
            strain = [];stress = [];eq = [];plastic = [];failed = [];outside = []
            energy = 0.
            for index,record in enumerate(records):
                strain.append(sum(e*w for e,s,w,f in record)/volumes[index])
                stress.append(sum(s['stress']*w for e,s,w,f in record)/volumes[index])
                eq.append(max(s['equivalent_stress'] for e,s,w,f in record))
                plastic.append(max(s['plastic_strain'] for e,s,w,f in record))
                failed.append(any(f for e,s,w,f in record))
                outside.append(any(s['outside_curve'] for e,s,w,f in record))
                energy += sum(.5*float(e@s['stress'])*w for e,s,w,f in record)
            result.steps.append(StepResult(level,_readonly(u.reshape(-1,3)),_readonly((internal-target).reshape(-1,3)),
                _readonly(strain),_readonly(stress),_readonly(eq),_readonly(plastic),_readonly(failed,bool),_readonly(outside,bool),
                residual,iteration,converged,energy))
            if not converged:
                result.status='nonconverged';result.message='Equilibrium tolerance was not reached.';return result
            if any(failed) and stop_at_failure:
                result.status='failure';result.message='A material failure or measured-curve limit was reached.';return result
        result.status='failure' if any(np.any(s.failed) for s in result.steps) else 'converged'
        result.message='Proportional small-strain equilibrium solved.'
    except InterruptedError as exc:
        result.status='cancelled';result.message=str(exc)
    return result
