"""Automatic mapped partitions retain native 1D resolution and explicit seeds."""
import math
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from caelab_prep.reconstruction.structured_surface import (
    Candidate, Side, assign_intervals, native_interval_minima,
)


class EdgeMesh:
    def __init__(self, points, segments):
        self.points, self.segments = points, segments

    def Points(self):
        return [SimpleNamespace(p=point) for point in self.points]

    def Elements1D(self):
        return [SimpleNamespace(index=edge, vertices=[SimpleNamespace(nr=a + 1), SimpleNamespace(nr=b + 1)])
                for edge, a, b in self.segments]

    def EdgeDescriptor(self, index):
        return SimpleNamespace(edgenr=index)


def candidate():
    return Candidate(0, tuple(Side(((edge, True),)) for edge in range(4)))


def test_native_nonuniform_short_span_is_not_coarsened_or_double_counted():
    mesh = EdgeMesh([(0., 0., 0.), (.01, 0., 0.), (1., 0., 0.)],
                    [(1, 0, 1), (1, 1, 2), (1, 1, 0), (1, 2, 1)])
    counts = native_interval_minima(mesh, [91], {91: 1.})
    assert counts == {91: 100}
    assert 1. / counts[91] <= .01
    uniform = EdgeMesh([(0., 0., 0.), (.5, 0., 0.), (1., 0., 0.)], mesh.segments)
    assert native_interval_minima(uniform, [91], {91: 1.}) == {91: 2}


def test_distinct_cad_edges_with_shared_endpoints_keep_separate_resolution():
    mesh = EdgeMesh([(0., 0., 0.), (1., 0., 0.)], [(1, 0, 1), (2, 1, 0)])
    assert native_interval_minima(mesh, [91, 92], {91: 1., 92: 2.}) == {91: 1, 92: 2}


def test_periodic_tangent_alias_cannot_replace_the_actual_native_segments():
    from scipy.integrate import quad

    # All old 20 equal-arc samples see the same tangent, despite 20 full waves.
    # Each period has identical length, so those sample positions are exact.
    old_parameters = np.linspace(0., 1., 21)
    assert np.allclose(np.cos(40 * math.pi * old_parameters), 1.)
    length = 20 * quad(lambda t: math.sqrt(1 + (.4 * math.pi * math.cos(40 * math.pi * t)) ** 2),
                       0., 1. / 20, epsabs=1e-12, epsrel=1e-12)[0]
    # These are supplied native positions, deliberately not an equal-arc mock.
    parameter = np.linspace(0., 1., 201)
    points = np.column_stack((parameter, .01 * np.sin(40 * math.pi * parameter), np.zeros_like(parameter)))
    mesh = EdgeMesh(points, [(1, i, i + 1) for i in range(len(points) - 1)])
    count = native_interval_minima(mesh, [17], {17: length})[17]
    assert count >= 200
    assert length / count <= np.linalg.norm(np.diff(points, axis=0), axis=1).min()
    assert not np.allclose(points[:, 1], 0.)


def test_curved_opposite_edges_receive_the_same_native_minimum():
    lengths = {0: 76., 1: math.pi * 4.76, 2: 76., 3: math.pi * 4.76}
    old, _, _ = assign_intervals([candidate()], lengths, 12.5)
    assert old == {0: 6, 1: 1, 2: 6, 3: 1}  # Original complex-CAD failure.
    counts, kept, rejected = assign_intervals([candidate()], lengths, 12.5,
                                             minimum_counts={0: 32, 1: 7, 2: 32, 3: 7})
    assert counts == {0: 32, 1: 7, 2: 32, 3: 7}
    assert kept == [candidate()] and not rejected


def test_explicit_low_seed_is_not_changed_to_satisfy_automatic_resolution():
    lengths = {edge: 14.9539810310874 for edge in range(4)}
    fixed = {1: 1}
    counts, kept, rejected = assign_intervals([candidate()], lengths, 12.5, fixed,
                                             minimum_counts={3: 7})
    assert fixed == {1: 1} and not counts and not kept
    assert "Fixed edge counts are retained" in rejected[0]


def test_shared_opposite_chain_propagates_the_native_minimum():
    faces = [candidate(), Candidate(1, tuple(Side(((edge, True),)) for edge in (4, 3, 5, 6)))]
    counts, kept, rejected = assign_intervals(faces, {i: 10. for i in range(7)}, 12.5,
                                             minimum_counts={1: 7})
    assert counts[1] == counts[3] == counts[6] == 7
    assert len(kept) == 2 and not rejected


def test_native_probe_retains_local_face_sizes_and_explicit_seed(tmp_path):
    if not os.environ.get("CAELAB_NETGEN_ROOT"):
        pytest.skip("Set CAELAB_NETGEN_ROOT to the public OCCT runtime.")
    from caelab_prep.reconstruction.netgen_fill import _runtime

    python, env, _ = _runtime()
    env["PYTHONPATH"] = os.pathsep.join((str(Path(__file__).parents[2] / "src"), env.get("PYTHONPATH", "")))
    code = """
import sys
import numpy as np
from netgen.occ import Box, Pnt
from caelab_prep.reconstruction.cad_mesh_pipeline import CadTopology, CadSurfacePlan
path = sys.argv[1]
Box(Pnt(0, 0, 0), Pnt(1, 1, 1)).WriteBrep(path)
request = dict(path=path, dimension=2, coordinate_unit='mm', size=1., grading=.3,
               segmentsperedge=1., curvaturesafety=2., threads=1, face_sizes={},
               structured=True, surface_mode='quad-dom', edge_seeds={})
coarse = CadSurfacePlan(request, CadTopology(request))
coarse.apply()
request.update(face_sizes={'0': .125}, edge_seeds={'0': {'n_nodes': 3, 'bias': 1.}})
topology = CadTopology(request)
plan = CadSurfacePlan(request, topology)
plan.apply()
assert plan.effective_seeds['0'] == {'n_nodes': 3, 'bias': 1.}
assert np.allclose(topology.geometry.edges[topology.edge_map.index(0)].partition, [.5])
# SetFaceMeshsize constrains Netgen's 2D surface stage. The mapped edge-size
# coordination must retain that local target alongside the native 1D minimum.
assert any(seed['n_nodes'] > coarse.effective_seeds[edge]['n_nodes']
           for edge, seed in plan.effective_seeds.items() if edge != '0')
assert all(seed['n_nodes'] - 1 >= plan.native_minimum_counts[edge]
           for edge in plan.native_minimum_counts
           if (seed := plan.effective_seeds.get(str(edge))) is not None)
assert topology.face_count == 6 and topology.solid_count == 1
"""
    result = subprocess.run([python, "-c", code, str(tmp_path / "native-sizing.brep")],
                            env=env, text=True, capture_output=True, timeout=25)
    assert result.returncode == 0, result.stdout + result.stderr
