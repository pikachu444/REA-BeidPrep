"""Portable, array-backed pyramid-free candidates and owned native workers.

The desktop process never imports a CAD SDK. Opening a package reconstructs its
saved Tet seed and checks the actual MSH against every original CAD boundary.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path, PureWindowsPath
import shutil
import sys
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import numpy as np

from ..cae_core.errors import PrepError
from ..reconstruction.meshing_process import OwnedMeshingProcess, cancellable_iter, check_cancelled, current_cancellation
from ..reconstruction.worker_limits import with_worker_deadline
from .mesh_candidates import AssetDigest, CellInventory, MeshCell, MeshNode, MeshPart, NativeMesh, _sha


SOURCE_KIND = "pyramid_free"
FAMILIES = ((4, "tetrahedra", "Tetrahedron 4"), (5, "hexahedra", "Hexahedron 8"),
            (6, "wedges", "Prism 6"))


def package_assets(path):
    folder = Path(path).expanduser().resolve()
    if folder.is_file():
        folder = folder.parent
    report_path = folder / "report.json"
    report = json.loads(report_path.read_text(encoding="utf8"))
    if report.get("accepted") is not True or report.get("method") != "ordered-simplex-thirding":
        raise PrepError("invalid_candidate", "Select a completed, accepted pyramid-free mesh package.")
    assets = [AssetDigest("pyramid_free_report", str(report_path), _sha(report_path))]
    for role, name in (("msh", "mesh.msh"), ("source", report.get("source_cad")),
                       ("seed", report.get("seed_checkpoint"))):
        if (not isinstance(name, str) or Path(name).name != name or PureWindowsPath(name).name != name
                or (folder / name).resolve().parent != folder):
            raise PrepError("invalid_candidate", "The complete saved CAD, Tet seed and MSH must remain together.")
        item = folder / name
        assets.append(AssetDigest(role, str(item), _sha(item)))
    by_role = {a.kind: a for a in assets}
    source_hash = report.get("reference_cad", {}).get("sha256", report.get("sha256"))
    if (by_role["seed"].sha256 != report.get("seed_checkpoint_sha256")
            or by_role["source"].sha256 != source_hash
            or report.get("mesh_sha256", by_role["msh"].sha256) != by_role["msh"].sha256):
        raise PrepError("candidate_changed", "A saved pyramid-free input or mesh changed.")
    return folder, report, tuple(assets)


def worker_environment(*, memory_limit_mib=3072, timeout=None):
    if type(memory_limit_mib) is not int or memory_limit_mib < 256:
        raise ValueError("The meshing memory limit must be an integer of at least 256 MiB.")
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(Path(__file__).resolve().parents[2]), env.get("PYTHONPATH"))))
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
               NUMEXPR_NUM_THREADS="1", REA_MESH_MEMORY_LIMIT_MIB=str(memory_limit_mib))
    return with_worker_deadline(env, timeout)


def _inspect(folder, assets, *, cancel=None, timeout=300., coordinates=None):
    cancel = current_cancellation(cancel)
    check_cancelled(cancel)
    with TemporaryDirectory(prefix="rea-pyramid-free-") as temp:
        temporary = Path(temp)
        command = [sys.executable, "-u", "-X", "faulthandler", "-m",
                   "caelab_prep.adapters.pyramid_free_archive", str(folder), str(temporary)]
        if coordinates is not None:
            np.save(temporary / "coordinates.npy", coordinates, allow_pickle=False)
            command.append("--coordinates")
        result = OwnedMeshingProcess(command, env=worker_environment(timeout=timeout), cancel=cancel, timeout=timeout).run()
        check_cancelled(cancel)
        reply = temporary / "result.json"
        if not reply.is_file():
            raise PrepError("pyramid_free_worker", "The mesh inspection stopped before completion.",
                            {"reason": result.stdout[-2000:]})
        report = json.loads(reply.read_text(encoding="utf8"))
        if result.returncode or not report.get("ok"):
            raise PrepError("invalid_candidate", report.get("error", "Pyramid-free mesh inspection failed."))
        if package_assets(folder)[2] != assets:
            raise PrepError("candidate_changed", "The saved package changed during mesh inspection.")
        if coordinates is not None:
            return report["audit"]
        with np.load(temporary / "mesh.npz", allow_pickle=False) as data:
            arrays = {key: data[key] for key in data.files}
        for array in arrays.values():
            array.setflags(write=False)
        return arrays, report["audit"], int(report["solid_tag"])


@dataclass(frozen=True)
class PyramidFreeCandidate:
    folder: Path
    arrays: dict
    report: dict
    audit: dict
    assets: tuple
    solid_tag: int

    @property
    def mesh_uuid(self):
        digest = next(a.sha256 for a in self.assets if a.kind == "msh")
        return str(uuid5(NAMESPACE_URL, "rea-pyramid-free:" + digest))

    @property
    def part_uuid(self):
        return str(uuid5(UUID(self.mesh_uuid), f"CAD solid {self.solid_tag}"))

    @property
    def admissible(self):
        return self.audit.get("accepted") is True

    @property
    def element_count(self):
        return sum(len(self.arrays[name]) for _, name, _ in FAMILIES)

    def _parts_and_inventory(self):
        cancel = current_cancellation()
        ids = sorted(int(i) for _, name, _ in FAMILIES
                     for i in cancellable_iter(self.arrays[name + "_ids"], cancel))
        check_cancelled(cancel)
        parts = (MeshPart(self.part_uuid, 3, self.solid_tag, "CAD solid", tuple(ids)),)
        inventory = tuple(CellInventory(3, typ, title, 1, len(self.arrays[name]), "physical", True)
                          for typ, name, title in FAMILIES)
        inventory += tuple(CellInventory(2, typ, title, 1, len(self.arrays[name]), "boundary", True)
                           for typ, name, title in ((2, "triangles", "Triangle 3"), (3, "quads", "Quadrilateral 4")))
        return parts, inventory

    def to_native_mesh(self, *, length_unit=None):
        cancel = current_cancellation()
        check_cancelled(cancel)
        if length_unit not in (None, "mm"):
            raise PrepError("unit_mismatch", "This CAD mesh was generated in millimetres; relabeling is not a conversion.")
        if not self.admissible or package_assets(self.folder)[2] != self.assets:
            raise PrepError("candidate_changed", "Reopen the complete accepted candidate before adoption.")
        a = self.arrays
        from .mesh_adoption_resources import preflight_adoption
        preflight_adoption(len(a["points"]),
            ((a[name].shape[1], len(a[name]), int(typ == 6)) for typ, name, _ in FAMILIES))
        check_cancelled(cancel)
        owner = self.part_uuid
        nodes = []
        for index, (i, xyz) in enumerate(zip(a["node_ids"], a["points"])):
            if index % 4096 == 0:
                check_cancelled(cancel)
            nodes.append(MeshNode(int(i), tuple(map(float, xyz))))
        nodes = tuple(nodes)
        cells = []
        for typ, name, title in FAMILIES:
            for index, (i, row) in enumerate(zip(a[name + "_ids"], a[name])):
                if index % 4096 == 0:
                    check_cancelled(cancel)
                cells.append(MeshCell(int(i), 3, typ, title, 1, tuple(map(int, a["node_ids"][row])), owner))
        cells.sort(key=lambda cell: cell.id)
        check_cancelled(cancel)
        parts, inventory = self._parts_and_inventory()
        return NativeMesh(nodes, tuple(cells), parts, "mm", None, self.mesh_uuid, 3, inventory,
                          len(a["triangles"]) + len(a["quads"]), (), self.assets, SOURCE_KIND)

    def save(self, parent, cancel=None):
        cancel = current_cancellation(cancel)
        check_cancelled(cancel)
        if package_assets(self.folder)[2] != self.assets:
            raise PrepError("candidate_changed", "The source package changed before saving.")
        target = Path(parent).expanduser().resolve() / ("pyramid-free-" + uuid4().hex[:12])
        pending = target.with_name(target.name + ".pending")
        try:
            pending.mkdir(parents=True)
            files = [(Path(asset.path), asset.sha256) for asset in self.assets]
            required = {path.name for path, _ in files}
            files.extend((path, _sha(path)) for path in self.folder.iterdir()
                         if path.is_file() and not path.is_symlink() and path.name not in required)
            for source, digest in files:
                check_cancelled(cancel)
                shutil.copyfile(source, pending / source.name)
                if _sha(pending / source.name) != digest:
                    raise PrepError("candidate_changed", "An input changed while the package was being copied.")
            check_cancelled(cancel)
            pending.rename(target)
        finally:
            if pending.exists():
                shutil.rmtree(pending)
        return target


def load_pyramid_free_candidate(path, *, cancel=None, timeout=300.):
    cancel = current_cancellation(cancel)
    check_cancelled(cancel)
    folder, report, assets = package_assets(path)
    arrays, audit, solid_tag = _inspect(folder, assets, cancel=cancel, timeout=timeout)
    return PyramidFreeCandidate(folder, arrays, report, audit, assets, solid_tag)


def generate_pyramid_free_candidate(source, parent, *, size_mm, cancel=None, timeout=300.,
                                    netgen_python=None, memory_limit_mib=3072, storage_mode="auto",
                                    boundary_tolerance_mm=0.):
    cancel = current_cancellation(cancel)
    check_cancelled(cancel)
    if not math.isfinite(size_mm) or size_mm <= 0 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Mesh size and computation time limit must be finite and positive.")
    if storage_mode not in {"auto", "native", "stream"}:
        raise ValueError("Expected auto, native or stream storage.")
    if not math.isfinite(boundary_tolerance_mm) or boundary_tolerance_mm < 0:
        raise ValueError("Boundary tolerance must be finite and nonnegative.")
    source = Path(source).expanduser().resolve()
    if source.suffix.lower() not in (".step", ".stp", ".brep") or not source.is_file():
        raise ValueError("Choose a STEP or BREP file containing one closed solid.")
    parent = Path(parent).expanduser().resolve()
    parent.mkdir(parents=True, exist_ok=True)
    output = parent / ("pyramid-free-" + uuid4().hex[:12])
    command = [sys.executable, "-u", "-X", "faulthandler", "-m", "caelab_prep.adapters.pyramid_free_worker",
               str(source), str(output), "--netgen-size-mm", str(size_mm), "--seed-timeout", str(timeout * .75),
               "--storage-mode", storage_mode, "--boundary-tolerance-mm", str(boundary_tolerance_mm)]
    if netgen_python is not None:
        command.extend(("--netgen-python", str(netgen_python)))
    with TemporaryDirectory(prefix="rea-pyramid-preview-") as temp:
        preview = Path(temp)
        command.extend(("--preview-output", str(preview)))
        try:
            result = OwnedMeshingProcess(command, env=worker_environment(memory_limit_mib=memory_limit_mib, timeout=timeout),
                                         cancel=cancel, timeout=timeout).run(log_path=parent / (output.name + ".log"))
        except Exception as error:
            # Completed CAD/Tet stages intentionally survive cancellation or a
            # timeout. The next invocation can reopen them without repeating work.
            if isinstance(error, InterruptedError):
                raise
            raise PrepError("pyramid_free_worker", "Meshing stopped; completed stages are retained.",
                            {"folder": str(output), "reason": str(error)}) from error
        report_path = output / "report.json"
        report = json.loads(report_path.read_text(encoding="utf8")) if report_path.is_file() else {}
        if result.returncode or report.get("accepted") is not True:
            raise PrepError("mesh_quality", report.get("error", "Meshing did not produce an accepted mesh."),
                            {"folder": str(output), "stage": report.get("stage")})
        if report.get("storage_backend") == "chunked_msh41":
            # The owned generation process already inspected every saved byte
            # and native cell. Its private transfer avoids immediately repeating
            # that expensive inspection; future saved-package opens recheck it.
            folder, report, assets = package_assets(output)
            reply = json.loads((preview / "result.json").read_text(encoding="utf8"))
            path = preview / "mesh.npz"
            if (reply.get("ok") is not True or reply.get("mesh_sha256") != report.get("mesh_sha256")
                    or reply.get("compact_sha256") != _sha(path) or reply["audit"]["quality"] != report["quality"]):
                raise PrepError("candidate_changed", "The generated mesh transfer is incomplete or changed.")
            check_cancelled(cancel)
            with np.load(path, allow_pickle=False) as data:
                arrays = {key: data[key] for key in data.files}
            for array in arrays.values():
                array.setflags(write=False)
            if _sha(path) != reply["compact_sha256"] or package_assets(folder)[2] != assets:
                raise PrepError("candidate_changed", "The generated mesh changed during preview transfer.")
            check_cancelled(cancel)
            return PyramidFreeCandidate(folder, arrays, report, reply["audit"], assets, int(reply["solid_tag"]))
    return load_pyramid_free_candidate(output, cancel=cancel)


def read_native_admission(native, *, solver_adoption, solver_selection=None):
    cancel = current_cancellation()
    check_cancelled(cancel)
    from .generated_mesh_adoption import GeneratedSolidAdmission, require_supported_generated_solid
    if solver_adoption:
        require_supported_generated_solid(native, solver_selection=solver_selection)
    manifests = [a for a in native.assets if a.kind == "pyramid_free_report"]
    if len(manifests) != 1:
        raise PrepError("invalid_native_mesh", "A complete pyramid-free package is required.")
    c = load_pyramid_free_candidate(manifests[0].path)
    a = c.arrays
    parts, inventory = c._parts_and_inventory()
    if (native.assets != c.assets or native.groups or native.source_kind != SOURCE_KIND or native.dimension != 3
            or native.geometry_resource_uuid is not None or native.mesh_uuid != c.mesh_uuid or native.length_unit != "mm"
            or native.parts != parts or native.inventory != inventory or native.unused_node_ids
            or native.omitted_boundary_cells != len(a["triangles"]) + len(a["quads"])
            or len(native.nodes) != len(a["points"]) or len(native.elements) != c.element_count):
        raise PrepError("invalid_native_mesh", "Native ownership or inventory differs from its saved mesh.")
    for index, (node, i, xyz) in enumerate(zip(native.nodes, a["node_ids"], a["points"])):
        if index % 4096 == 0:
            check_cancelled(cancel)
        if node != MeshNode(int(i), tuple(map(float, xyz))):
            raise PrepError("invalid_native_mesh", "Native coordinates differ from the saved candidate.")
    # Compare without allocating a second million-element Python object graph.
    by_id = {cell.id: cell for cell in cancellable_iter(native.elements, cancel)}
    if len(by_id) != c.element_count:
        raise PrepError("invalid_native_mesh", "Duplicate native element IDs.")
    owner = c.part_uuid
    for typ, name, title in FAMILIES:
        for index, (i, row) in enumerate(zip(a[name + "_ids"], a[name])):
            if index % 4096 == 0:
                check_cancelled(cancel)
            expected = MeshCell(int(i), 3, typ, title, 1, tuple(map(int, a["node_ids"][row])), owner)
            if by_id.get(int(i)) != expected:
                raise PrepError("invalid_native_mesh", "Native connectivity differs from the saved candidate.")
    volumes = {c.solid_tag: sum(q["volume"] for q in c.audit["quality"].values())}
    original = c.report.get("source_original_path")
    origins = c.report.get("original_input_paths", [original] if original is not None else [])
    if (not isinstance(origins, list) or any(not isinstance(path, str) or not path.strip()
            or not (Path(path).is_absolute() or PureWindowsPath(path).is_absolute()) for path in origins)
            or original is not None and (not isinstance(original, str) or original not in origins)):
        raise PrepError("invalid_native_mesh", "Original pyramid-free input paths are incomplete or invalid.")
    return GeneratedSolidAdmission(native, .025, .08, volumes, original,
                                   tuple(dict.fromkeys([*(asset.path for asset in c.assets), *origins])))


def validate_native_coordinates(admission, coordinates):
    manifest = next(a.path for a in admission.mesh.assets if a.kind == "pyramid_free_report")
    folder, _, assets = package_assets(manifest)
    if (set(coordinates) != {n.id for n in admission.mesh.nodes}
            or any(len(row) != 3 or not all(map(math.isfinite, row)) for row in coordinates.values())):
        raise PrepError("native_precision", "Native coordinates are incomplete or nonfinite.")
    values = np.array([coordinates[n.id] for n in admission.mesh.nodes], dtype=float)
    audit = _inspect(folder, assets, coordinates=values)
    actual = sum(q["volume"] for q in audit["quality"].values())
    if not audit["accepted"] or not math.isclose(actual, sum(admission.volumes.values()), rel_tol=1e-9):
        raise PrepError("native_precision", "Native coordinate rounding changed the mesh quality or volume.")
    return audit


def write_calculix_include(candidate, destination, *, cancel=None):
    """Stream every native C3D4/C3D8/C3D6 without building a Python cell graph."""
    from .mesher_solver_gate import _ccx_coordinate
    cancel = current_cancellation(cancel)
    check_cancelled(cancel)
    if package_assets(candidate.folder)[2] != candidate.assets:
        raise PrepError("candidate_changed", "The saved candidate changed before export.")
    # Re-read actual assets rather than trusting caller-modified preview arrays.
    c = load_pyramid_free_candidate(candidate.folder, cancel=cancel)
    destination = Path(destination).expanduser().resolve()
    if destination.exists():
        raise FileExistsError(f"Choose a new output file: {destination}")
    if any(destination == Path(a.path).resolve() for a in c.assets):
        raise PrepError("original_source_required", "The mesh export cannot replace an input file.")
    points = c.arrays["points"]
    encoded = np.empty_like(points)
    for i, point in enumerate(points):
        if i % 4096 == 0:
            check_cancelled(cancel)
        encoded[i] = [float(_ccx_coordinate(float(value))) for value in point]
    rounded = _inspect(c.folder, c.assets, cancel=cancel, coordinates=encoded)
    volume = sum(q["volume"] for q in c.audit["quality"].values())
    if not math.isclose(sum(q["volume"] for q in rounded["quality"].values()), volume, rel_tol=1e-9):
        raise PrepError("native_precision", "CalculiX field rounding changed the mesh volume.")
    pending = destination.with_name(destination.name + "." + uuid4().hex[:12] + ".pending")
    try:
        with pending.open("x", encoding="ascii", newline="\n") as stream:
            stream.write("** REA pyramid-free CAD mesh; coordinates in mm\n"
                         "** Mesh include: assign material, solid section, loads and analysis step separately.\n*NODE\n")
            for i, point in zip(c.arrays["node_ids"], points):
                if int(i) % 4096 == 0:
                    check_cancelled(cancel)
                stream.write(f"{int(i)}, " + ", ".join(_ccx_coordinate(float(v)) for v in point) + "\n")
            for typ, name, _ in FAMILIES:
                keyword = {4: "C3D4", 5: "C3D8", 6: "C3D6"}[typ]
                stream.write(f"*ELEMENT, TYPE={keyword}, ELSET=PART_1\n")
                for i, row in zip(c.arrays[name + "_ids"], c.arrays[name]):
                    if int(i) % 4096 == 0:
                        check_cancelled(cancel)
                    stream.write(", ".join(map(str, (int(i), *map(int, c.arrays["node_ids"][row])))) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        check_cancelled(cancel)
        if package_assets(c.folder)[2] != c.assets:
            raise PrepError("candidate_changed", "The saved package changed during export.")
        os.link(pending, destination)  # Atomic no-overwrite publication.
    finally:
        pending.unlink(missing_ok=True)
    return destination
