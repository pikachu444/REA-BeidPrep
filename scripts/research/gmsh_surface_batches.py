"""Resume a CAD surface in bounded visible-face batches, preserving its 1D mesh.

This is a research checkpoint tool, not a Tet or mixed-mesh acceptance gate.
Gmsh documents MeshOnlyVisible as experimental; every batch independently
checks the original owned 0D/1D nodes/elements and unselected oriented Tri3s.
See https://gmsh.info/doc/texinfo/#Mesh-options .

`init CAD MSH WORK --record producer.json` starts a NEW scratch work folder.
`resume WORK` continues its committed checkpoint. `export WORK DEST` makes a
new immutable consumer snapshot. Only two owned MSH slots are retained: the
current and preceding commit. Never consume those rotating slots as immutable
inputs; use export. Initial inputs and exported snapshots are never overwritten.
Export includes a directly reusable ``producer-binding.json``. Explicit
``active_size_fields`` recipes travel with every checkpoint and are reinstalled
after the recorded size options on each fresh native invocation. An MSH alone
does not retain these fields.

An interrupted slot write cannot invalidate the current committed checkpoint.
The previous slot may be replaced before the final pointer commit. JSON/log
history is small and retained. A native timeout leaves the last completed
batch reusable; a partial native batch is never committed.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from copy import deepcopy
from hashlib import file_digest, sha256
import importlib.util
import json
import math
import os
from pathlib import Path
import shutil
import sys
import time


SCHEMA = "rea-gmsh-surface-batches-v1"
SETTING_KEYS = (
    "Mesh.MeshSizeMax", "Mesh.MeshSizeMin", "Mesh.MeshSizeFromCurvature",
    "Mesh.MeshSizeFromPoints", "Mesh.MeshSizeExtendFromBoundary", "Mesh.Algorithm",
)
SURFACE_OPTION_VALUES = {
    "Mesh.Algorithm": {1, 2, 5, 6},
    "Mesh.MeshSizeExtendFromBoundary": {0, 1, 2},
}


def digest(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def atomic_json(path, value):
    path = Path(path)
    pending = path.with_name(path.name + ".pending")
    with pending.open("w") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(pending, path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def load_json(path):
    return json.loads(Path(path).read_text())


def size_fields_module():
    path = Path(__file__).with_name("gmsh_size_fields.py")
    spec = importlib.util.spec_from_file_location("rea_restart_size_fields", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def active_size_fields(record):
    """Read an explicit plan, including a legacy wrapper's recorded producer.

    This never guesses fields from old free-form history. A plan digest without
    its plan is rejected: deleting an active field must not silently revert to
    global sizes or to an older ancestor's fields.
    """
    current = record
    for _ in range(128):
        if not isinstance(current, dict):
            # Older metadata may store a producer path/string, not an embedded
            # JSON record. It contains no explicit plan that can be replayed.
            return None
        if "active_size_fields" in current:
            plan = current["active_size_fields"]
            if not isinstance(plan, dict):
                raise ValueError("An active size field plan must be an explicit object")
            digest_value = size_fields_module().plan_sha256(plan)
            expected = current.get("active_size_fields_sha256")
            if expected is not None and expected != digest_value:
                raise ValueError("Active size field plan digest changed")
            return deepcopy(plan)
        if "active_size_fields_sha256" in current:
            raise ValueError("Recorded active size field plan is missing")
        if "producer_record" not in current:
            return None
        current = current["producer_record"]
    raise ValueError("Producer ancestry exceeds the bounded size-plan lookup")


def carry_size_fields(record, binding):
    """Attach the exact active plan to a new consumer producer record."""
    result = dict(record)
    plan = active_size_fields(binding)
    if plan is not None:
        result["active_size_fields"] = plan
        result["active_size_fields_sha256"] = size_fields_module().plan_sha256(plan)
    return result


def restore_meshing_settings(gmsh, binding, source, *, check=None):
    """Restore scalar options first, then source/domain-bound native fields.

    Older producers did not record MeshSizeFactor; their existing fresh-process
    behavior was the native default 1. Explicit factors are always retained.
    This function is used once on each freshly imported original CAD model.
    """
    fields = size_fields_module()
    settings = {"Mesh.MeshSizeFactor": 1., **binding["settings"]}
    plan = active_size_fields(binding)
    if plan is not None:
        fields.validate_plan(plan, source_sha256=digest(source),
                             domain=domain_record(gmsh.model),
                             size_options={key: settings[key] for key in fields.SIZE_OPTIONS})
    for key, value in settings.items():
        gmsh.option.setNumber(key, value)
    if plan is None:
        return None
    return fields.install_plan(gmsh, plan, source_path=source, check=check)


@contextmanager
def work_lock(work):
    """Exclusive POSIX ownership, released by the OS even after SIGKILL."""
    if os.name != "posix":
        raise RuntimeError("This research checkpoint tool currently requires POSIX flock")
    import fcntl
    with (work / "OWNER.lock").open("a+") as stream:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("Another process owns this surface checkpoint folder") from error
        try:
            stream.seek(0); stream.truncate(); stream.write(str(os.getpid()) + "\n"); stream.flush()
            yield
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def normalize_record(record, source, mesh):
    """Accept explicit producer binding or the existing staged-Gmsh record."""
    source_hash, mesh_hash = digest(source), digest(mesh)
    if record.get("source_sha256") != source_hash:
        raise ValueError("Producer record belongs to a different CAD source")
    recorded_mesh = record.get("mesh_sha256")
    if recorded_mesh is None:
        matches = [row.get("mesh", {}).get("sha256") for row in record.get("stages", [])
                   if Path(row.get("mesh", {}).get("path", "")).resolve() == mesh.resolve()]
        if len(matches) == 1:
            recorded_mesh = matches[0]
    if recorded_mesh != mesh_hash:
        raise ValueError("Producer record does not bind these exact input MSH bytes")
    recorded_settings = record.get("settings", record.get("options", {}))
    settings = {key: recorded_settings[key] for key in SETTING_KEYS}
    if "Mesh.MeshSizeFactor" in recorded_settings:
        settings["Mesh.MeshSizeFactor"] = recorded_settings["Mesh.MeshSizeFactor"]
    if any(isinstance(v, bool) or not isinstance(v, (float, int))
           or not math.isfinite(v) for v in settings.values()):
        raise ValueError("Meshing settings must be finite numbers")
    if (settings["Mesh.MeshSizeMax"] <= 0 or settings["Mesh.MeshSizeMin"] < 0
            or settings["Mesh.MeshSizeMin"] > settings["Mesh.MeshSizeMax"]
            or settings["Mesh.MeshSizeFromCurvature"] < 0
            or settings.get("Mesh.MeshSizeFactor", 1.) <= 0):
        raise ValueError("Invalid recorded mesh size settings")
    policy = record.get("source_policy")
    if policy is None and record.get("cad_geometry_modified") is False:
        policy = "original_geometry"
    if policy not in {"original_geometry", "representation_candidate", "explicit_geometry_candidate"}:
        raise ValueError("An explicit original/candidate geometry policy is required")
    return carry_size_fields(dict(source_sha256=source_hash, initial_mesh_sha256=mesh_hash,
                settings=settings, source_policy=policy,
                producer_record_sha256=sha256(encoded(record)).hexdigest(),
                producer_inventory=record.get("cad_inventory")), record)


def validate_surface_overrides(value):
    if not isinstance(value, dict) or any(key not in SURFACE_OPTION_VALUES for key in value):
        raise ValueError("Only Algorithm and MeshSizeExtendFromBoundary may be requested for initial 2D generation")
    for key, item in value.items():
        if (isinstance(item, bool) or not isinstance(item, (float, int)) or not math.isfinite(item)
                or item not in SURFACE_OPTION_VALUES[key]):
            raise ValueError("Unsupported or non-finite requested surface option")
    return dict(value)


def effective_surface_settings(producer, overrides, *, input_triangles):
    if input_triangles:
        raise ValueError("A new surface profile requires a 1D-only checkpoint; do not mix existing partial surfaces")
    result = dict(producer)
    result.update(validate_surface_overrides(overrides))
    return result


def domain_record(model):
    inventory = {str(dim): [tag for _, tag in model.getEntities(dim)] for dim in range(4)}
    if len(inventory["3"]) != 1:
        raise ValueError("This surface restart currently requires one CAD solid")
    boundaries = {}
    types = {}
    for dim in range(4):
        for tag in inventory[str(dim)]:
            key = f"{dim}:{tag}"
            types[key] = model.getType(dim, tag)
            if dim:
                boundaries[key] = [[int(d), int(t)] for d, t in model.getBoundary(
                    [(dim, tag)], combined=False, oriented=True)]
    return dict(inventory=inventory, types=types, oriented_boundaries=boundaries)


def canonical_cells(node_keys, cells, *, cyclic=False):
    """Coordinate/classification identity permits renumbering, never reversal."""
    import numpy as np
    points = node_keys[cells]
    if cyclic and len(points):
        first = np.lexsort(tuple(points[:, :, i] for i in range(points.shape[2]-1, -1, -1)), axis=1)[:, 0]
        indices = (first[:, None] + np.arange(cells.shape[1])) % cells.shape[1]
        points = np.take_along_axis(points, indices[:, :, None], axis=1)
    rows = points.reshape(len(cells), cells.shape[1] * node_keys.shape[1])
    if len(rows):
        rows = rows[np.lexsort(rows.T[::-1])]
    return np.ascontiguousarray(rows, dtype="<f8")


def fingerprints(model):
    """Record all linear mesh ownership and oriented connectivity, tag-free."""
    import numpy as np
    tags, xyz, _ = model.mesh.getNodes(returnParametricCoord=False)
    order = np.argsort(tags)
    tags = tags[order]
    xyz = np.asarray(xyz).reshape(-1, 3)[order]
    if not np.isfinite(xyz).all() or len(np.unique(tags)) != len(tags):
        raise ValueError("Invalid mesh node coordinates or repeated node tags")
    keys = np.empty((len(tags), 5), dtype=np.float64)
    keys[:, :2] = -1
    keys[:, 2:] = xyz
    node_hashes = {}
    for dim in range(4):
        for _, owner in model.getEntities(dim):
            owned, coords, parameters = model.mesh.getNodes(dim, owner, returnParametricCoord=True)
            locations = np.searchsorted(tags, owned)
            if len(owned) and (locations.max() >= len(tags) or not np.array_equal(tags[locations], owned)):
                raise ValueError("Owned mesh nodes have no global node identity")
            if len(owned) and np.any(keys[locations, 0] != -1):
                raise ValueError("A mesh node is classified on multiple CAD entities")
            keys[locations, :2] = (dim, owner)
            rows = np.asarray(coords).reshape(-1, 3)
            if not np.array_equal(rows, xyz[locations]):
                raise ValueError("Owned node coordinates differ from the global node coordinates")
            permutation = np.arange(len(rows))
            if len(rows):
                permutation = np.lexsort(rows.T[::-1])
                rows = rows[permutation]
            if len(rows) > 1 and np.any(np.all(rows[1:] == rows[:-1], axis=1)):
                raise ValueError("Distinct mesh nodes share a CAD owner and coordinate identity")
            parameters = np.asarray(parameters, dtype=np.float64)
            if not np.isfinite(parameters).all():
                raise ValueError("Non-finite native node parameters")
            layout = "absent"
            if len(parameters):
                if dim == 0 or len(parameters) != dim * len(owned):
                    raise ValueError("Incomplete native node parameter array")
                parameters = parameters.reshape(len(owned), dim)[permutation]
                layout = f"{dim}d"
            node_hashes[f"{dim}:{owner}"] = dict(count=len(owned), sha256=sha256(
                np.ascontiguousarray(rows, dtype="<f8").tobytes()).hexdigest(),
                parametric_layout=layout, parametric_count=int(parameters.size),
                parametric_sha256=sha256(np.ascontiguousarray(parameters, dtype="<f8").tobytes()).hexdigest())
    if np.any(keys[:, 0] < 0):
        raise ValueError("Unclassified mesh nodes cannot be resumed safely")
    result = dict(nodes=len(tags), vertices={}, curves={}, faces={})
    for dim, section, allowed, width in ((0, "vertices", 15, 1), (1, "curves", 1, 2), (2, "faces", 2, 3)):
        for _, owner in model.getEntities(dim):
            types, element_tags, flat = model.mesh.getElements(dim, owner)
            if any(int(kind) != allowed and len(ids) for kind, ids in zip(types, element_tags)):
                raise ValueError("Only Point1, Line2 and Tri3 checkpoints are supported")
            pieces = [np.asarray(nodes, dtype=np.uint64) for kind, nodes in zip(types, flat) if int(kind) == allowed]
            raw = np.concatenate(pieces) if pieces else np.empty(0, dtype=np.uint64)
            locations = np.searchsorted(tags, raw)
            if len(raw) and (locations.max() >= len(tags) or not np.array_equal(tags[locations], raw)):
                raise ValueError("Element references a missing node")
            cells = locations.reshape(-1, width)
            canonical = canonical_cells(keys, cells, cyclic=(dim == 2))
            result[section][str(owner)] = dict(elements=len(cells),
                connectivity_sha256=sha256(canonical.tobytes()).hexdigest(),
                owned_nodes=node_hashes[f"{dim}:{owner}"])
    if any(len(ids) for ids in model.mesh.getElements(3)[1]):
        raise ValueError("Do not resume surfaces underneath existing volume cells")
    return result


def check_preserved(baseline, before, after, selected):
    if after["vertices"] != baseline["vertices"] or after["curves"] != baseline["curves"]:
        raise ValueError("Native surface generation changed original owned 0D/1D data")
    selected = {str(tag) for tag in selected}
    if set(after["faces"]) != set(before["faces"]):
        raise ValueError("CAD face ownership inventory changed")
    for tag in before["faces"]:
        if tag not in selected and after["faces"][tag] != before["faces"][tag]:
            raise ValueError(f"Native generation changed an unselected owned oriented face: {tag}")
    if any(after["faces"][tag]["elements"] == 0 for tag in selected):
        raise ValueError("The native batch left a selected face without triangles")


def face_boundary_status(triangles, signed_curve_lines, *, triangle_coordinates=None):
    """Check complete Tri3 perimeter against CAD wires; opposite seams cancel.

    A whole face may have either orientation relative to its CAD wire. This
    check records that sign and requires consistent interior cancellation; it
    does not claim global solid-outward orientation or geometric injectivity.
    """
    import numpy as np
    triangles = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    if not len(triangles):
        return dict(complete=False, reason="empty_face", triangles=0)
    if np.any(np.diff(np.sort(triangles, axis=1), axis=1) == 0):
        return dict(complete=False, reason="repeated_triangle_node", triangles=len(triangles))
    if triangle_coordinates is not None:
        points = np.asarray(triangle_coordinates, dtype=np.float64)
        if points.shape != (len(triangles), 3, 3) or not np.isfinite(points).all():
            return dict(complete=False, reason="invalid_triangle_coordinates", triangles=len(triangles))
        cross = np.cross(points[:, 1]-points[:, 0], points[:, 2]-points[:, 0])
        if not np.isfinite(cross).all() or np.any(np.max(np.abs(cross), axis=1) == 0):
            return dict(complete=False, reason="zero_or_nonfinite_physical_triangle_area", triangles=len(triangles))
    if len(np.unique(np.sort(triangles, axis=1), axis=0)) != len(triangles):
        return dict(complete=False, reason="duplicate_triangle", triangles=len(triangles))

    def balance(edges):
        edges = np.asarray(edges, dtype=np.int64).reshape(-1, 2)
        keys, inverse, counts = np.unique(np.sort(edges, axis=1), axis=0,
                                          return_inverse=True, return_counts=True)
        winding = np.bincount(inverse, weights=np.where(edges[:, 0] < edges[:, 1], 1, -1), minlength=len(keys)).astype(np.int64)
        return keys, counts, winding

    edges = triangles[:, ((0, 1), (1, 2), (2, 0))].reshape(-1, 2)
    keys, counts, winding = balance(edges)
    if np.any(counts > 2) or np.any((counts == 2) & (winding != 0)):
        return dict(complete=False, reason="nonmanifold_or_inconsistent_interior_edge", triangles=len(triangles))
    actual_keys, actual_signs = keys[winding != 0], winding[winding != 0]
    pieces = []
    for lines, sign in signed_curve_lines:
        lines = np.asarray(lines, dtype=np.int64).reshape(-1, 2)
        # Collapsed source edges contribute no one-dimensional perimeter.
        lines = lines[lines[:, 0] != lines[:, 1]]
        pieces.append(lines if sign > 0 else lines[:, ::-1])
    expected = np.concatenate(pieces) if pieces else np.empty((0, 2), dtype=np.int64)
    expected_keys, _, expected_signs = balance(expected)
    keep = expected_signs != 0
    expected_keys, expected_signs = expected_keys[keep], expected_signs[keep]
    if np.any(np.abs(expected_signs) != 1):
        return dict(complete=False, reason="repeated_or_inconsistent_CAD_wire", triangles=len(triangles))
    if not np.array_equal(actual_keys, expected_keys):
        return dict(complete=False, reason="triangle_perimeter_does_not_match_CAD_curves", triangles=len(triangles),
                    triangle_boundary_edges=len(actual_keys), expected_boundary_edges=len(expected_keys))
    if np.array_equal(actual_signs, expected_signs):
        orientation = 1
    elif np.array_equal(actual_signs, -expected_signs):
        orientation = -1
    else:
        return dict(complete=False, reason="inconsistent_CAD_wire_orientation", triangles=len(triangles))
    return dict(complete=True, reason="complete_topological_face_perimeter", triangles=len(triangles),
                boundary_edges=len(actual_keys), orientation_relative_to_CAD_wire=orientation)


def native_face_completion(model, faces):
    import numpy as np
    node_tags, coordinates, _ = model.mesh.getNodes(returnParametricCoord=False)
    order = np.argsort(node_tags)
    node_tags = node_tags[order]
    coordinates = np.asarray(coordinates).reshape(-1, 3)[order]
    result = {}
    for face in faces:
        _, triangles = model.mesh.getElementsByType(2, int(face))
        triangles = np.asarray(triangles).reshape(-1, 3)
        lines = []
        for dim, signed_curve in model.getBoundary([(2, int(face))], combined=False, oriented=True):
            if dim != 1:
                raise ValueError("Unexpected non-curve boundary of CAD face")
            _, connectivity = model.mesh.getElementsByType(1, abs(signed_curve))
            lines.append((connectivity, 1 if signed_curve > 0 else -1))
        locations = np.searchsorted(node_tags, triangles)
        if len(triangles) and (locations.max() >= len(node_tags) or not np.array_equal(node_tags[locations], triangles)):
            raise ValueError("Face completeness audit found a missing mesh node")
        result[str(face)] = face_boundary_status(triangles, lines, triangle_coordinates=coordinates[locations])
    return result


def resolve_current(work, state):
    current = state["current"]
    path = Path(current["mesh"])
    if not path.is_absolute():
        path = work / path
    if digest(path) != current["sha256"]:
        raise ValueError("Current checkpoint mesh hash does not match its committed pointer")
    return path


def verify_serialized_checkpoint(gmsh, source, mesh, expected_domain, expected_mesh):
    """Reimport CAD and the actual pending bytes into a separate native model."""
    previous = gmsh.model.getCurrent()
    name = "rea_checkpoint_reopen"
    if name in gmsh.model.list():
        raise ValueError("Unexpected checkpoint audit model already exists")
    gmsh.model.add(name)
    try:
        gmsh.model.occ.importShapes(str(source), highestDimOnly=True)
        gmsh.model.occ.synchronize()
        if domain_record(gmsh.model) != expected_domain:
            raise ValueError("Reopened CAD domain differs from checkpoint source")
        gmsh.merge(str(mesh))
        if domain_record(gmsh.model) != expected_domain or fingerprints(gmsh.model) != expected_mesh:
            raise ValueError("Serialized checkpoint lost mesh ownership, orientation or native parameters")
    finally:
        gmsh.model.remove()
        gmsh.model.setCurrent(previous)


def commit_checkpoint(work, state, pending_mesh, record):
    """Commit bytes + metadata before one atomic pointer; only owned slots rotate."""
    current_slot = state["current"].get("slot")
    slot = 1 - current_slot if current_slot in (0, 1) else 0
    target = work / f"slot-{slot}.msh"
    if pending_mesh.resolve() == target.resolve():
        raise ValueError("Checkpoint staging file must not be a committed slot")
    mesh_hash = digest(pending_mesh)
    with pending_mesh.open("rb") as stream:
        os.fsync(stream.fileno())
    os.replace(pending_mesh, target)
    record = dict(record, mesh_sha256=mesh_hash, slot=slot)
    atomic_json(work / f"slot-{slot}.json", record)
    next_state = dict(state, generation=state["generation"]+1,
                      previous=state["current"], current=dict(slot=slot, mesh=target.name,
                      sha256=mesh_hash, fingerprints=record["fingerprints"],
                      completed_faces=record.get("completed_faces", [])))
    atomic_json(work / "CURRENT.json", next_state)
    return next_state


def export_checkpoint(work, destination):
    state = load_json(work / "CURRENT.json")
    if state.get("session_sha256") != digest(work / "SESSION.json"):
        raise ValueError("Session binding/settings/domain metadata changed")
    source = resolve_current(work, state)
    destination.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(source, destination / "surface.msh")
    with (destination / "surface.msh").open("rb") as stream:
        os.fsync(stream.fileno())
    session = load_json(work / "SESSION.json")
    exported = dict(session=session, state=state, mesh_sha256=digest(destination / "surface.msh"),
                    producer_work=str(work.resolve()), partial_surface=True, full_mesh_accepted=False)
    atomic_json(destination / "checkpoint.json", exported)
    prior = session["producer_record"]
    history = prior.get("history", [])
    if not isinstance(history, list):
        raise ValueError("Producer history must be a JSON list")
    entry = dict(operation="immutable staged surface export", generation=state["generation"],
                 input_mesh_sha256=session["initial_mesh_sha256"],
                 session_sha256=state["session_sha256"], mesh_sha256=exported["mesh_sha256"])
    producer = carry_size_fields(dict(source_sha256=session["source_sha256"],
                    mesh_sha256=exported["mesh_sha256"], settings=dict(session["settings"]),
                    source_policy=session["source_policy"], cad_inventory=session["domain"]["inventory"],
                    producer_record=prior, history=[*history, entry], lineage=entry,
                    full_mesh_accepted=False), session)
    atomic_json(destination / "producer-binding.json", producer)
    for path in destination.iterdir():
        path.chmod(0o444)
    return exported


def configure_limits(seconds):
    # Called only by the disposable CLI, before importing NumPy or Gmsh.
    if not math.isfinite(seconds) or not 0 < seconds <= 240:
        raise ValueError("Worker seconds must be in (0, 240]")
    from caelab_prep.reconstruction.worker_limits import arm_worker_limits, with_worker_deadline
    environment = with_worker_deadline(os.environ, seconds)
    memory = int(environment.get("REA_MESH_MEMORY_LIMIT_MIB", "3072"))
    if memory <= 0:
        raise ValueError("Inherited memory limit must be positive MiB")
    environment["REA_MESH_MEMORY_LIMIT_MIB"] = str(min(memory, 3072))
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        environment[name] = "1"
    os.environ.update(environment)
    arm_worker_limits()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    for mode in ("init", "resume"):
        command = sub.add_parser(mode)
        if mode == "init":
            command.add_argument("source", type=Path)
            command.add_argument("mesh", type=Path)
        command.add_argument("work", type=Path)
        if mode == "init":
            command.add_argument("--record", type=Path, required=True)
            command.add_argument("--surface-settings", type=Path,
                                 help="Explicit initial 2D Algorithm/Extend override JSON; only with a 1D input")
        else:
            command.add_argument("--source", type=Path)
        command.add_argument("--batch-size", type=int, default=16)
        command.add_argument("--max-batches", type=int, default=1)
        command.add_argument("--seconds", type=float, default=180.)
        command.add_argument("--active", type=Path)
        command.add_argument("--faces", type=int, nargs="+", help="At most 32 explicit incomplete faces; other faces stay pending")
    command = sub.add_parser("export")
    command.add_argument("work", type=Path)
    command.add_argument("destination", type=Path)
    args = parser.parse_args(argv)
    work = args.work.resolve()
    if args.mode == "init":
        work.mkdir(parents=True, exist_ok=False)
    elif not work.is_dir():
        raise ValueError("Checkpoint work folder does not exist")
    with work_lock(work):
        return run_locked(args, work)


def run_locked(args, work):
    if args.mode == "export":
        result = export_checkpoint(work, args.destination.resolve())
        print(json.dumps(dict(mesh_sha256=result["mesh_sha256"], snapshot=str(args.destination.resolve()))))
        return
    if not 1 <= args.batch_size <= 32 or not 1 <= args.max_batches <= 32:
        raise ValueError("Batch size and invocation batch count must be in [1,32]")
    configure_limits(args.seconds)
    started = time.monotonic()
    if args.mode == "init":
        source, mesh = args.source.resolve(), args.mesh.resolve()
        producer_record = load_json(args.record)
        binding = normalize_record(producer_record, source, mesh)
        requested = validate_surface_overrides(load_json(args.surface_settings)) if args.surface_settings else {}
        session = dict(schema=SCHEMA, source=str(source), initial_mesh=str(mesh), **binding,
                       producer_record=producer_record, producer_settings=dict(binding["settings"]),
                       requested_surface_overrides=requested,
                       surface_override_file_sha256=digest(args.surface_settings) if args.surface_settings else None)
        state = None
    else:
        session = load_json(work / "SESSION.json")
        state = load_json(work / "CURRENT.json")
        if session.get("schema") != SCHEMA or state.get("schema") != SCHEMA:
            raise ValueError("Unknown checkpoint schema")
        if digest(work / "SESSION.json") != state["session_sha256"]:
            raise ValueError("Session binding/settings/domain metadata changed")
        if any("parametric_layout" not in row.get("owned_nodes", {})
               for section in ("vertices", "curves", "faces")
               for row in state["current"]["fingerprints"][section].values()):
            raise ValueError("Legacy XYZ-only checkpoint: export it, then initialize a new work folder with native parameters")
        source = args.source.resolve() if args.source else Path(session["source"])
        if digest(source) != session["source_sha256"]:
            raise ValueError("Resume CAD source has changed")
        mesh = resolve_current(work, state)
    script_hash = digest(__file__)
    source_snapshot = work / "sources" / (script_hash + ".py")
    if not source_snapshot.exists():
        source_snapshot.parent.mkdir(exist_ok=True)
        shutil.copyfile(__file__, source_snapshot)
        source_snapshot.chmod(0o444)
    import gmsh
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        for dimension in (1, 2, 3):
            gmsh.option.setNumber(f"Mesh.MaxNumThreads{dimension}D", 1)
        gmsh.model.occ.importShapes(str(source), highestDimOnly=True)
        gmsh.model.occ.synchronize()
        domain = domain_record(gmsh.model)
        if args.mode == "init":
            if session["producer_inventory"] is not None and session["producer_inventory"] != domain["inventory"]:
                raise ValueError("Producer domain inventory differs from freshly loaded CAD")
            session.update(domain=domain, domain_sha256=sha256(encoded(domain)).hexdigest(), gmsh_version=gmsh.__version__)
        elif domain != session["domain"] or gmsh.__version__ != session["gmsh_version"]:
            raise ValueError("CAD topology/entity identity or Gmsh version changed")
        gmsh.merge(str(mesh))
        if domain_record(gmsh.model) != domain:
            raise ValueError("Merging the saved mesh changed the source CAD domain")
        before = fingerprints(gmsh.model)
        if args.mode == "init" and args.surface_settings:
            session["settings"] = effective_surface_settings(session["producer_settings"],
                session["requested_surface_overrides"], input_triangles=sum(row["elements"] for row in before["faces"].values()))
        field_replay = restore_meshing_settings(gmsh, session, source)
        completion = native_face_completion(gmsh.model, [int(tag) for tag in before["faces"]])
        if args.mode == "init":
            session["baseline"] = dict(vertices=before["vertices"], curves=before["curves"])
            atomic_json(work / "SESSION.json", session)
            state = dict(schema=SCHEMA, session_sha256=digest(work / "SESSION.json"), generation=0,
                         previous=None, current=dict(mesh=str(mesh), sha256=digest(mesh), fingerprints=before,
                         completed_faces=sorted(int(tag) for tag, value in completion.items() if value["complete"])))
            atomic_json(work / "CURRENT.json", state)
        elif before != state["current"]["fingerprints"]:
            raise ValueError("Reopened mesh differs from the committed ownership/connectivity record")
        options = dict(session["settings"], **{"Mesh.MeshOnlyVisible": 1, "Mesh.MeshOnlyEmpty": 1,
            "Mesh.Binary": 1, "Mesh.MshFileVersion": 4.1, "Mesh.SaveAll": 1, "Mesh.SaveParametric": 1})
        for name, value in options.items():
            gmsh.option.setNumber(name, value)
        if args.faces is not None:
            if len(args.faces) > 32 or len(set(args.faces)) != len(args.faces):
                raise ValueError("Explicit face selection must have at most 32 distinct entries")
            if any(str(tag) not in completion or completion[str(tag)]["complete"] for tag in args.faces):
                raise ValueError("Explicit selection must contain only existing incomplete CAD faces")
        for _ in range(args.max_batches):
            missing = sorted(int(tag) for tag, info in completion.items() if not info["complete"])
            requested = missing if args.faces is None else [tag for tag in args.faces if tag in missing]
            if not requested:
                break
            selected = requested[:args.batch_size]
            progress = dict(pid=os.getpid(), stage="native_face_batch", selected_faces=selected,
                            checkpoint=str(work / "CURRENT.json"), generation=state["generation"],
                            completed_faces=len(before["faces"])-len(missing), remaining_faces=len(missing),
                            source_policy=session["source_policy"], full_mesh_accepted=False,
                            next_step="Resume only missing faces from CURRENT.json")
            atomic_json(work / "ACTIVE.json", progress)
            if args.active:
                prior = load_json(args.active) if args.active.exists() else {}
                prior.update(phase=progress["stage"], checkpoint=progress["checkpoint"], next_step=progress["next_step"])
                atomic_json(args.active, prior)
            gmsh.model.setVisibility(gmsh.model.getEntities(), 0, recursive=False)
            gmsh.model.setVisibility([(2, tag) for tag in selected], 1, recursive=False)
            incomplete_existing = [(2, tag) for tag in selected if before["faces"][str(tag)]["elements"]]
            if incomplete_existing:
                gmsh.model.mesh.clear(incomplete_existing)
            batch_started = time.monotonic()
            gmsh.model.mesh.generate(2)
            gmsh.model.setVisibility(gmsh.model.getEntities(), 1, recursive=False)
            if domain_record(gmsh.model) != domain:
                raise ValueError("Surface generation changed CAD domain identity")
            after = fingerprints(gmsh.model)
            check_preserved(session["baseline"], before, after, selected)
            selected_completion = native_face_completion(gmsh.model, selected)
            incomplete = {tag: info for tag, info in selected_completion.items() if not info["complete"]}
            if incomplete:
                raise ValueError("Native batch returned incomplete CAD face perimeters: " + json.dumps(incomplete))
            pending = work / "next.pending.msh"
            gmsh.write(str(pending))
            with pending.open("ab") as stream:
                stream.write(("\n$Comments\nREA source CAD sha256: " + session["source_sha256"] + "\n$EndComments\n").encode())
            if digest(source) != session["source_sha256"]:
                raise ValueError("Source CAD changed during the native batch")
            verify_serialized_checkpoint(gmsh, source, pending, domain, after)
            completion.update(selected_completion)
            completed = sorted(int(tag) for tag, info in completion.items() if info["complete"])
            record = dict(schema=SCHEMA, source_sha256=session["source_sha256"], domain_sha256=session["domain_sha256"],
                          script_sha256=script_hash,
                          settings=session["settings"], source_policy=session["source_policy"], fingerprints=after,
                          size_field_replay=field_replay,
                          selected_faces=selected, completed_faces=completed, seconds=time.monotonic()-batch_started,
                          selected_face_completion=selected_completion,
                          original_0d_1d_preserved=True, unselected_owned_oriented_triangles_preserved=True,
                          serialized_reopen_verified=True,
                          full_mesh_accepted=False, surface_closure_audited=False)
            state = commit_checkpoint(work, state, pending, record)
            with (work / "history.jsonl").open("a") as stream:
                stream.write(json.dumps({k: v for k, v in record.items() if k not in ("fingerprints", "completed_faces")}, allow_nan=False)+"\n")
                stream.flush(); os.fsync(stream.fileno())
            before = after
            print(json.dumps(dict(generation=state["generation"], batch_faces=selected,
                                  completed_faces=len(completed), total_faces=len(before["faces"]),
                                  seconds=record["seconds"], nodes=after["nodes"])), flush=True)
        remaining = [int(tag) for tag, info in completion.items() if not info["complete"]]
        atomic_json(work / "ACTIVE.json", dict(pid=None, stage="batch_invocation_complete", generation=state["generation"],
                    checkpoint=str(work / "CURRENT.json"), remaining_faces=remaining, seconds=time.monotonic()-started,
                    source_policy=session["source_policy"], full_mesh_accepted=False,
                    size_field_replay=field_replay,
                    next_step="Resume missing faces; audit whole skin before volume meshing"))
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    main()
