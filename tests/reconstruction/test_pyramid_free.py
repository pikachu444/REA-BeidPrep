"""Shared linear faces, family limits and serialized CAD ownership of mixed refinements."""

import numpy as np
import pytest

from caelab_prep.reconstruction.pyramid_free import PyramidFreeSubdivision


def test_two_tets_share_refined_face_and_volume_for_permuted_inputs():
    from scipy.spatial import ConvexHull

    from caelab_prep.adapters.gmsh_quality import FAMILIES
    from caelab_prep.adapters.pyramid_free_mesh import face_incidence

    xyz = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [0.2, 0.1, -2.0]])
    tets = np.array([[1, 3, 0, 2], [4, 2, 1, 0]])
    skin = np.array([[0, 1, 3], [1, 2, 3], [2, 0, 3], [0, 4, 1], [1, 4, 2], [2, 4, 0]])
    for permutation in [np.arange(5), np.array([2, 4, 3, 0, 1])]:
        order = np.argsort(permutation)
        result = PyramidFreeSubdivision.from_tetrahedra(xyz[order], permutation[tets])
        tri, quad = result.refine_triangles(permutation[skin])
        cells = {4: result.tet4, 5: result.hex8, 6: result.wedge6}
        verified = face_incidence(cells, {2: tri, 3: quad})
        assert verified["wedge6_tet4"] > 0 and verified["hex8_wedge6"] > 0
        assert (len(tri), len(quad)) == (18, 18)
        volume = {
            typ: sum(ConvexHull(result.points[el]).volume for el in block) for typ, block in cells.items()
        }
        assert volume == pytest.approx({4: 0.5 / 9, 5: 1 / 9, 6: 1 / 3})
        assert {FAMILIES[typ][0] for typ in cells} == {"tet4", "hex8", "wedge6"}


def test_refinement_refuses_invalid_source():
    points = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]])
    for invalid in ([[0, 1, 1, 3]], [[0, 1, 2, 4]], [[0, 1, 3, 2], [1, 2, 3, 0]]):
        with pytest.raises(ValueError):
            PyramidFreeSubdivision.from_tetrahedra(points, invalid)
    from caelab_prep.adapters.pyramid_free_mesh import _check_connected_seed

    with pytest.raises(ValueError, match="face-connected"):
        _check_connected_seed(np.array([[0, 1, 2, 3], [4, 5, 6, 7]]))


def test_gmsh_saved_mesh_preserves_oriented_cad_groups(tmp_path):
    gmsh = pytest.importorskip("gmsh")
    from caelab_prep.adapters.pyramid_free_mesh import audit_reopened_model, refine_tetrahedral_model

    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addBox(0, 0, 0, 2, 2, 2)
        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", 1.0)
        gmsh.model.mesh.generate(3)
        counts = {
            f: len(gmsh.model.mesh.getElementsByType(2, f)[0]) for _, f in gmsh.model.getEntities(2)
        }
        info, skin = refine_tetrahedral_model(gmsh.model)
        assert info["seed_tets"] > 0
        gmsh.write(str(tmp_path / "mixed.msh"))
        gmsh.clear()
        gmsh.open(str(tmp_path / "mixed.msh"))
        report = audit_reopened_model(
            gmsh.model, cad_volume=8, source_face_counts=counts, expected_skin=skin
        )
        assert report["accepted"] and report["hex_volume_fraction"] == pytest.approx(2 / 9)
        left, right = list(counts)[:2]
        skin[left], skin[right] = skin[right], skin[left]
        with pytest.raises(ValueError, match="CAD face"):
            audit_reopened_model(gmsh.model, cad_volume=8, source_face_counts=counts, expected_skin=skin)
    finally:
        gmsh.finalize()


def test_quality_selects_a_shared_axis_order_for_a_skew_source():
    from caelab_prep.adapters.gmsh_quality import FAMILIES, _corner_jacobians
    from caelab_prep.adapters.pyramid_free_mesh import _vertex_order

    points = np.array([[-2, 1, -3], [3, -1, 1], [3, -2, 2], [-3, 4, -4]], dtype=float)
    seed = np.array([[0, 1, 2, 3]])
    name, order = _vertex_order(points, seed, 0.025)
    assert name == "x"

    def worst(xyz, tets):
        mesh = PyramidFreeSubdivision.from_tetrahedra(xyz, tets)
        return min(
            _corner_jacobians(mesh.points[block], FAMILIES[typ][1]).min()
            for typ, block in ((4, mesh.tet4), (5, mesh.hex8), (6, mesh.wedge6))
        )

    assert worst(points, seed) == pytest.approx(0.01856153488)
    assert worst(points[order], np.argsort(order)[seed]) == pytest.approx(0.03754255279)


def test_netgen_step_reopens_pyramid_free_without_a_cached_seed(tmp_path):
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    gmsh = pytest.importorskip("gmsh")
    ngpython = os.environ.get("REA_TEST_NETGEN_PYTHON")
    if not ngpython:
        pytest.skip("Stock Netgen interpreter not selected")
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addBox(0, 0, 0, 2, 2, 2)
        gmsh.model.occ.synchronize()
        source = tmp_path / "cube.step"
        gmsh.write(str(source))
    finally:
        gmsh.finalize()
    script = Path(__file__).resolve().parents[2] / "scripts/reconstruction/pyramid_free_hybrid.py"
    out = tmp_path / "mesh"
    completed = subprocess.run(
        [
            sys.executable,
            str(script),
            str(source),
            str(out),
            "--netgen-size-mm",
            "0.6",
            "--netgen-python",
            ngpython,
            "--seed-timeout",
            "60",
        ],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads((out / "report.json").read_text())
    assert report["accepted"] and report["seed"] == "Netgen OCC"
    assert report["meshed_cad_curves"] == 12
    assert report["reference_cad"]["faces"] == 6 and report["relative_volume_error"] < 1e-10
    assert set(report["quality"]) == {"hex8", "wedge6", "tet4"} and (out / "mesh.msh").is_file()
    assert report["seed_quality"]["min_abs_sicn"] == pytest.approx(report["quality"]["tet4"]["minSICN"])
    assert [a["sizing"] for a in report["seed_attempts"]] == ["stock"]
    assert (out / report["seed_attempts"][0]["log"]).is_file()
    assert report["stage"] == "complete"
    assert (out / report["source_cad"]).read_bytes() == source.read_bytes()
    seed = out / report["seed_checkpoint"]
    assert seed.is_file()
    # A new process can finish from the retained initial mesh without invoking
    # Netgen again, even after moving the complete result directory.
    moved = tmp_path / "moved-result"
    out.rename(moved)
    resumed = tmp_path / "resumed"
    result = subprocess.run(
        [sys.executable, str(script), str(moved / seed.name), str(resumed),
         "--reference-cad", str(moved / report["source_cad"])],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    replay = json.loads((resumed / "report.json").read_text())
    assert replay["accepted"] and replay["seed"] == "REA Tet4 checkpoint"
    assert "seed_attempts" not in replay
    assert (resumed / replay["seed_checkpoint"]).read_bytes() == (moved / seed.name).read_bytes()
    assert replay["quality"] == report["quality"]


def test_tet_sicn_is_inherited_for_reversed_and_positive_parent():
    from caelab_prep.adapters.pyramid_free_mesh import inherited_tet_quality

    gmsh = pytest.importorskip("gmsh")
    xyz = np.array([[0, 0, 0], [3, 0, 0], [0.2, 2, 0], [0.4, 0.7, 0.02]])
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        def add_tets(name, points, tets):
            gmsh.model.add(name)
            gmsh.model.addDiscreteEntity(3, 1)
            gmsh.model.mesh.addNodes(3, 1, np.arange(1, len(points) + 1), points.ravel())
            gmsh.model.mesh.addElementsByType(1, 4, [], (tets + 1).ravel())
            return inherited_tet_quality(gmsh.model)

        for i, conn in enumerate(([[0, 1, 2, 3]], [[1, 0, 2, 3]])):
            tets = np.array(conn)
            parent = add_tets(f"parent{i}", xyz, tets)
            child = PyramidFreeSubdivision.from_tetrahedra(xyz, tets)
            result = add_tets(f"children{i}", child.points, child.tet4)
            assert parent["below_sicn_floor"] == 1 and result["below_sicn_floor"] == 3
            assert parent["worst_centroid_mm"] == pytest.approx(xyz.mean(axis=0))
            assert result["min_abs_sicn"] == pytest.approx(parent["min_abs_sicn"])
    finally:
        gmsh.finalize()


def test_netgen_step_timeout_retains_last_face_and_previous_surface_failure(tmp_path, monkeypatch):
    import runpy
    import subprocess
    from pathlib import Path

    pytest.importorskip("gmsh")
    script = Path(__file__).resolve().parents[2] / "scripts/reconstruction/pyramid_free_hybrid.py"
    run_seed = runpy.run_path(str(script))["fresh_netgen_seed"]
    budgets = []

    def worker(command, *, stdout, timeout, **kwargs):
        budgets.append(timeout)
        if "--feature-sizing" in command:
            stdout.write(b"Face 9 / 10 (plane space projection)\n")
            raise subprocess.TimeoutExpired(command, timeout)
        stdout.write(b"Face 7 / 10 (parameter space projection)\nERROR: Problem in Surface mesh generation\n")
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(subprocess, "run", worker)
    report = {}
    with pytest.raises(ValueError, match="exceeded"):
        run_seed(tmp_path / "source.step", tmp_path, 2, None, 10, report)
    first, second = report["seed_attempts"]
    assert 0 < budgets[1] < budgets[0] <= 10
    assert first["surface_error_faces"] == [7] and not first["timed_out"]
    assert second["surface_error_faces"] == [] and second["timed_out"]
    assert second["last_reported_face"]["number"] == 9
    assert (tmp_path / second["log"]).read_text().startswith("Face 9")


def test_corner_only_seed_failure_triggers_retry_and_accepts_joint_improvement(tmp_path, monkeypatch):
    """Passing SICN cannot hide a failed corner Jacobian, or veto its repair."""
    import subprocess
    from caelab_prep.adapters.pyramid_free_worker import fresh_netgen_seed
    gmsh = pytest.importorskip("gmsh")
    initial = np.array(((0., 0., 0.), (1., 0., 0.), (.5, .04, 0.), (.5, .016, .03)))
    improved = np.array(((0., 0., 0.), (1., 0., 0.),
        (.18828051356678077, .08965553693422709, 0.),
        (.6671935532589381, .4424246587047094, .1593275395021247)))
    commands = []

    def worker(command, **kwargs):
        commands.append(command)
        np.savez_compressed(command[7], points=initial if len(commands) == 1 else improved,
            tetrahedra=np.array(((0, 1, 2, 3),)), body_ids=np.array((0,)),
            triangles=np.array(((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))),
            face_ids=np.arange(4), cad_face_areas=np.ones(4), cad_body_volumes=np.array((1.,)),
            hexahedra=np.empty((0, 8), int), wedges=np.empty((0, 6), int),
            pyramids=np.empty((0, 5), int), quads=np.empty((0, 4), int), netgen_version=np.asarray("test"))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", worker)
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("seed")
        report = {}
        fresh_netgen_seed(tmp_path / "source.step", tmp_path, 1., None, 10., report)
        first, second = report["seed_attempts"]
        assert first["quality"]["min_abs_sicn"] > .08
        assert first["quality"]["min_corner_sj"] < .025
        assert .08 < second["quality"]["min_abs_sicn"] < first["quality"]["min_abs_sicn"]
        assert second["quality"]["min_corner_sj"] > .025 and second["selected"]
    finally:
        gmsh.finalize()


@pytest.mark.parametrize("outcome", ["improved", "worse", "timeout"])
@pytest.mark.parametrize("repair_policy,offset", [("tangent", .001), ("cavity", .1)])
@pytest.mark.parametrize("boundary_tolerance", [0., .02])
def test_quality_retry_keeps_the_better_complete_seed_with_one_shared_budget(tmp_path, monkeypatch, outcome,
                                                                            repair_policy, offset, boundary_tolerance):
    import runpy
    import subprocess
    from pathlib import Path

    gmsh = pytest.importorskip("gmsh")
    script = Path(__file__).resolve().parents[2] / "scripts/reconstruction/pyramid_free_hybrid.py"
    run_seed = runpy.run_path(str(script))["fresh_netgen_seed"]
    budgets, commands, deadlines = [], [], []

    def worker(command, *, stdout, timeout, **kwargs):
        budgets.append(timeout)
        commands.append(command)
        deadlines.append(float(kwargs['env']['REA_MESH_DEADLINE_MONOTONIC']))
        retry = "--repair-seed" in command
        if retry and outcome == "timeout":
            stdout.write(b"Generating retry mesh\n")
            raise subprocess.TimeoutExpired(command, timeout)
        height = (.8 if outcome == "improved" else .001) if retry else .01
        np.savez_compressed(
            command[7], points=np.array(((0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (offset, offset, height))),
            tetrahedra=np.array(((0, 1, 2, 3),)), body_ids=np.array((0,)),
            triangles=np.array(((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))),
            face_ids=np.arange(4), cad_face_areas=np.ones(4), cad_body_volumes=np.array((1.,)),
            hexahedra=np.empty((0, 8), int), wedges=np.empty((0, 6), int),
            pyramids=np.empty((0, 5), int), quads=np.empty((0, 4), int),
            netgen_version=np.asarray("test-process"),
        )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", worker)
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("seed")
        report = {}
        run_seed(tmp_path / "source.step", tmp_path, 2, None, 10, report,
                 boundary_tolerance_mm=boundary_tolerance)
        assert [a["sizing"] for a in report["seed_attempts"]] == ["stock", repair_policy]
        assert 0 < budgets[1] < budgets[0] <= 10
        assert deadlines[1] == deadlines[0]
        assert commands[1][commands[1].index("--repair-seed") + 1] == str(tmp_path / "seed-stock.npz")
        assert "--defer-boundary-quality" not in commands[0]
        assert ("--defer-boundary-quality" in commands[1]) == (boundary_tolerance > 0 and repair_policy == "tangent")
        if repair_policy == "cavity":
            assert commands[1][-2:] == ["--repair-kind", "cavity"]
        else:
            assert commands[1][-2:] == ["--repair-kind", "boundary"]
        selected = repair_policy if outcome == "improved" else "stock"
        assert report["selected_seed_policy"] == selected
        assert report["seed_checkpoint"] == f"seed-{selected}.npz"
        assert (tmp_path / "seed-stock.npz").is_file()
        # Gmsh also retains its empty default model after initialize().
        assert [name for name in gmsh.model.list() if name] == [repair_policy + "-seed" if outcome == "improved" else "seed"]
        coordinates = gmsh.model.mesh.getNodes()[1].reshape(-1, 3)
        assert coordinates[:, 2].max() == pytest.approx(.8 if outcome == "improved" else .01)
    finally:
        gmsh.finalize()


@pytest.mark.parametrize("interval", [(0., 0.), (-np.finfo(float).max, np.finfo(float).max)])
def test_trim_sizing_retains_degenerate_edges_without_native_point_evaluation(interval):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from caelab_prep.reconstruction.cad_feature_sizing import preserve_trimmed_features

    edge = Mock(mass=1e-17, vertices=[], bounding_box=((0, 0, 0), (0, 0, 0)), parameter_interval=interval)
    face = SimpleNamespace(edges=[edge], mass=1e-20)
    topology = Mock(complete=SimpleNamespace(edges=[edge], faces=[face]), original_edges={edge: 0}, chosen=[0])
    sizing = preserve_trimmed_features(topology, 3)
    edge.Value.assert_not_called()
    topology.rebuild.assert_not_called()
    assert sizing["unsampled_curve_edge_ids"] == [0] and sizing["edge_size_bounds"] == []


def test_replay_reads_its_archived_bytes_when_original_paths_change(tmp_path, monkeypatch):
    from hashlib import sha256
    from itertools import combinations
    from pathlib import Path
    import runpy
    import shutil

    gmsh = pytest.importorskip("gmsh")
    points = np.array(((0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)))
    skin = np.array(((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)))
    reference = tmp_path / "tet.step"
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        nodes = [occ.addPoint(*row) for row in points]
        edges = {(a, b): occ.addLine(nodes[a], nodes[b]) for a, b in combinations(range(4), 2)}
        faces = []
        for triangle in skin:
            cycle = [edges[(a, b)] if a < b else -edges[(b, a)]
                     for a, b in zip(triangle, np.roll(triangle, -1))]
            faces.append(occ.addPlaneSurface([occ.addCurveLoop(cycle)]))
        occ.addVolume([occ.addSurfaceLoop(faces)])
        occ.synchronize()
        gmsh.write(str(reference))
    finally:
        gmsh.finalize()
    source = tmp_path / "seed.npz"
    np.savez_compressed(source, points=points, tetrahedra=np.array(((0, 1, 2, 3),)),
                        source_sha256=np.asarray(sha256(reference.read_bytes()).hexdigest()),
                        triangles=skin, face_ids=np.arange(4), body_ids=np.zeros(1, int),
                        cad_face_areas=np.ones(4), cad_body_volumes=np.array((1/6,)),
                        hexahedra=np.empty((0, 8), int), wedges=np.empty((0, 6), int),
                        pyramids=np.empty((0, 5), int), quads=np.empty((0, 4), int))
    originals = {source: source.read_bytes(), reference: reference.read_bytes()}
    copy = shutil.copyfile

    def change_original_after_copy(src, dst):
        value = copy(src, dst)
        if src in originals:
            src.write_bytes(b"the caller replaced this input after it was archived")
        return value

    monkeypatch.setattr(shutil, "copyfile", change_original_after_copy)
    script = Path(__file__).resolve().parents[2] / "scripts/reconstruction/pyramid_free_hybrid.py"
    build = runpy.run_path(str(script))["build"]
    output = tmp_path / "replayed"
    report = build(source, output, reference_cad=reference)
    assert report["accepted"], report
    assert report["sha256"] == sha256(originals[source]).hexdigest()
    assert report["reference_cad"]["sha256"] == sha256(originals[reference]).hexdigest()
    assert (output / report["seed_checkpoint"]).read_bytes() == originals[source]
    assert (output / report["source_cad"]).read_bytes() == originals[reference]
