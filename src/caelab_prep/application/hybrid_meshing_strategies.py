"""Public, headless contract for single-solid STEP/BREP hybrid mesh generators."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Protocol

from .hybrid_hex_core import _hybrid_parameters, generate_hybrid_hex_core


@dataclass(frozen=True)
class HybridMeshingRequest:
    length_unit: str | None
    core_size: float
    boundary_size: float | None = None
    safety_margin: float = 0.
    min_scaled_jacobian: float = .025
    min_tet_sicn: float = .08
    relative_volume_tolerance: float = .03
    allow_tet_fallback: bool = False
    timeout: float = 120.

    def __post_init__(self):
        _hybrid_parameters(self.core_size, self.boundary_size, self.safety_margin,
                           self.min_scaled_jacobian, self.min_tet_sicn, self.relative_volume_tolerance,
                           self.timeout, self.allow_tet_fallback)

    @property
    def surface_size(self):
        return self.core_size if self.boundary_size is None else self.boundary_size

    def quality_options(self):
        return dict(length_unit=self.length_unit, min_scaled_jacobian=self.min_scaled_jacobian,
                    min_tet_sicn=self.min_tet_sicn, relative_volume_tolerance=self.relative_volume_tolerance)


class HybridMeshingStrategy(Protocol):
    """Write one complete saved package in a child directory and return its report path."""

    name: str

    def supports(self, request: HybridMeshingRequest) -> bool: ...

    def generate(self, source: Path, directory: Path, request: HybridMeshingRequest,
                 *, timeout: float, cancel_event: Event | None) -> Path: ...


@dataclass(frozen=True)
class CartesianHybridStrategy:
    thin_wall_retry: bool = False

    @property
    def name(self):
        return "thin_wall" if self.thin_wall_retry else "cartesian"

    def supports(self, request):
        return not self.thin_wall_retry or request.safety_margin == 0

    def generate(self, source, directory, request, *, timeout, cancel_event):
        candidate = generate_hybrid_hex_core(
            source, directory, core_size=request.core_size, boundary_size=request.boundary_size,
            safety_margin=request.safety_margin, adaptive_core=True, thin_wall_retry=self.thin_wall_retry,
            allow_tet_fallback=request.allow_tet_fallback and not self.thin_wall_retry,
            timeout=timeout, cancel_event=cancel_event, **request.quality_options())
        return candidate.report_path


class HxtHybridStrategy:
    name = "hxt"

    def supports(self, request):
        return request.safety_margin == 0

    def generate(self, source, directory, request, *, timeout, cancel_event):
        from .field_hex import generate_field_hex_candidate
        candidate = generate_field_hex_candidate(source, directory, mesh_size=request.surface_size,
            timeout=timeout, cancel_event=cancel_event, **request.quality_options())
        return candidate.report_path
