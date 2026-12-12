"""Restore intrinsic curve-node order before resuming empty CAD faces.

Usage::

    python scripts/research/gmsh_curve_order.py CAD INPUT_MSH PRODUCER_JSON NEW_DIR \
        --faces FACE_ID [FACE_ID ...] --seconds 120

The producer's recorded size options and ``active_size_fields`` are restored on
every invocation. An optional ``--curve-plan`` appends a source/input-bound
recipe update; existing recipes are retained unless explicitly replaced by ID.
The update JSON uses schema ``rea.gmsh-size-field-update.v1``, source_sha256,
input_mesh_sha256, recipes and optional replace_ids. Recipes follow
``gmsh_size_fields.py``. Legacy narrow-curve plans remain accepted and become
named curve-distance recipes tied to their exact input JSON hash. The output
``surface.msh`` and ``producer-binding.json`` can be passed directly to this CLI
or ``gmsh_surface_batches.py init`` without resupplying the plan.

With --refine-chord-mm instead of --faces, split the largest sampled deviation
among curves with all incident faces empty. Keep old node IDs and parameters,
assign each split Line2 ID to its first child, and generate all incident faces.
The three samples per interval are not a continuous deviation certificate.

By default this changes storage order only: owned node IDs, XYZ and parameters, original
Line2 IDs/connectivity, source vertices and every unselected owned Tri3/UV are
preserved. Every incident face of a curve needing reordering must be empty.
The helper preflights all curves before mutation and restores their original
storage on a Python/native error. The disposable POSIX CLI has its own deadline,
3 GiB maximum address space, one thread, atomic report and actual saved-byte
reopen checks. It never replaces its input files or an existing output folder.

Gmsh 4.15.2 src/mesh/meshGFace.cpp, buildConsecutiveListOfVertices, consumes
GEdge::mesh_vertices from the low parameter endpoint to the high endpoint, then
tries both face-use directions. src/mesh/meshGEdge.cpp constructs this intrinsic
order; orientMeshGEdge reverses Line2 orientation separately. Thus sorting does
not reverse a CAD arc or its use in a face wire. Primary source:
https://gmsh.info/src/gmsh-4.15.2-source.tgz ; API clear/addNodes:
https://gmsh.info/doc/texinfo/#Namespace-gmsh_002fmodel_002fmesh

This is a private surface restart, not a whole-skin, Tet or mixed-mesh quality
approval. Existing quality floors and downstream acceptance are unchanged.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import importlib.util
import json
import math
import os
from pathlib import Path
import time


def _batches():
    path = Path(__file__).with_name("gmsh_surface_batches.py")
    spec = importlib.util.spec_from_file_location("rea_curve_order_batches", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _positive_ids(values, maximum, label):
    values = list(values)
    if (not 1 <= len(values) <= maximum or len(set(values)) != len(values)
            or any(isinstance(v, bool) or not isinstance(v, int) or v <= 0 for v in values)):
        raise ValueError(f"Select one to {maximum} distinct positive {label} IDs")
    return values


def tagged_fingerprints(model):
    """Exact tag/owner/XYZ/parameter/element identity, independent of row order."""
    import numpy as np
    result = {}
    for dim in range(3):
        for _, owner in model.getEntities(dim):
            tags, flat, parameters = model.mesh.getNodes(dim, owner, returnParametricCoord=True)
            tags = np.asarray(tags, dtype=np.uint64)
            xyz = np.asarray(flat, dtype=np.float64).reshape(-1, 3)
            uv = np.asarray(parameters, dtype=np.float64)
            if (len(tags) != len(xyz) or not np.isfinite(xyz).all() or not np.isfinite(uv).all()
                    or len(np.unique(tags)) != len(tags) or (len(tags) and not tags.min())):
                raise ValueError("Invalid owned native node data")
            if len(uv) and (not dim or len(uv) != dim * len(tags)):
                raise ValueError("Incomplete owned native parameter data")
            order = np.argsort(tags)
            data = sha256(np.ascontiguousarray(tags[order], dtype="<u8").tobytes())
            data.update(np.ascontiguousarray(xyz[order], dtype="<f8").tobytes())
            if len(uv):
                data.update(np.ascontiguousarray(uv.reshape(len(tags), dim)[order], dtype="<f8").tobytes())
            elements = []
            kinds, element_tags, nodes = model.mesh.getElements(dim, owner)
            for kind, ids, connectivity in zip(kinds, element_tags, nodes):
                ids = np.asarray(ids, dtype=np.uint64)
                flat_nodes = np.asarray(connectivity, dtype=np.uint64)
                if not len(ids):
                    continue
                if len(flat_nodes) % len(ids) or len(np.unique(ids)) != len(ids):
                    raise ValueError("Invalid native element data")
                permutation = np.argsort(ids)
                cell_hash = sha256(np.ascontiguousarray(ids[permutation], dtype="<u8").tobytes())
                cell_hash.update(np.ascontiguousarray(
                    flat_nodes.reshape(len(ids), -1)[permutation], dtype="<u8").tobytes())
                elements.append(dict(type=int(kind), count=len(ids), sha256=cell_hash.hexdigest()))
            result[f"{dim}:{owner}"] = dict(nodes=len(tags), parameter_count=len(uv),
                                            nodes_sha256=data.hexdigest(), elements=elements)
    return result


def reorder_curve_nodes(model, curves, *, check=None):
    """Re-register owned curve nodes in strict intrinsic parameter order only.

    All selected curves are checked before any mutation. Nonempty incident
    faces are allowed only when that curve is already ordered and needs no
    change. A callback can enforce cancellation/deadline at transaction steps.
    Numerical parameter values and Line2 directions are never normalized.
    """
    import numpy as np
    curves = _positive_ids(curves, 256, "curve")
    check = check or (lambda: None)
    if any(len(ids) for ids in model.mesh.getElements(3)[1]):
        raise ValueError("Curve storage cannot be reordered underneath existing volume elements")
    available = {int(tag) for _, tag in model.getEntities(1)}
    if not set(curves) <= available:
        raise ValueError("A selected curve is absent from the source CAD")
    before = tagged_fingerprints(model)
    saved, rows = {}, []
    for curve in curves:
        check()
        tags, flat, parameters = model.mesh.getNodes(1, curve, includeBoundary=False, returnParametricCoord=True)
        tags = np.asarray(tags, dtype=np.uint64).copy()
        xyz = np.asarray(flat, dtype=np.float64).reshape(-1, 3).copy()
        parameters = np.asarray(parameters, dtype=np.float64).copy()
        if (parameters.shape != (len(tags),) or xyz.shape != (len(tags), 3)
                or not np.isfinite(parameters).all() or not np.isfinite(xyz).all()):
            raise ValueError("Complete finite original curve parameters are required")
        order = np.argsort(parameters, kind="stable")
        if len(tags) > 1 and np.any(np.diff(parameters[order]) <= 0):
            raise ValueError("Duplicate native curve parameters cannot be ordered safely")
        low, high = model.getParametrizationBounds(1, curve)
        low, high = float(np.asarray(low).item()), float(np.asarray(high).item())
        if not math.isfinite(low) or not math.isfinite(high) or low > high:
            raise ValueError("Unsupported native curve parameter bounds")
        if np.any(parameters < low) or np.any(parameters > high):
            raise ValueError("A native curve parameter lies outside the original bounds")
        changed = not np.array_equal(order, np.arange(len(tags)))
        incident = sorted(map(int, model.getAdjacencies(1, curve)[0]))
        rows.append(dict(curve=curve, owned_nodes=len(tags), incident_faces=incident,
                         parameter_bounds=[low, high], storage_reordered=changed))
        if not changed:
            continue
        if any(any(len(ids) for ids in model.mesh.getElements(2, face)[1]) for face in incident):
            raise ValueError("Every incident face of a reordered curve must have an empty mesh")
        kinds, element_tags, connectivity = model.mesh.getElements(1, curve)
        if any(int(kind) != 1 and len(ids) for kind, ids in zip(kinds, element_tags)):
            raise ValueError("Curve reordering supports only original Line2 elements")
        pieces = [(np.asarray(ids, dtype=np.uint64).copy(), np.asarray(nodes, dtype=np.uint64).reshape(-1, 2).copy())
                  for kind, ids, nodes in zip(kinds, element_tags, connectivity) if int(kind) == 1]
        if not pieces or not sum(len(ids) for ids, _ in pieces):
            raise ValueError("A reordered curve must retain an existing Line2 mesh")
        line_tags = np.concatenate([piece[0] for piece in pieces])
        lines = np.vstack([piece[1] for piece in pieces])
        undirected = {tuple(sorted(map(int, line))) for line in lines}
        if any(tuple(sorted((int(a), int(b)))) not in undirected
               for a, b in zip(tags[order][:-1], tags[order][1:])):
            raise ValueError("Parameter order disagrees with the preserved curve chain")
        saved[curve] = (tags, xyz, parameters, line_tags, lines, order)
    touched = []
    try:
        for curve, (tags, xyz, parameters, line_tags, lines, order) in saved.items():
            check()
            touched.append(curve)
            model.mesh.clear([(1, curve)])
            model.mesh.addNodes(1, curve, tags[order], xyz[order].ravel(), parameters[order])
            model.mesh.addElementsByType(curve, 1, line_tags, lines.ravel())
            observed = model.mesh.getNodes(1, curve, includeBoundary=False, returnParametricCoord=True)
            if (not np.array_equal(observed[0], tags[order])
                    or not np.array_equal(observed[1], xyz[order].ravel())
                    or not np.array_equal(observed[2], parameters[order])):
                raise ValueError("Native curve registration did not retain the requested storage order")
        check()
        if tagged_fingerprints(model) != before:
            raise ValueError("Curve ordering changed mesh IDs, geometry, parameters or connectivity")
    except BaseException as error:
        failures = []
        for curve in reversed(touched):
            tags, xyz, parameters, line_tags, lines, _ = saved[curve]
            try:
                model.mesh.clear([(1, curve)])
                model.mesh.addNodes(1, curve, tags, xyz.ravel(), parameters)
                model.mesh.addElementsByType(curve, 1, line_tags, lines.ravel())
            except Exception as restore_error:
                failures.append(restore_error)
        if failures or tagged_fingerprints(model) != before:
            raise RuntimeError("Native curve ordering could not completely restore the original mesh") from error
        raise
    return dict(curves=rows, reordered_curves=list(saved), intrinsic_parameter_order="ascending",
                original_ids_XYZ_parameters_and_Line2_preserved=True)


def check_tagged_preserved(before, after, selected_faces):
    selected = {f"2:{face}" for face in selected_faces}
    if set(before) != set(after) or any(before[key] != after[key] for key in before if key not in selected):
        raise ValueError("Native generation changed original IDs/0D/1D or an unselected owned face/UV")


def _preserved_elements(model, selected_faces):
    result = {}
    for dim in range(3):
        for _, tag in model.getEntities(dim):
            if dim == 2 and tag in selected_faces:
                continue
            kinds, ids, nodes = model.mesh.getElements(dim, tag)
            for kind, element_ids, connectivity in zip(kinds, ids, nodes):
                if len(element_ids):
                    result[dim, tag, int(kind)] = (element_ids.copy(), connectivity.copy())
    return result


def _restore_preserved_element_tags(model, expected):
    """Undo native Line2 tag reassignment using verified owner/connectivity.

    Gmsh can reconstruct boundary Line2 objects even with Mesh.Renumber=0.
    Only IDs are restored; new selected-face IDs are displaced if necessary.
    Node order, geometry, parameter values and element orientation stay intact.
    """
    import numpy as np
    old, new = [], []
    for (dim, owner, kind), (wanted_ids, wanted_nodes) in expected.items():
        actual_ids, actual_nodes = model.mesh.getElementsByType(kind, owner)
        if len(actual_ids) != len(wanted_ids) or len(actual_nodes) != len(wanted_nodes):
            raise ValueError("Native generation changed a preserved element inventory")
        width = len(wanted_nodes) // len(wanted_ids)
        wanted = wanted_nodes.reshape(-1, width)
        actual = actual_nodes.reshape(-1, width)
        order0, order1 = np.lexsort(wanted.T[::-1]), np.lexsort(actual.T[::-1])
        if not np.array_equal(wanted[order0], actual[order1]):
            raise ValueError("Native generation changed preserved oriented element connectivity")
        old.append(actual_ids[order1])
        new.append(wanted_ids[order0])
    if not old:
        return dict(restored_original_element_tags=0, reassigned_generated_element_tags=0)
    old, new = np.concatenate(old), np.concatenate(new)
    all_ids = np.sort(np.concatenate(model.mesh.getElements()[1]))
    if len(np.unique(all_ids)) != len(all_ids) or len(np.unique(new)) != len(new):
        raise ValueError("Ambiguous native element identity")
    targets = all_ids.copy()
    locations = np.searchsorted(all_ids, old)
    if not np.array_equal(all_ids[locations], old):
        raise ValueError("A preserved element has no global identity")
    targets[locations] = new
    mapped = np.zeros(len(all_ids), bool)
    mapped[locations] = True
    collision = ~mapped & np.isin(targets, new)
    next_id = int(max(all_ids.max(), new.max())) + 1
    targets[collision] = np.arange(next_id, next_id + int(collision.sum()), dtype=np.uint64)
    if len(np.unique(targets)) != len(targets):
        raise ValueError("Preserving original element IDs would create a collision")
    changed = all_ids != targets
    if np.any(changed):
        model.mesh.renumberElements(all_ids, targets)
    return dict(restored_original_element_tags=int(np.count_nonzero(old != new)),
                reassigned_generated_element_tags=int(collision.sum()))


def output_producer_record(producer, binding, report, report_sha256):
    history = producer.get("history", [])
    if not isinstance(history, list):
        raise ValueError("Producer history must be a JSON list")
    entry = dict(operation="intrinsic curve-owned node storage ordering and empty-face resume",
                 source_sha256=binding["source_sha256"], input_mesh_sha256=binding["initial_mesh_sha256"],
                 input_record_sha256=binding["producer_file_sha256"], selected_faces=report["selected_faces"],
                 ordered_curves=report["curve_order"]["reordered_curves"],
                 background_fields=report["background_fields"], script_sha256=report["script_sha256"],
                 helper_sha256=report["helper_sha256"], report_sha256=report_sha256)
    if "refinement" in report:
        entry.update(operation="sampled chord refinement and incident face generation", refinement=report["refinement"])
    return _batches().carry_size_fields(dict(source_sha256=binding["source_sha256"], mesh_sha256=report["output_mesh_sha256"],
                source_policy=binding["source_policy"], settings=dict(binding["settings"]),
                producer_record=producer, history=[*history, entry], lineage=entry, full_mesh_accepted=False), binding)


def _size_plan(plan, binding, available_curves):
    if (plan.get("source_sha256") != binding["source_sha256"]
            or plan.get("partial_mesh_sha256") != binding["initial_mesh_sha256"]):
        raise ValueError("The local size plan does not bind this CAD and input mesh")
    rows = plan.get("curve_plan")
    if not isinstance(rows, list) or len(rows) > 256:
        raise ValueError("Expected at most 256 local curve size entries")
    seen, result = set(), []
    for row in rows:
        curve, intervals, size = row.get("curve"), row.get("new_intervals"), row.get("limit_mm")
        if (isinstance(curve, bool) or not isinstance(curve, int) or curve not in available_curves or curve in seen
                or isinstance(intervals, bool) or not isinstance(intervals, int) or not 1 <= intervals <= 200000
                or isinstance(size, bool) or not isinstance(size, (float, int)) or not math.isfinite(size)
                or not 0 < size <= binding["settings"]["Mesh.MeshSizeMax"]):
            raise ValueError("Invalid original-curve local size entry")
        seen.add(curve)
        result.append(dict(curve=curve, limit_mm=float(size), sampling=min(4096, max(64, 2 * intervals)), growth=.3))
    return result


def append_size_plan(plan, binding, domain, input_plan_sha256):
    """Convert an exactly bound explicit update without dropping prior fields."""
    batches = _batches()
    fields = batches.size_fields_module()
    if plan.get("schema") == "rea.gmsh-size-field-update.v1":
        required = {"schema", "source_sha256", "input_mesh_sha256", "recipes"}
        if set(plan) not in (required, required | {"replace_ids"}):
            raise ValueError("Unsupported explicit size recipe update keys")
        if (plan["source_sha256"] != binding["source_sha256"]
                or plan["input_mesh_sha256"] != binding["initial_mesh_sha256"]):
            raise ValueError("The size recipe update does not bind this exact CAD and input mesh")
        recipes, replacements = plan["recipes"], plan.get("replace_ids", ())
    else:
        rows = _size_plan(plan, binding, set(domain["inventory"]["1"]))
        recipes = [dict(id=f"curve-plan-{input_plan_sha256}-{row['curve']}",
                        kind="curve_distance", curves=[row["curve"]], sampling=row["sampling"],
                        minimum_size_mm=row["limit_mm"], growth=row["growth"]) for row in rows]
        replacements = ()
    options = {"Mesh.MeshSizeFactor": 1., **binding["settings"]}
    updated = fields.make_plan(source_sha256=binding["source_sha256"], domain=domain,
                              size_options={key: options[key] for key in fields.SIZE_OPTIONS},
                              recipes=recipes, previous=batches.active_size_fields(binding),
                              replace_ids=replacements)
    return batches.carry_size_fields(binding, {"active_size_fields": updated})


def _source_normal_observations(model, faces):
    import numpy as np
    from caelab_prep.reconstruction.tet_seed_repair import fixed_facet_sicn_bounds
    tags, flat, _ = model.mesh.getNodes(returnParametricCoord=False)
    order = np.argsort(tags)
    tags, xyz = tags[order], np.asarray(flat).reshape(-1, 3)[order]
    uses = {}
    for dim, signed in model.getBoundary(model.getEntities(3), combined=False, oriented=True):
        uses.setdefault(abs(int(signed)), []).append(1 if signed > 0 else -1)
    result = []
    for face in faces:
        if len(uses.get(face, [])) != 1:
            raise ValueError("Selected face must have one unambiguous source-solid use")
        flat = model.mesh.getElementsByType(2, face)[1]
        tri = np.searchsorted(tags, flat).reshape(-1, 3)
        points = xyz[tri]
        _, uv = model.getClosestPoint(2, face, points.mean(axis=1).ravel())
        derivative = np.asarray(model.getDerivative(2, face, uv)).reshape(-1, 2, 3)
        source = uses[face][0] * np.cross(derivative[:, 0], derivative[:, 1])
        actual = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
        denominator = np.linalg.norm(source, axis=1) * np.linalg.norm(actual, axis=1)
        if np.any(denominator <= 0) or not np.isfinite(denominator).all():
            raise ValueError("Degenerate source normal or generated triangle")
        alignment = np.einsum("ij,ij->i", actual, source) / denominator
        if not np.isfinite(alignment).all() or np.any(alignment <= 0):
            raise ValueError("Generated face disagrees with its source-solid normal")
        bounds = fixed_facet_sicn_bounds(xyz, tri)
        result.append(dict(face=face, triangles=len(tri), minimum_normal_alignment=float(alignment.min()),
                           deficient_fixed_facets=int(np.count_nonzero(bounds < .08)),
                           minimum_fixed_facet_bound=float(bounds.min())))
    return result


def _sample_chords(model, curve, parameters, xyz):
    """Distance from three interior CAD samples to each finite mesh segment."""
    import numpy as np

    t = parameters[:-1, None] + np.diff(parameters)[:, None] * np.array([.25, .5, .75])
    samples = model.getValue(1, curve, t.ravel()).reshape(-1, 3, 3)
    direction = np.diff(xyz, axis=0)
    squared = (direction**2).sum(axis=1)
    if not np.all(squared > 0):
        raise ValueError("Cannot refine a collapsed Line2")
    delta = samples - xyz[:-1, None]
    fraction = np.einsum('ijk,ik->ij', delta, direction) / squared[:, None]
    error = np.linalg.norm(delta - np.clip(fraction, 0, 1)[:, :, None] * direction[:, None], axis=2)
    if not np.isfinite(error).all():
        raise ValueError("Nonfinite curve error")
    return error.max(axis=1)


def refine_worst_curve(model, target, check):
    """On a disposable model, refine one wire and require all its empty faces."""
    import numpy as np

    if not math.isfinite(target) or target <= 0:
        raise ValueError("A positive finite chord target is required")
    mesh = model.mesh
    if any(len(ids) for ids in mesh.getElements(3)[1]):
        raise ValueError("Cannot refine underneath a volume")
    worst, selected = target, None
    for _, curve in model.getEntities(1):
        check()
        faces = sorted(set(map(int, model.getAdjacencies(1, curve)[0])))
        if not faces or any(len(mesh.getElementsByType(2, face)[0]) for face in faces):
            continue
        line_ids, flat = mesh.getElementsByType(1, curve)
        if not len(line_ids):
            continue
        tags, coords, params = mesh.getNodes(1, curve)
        if len(tags) != len(params) or len(line_ids) != len(tags) + 1:
            raise ValueError("Incomplete parametric Line2 chain")
        order = np.argsort(params)
        endpoints = model.getBoundary([(1, curve)], combined=False, oriented=False)
        if len(endpoints) != 2:
            raise ValueError("Expected two curve endpoints, possibly coincident")
        ends = [mesh.getNodes(0, vertex) for _, vertex in endpoints]
        if any(len(end[0]) != 1 for end in ends):
            raise ValueError("Missing CAD vertex")
        chain = np.concatenate([ends[0][0], tags[order], ends[1][0]])
        xyz = np.vstack([ends[0][1], coords.reshape(-1, 3)[order], ends[1][1]])
        low, high = model.getParametrizationBounds(1, curve)
        u = np.concatenate([low, params[order], high])
        if not np.all(np.diff(u) > 0):
            raise ValueError("Invalid intrinsic curve order")
        edges = flat.reshape(-1, 2)
        permutation = np.argsort(edges[:, 0])
        positions = np.searchsorted(edges[permutation, 0], chain[:-1])
        if (np.any(positions == len(edges)) or
                not np.array_equal(edges[permutation[positions]], np.column_stack((chain[:-1], chain[1:])))):
            raise ValueError("Line2 direction or connectivity disagrees with CAD parameters")
        errors = _sample_chords(model, curve, u, xyz)
        if errors.max() > worst:
            worst = float(errors.max())
            selected = curve, faces, chain, xyz, u, line_ids[permutation[positions]], errors
    if selected is None:
        raise ValueError("No eligible empty-face curve exceeds the sampled chord target")
    curve, faces, chain, xyz, u, lines, errors = selected
    original = chain.copy(), xyz.copy(), u.copy(), lines.copy()
    next_node, next_line = int(mesh.getMaxNodeTag()) + 1, int(mesh.getMaxElementTag()) + 1
    for _ in range(12):
        check()
        split = np.flatnonzero(errors > target)
        if not len(split):
            break
        if len(chain) - len(original[0]) + len(split) > 256:
            raise ValueError("Curve insertion budget exhausted")
        mid = u[split] + .5 * (u[split+1] - u[split])
        new = model.getValue(1, curve, mid).reshape(-1, 3)
        chain = np.insert(chain, split + 1, np.arange(next_node, next_node + len(split)))
        xyz = np.insert(xyz, split + 1, new, axis=0)
        u = np.insert(u, split + 1, mid)
        lines = np.insert(lines, split + 1, np.arange(next_line, next_line + len(split)))
        next_node += len(split)
        next_line += len(split)
        errors = _sample_chords(model, curve, u, xyz)
    if errors.max() > target or not np.all(np.diff(u) > 0):
        raise ValueError("Failed to reach sampled chord target on a strict parameter chain")
    at = np.searchsorted(u, original[2])
    if not all(np.array_equal(a, b) for a, b in zip(
            (chain[at], xyz[at], u[at], lines[at[:-1]]), original)):
        raise ValueError("Refinement lost an original node, parameter or leading segment ID")
    edges = np.column_stack((chain[:-1], chain[1:])).ravel()
    mesh.clear([(1, curve)])
    mesh.addNodes(1, curve, chain[1:-1], xyz[1:-1].ravel(), u[1:-1])
    mesh.addElementsByType(curve, 1, lines, edges)
    observed = (*mesh.getNodes(1, curve), *mesh.getElementsByType(1, curve))
    expected = (chain[1:-1], xyz[1:-1].ravel(), u[1:-1], lines, edges)
    if not all(np.array_equal(a, b) for a, b in zip(observed, expected)):
        raise ValueError("Native refinement did not retain the requested chain")
    return dict(curve=int(curve), incident_faces=faces, added_nodes=len(chain)-len(original[0]),
                target_mm=target, sampled_before_mm=worst, sampled_after_mm=float(errors.max()))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "mesh", "record", "output"):
        parser.add_argument(name, type=Path)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--faces", type=int, nargs="+")
    selection.add_argument("--refine-chord-mm", type=float)
    parser.add_argument("--curve-plan", type=Path)
    parser.add_argument("--seconds", type=float, default=180.)
    args = parser.parse_args(argv)
    faces = _positive_ids(args.faces, 32, "face") if args.faces else []
    batches = _batches()
    batches.configure_limits(args.seconds)  # Before NumPy, Gmsh and native imports.
    source, mesh, record, output = (getattr(args, key).resolve() for key in ("source", "mesh", "record", "output"))
    producer = batches.load_json(record)
    if not isinstance(producer.get("history", []), list):
        raise ValueError("Producer history must be a JSON list")
    binding = batches.normalize_record(producer, source, mesh)
    binding["producer_file_sha256"] = batches.digest(record)
    plan = batches.load_json(args.curve_plan) if args.curve_plan else None
    plan_hash = batches.digest(args.curve_plan) if args.curve_plan else None
    output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    report = dict(source_sha256=binding["source_sha256"], input_mesh_sha256=binding["initial_mesh_sha256"],
                  input_record_sha256=binding["producer_file_sha256"], input_plan_sha256=plan_hash,
                  source_policy=binding["source_policy"], selected_faces=faces,
                  script_sha256=batches.digest(__file__), helper_sha256=batches.digest(batches.__file__),
                  full_mesh_accepted=False, cad_geometry_modified=False)

    def save(stage, **values):
        report.update(stage=stage, seconds=time.monotonic() - started, **values)
        batches.atomic_json(output / "report.json", report)

    def check():
        if time.monotonic() - started >= args.seconds:
            raise TimeoutError("Curve ordering and surface generation share one bounded deadline")

    def unchanged():
        for path, expected in ((source, binding["source_sha256"]), (mesh, binding["initial_mesh_sha256"]),
                               (record, binding["producer_file_sha256"])):
            if batches.digest(path) != expected:
                raise ValueError("An immutable source, mesh or producer input changed")
        if args.curve_plan and batches.digest(args.curve_plan) != plan_hash:
            raise ValueError("The immutable local size plan changed")

    import gmsh
    from caelab_prep.adapters.pyramid_free_provenance import bind_gmsh_seed
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.NumThreads", 1)
        for dim in (1, 2, 3):
            gmsh.option.setNumber(f"Mesh.MaxNumThreads{dim}D", 1)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        gmsh.model.occ.importShapes(str(source), highestDimOnly=True)
        gmsh.model.occ.synchronize()
        domain = batches.domain_record(gmsh.model)
        if binding["producer_inventory"] is not None and binding["producer_inventory"] != domain["inventory"]:
            raise ValueError("Producer inventory differs from the source CAD")
        if not set(faces) <= set(domain["inventory"]["2"]):
            raise ValueError("Selected faces are absent from the source CAD")
        gmsh.merge(str(mesh))
        if batches.domain_record(gmsh.model) != domain:
            raise ValueError("Input MSH changed the original CAD domain")
        if args.refine_chord_mm is not None:
            # Validate the complete input before any native clear can discard
            # unsupported elements, duplicate owners or malformed parameter data.
            batches.fingerprints(gmsh.model)
            prior = tagged_fingerprints(gmsh.model)
            refinement = refine_worst_curve(gmsh.model, args.refine_chord_mm, check)
            faces = _positive_ids(refinement["incident_faces"], 32, "face")
            report.update(selected_faces=faces, refinement=refinement)
            altered = tagged_fingerprints(gmsh.model)
            curve_key = "1:" + str(refinement["curve"])
            if set(altered) != set(prior) or any(prior[k] != altered[k] for k in prior if k != curve_key):
                raise ValueError("Refining one curve changed another entity")
        before = batches.fingerprints(gmsh.model)
        tagged_before = tagged_fingerprints(gmsh.model)
        original_elements = _preserved_elements(gmsh.model, faces)
        if any(before["faces"][str(face)]["elements"] for face in faces):
            raise ValueError("Only empty selected faces may be resumed")
        if plan is not None:
            binding = append_size_plan(plan, binding, domain, plan_hash)
        options = {**binding["settings"], "Mesh.MaxRetries": 0, "Mesh.MeshOnlyVisible": 1,
                   "Mesh.MeshOnlyEmpty": 1, "Mesh.Renumber": 0, "Mesh.SaveAll": 1,
                   "Mesh.SaveParametric": 1, "Mesh.Binary": 1, "Mesh.MshFileVersion": 4.1}
        for name, value in options.items():
            gmsh.option.setNumber(name, value)
        field_replay = batches.restore_meshing_settings(gmsh, binding, source, check=check)
        curves = sorted({abs(int(curve)) for face in faces for dim, curve in gmsh.model.getBoundary(
            [(2, face)], combined=False, oriented=True) if dim == 1})
        curve_order = reorder_curve_nodes(gmsh.model, curves, check=check)
        if batches.fingerprints(gmsh.model) != before:
            raise ValueError("Storage reordering changed the original logical mesh")
        active_plan = batches.active_size_fields(binding)
        fields = active_plan["recipes"] if active_plan is not None else []
        gmsh.model.setVisibility(gmsh.model.getEntities(), 0, recursive=False)
        gmsh.model.setVisibility([(2, face) for face in faces], 1, recursive=False)
        save("native_surface_generation", curve_order=curve_order, effective_options=options,
             background_fields=fields, size_field_replay=field_replay, gmsh_version=gmsh.__version__,
             logical_and_tagged_mesh_unchanged_by_ordering=True)
        gmsh.model.mesh.generate(2)
        check()
        gmsh.model.setVisibility(gmsh.model.getEntities(), 1, recursive=False)
        after = batches.fingerprints(gmsh.model)
        batches.check_preserved(before, before, after, faces)
        restored_ids = _restore_preserved_element_tags(gmsh.model, original_elements)
        tagged_after = tagged_fingerprints(gmsh.model)
        check_tagged_preserved(tagged_before, tagged_after, faces)
        completion = batches.native_face_completion(gmsh.model, faces)
        if not all(row["complete"] for row in completion.values()):
            raise ValueError("Native generation left an incomplete selected face")
        normals = _source_normal_observations(gmsh.model, faces)
        unchanged()
        pending = output / "surface.pending.msh"
        gmsh.write(str(pending))
        bind_gmsh_seed(pending, source)
        batches.verify_serialized_checkpoint(gmsh, source, pending, domain, after)
        old_model = gmsh.model.getCurrent()
        gmsh.model.add("rea_curve_order_tagged_reopen")
        try:
            gmsh.model.occ.importShapes(str(source), highestDimOnly=True)
            gmsh.model.occ.synchronize()
            gmsh.merge(str(pending))
            if tagged_fingerprints(gmsh.model) != tagged_after:
                raise ValueError("Serialized MSH changed native IDs, parameters or element connectivity")
        finally:
            gmsh.model.remove()
            gmsh.model.setCurrent(old_model)
        check()
        unchanged()
        with pending.open("rb") as stream:
            os.fsync(stream.fileno())
        target = output / "surface.msh"
        os.replace(pending, target)
        save("surface_saved", output_mesh_sha256=batches.digest(target),
             native_element_ID_restoration=restored_ids,
             selected_face_completion=completion, source_normal_observations=normals,
             fingerprints=after, tagged_fingerprints=tagged_after,
             unchanged_prescribed_owned_0D_1D="refinement" not in report, unchanged_unselected_owned_Tri_UV=True,
             unchanged_original_node_and_element_IDs=True, serialized_reopen_verified=True)
        batches.atomic_json(output / "producer-binding.json", output_producer_record(
            producer, binding, report, batches.digest(output / "report.json")))
        print(json.dumps({key: report[key] for key in ("stage", "seconds", "output_mesh_sha256", "full_mesh_accepted")}))
    except BaseException as error:
        save("failed", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    main()
