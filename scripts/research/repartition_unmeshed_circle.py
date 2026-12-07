"""Reduce an oversampled CAD circular arc before meshing its incident faces.

This explicit research operation keeps the source shape and its vertex nodes,
all other curve partitions, and every existing face mesh/native parameter.
Only open Circle arcs with entirely unmeshed incident faces are supported.
The resulting linear chord approximation changes; it is not whole-mesh acceptance.
"""
from __future__ import annotations

import argparse
import importlib.util
import math
import os
from pathlib import Path
import time


HELPER = Path(__file__).with_name("gmsh_surface_batches.py")


def load_helper():
    spec = importlib.util.spec_from_file_location("circle_surface_batches", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ordered_open_chain(lines):
    """Require one consistently directed Line2 chain with no unused cycles."""
    following, preceding = {}, {}
    for row in lines:
        if len(row) != 2:
            raise ValueError("Expected Line2 cells")
        a, b = map(int, row)
        if a == b or a in following or b in preceding:
            raise ValueError("Repeated, branched or inconsistently directed curve segments")
        following[a], preceding[b] = b, a
    starts, ends = set(following)-set(preceding), set(preceding)-set(following)
    if len(starts) != 1 or len(ends) != 1:
        raise ValueError("A single open curve chain is required")
    chain = [starts.pop()]
    seen = set(chain)
    while chain[-1] in following:
        node = following[chain[-1]]
        if node in seen:
            raise ValueError("Curve chain contains a cycle")
        chain.append(node)
        seen.add(node)
    if len(chain) != len(following)+1:
        raise ValueError("Curve contains disconnected segments or cycles")
    return chain


def validate_partition(lower, upper, intervals, old_intervals, curvature):
    if (isinstance(intervals, bool) or not isinstance(intervals, int)
            or not 4 <= intervals <= 8192 or intervals >= old_intervals):
        raise ValueError("Choose 4..8192 intervals, strictly fewer than the original chain")
    if not all(math.isfinite(float(v)) for v in (lower, upper, curvature)):
        raise ValueError("Nonfinite circle parameters or curvature setting")
    if lower >= upper or upper-lower > 2*math.pi*(1+1e-12) or curvature < 0:
        raise ValueError("Expected increasing angular parameters of one circular arc")
    step = (upper-lower)/intervals
    if curvature and step > 2*math.pi/curvature*(1+1e-12):
        raise ValueError("Proposed partition violates the recorded curvature resolution")
    return step


def check_unchanged(before, after, curve):
    if before["vertices"] != after["vertices"] or before["faces"] != after["faces"]:
        raise ValueError("Existing vertex or face data changed")
    if before["curves"].keys() != after["curves"].keys():
        raise ValueError("Source curve inventory changed")
    if any(value != after["curves"][key] for key, value in before["curves"].items()
           if int(key) != curve):
        raise ValueError("An unselected curve or its native parameters changed")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "mesh", "record", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--curve", type=int, required=True)
    parser.add_argument("--intervals", type=int, required=True)
    parser.add_argument("--seconds", type=float, default=90.)
    args = parser.parse_args(argv)
    helper = load_helper()
    helper.configure_limits(args.seconds)
    import gmsh
    import numpy as np

    source, mesh = args.source.resolve(), args.mesh.resolve()
    producer = helper.load_json(args.record)
    binding = helper.normalize_record(producer, source, mesh)
    producer_file_sha256 = helper.digest(args.record)
    args.output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    report = dict(source_sha256=binding["source_sha256"],
                  input_mesh_sha256=binding["initial_mesh_sha256"],
                  input_producer_record_sha256=binding["producer_record_sha256"],
                  input_producer_file_sha256=producer_file_sha256,
                  source_policy=binding["source_policy"],
                  producer_settings=binding["settings"],
                  curve=args.curve, requested_intervals=args.intervals,
                  script_sha256=helper.digest(__file__), helper_sha256=helper.digest(HELPER),
                  source_CAD_modified=False, full_mesh_accepted=False)

    def save(stage, **values):
        report.update(stage=stage, seconds=time.monotonic()-started, **values)
        helper.atomic_json(args.output/"report.json", report)

    save("loading_source")
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        gmsh.model.occ.importShapes(str(source), highestDimOnly=True)
        gmsh.model.occ.synchronize()
        domain = helper.domain_record(gmsh.model)
        gmsh.merge(str(mesh))
        if helper.domain_record(gmsh.model) != domain:
            raise ValueError("Input mesh changes the source CAD domain")
        if any(len(tags) for tags in gmsh.model.mesh.getElements(3)[1]):
            raise ValueError("A volume mesh must not be repartitioned by this surface operation")
        report["size_field_replay"] = helper.restore_meshing_settings(gmsh, binding, source)
        before = helper.fingerprints(gmsh.model)
        curve = args.curve
        if str(curve) not in before["curves"] or gmsh.model.getType(1, curve) != "Circle":
            raise ValueError("Select an original CAD Circle arc")
        affected = [int(face) for face in gmsh.model.getAdjacencies(1, curve)[0]]
        if not affected or any(before["faces"][str(face)]["elements"] for face in affected):
            raise ValueError("All incident faces must be entirely unmeshed")
        old_lines = gmsh.model.mesh.getElementsByType(1, curve)[1].reshape(-1, 2)
        chain = ordered_open_chain(old_lines)
        ends = np.asarray([chain[0], chain[-1]], dtype=np.uint64)
        boundary_vertices = {abs(tag) for dim, tag in
                             gmsh.model.getBoundary([(1, curve)], oriented=False) if dim == 0}
        endpoint_records = [gmsh.model.mesh.getNode(int(tag)) for tag in ends]
        if (len(boundary_vertices) != 2 or
                any(row[2] != 0 for row in endpoint_records) or
                {row[3] for row in endpoint_records} != boundary_vertices):
            raise ValueError("Arc endpoints must be the two unchanged original CAD vertex nodes")
        endpoints = np.asarray([row[0] for row in endpoint_records])
        lower, upper = gmsh.model.getParametrizationBounds(1, curve)
        lower, upper = float(lower[0]), float(upper[0])
        step = validate_partition(lower, upper, args.intervals, len(old_lines),
                                  binding["settings"]["Mesh.MeshSizeFromCurvature"])
        ideal_ends = np.asarray(gmsh.model.getValue(1, curve, [lower, upper])).reshape(2, 3)
        direct = float(np.linalg.norm(endpoints-ideal_ends))
        reverse = float(np.linalg.norm(endpoints[::-1]-ideal_ends))
        if direct == reverse:
            raise ValueError("Ambiguous source endpoint parameter order")
        if direct > reverse:
            ends, endpoints = ends[::-1], endpoints[::-1]
        parameters = np.linspace(lower, upper, args.intervals+1)
        points = np.asarray(gmsh.model.getValue(1, curve, parameters)).reshape(-1, 3)
        full = np.vstack((endpoints[0], points[1:-1], endpoints[1]))
        lengths = np.linalg.norm(np.diff(full, axis=0), axis=1)
        if (not np.isfinite(full).all() or not np.all(lengths > 0) or
                lengths.max() > binding["settings"]["Mesh.MeshSizeMax"]*(1+1e-12)):
            raise ValueError("New arc chords are invalid or exceed the recorded maximum size")
        midpoint = np.asarray(gmsh.model.getValue(
            1, curve, (parameters[:-1]+parameters[1:])/2)).reshape(-1, 3)
        errors = np.linalg.norm(midpoint-(full[:-1]+full[1:])/2, axis=1)
        save("partition_validated", old_intervals=len(old_lines), new_intervals=args.intervals,
             incident_unmeshed_faces=affected, maximum_angular_step=step,
             maximum_chord_mm=float(lengths.max()),
             maximum_midpoint_chord_sample_error_mm=float(errors.max()),
             endpoint_to_analytic_circle_residual_mm=float(np.linalg.norm(endpoints-ideal_ends, axis=1).max()))
        gmsh.model.mesh.clear([(1, curve)])
        first = int(gmsh.model.mesh.getNodes()[0].max())+1
        new_ids = np.arange(first, first+args.intervals-1, dtype=np.uint64)
        gmsh.model.mesh.addNodes(1, curve, new_ids, points[1:-1].ravel(), parameters[1:-1])
        new_chain = np.r_[ends[:1], new_ids, ends[1:]]
        new_lines = np.column_stack((new_chain[:-1], new_chain[1:]))
        gmsh.model.mesh.addElementsByType(curve, 1, [], new_lines.ravel())
        after = helper.fingerprints(gmsh.model)
        check_unchanged(before, after, curve)
        if helper.domain_record(gmsh.model) != domain:
            raise ValueError("Source CAD domain changed")
        if (helper.digest(source) != binding["source_sha256"] or
                helper.digest(mesh) != binding["initial_mesh_sha256"] or
                helper.digest(args.record) != producer_file_sha256):
            raise ValueError("Source CAD, input mesh or producer record changed during this operation")
        for key, value in {"Mesh.Binary": 1, "Mesh.MshFileVersion": 4.1,
                           "Mesh.SaveAll": 1, "Mesh.SaveParametric": 1}.items():
            gmsh.option.setNumber(key, value)
        pending = args.output/"partial.pending.msh"
        gmsh.write(str(pending))
        helper.verify_serialized_checkpoint(gmsh, source, pending, domain, after)
        if (helper.digest(source) != binding["source_sha256"] or
                helper.digest(mesh) != binding["initial_mesh_sha256"] or
                helper.digest(args.record) != producer_file_sha256):
            raise ValueError("Source CAD, input mesh or producer record changed during this operation")
        target = args.output/"partial.msh"
        with pending.open("rb") as stream:
            os.fsync(stream.fileno())
        pending.replace(target)
        output_hash = helper.digest(target)
        save("partial_candidate_saved", output_mesh_sha256=output_hash,
             original_CAD_vertex_data_unchanged=True, all_other_curves_unchanged=True,
             all_existing_owned_faces_and_UV_unchanged=True,
             new_node_CAD_evaluation_error_mm=0., serialized_reopen_verified=True)
        output_record = dict(producer)
        output_record["mesh_sha256"] = output_hash
        history = list(producer.get("circle_station_reapproximation_history", []))
        if "circle_station_reapproximation" in producer:
            history.append(producer["circle_station_reapproximation"])
        output_record["circle_station_reapproximation_history"] = history
        output_record["circle_station_reapproximation"] = report
        output_record["transform_script_sha256"] = report["script_sha256"]
        output_record = helper.carry_size_fields(output_record, binding)
        helper.atomic_json(args.output/"producer-binding.json", output_record)
        import json
        print(json.dumps({key: report[key] for key in
                          ("stage", "curve", "old_intervals", "new_intervals", "seconds",
                           "maximum_chord_mm", "maximum_midpoint_chord_sample_error_mm")}))
    except BaseException as error:
        save("failed", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    main()
