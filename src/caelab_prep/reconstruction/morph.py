"""Reusable mesh influence fields, implemented from measured behavior.

The oracle is recovered mathematical bytecode evaluated separately from this
product. No protected source or code object is imported by this module.
Topology limits the affected set; Distance uses straight-line distances inside
that set. The selected nodes themselves are translated by the caller.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math

import numpy as np


class NodeIncidence:
    """Build once per connectivity revision and reuse for successive drags."""

    def __init__(self, elements: Mapping | Sequence):
        self._by_node = {}
        cells = elements.values() if isinstance(elements, Mapping) else elements
        for connectivity in cells:
            cell = tuple(connectivity)
            for node in dict.fromkeys(cell):
                self._by_node.setdefault(node, []).append(cell)

    def neighbours(self, node):
        seen = set()
        for cell in self._by_node.get(node, ()):
            for neighbour in cell:
                if neighbour != node and neighbour not in seen:
                    seen.add(neighbour)
                    yield neighbour


def falloff_values(indices, *, fade: float, rings: int, shape: str):
    """Normalized geometric decay; optional cubic endpoint smoothing."""
    fade = float(fade)
    rings = int(rings)
    if not math.isfinite(fade) or fade <= 1:
        raise ValueError("Fade must be greater than one.")
    if rings < 1:
        raise ValueError("At least one ring is required.")
    coordinate = np.clip(np.asarray(indices, dtype=np.float64), 0, rings)
    last = fade ** (-rings)
    weight = (np.power(fade, -coordinate) - last) / (1 - last)
    weight = np.clip(weight, 0, 1)
    if shape != "exponential":
        weight = weight * weight * (3 - 2 * weight)
    return weight


@dataclass(frozen=True)
class MorphInfluence:
    ids: tuple
    layers: np.ndarray
    weights: np.ndarray
    base: np.ndarray
    ring_weights: np.ndarray
    seed_ids: tuple
    metric: str
    shape: str

    def __len__(self):
        return len(self.ids)

    def positions(self, displacement):
        vector = np.asarray(displacement, dtype=np.float64)
        if vector.shape != (3,) or not np.isfinite(vector).all():
            raise ValueError("Displacement requires three finite coordinates.")
        return self.base + self.weights[:, None] * vector


def prepare_morph(points: Mapping, topology: NodeIncidence, seeds: Sequence,
                  *, fade=1.25, rings=5, shape="smoothstep", metric="distance"):
    """Prepare a field once; pointer movement only evaluates its translations.

    Every node in an element is a neighbour, including a quad's diagonal.
    There is no implicit PART, shell-family, or visible-coordinate filter.
    A caller must supply the actual editable topology and reject read-only
    nodes as a whole operation rather than silently pinning them.
    """
    shape = shape or "smoothstep"
    metric = metric or "distance"
    rings = int(rings)
    by_ring = falloff_values(np.arange(rings + 1), fade=fade, rings=rings, shape=shape)
    selected = tuple(dict.fromkeys(node for node in seeds if node in points))
    visited = set(selected)
    frontier = list(selected)
    followers, depths = [], []
    for depth in range(1, rings):
        following = []
        for node in frontier:
            for neighbour in topology.neighbours(node):
                if neighbour not in visited:
                    visited.add(neighbour)
                    if neighbour in points:
                        following.append(neighbour)
                        followers.append(neighbour)
                        depths.append(depth)
        frontier = following
        if not frontier:
            break
    base = np.asarray([points[node] for node in followers], dtype=np.float64).reshape((-1, 3))
    layers = np.asarray(depths, dtype=np.int64)
    if metric != "ring" and followers:
        # Streaming over seeds avoids a followers x seeds x xyz temporary.
        minimum_squared = np.full(len(followers), np.inf)
        for seed in selected:
            difference = base - np.asarray(points[seed], dtype=np.float64)
            np.minimum(minimum_squared, np.einsum("ij,ij->i", difference, difference), out=minimum_squared)
        distances = np.sqrt(minimum_squared)
        extent = float(distances.max())
        if extent <= 1e-12:
            weights = by_ring[layers]
        else:
            normalized_layer = distances * ((rings - 1) / extent)
            weights = falloff_values(normalized_layer, fade=fade, rings=rings, shape=shape)
    else:
        weights = by_ring[layers]
    for array in (base, layers, weights, by_ring):
        array.flags.writeable = False
    return MorphInfluence(tuple(followers), layers, weights, base, by_ring, selected, metric, shape)
