"""Physical probes for a deliberately *unsupported* generated Pyramid5 route.

These independently written solver decks investigate BRICK(a,b,c,d,e,e,e,e),
not a product exporter. They must not be used to claim session adoption works.
Set CAELAB_STARTER and CAELAB_ENGINE to run the optional real solver checks;
CAELAB_TH_TO_CSV and G3_OPENCOURANT_PATH may override the installation paths.
No executable is downloaded. The known physical/output failures are strict
xfails, so a solver fix prompts review instead of silently changing support.

Primary references (accessed 2026-12-01):
https://help.altair.com/hwsolvers/rad/topics/solvers/rad/brick_starter_r.htm
https://help.altair.com/hwsolvers/rad/topics/solvers/rad/prop_type14_solid_starter_r.htm
https://help.altair.com/hwsolvers/rad/topics/solvers/rad/impdisp_starter_r.htm
https://help.altair.com/hwsolvers/rad/topics/solvers/rad/th_bric_starter_r.htm
"""
from __future__ import annotations

import csv
from dataclasses import replace
import json
import os
from pathlib import Path
import re
import subprocess

import pytest

from caelab_prep.application.mesh_candidates import MeshCell, MeshNode, MeshPart, NativeMesh
from caelab_prep.application.mesher_solver_gate import require_generated_mesh_support
from caelab_prep.cae_core import PrepError


_RHO, _E, _NU = 7.8e-9, 210000.0, 0.3
_DURATION, _STRAIN_RATE = 1e-5, 10.0
_PYRAMID = ((0., 0., 0.), (1., 0., 0.), (1., 1., 0.), (0., 1., 0.), (.5, .5, 1.))
_APEX_BRICK = (1, 2, 3, 4, 5, 5, 5, 5)


class _PhysicalMismatch(AssertionError):
    """An observed physical mismatch, distinct from an execution/setup error."""


def test_pyramid_and_disguised_degenerate_hex_remain_outside_generated_solver_gate():
    part = MeshPart("pyramid", 3, 1, "Pyramid", (1,))
    pyramid = MeshCell(1, 3, 7, "Pyramid 5", 1, (1, 2, 3, 4, 5), part.uuid)
    mesh = NativeMesh(nodes=tuple(MeshNode(i, p) for i, p in enumerate(_PYRAMID, 1)),
        elements=(pyramid,), parts=(part,), length_unit="mm", geometry_resource_uuid=None,
        mesh_uuid="probe", dimension=3, inventory=(), omitted_boundary_cells=0,
        unused_node_ids=(), assets=())
    with pytest.raises(PrepError, match="Pyramid 5"):
        require_generated_mesh_support(mesh, solver="opencourant", version="20261011")
    disguised = replace(mesh, elements=(replace(pyramid, element_type=5,
        element_name="Hexahedron 8", node_ids=_APEX_BRICK),))
    with pytest.raises(PrepError, match="Hexahedron 8"):
        require_generated_mesh_support(disguised, solver="opencourant", version="20261011")


def _integers(*values):
    return "".join(f"{value:>10}" for value in values) + "\n"


def _reals(*values):
    return "".join(f"{value:20.12g}" for value in values) + "\n"


def _geometry(kind):
    if kind == "pyramid":
        return _PYRAMID, [(1, _APEX_BRICK)], [], {1: 1 / 3}
    # A cube meets the pyramid's whole quadrilateral base; a tetrahedron
    # shares one of the pyramid's triangular faces. IDs stay distinct.
    nodes = ((0., 0., -1.), (1., 0., -1.), (1., 1., -1.), (0., 1., -1.),
             *_PYRAMID[:4], _PYRAMID[4], (.5, -.5, .5))
    bricks = [(1, (1, 2, 3, 4, 5, 6, 7, 8)), (2, (5, 6, 7, 8, 9, 9, 9, 9))]
    tetrahedra = [(3, (5, 6, 9, 10))]
    volumes = {1: 1., 2: 1 / 3, 3: 1 / 8}
    if kind == "skewed_mixed":
        # An affine geometry transform with determinant 1.7, not a new
        # node ordering or an independently meshed/disconnected assembly.
        nodes = tuple((x + .3*y + .2*z, y + .1*z, 1.7*z) for x, y, z in nodes)
        volumes = {eid: value * 1.7 for eid, value in volumes.items()}
    return nodes, bricks, tetrahedra, volumes


def _mass_center(kind):
    """Analytic first volume moment, independent of repeated BRICK corners."""
    if kind == "pyramid":
        return (.5, .5, .25)
    volumes = (1., 1 / 3, 1 / 8)
    centers = ((.5, .5, -.5), (.5, .5, .25), (.5, 0., .375))
    x, y, z = (sum(v * c[axis] for v, c in zip(volumes, centers)) / sum(volumes)
               for axis in range(3))
    return (x + .3*y + .2*z, y + .1*z, 1.7*z) if kind == "skewed_mixed" else (x, y, z)


def _starter_mass_center(text):
    section = text.split("TOTAL MASS AND MASS CENTER", 1)[1].split("TOTAL INERTIA", 1)[0]
    values = []
    for line in section.splitlines():
        fields = line.split()
        if len(fields) == 4:
            try:
                values.append(tuple(float(field.replace("D", "E")) for field in fields))
            except ValueError:
                pass
    assert len(values) == 1, "Expected exactly one Starter total mass/center row."
    return values[0]


def _deck(kind, mode, isolid):
    nodes, bricks, tetrahedra, volumes = _geometry(kind)
    lines = ["#RADIOSS STARTER\n/BEGIN\nDegenerate pyramid physical probe\n",
             _integers(2024, 0), "                  Mg                  mm                   s\n" * 2,
             "/MAT/LAW1/1\nElastic steel\n", _reals(_RHO), _reals(_E, _NU),
             "/PROP/SOLID/1\nExplicit experimental formulation\n",
             _integers(isolid, 4, 0, 0, 0, 0, 1000, 1).rstrip("\n") + _reals(0),
             _reals(1.1, .05, .1, 0, 0), _reals(0, 0, 0, 0, 0), "/NODE\n"]
    lines += [f"{nid:10d}" + _reals(*point) for nid, point in enumerate(nodes, 1)]
    lines += ["/PART/1\nPatch\n", _integers(1, 1, 0), "/BRICK/1\n"]
    lines += [_integers(eid, *connection) for eid, connection in bricks]
    if tetrahedra:
        lines += ["/TETRA4/1\n"] + [_integers(eid, *connection) for eid, connection in tetrahedra]
    lines += ["/FUNCT/1\nAffine displacement\n", _reals(0, 0),
              _reals(_DURATION, _DURATION * _STRAIN_RATE)]
    # All translational DOFs have exact affine displacement. Rotation DOFs
    # are fixed as in the existing solver oracle. Fscale=0 means default 1,
    # hence zero X displacement uses BCS instead of an imposed zero scale.
    for nid, point in enumerate(nodes, 1):
        coefficient = point[0 if mode == "extension" else 1]
        fixed = "111" if coefficient == 0 else "011"
        lines += [f"/GRNOD/NODE/{nid}\nNode {nid}\n", _integers(nid),
                  f"/BCS/{nid}\nGuide {nid}\n", f"{fixed:>6} 111" + _integers(0, nid)]
        if coefficient:
            lines += [f"/IMPDISP/{nid}\nAffine {nid}\n", _integers(1, "X", 0, 0, nid, 0, 0),
                      _reals(1, coefficient, 0, 1)]
    lines += ["/TH/BRIC/1\nSolids\n", _integers("SX", "SY", "SZ", "SXY", "IE", "VOL")]
    lines += [_integers(eid) for eid, _ in bricks + tetrahedra]
    component = "SX" if mode == "extension" else "SXY"
    if isolid == 17:
        lines += ["/TH/BRIC/2\nIntegration points\n",
                  _integers(*(f"{component}{i}{j}{k}" for i in (1, 2) for j in (1, 2) for k in (1, 2)))]
        lines += [_integers(eid) for eid, _ in bricks]
    lines += ["/TH/NODE/3\nNodes\n", _integers("DX", "DY", "DZ", "REACX", "REACY", "REACZ")]
    lines += [_integers(nid, 0) for nid in range(1, len(nodes) + 1)]
    lines += ["/END\n"]
    return "".join(lines), volumes, bricks


@pytest.fixture(scope="module")
def actual_solver():
    starter, engine = os.environ.get("CAELAB_STARTER"), os.environ.get("CAELAB_ENGINE")
    if not (starter and engine):
        pytest.skip("Set CAELAB_STARTER and CAELAB_ENGINE for the optional actual solver probe.")
    installation = Path(os.environ.get("G3_OPENCOURANT_PATH", str(Path(starter).resolve().parents[1])))
    converter = os.environ.get("CAELAB_TH_TO_CSV", str(installation / "exec/th_to_csv_linux64_gf"))
    binaries = tuple(Path(p) for p in (starter, engine, converter))
    assert all(p.is_file() and os.access(p, os.X_OK) for p in binaries)
    return installation, binaries


def _run(folder, actual_solver, kind="pyramid", mode="extension", isolid=17):
    installation, binaries = actual_solver
    deck, _, _ = _deck(kind, mode, isolid)
    (folder / "patch_0000.rad").write_text(deck)
    (folder / "patch_0001.rad").write_text(
        "#RADIOSS ENGINE\n/RUN/patch/1\n1e-5\n/TFILE/4\n1e-6\n")
    environment = dict(os.environ, PWD=str(folder), OPENCOURANT_PATH=str(installation),
        RAD_CFG_PATH=str(installation / "hm_cfg_files"),
        RAD_H3D_PATH=str(installation / "extlib/h3d/lib/linux64"),
        OMP_NUM_THREADS="1", OMP_STACKSIZE="400m")
    environment["LD_LIBRARY_PATH"] = os.pathsep.join([
        str(installation / "extlib/hm_reader/linux64"), str(installation / "extlib/h3d/lib/linux64")])
    outputs = []
    for executable, args, label in zip(binaries,
            (["-i", "patch_0000.rad", "-np", "1"], ["-i", "patch_0001.rad"], ["patchT01"]),
            ("starter", "engine", "converter")):
        completed = subprocess.run([str(executable), *args], cwd=folder, env=environment,
                                   capture_output=True, text=True, timeout=30)
        (folder / f"{label}.log").write_text(completed.stdout + completed.stderr)
        assert completed.returncode == 0, completed.stdout + completed.stderr
        outputs.append(completed.stdout)
    assert "NORMAL TERMINATION" in outputs[0] and "0 ERROR(S)" in outputs[0]
    assert "0 WARNING(S)" in outputs[0] and "NORMAL TERMINATION" in outputs[1]
    assert int(re.search(r"TOTAL NUMBER OF CYCLES\s*:\s*(\d+)", outputs[1])[1]) > 1
    result = _read_patch_result(folder, kind, mode, isolid)
    (folder / "physical-oracle.json").write_text(json.dumps(result[3], indent=2) + "\n")
    return result


def _read_patch_result(folder, kind, mode, isolid):
    """Read an executed patch, also usable to recheck preserved raw outputs."""
    _, bricks, _, volumes = _geometry(kind)
    with (folder / "patchT01.csv").open() as stream:
        rows = [{k: float(v) for k, v in row.items() if k and v} for row in csv.DictReader(stream)]
    assert len(rows) >= 8 and rows[-1]["time"] >= .8 * _DURATION
    starter_mass, *center = _starter_mass_center((folder / "patch_0000.out").read_text())
    report = {"kind": kind, "mode": mode, "isolid": isolid, "expected_volumes": volumes,
              "expected_mass": sum(volumes.values()) * _RHO, "observed": rows[-1],
              "starter_mass": starter_mass, "starter_mass_center": center,
              "expected_mass_center": _mass_center(kind),
              "scope": "Native solver experiment; generated mixed adoption remains blocked."}
    return rows, volumes, bricks, report


def _variables(row, group, identifier):
    columns = [(int(match[1]), value) for key, value in row.items()
        if (match := re.fullmatch(rf"{re.escape(group)}\s+{identifier}\s+var (\d+)", key))]
    return [value for _, value in sorted(columns)]


@pytest.fixture(scope="module", params=[(kind, mode) for kind in
        ("pyramid", "mixed", "skewed_mixed") for mode in ("extension", "shear")],
        ids=lambda p: "-".join(p))
def full_integration_patch(request, actual_solver, tmp_path_factory):
    kind, mode = request.param
    folder = tmp_path_factory.mktemp(f"mixed-i17-{kind}-{mode}")
    return mode, _run(folder, actual_solver, kind, mode, 17)


def test_isolid17_mass_energy_and_all_integration_point_stresses(full_integration_patch):
    mode, (rows, volumes, bricks, _) = full_integration_patch
    volume = sum(volumes.values())
    modulus = _E * (1 - _NU) / ((1 + _NU) * (1 - 2 * _NU)) if mode == "extension" else _E / (2 * (1 + _NU))
    for row in rows:
        assert row["MASS"] == pytest.approx(volume * _RHO, rel=1e-6)
        if row["time"] < .3 * _DURATION:
            continue
        strain = _STRAIN_RATE * row["time"]
        # Ismstr=4 uses finite geometry; 2e-4 includes its O(strain) correction
        # to the independently computed infinitesimal-strain oracle.
        assert row["INTERNAL ENERGY"] == pytest.approx(.5 * modulus * strain**2 * volume, rel=2e-4)
        for eid, _ in bricks:
            values = _variables(row, "Integration points", eid)
            assert len(values) == 8
            assert values == pytest.approx([modulus * strain] * 8, rel=2e-4)


@pytest.mark.xfail(strict=True, raises=_PhysicalMismatch, reason="OpenCourant 20261011 repeated-apex BRICK mean TH stress is 4/3 of the affine oracle; mixed adoption remains blocked.")
def test_isolid17_pyramid_mean_stress_matches_physical_stress(full_integration_patch):
    mode, (rows, _, bricks, _) = full_integration_patch
    pyramid_id = next(eid for eid, conn in bricks if len(set(conn)) == 5)
    row = rows[-1]
    component = 0 if mode == "extension" else 3
    mean = _variables(row, "Solids", pyramid_id)[component]
    integration_points = _variables(row, "Integration points", pyramid_id)
    expected = sum(integration_points) / 8
    if mean != pytest.approx(expected, rel=2e-4):
        raise _PhysicalMismatch(f"Pyramid mean stress {mean}, integration-point mean {expected}")


@pytest.mark.xfail(strict=True, raises=_PhysicalMismatch, reason="OpenCourant 20261011 repeated-apex BRICK TH volume is 9/16 of geometric volume; native adoption remains blocked.")
def test_isolid17_pyramid_volume_matches_deformed_geometry(full_integration_patch):
    mode, (rows, volumes, bricks, _) = full_integration_patch
    pyramid_id = next(eid for eid, conn in bricks if len(set(conn)) == 5)
    for row in rows:
        expected = volumes[pyramid_id] * (1 + _STRAIN_RATE * row["time"] if mode == "extension" else 1)
        observed = _variables(row, "Solids", pyramid_id)[5]
        if observed != pytest.approx(expected, rel=2e-4):
            raise _PhysicalMismatch(f"Pyramid TH volume {observed}, geometric volume {expected}")


@pytest.mark.xfail(strict=True, raises=_PhysicalMismatch, reason="OpenCourant 20261011 equal BRICK corner masses overweight the repeated apex; native adoption remains blocked.")
def test_isolid17_initial_mass_center_matches_geometry(full_integration_patch):
    _, (_, _, _, report) = full_integration_patch
    observed, expected = report["starter_mass_center"], report["expected_mass_center"]
    if observed != pytest.approx(expected, rel=1e-6, abs=1e-10):
        raise _PhysicalMismatch(f"Starter mass center {observed}, uniform-density geometry {expected}")


@pytest.mark.xfail(strict=True, raises=_PhysicalMismatch, reason="OpenCourant 20261011 repeated-apex BRICK TH internal-energy density is 4/3 of the affine oracle.")
def test_isolid17_pyramid_internal_energy_density_matches_physical_density(full_integration_patch):
    mode, (rows, _, bricks, _) = full_integration_patch
    pyramid_id = next(eid for eid, conn in bricks if len(set(conn)) == 5)
    row = rows[-1]
    modulus = _E * (1 - _NU) / ((1 + _NU) * (1 - 2 * _NU)) if mode == "extension" else _E / (2 * (1 + _NU))
    expected = .5 * modulus * (_STRAIN_RATE * row["time"])**2
    observed = _variables(row, "Solids", pyramid_id)[4]
    if observed != pytest.approx(expected, rel=2e-4):
        raise _PhysicalMismatch(f"Pyramid TH energy density {observed}, physical density {expected}")


@pytest.mark.parametrize("isolid", [1, 2, 24])
@pytest.mark.xfail(strict=True, raises=_PhysicalMismatch, reason="One-point degenerate Pyramid5 loses 25% of physical mass despite normal solver termination.")
def test_one_point_pyramid_mass_matches_geometry(actual_solver, tmp_path, isolid):
    rows, volumes, _, _ = _run(tmp_path, actual_solver, isolid=isolid)
    expected = sum(volumes.values()) * _RHO
    if rows[0]["MASS"] != pytest.approx(expected, rel=1e-6):
        raise _PhysicalMismatch(f"Pyramid mass {rows[0]['MASS']}, geometric mass {expected}")
