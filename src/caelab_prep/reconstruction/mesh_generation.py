"""Qt-free mesh candidates shared by desktop and automated workflows.

The request owns its input snapshot. Strategies own the numerical operation;
the service owns dispatch, cancellation boundaries and quality evaluation.
Document changes remain in the existing adoption command.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, Protocol

import numpy as np

from .meshing_process import check_cancelled
from .native.quad import QuadOptions, quad_face, smooth_mesh, element_metrics
from .native.tetra import quality_values as tetra_quality_values


@dataclass
class MeshCandidate:
    points: np.ndarray
    blocks: dict[str, np.ndarray]
    qualities: list[tuple[int, str, float]]
    stamp: tuple
    name: str
    diagnostic: str


def vertex_normals(points, triangles):
    normals = np.zeros_like(points)
    for triangle in triangles:
        a, b, c = points[triangle]
        cross = np.cross(b - a, c - a)
        for vertex in triangle:
            normals[vertex] += cross
    lengths = np.linalg.norm(normals, axis=1)
    normals /= np.maximum(lengths[:, None], 1e-300)
    normals[lengths <= 1e-300] = [0, 0, 1]
    return normals


def _snapshot(array):
    value = np.array(array, copy=True)
    value.setflags(write=False)
    return value


@dataclass(frozen=True)
class MeshGenerationRequest:
    source: tuple
    mode: str
    options: QuadOptions
    stamp: tuple
    name: str
    fixed_ids: frozenset = field(default_factory=frozenset)
    locked_ids: tuple = ()
    node_sizes: Mapping | None = None
    tetra_options: Mapping = field(default_factory=dict)
    tetra_surface: tuple | None = None

    @classmethod
    def capture(cls, source, mode, options, *, stamp, name, fixed_ids=(),
                locked_ids=(), node_sizes=None, tetra_options=None, tetra_surface=None):
        xyz, triangles, quads, identifiers = source
        return cls(
            (_snapshot(xyz), _snapshot(triangles), _snapshot(quads), tuple(identifiers)),
            mode, options, tuple(stamp), name, frozenset(fixed_ids),
            tuple(tuple(edge) for edge in locked_ids),
            MappingProxyType(dict(node_sizes)) if node_sizes is not None else None,
            MappingProxyType(deepcopy(dict(tetra_options or {}))),
            tuple(_snapshot(a) for a in tetra_surface) if tetra_surface is not None else None,
        )


class _SurfaceInput:
    """Validated local constraints over a captured source, without document IDs."""

    def __init__(self, request):
        self.xyz, self.triangles, self.quads, identifiers = request.source
        self.mapping = {value: index for index, value in enumerate(identifiers)}
        missing = request.fixed_ids - self.mapping.keys()
        if missing:
            raise ValueError(f"Fixed node IDs are outside the source: {sorted(missing)[:8]}")
        self.fixed = np.array([value in request.fixed_ids for value in identifiers], np.uint8)
        self.split = np.vstack((self.triangles, self.quads[:, [0, 1, 2]], self.quads[:, [0, 2, 3]]))
        self.normals = vertex_normals(self.xyz, self.split)
        self.edges = []
        for a, b in request.locked_ids:
            if a not in self.mapping or b not in self.mapping:
                raise ValueError("A preserved edge contains a node outside the source.")
            self.edges.append([self.mapping[a], self.mapping[b]])


class MeshStrategy(Protocol):
    def generate(self, source, request, *, cancel=None): ...


class QuadSurfaceStrategy:
    def generate(self, source, request, *, cancel=None):
        sizes = None
        if request.node_sizes is not None:
            if request.options.target_size <= 0:
                raise ValueError("Set a positive target size before adding local sizes.")
            sizes = np.full(len(source.xyz), request.options.target_size)
            for node, value in request.node_sizes.items():
                if node not in source.mapping:
                    raise ValueError(f"Local-size node {node} is outside the source.")
                sizes[source.mapping[node]] = value
        check_cancelled(cancel)
        result = quad_face(source.xyz, source.normals, source.split, source.fixed,
                           options=request.options,
                           locked_edges=np.asarray(source.edges, np.int32).reshape(-1, 2),
                           node_sizes=sizes)
        return result.xyz, {"triangle": result.triangles, "quad": result.quads}, result.diagnostic


class SmoothSurfaceStrategy:
    def generate(self, source, request, *, cancel=None):
        counts = Counter(
            tuple(sorted((int(cell[i]), int(cell[(i + 1) % len(cell)]))))
            for cell in [*source.triangles, *source.quads] for i in range(len(cell))
        )
        for edge, count in counts.items():
            if count == 1:
                source.fixed[list(edge)] = 1
        for edge in source.edges:
            if tuple(sorted(edge)) not in counts:
                raise ValueError("A preserved edge is absent from the source.")
            source.fixed[edge] = 1
        check_cancelled(cancel)
        points = smooth_mesh(source.xyz, source.normals, source.triangles, source.quads,
                             source.fixed, options=request.options)
        return points, {"triangle": source.triangles, "quad": source.quads}, (
            "Mixed mesh smoothed; boundary and fixed nodes preserved.")


class TetraVolumeStrategy:
    def generate(self, source, request, *, cancel=None):
        from .netgen_fill import fill_with_fallback
        options = dict(request.tetra_options)
        if len(source.quads):
            options["fast_enabled"] = False
        triangles = source.split
        if request.tetra_surface is not None:
            triangles, masks = request.tetra_surface
            options["masks"] = masks
        result = fill_with_fallback(source.xyz, triangles, cancel=cancel, **options).require_success()
        diagnostic = result.message
        if result.diagnostics.get("fallback"):
            diagnostic = f"Fast fill refused: {result.diagnostics['fast_message']}. {diagnostic}"
        elif result.diagnostics.get("selection_reason"):
            diagnostic += f" Selection: {result.diagnostics['selection_reason']}."
        if result.diagnostics.get("engine") == "netgen":
            diagnostic += " Standard fill reports its resulting quality; the Fast fill gate does not apply."
        return result.points, {"tetra": result.tetrahedra}, diagnostic


class MeshGenerationService:
    def __init__(self, strategies: Mapping[str, MeshStrategy] | None = None):
        self.strategies = dict(strategies) if strategies is not None else {
            "quad": QuadSurfaceStrategy(), "smooth": SmoothSurfaceStrategy(), "tetra": TetraVolumeStrategy(),
        }

    def generate(self, request: MeshGenerationRequest, *, cancel=None):
        check_cancelled(cancel)
        try:
            strategy = self.strategies[request.mode]
        except KeyError:
            raise ValueError(f"Unknown mesh operation: {request.mode}") from None
        source = _SurfaceInput(request)
        points, blocks, diagnostic = strategy.generate(source, request, cancel=cancel)
        # In-process surface kernels finish before cancellation takes effect.
        check_cancelled(cancel)
        quality = self._quality(points, blocks, cancel=cancel)
        if not quality:
            raise ValueError("The operation produced no elements.")
        return MeshCandidate(np.array(points, copy=True),
            {family: np.array(cells, copy=True) for family, cells in blocks.items() if len(cells)},
            quality, request.stamp, request.name, diagnostic)

    @staticmethod
    def _quality(points, blocks, *, cancel=None):
        if "tetra" in blocks:
            values = tetra_quality_values(points, blocks["tetra"])
            check_cancelled(cancel)
            return [(i + 1, "tetra", float(value)) for i, value in enumerate(values)]
        triangles, quads = blocks["triangle"], blocks["quad"]
        faces = np.vstack((triangles, quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]))
        normals = vertex_normals(points, faces)
        result = []
        for family, cells in blocks.items():
            for cell in cells:
                check_cancelled(cancel)
                result.append((len(result) + 1, family, float(element_metrics(points[cell], normals[cell])["quality"])))
        return result


def generate_candidate(source, mode, options, *, stamp, name, fixed_ids=(), locked_ids=(),
                       node_sizes=None, tetra_options=None, tetra_surface=None, cancel=None):
    """Compatibility entry point; GUI and batch calls use the same service."""
    request = MeshGenerationRequest.capture(source, mode, options, stamp=stamp, name=name,
        fixed_ids=fixed_ids, locked_ids=locked_ids, node_sizes=node_sizes,
        tetra_options=tetra_options, tetra_surface=tetra_surface)
    return MeshGenerationService().generate(request, cancel=cancel)
