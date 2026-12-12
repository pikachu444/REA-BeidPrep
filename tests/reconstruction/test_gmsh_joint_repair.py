"""Real OCC checkpoints and the isolated CLI, independent of desktop code."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

gmsh = pytest.importorskip('gmsh')
from caelab_prep.adapters import gmsh_joint_repair as repair
from caelab_prep.adapters.pyramid_free_provenance import digest


def _box(path, x=0.):
    gmsh.initialize(readConfigFiles=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        gmsh.model.occ.addBox(x, 0, 0, 2, 2, 2)
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    return path


def test_independent_worker_checkpoint_and_reopen(tmp_path):
    source = _box(tmp_path / 'input.brep')
    directory = tmp_path / 'first'
    report = repair.run(source, directory, size=.6, local_size=.3)
    assert report['stage'] == 'seed_quality_passed'
    assert not report['accepted']
    assert not report['attempts']
    seed = directory / report['checkpoint']['path']
    assert digest(seed) == report['checkpoint']['sha256']
    other = tmp_path / 'reopen'
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / 'src'))
    subprocess.run([sys.executable, '-m', 'caelab_prep.adapters.joint_tet_worker', source,
                    other, '--seed', seed, '--mixed'], check=True, timeout=60, env=env)
    reopened = json.loads((other / 'report.json').read_text())
    assert reopened['checkpoint']['audit'] == report['checkpoint']['audit']
    assert reopened['input_seed_sha256'] == digest(seed)
    assert reopened['mixed_stage'] == 'verified'
    audit = json.loads((other / reopened['mixed_audit']).read_text())
    assert audit['ok'] and audit['audit']['accepted']
    moved = _box(tmp_path / 'moved.brep', x=.1)
    with pytest.raises(ValueError, match='different original CAD'):
        repair.run(moved, tmp_path / 'wrong', seed=seed)
    assert not gmsh.isInitialized()


def test_readback_mismatch_does_not_publish(tmp_path, monkeypatch):
    source = _box(tmp_path / 'input.brep')
    real_snapshot = repair._snapshot
    calls = []

    def corrupt(model):
        snapshot = real_snapshot(model)
        if calls:
            snapshot['xyz'][0, 0] += .01
        calls.append(True)
        return snapshot

    monkeypatch.setattr(repair, '_snapshot', corrupt)
    directory = tmp_path / 'broken'
    with pytest.raises(ValueError, match='Saved mesh changed'):
        repair.run(source, directory, size=.6, local_size=.3)
    report = json.loads((directory / 'report.json').read_text())
    assert report['stage'] == 'failed' and 'checkpoint' not in report
    assert not (directory / 'initial.msh').exists()
    assert not gmsh.isInitialized()


def test_poles_require_matching_cad_and_restore_model(tmp_path):
    from caelab_prep.adapters.hybrid_boundary_sizing import collapsed_pole
    from caelab_prep.adapters.pyramid_free_stream import _pole_bounds

    source = tmp_path / 'sphere.brep'
    gmsh.initialize(readConfigFiles=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        model = gmsh.model
        model.occ.addSphere(0, 0, 0, 1)
        model.occ.synchronize()
        gmsh.write(str(source))
        gmsh.clear()
        model.add('seed')
        model.occ.importShapes(str(source))
        model.occ.synchronize()
        curves = {tag: collapsed_pole(gmsh, tag) for _, tag in model.getEntities(1)}
        pole = next(p for p in curves.values() if p)
        regular = next(tag for tag, p in curves.items() if not p)
        vertex, point = pole['vertex'], pole['point']
        entity = {'tag': pole['curve']}
        _pole_bounds(model, source, [(entity, vertex, point)])
        assert entity['bbox'] == pole['curve_bbox']
        for curve, v, xyz in [(regular, vertex, point), (pole['curve'], vertex+1, point),
                              (pole['curve'], vertex, [0., 0., 0.])]:
            with pytest.raises(ValueError, match='matching collapsed'):
                _pole_bounds(model, source, [({'tag': curve}, v, xyz)])
            assert model.getCurrent() == 'seed'
            assert not any(name.startswith('pole-reference-') for name in model.list())
    finally:
        gmsh.finalize()


def test_automatic_worker_recovers_a_deficient_fresh_interior_star(tmp_path, monkeypatch):
    import numpy as np
    from caelab_prep.adapters import pyramid_free_worker as worker
    from caelab_prep.adapters.pyramid_free_mesh import _indexed_mesh

    source = _box(tmp_path / 'box.brep')

    def distorted_seed(path):
        model = gmsh.model
        model.occ.importShapes(str(path))
        model.occ.synchronize()
        gmsh.option.setNumber('Mesh.MeshSizeMax', .5)
        model.mesh.generate(3)
        solid, = model.getEntities(3)
        points, blocks = _indexed_mesh(model)
        ids = np.sort(model.mesh.getNodes()[0])
        interior = np.searchsorted(ids, model.mesh.getNodes(*solid)[0])
        node = interior[np.argmin(np.linalg.norm(points[interior] - 1., axis=1))]
        tets = blocks[solid]
        star = tets[np.any(tets == node, axis=1)]
        others = np.unique(star[star != node])
        target = others[np.argmin(np.linalg.norm(points[others] - points[node], axis=1))]
        # Follow an edge until just before the first signed volume vanishes.
        xyz = points[star]
        before = np.linalg.det(xyz[:, 1:] - xyz[:, :1])
        xyz[star == node] = points[target]
        end = np.linalg.det(xyz[:, 1:] - xyz[:, :1])
        approaching = end < before
        limit = np.min(before[approaching] / (before - end)[approaching])
        moved = points[node] + .98 * limit * (points[target] - points[node])
        model.mesh.setNode(int(ids[node]), moved, [])
        return model.occ.getMass(*solid)

    monkeypatch.setattr(worker, 'cad_seed', distorted_seed)
    package = tmp_path / 'automatic'
    report = worker.build(source, package)
    assert report['accepted'], report.get('error')
    state = report['joint_repair']
    assert state['initial']['audit']['below'] > 0
    assert state['checkpoint']['audit']['below'] == 0
    assert state['stage'] == 'seed_quality_passed'
    assert report['seed_checkpoint_sha256'] == digest(package / report['seed_checkpoint'])
    assert (package / state['initial']['path']).is_file()
    # A caller-supplied failing checkpoint must not be silently modified.
    rejected = worker.build(package / state['initial']['path'], tmp_path / 'replay',
                            reference_cad=source)
    assert not rejected['accepted'] and 'joint_repair' not in rejected
    assert rejected['rejected_stage'] == 'seed_quality'


def test_cad_checks_repeat_on_parameter_or_oriented_triangle_change():
    from types import SimpleNamespace
    import numpy as np

    calls = []
    params = np.array([.2, .3])
    xyz = np.array([.2, .3, 0.])

    def inside(dim, tag, u, parametric):
        calls.append('trim')
        return int(u.sum() < 1.)

    def uv(dim, tag, coords):
        calls.append('normal')
        return coords[:2]

    model = SimpleNamespace(
        getEntities=lambda: [(2, 1)],
        mesh=SimpleNamespace(getNodes=lambda d, t: (np.array([1]), xyz, params)),
        getValue=lambda d, t, u: np.r_[u, 0.], isInside=inside,
        getParametrization=uv, getNormal=lambda tag, u: np.array([0., 0., 1.]))
    cache = {}
    tri = np.array([[0, 1, 2]])
    points = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]])
    for _ in range(2):
        repair._native_charts(model, np.array([1]), [], cache)
        assert repair._normals_match(model, points, {1: tri}, cache)
    assert calls == ['trim', 'normal']
    params[0] = xyz[0] = .9
    with pytest.raises(ValueError, match='outside'):
        repair._native_charts(model, np.array([1]), [], cache)
    assert not repair._normals_match(model, points, {1: tri[:, ::-1]}, cache)
    assert calls == ['trim', 'normal', 'trim', 'normal']
