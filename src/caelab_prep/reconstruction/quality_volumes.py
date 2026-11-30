"""Quadratic tetrahedron and collapsed-brick pyramid quality.

Coordinates use the application's positive determinant tetrahedron ordering.
Tet10 midsides follow edges 01, 12, 20, 03, 13, 23. A pyramid has its four
base nodes in counterclockwise order when viewed from the apex.

The characteristic lengths follow the public OpenCourant Starter formulae
in s10len3.F (default integration) and sdlen3.F / s8zderi3.F. These are
element estimates before the Engine's timestep scaling factor. Undefined
Tet10 inverse Jacobians are reported explicitly, never replaced by Tet4
lengths or a fabricated positive timestep.
"""
from __future__ import annotations

from itertools import combinations, product
import numpy as np

_TINY = 1e-300
_TET_EDGES = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
_FACES = ((1, 2, 3), (0, 2, 3), (0, 1, 3), (0, 1, 2))
_DEFAULT_MATERIAL = dict(E=210000., nu=.3, rho=7.85e-9, qb=.05)


def _coordinates(coords, width):
    from ..application.storage import require_memory
    raw = np.asarray(coords)
    if raw.ndim != 3 or raw.shape[1:] != (width, 3):
        raise ValueError(f'Expected an (elements, {width}, 3) coordinate array.')
    if raw.dtype.kind not in 'fiu':
        raise ValueError('Element coordinates must be real numeric values.')
    # Simultaneous FE gradients, Jacobians, inverses, quadrature and outputs.
    require_memory(len(raw) * 8 * (width * 3 + 8 * 9 + 4 * 10 * 3 + 160),
                   label='Volume element quality arrays')
    xyz = np.asarray(raw, dtype=float)
    if not np.isfinite(xyz).all():
        raise ValueError('Element coordinates must be finite.')
    return xyz


def _parameter(value, count, name):
    array = np.asarray(value)
    if array.dtype.kind not in 'fiu' or array.shape not in ((), (count,)):
        raise ValueError(f'{name} must be a real scalar or one value per element.')
    result = np.broadcast_to(array.astype(float), (count,))
    if not np.isfinite(result).all():
        raise ValueError(f'{name} must be finite.')
    return result


def _time_step(length, material):
    values = dict(_DEFAULT_MATERIAL)
    if material is not None:
        if not isinstance(material, dict):
            raise ValueError('Material must be a mapping of E, nu, rho and qb.')
        values.update(material)
    E, nu, rho, qb = (_parameter(values[key], len(length), key)
                      for key in ('E', 'nu', 'rho', 'qb'))
    if np.any(E <= 0) or np.any(rho <= 0) or np.any((nu <= -1) | (nu >= .5)) or np.any(qb < 0):
        raise ValueError('Require E > 0, rho > 0, -1 < nu < 0.5 and qb >= 0.')
    speed = np.sqrt(E / rho * ((1 - nu) / ((1 + nu) * (1 - 2 * nu))))
    return length * (np.hypot(1., qb) - qb) / speed


def _tetra_shape(xyz):
    """Corner geometry shared by higher-order and pyramid metrics."""
    jac = np.transpose(xyz[:, 1:] - xyz[:, :1], (0, 2, 1))
    volume = np.linalg.det(jac) / 6
    area = np.empty((len(xyz), 4))
    outward = np.empty((len(xyz), 4, 3))
    for opposite, (a, b, c) in enumerate(_FACES):
        normal = np.cross(xyz[:, b] - xyz[:, a], xyz[:, c] - xyz[:, a])
        area[:, opposite] = np.linalg.norm(normal, axis=1) / 2
        direction = np.einsum('mi,mi->m', normal, xyz[:, a] - xyz.mean(axis=1))
        outward[:, opposite] = normal * np.sign(direction)[:, None]
    heights = 3 * np.abs(volume[:, None]) / np.maximum(area, _TINY)
    length = np.min(heights, axis=1)
    edges = np.column_stack([np.linalg.norm(xyz[:, b] - xyz[:, a], axis=1)
                             for a, b in _TET_EDGES])
    dihedral = []
    for a, b in combinations(range(4), 2):
        normals = outward[:, [a, b]]
        norm_product = np.linalg.norm(normals[:, 0], axis=1) * np.linalg.norm(normals[:, 1], axis=1)
        cosine = np.einsum('mi,mi->m', normals[:, 0], normals[:, 1]) / np.maximum(norm_product, _TINY)
        dihedral.append(180 - np.degrees(np.arccos(np.clip(cosine, -1, 1))))
    angles = np.column_stack(dihedral)
    regular_collapse = np.sqrt(2 / 3) / np.sqrt(np.sqrt(3) / 4)
    return {'volume': volume,
            'aspect': edges.max(axis=1) / np.maximum(length, _TINY) * np.sqrt(2 / 3),
            'min_dihedral': angles.min(axis=1), 'max_dihedral': angles.max(axis=1),
            'collapse': np.min(heights / np.sqrt(np.maximum(area, _TINY)), axis=1) / regular_collapse,
            'char_length': length}


def _tet10_derivatives(barycentric):
    # N_i = L_i(2 L_i - 1), N_ij = 4 L_i L_j, with L0=1-r-s-t.
    basis = np.vstack((-np.ones((1, 3)), np.eye(3)))
    corners = (4 * barycentric - 1)[:, :, None] * basis[None]
    mids = np.stack([4 * (barycentric[:, a, None] * basis[b] +
                          barycentric[:, b, None] * basis[a])
                     for a, b in _TET_EDGES], axis=1)
    return np.concatenate((corners, mids), axis=1)


def tet10_metrics(coords, material=None):
    """Return per-element metrics; singular Gauss Jacobians give NaN length/dt.

    ``undefined_char_length`` identifies that explicit numerical failure.
    The corner volume remains signed even for curved midside geometry.
    Material parameters accept scalars or arrays of length M.
    """
    xyz = _coordinates(coords, 10)
    result = _tetra_shape(xyz[:, :4])
    low = (5 - np.sqrt(5)) / 20
    quadrature = np.full((4, 4), low)
    np.fill_diagonal(quadrature, 1 - 3 * low)
    derivatives = _tet10_derivatives(np.vstack((quadrature, np.eye(4))))
    jacobian = np.einsum('mni,qnj->mqij', xyz, derivatives)
    determinants = np.linalg.det(jacobian)
    largest = determinants.max(axis=1)
    result['jacobian_ratio'] = np.full(len(xyz), -1.)
    np.divide(determinants.min(axis=1), largest, out=result['jacobian_ratio'], where=largest > 0)
    integration = jacobian[:, :4]
    integration_det = determinants[:, :4]
    singular = (integration_det == 0) | ~np.isfinite(integration_det)
    inverse = np.full_like(integration, np.nan)
    inverse[~singular] = np.linalg.inv(integration[~singular])
    gradient = np.einsum('qnj,mqji->mqni', derivatives[:4], inverse)
    weights = np.abs(integration_det) / 24
    energy = np.einsum('mq,mqni,mqni->mn', weights, gradient, gradient)
    bound = np.maximum(32 * energy[:, :4].max(axis=1), (48 / 7) * energy[:, 4:].max(axis=1))
    result['char_length'] = np.sqrt(2 * weights.sum(axis=1) / np.maximum(bound, _TINY))
    result['undefined_char_length'] = singular.any(axis=1)
    result['dt'] = _time_step(result['char_length'], material)
    return result


def _brick_derivatives(point):
    signs = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
                      [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]])
    factors = 1 + signs * point
    return np.column_stack([signs[:, axis] * np.prod(factors[:, [i for i in range(3) if i != axis]], axis=1) / 8
                            for axis in range(3)])


def pyramid_metrics(coords, material=None, isolid=17):
    """Collapsed /BRICK quality with exact formulation-dependent length.

    Isolid 0/1/2/24 uses the one-point rule; all other values use the full
    integration estimate. Inverted full-integration lengths stay negative.
    ``warp`` is the largest angle across either base diagonal in degrees.
    """
    xyz = _coordinates(coords, 5)
    count = len(xyz)
    if material is not None and not isinstance(material, dict):
        raise ValueError('Material must be a mapping of E, nu, rho and qb.')
    formulation = _parameter((material or {}).get('isolid', isolid), count, 'isolid')
    if np.any(formulation != np.floor(formulation)):
        raise ValueError('isolid must be an integer formulation number.')
    corners = np.stack([xyz[:, [k, (k + 1) % 4, (k - 1) % 4, 4]] for k in range(4)], axis=1)
    tetra = _tetra_shape(corners.reshape(-1, 4, 3))
    volumes = tetra['volume'].reshape(count, 4)
    result = {'volume': np.where(np.all(volumes > 0, axis=1), volumes.sum(axis=1) / 2, volumes.min(axis=1))}
    for key, reduction in (('aspect', np.max), ('min_dihedral', np.min), ('max_dihedral', np.max), ('collapse', np.min)):
        result[key] = reduction(tetra[key].reshape(count, 4), axis=1)
    warps = []
    for a, b, c, d in ((0, 1, 2, 3), (1, 2, 3, 0)):
        first = np.cross(xyz[:, b] - xyz[:, a], xyz[:, c] - xyz[:, a])
        second = np.cross(xyz[:, c] - xyz[:, a], xyz[:, d] - xyz[:, a])
        cosine = np.einsum('mi,mi->m', first, second) / np.maximum(np.linalg.norm(first, axis=1) * np.linalg.norm(second, axis=1), _TINY)
        warps.append(np.degrees(np.arccos(np.clip(cosine, -1, 1))))
    result['warp'] = np.maximum(*warps)
    brick = xyz[:, [0, 1, 2, 3, 4, 4, 4, 4]]
    centre = np.einsum('mni,nj->mij', brick, _brick_derivatives(np.zeros(3)))
    one_point = np.isin(formulation, (0, 1, 2, 24))
    face_areas = [np.linalg.norm(np.cross(xyz[:, 2] - xyz[:, 0], xyz[:, 3] - xyz[:, 1]), axis=1) / 2]
    face_areas.extend(np.linalg.norm(np.cross(xyz[:, 4] - xyz[:, k], xyz[:, 4] - xyz[:, (k + 1) % 4]), axis=1) / 2 for k in range(4))
    one_length = np.abs(8 * np.linalg.det(centre)) / np.maximum(np.max(face_areas, axis=0), _TINY)
    cross_bound = np.max([np.linalg.norm(np.cross(centre[:, :, a], centre[:, :, b]), axis=1)
                          for a, b in combinations(range(3), 2)], axis=0)
    minimum_det = np.full(count, np.inf)
    for point in product((-1 / np.sqrt(3), 1 / np.sqrt(3)), repeat=3):
        jac = np.einsum('mni,nj->mij', brick, _brick_derivatives(np.asarray(point)))
        minimum_det = np.minimum(minimum_det, np.linalg.det(jac))
    full_length = 2 * minimum_det / np.maximum(cross_bound, _TINY)
    result['char_length'] = np.where(one_point, one_length, full_length)
    result['undefined_char_length'] = ~np.isfinite(result['char_length'])
    result['dt'] = _time_step(result['char_length'], material)
    return result
