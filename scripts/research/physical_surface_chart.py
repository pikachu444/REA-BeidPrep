"""Bounded research CLI for original-CAD physical-metric surface charts.

Usage: physical_surface_chart.py CAD INPUT_MSH PRODUCER_JSON NEW_OUTPUT
       --faces FACE_ID [FACE_ID ...] --seconds 120

Each selected face must have one simple, unambiguous UV loop. A constant
Jacobian metric only guides temporary plane meshing; new interior nodes are
evaluated on the original CAD face. Original curve coordinates, segments,
native parameters and every unselected owned oriented face remain unchanged.
The actual mapped triangle edges are checked against the requested maximum.

The disposable CLI retains the producer policy/settings, CAD/source binding,
surface checkpoints and actual serialized-reopen audit. Endpoint UV choices
can only be reconciled within the tolerance of the identified source CAD
vertex. Its XYZ is never moved and its native parameter data is never changed.
Recorded CAD size fields are validated/restored on the source model and passed
unchanged to the output producer. They are not transformed onto the temporary
metric chart, whose explicit local sizing profile is reported separately.

This emits a private surface candidate, including its deficient-facet count.
It does not certify whole-skin intersections, volume quality or product
acceptance. Periodic/ambiguous charts, multiple loops and original boundary
segments requiring refinement need a different method. Gmsh and OCP remain
optional research dependencies and are imported only by the isolated CLI.
"""
from __future__ import annotations
import argparse
from hashlib import sha256
import importlib.util
import json
import os
import time
from pathlib import Path

def load_helper(path):
    spec = importlib.util.spec_from_file_location('surface_batches', path)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper

def assert_inputs_unchanged(source, mesh, record, binding, digest):
    """Recheck the bytes used by the private operation before publication."""
    for label, path, key in (
        ('Source CAD', source, 'source_sha256'),
        ('Input MSH', mesh, 'initial_mesh_sha256'),
        ('Producer record', record, 'producer_file_sha256'),
    ):
        if digest(path) != binding[key]:
            raise ValueError(f'{label} changed during the surface operation')


def output_producer_record(producer, binding, report, report_sha256, *, helper=None):
    """Keep the incoming history and make this private surface directly resumable."""
    history = producer.get('history', [])
    if not isinstance(history, list):
        raise ValueError('Producer history must be a JSON list')
    entry = dict(
        operation='original-CAD physical-metric surface chart',
        source_sha256=binding['source_sha256'],
        input_mesh_sha256=binding['initial_mesh_sha256'],
        input_record_sha256=binding['producer_file_sha256'],
        selected_faces=[row['face'] for row in report['faces']],
        requested_profile=report['requested_face_profile'],
        effective_default_settings=dict(binding['settings']),
        effective_face_profiles=[dict(face=row['face'], options=row['effective_chart_options'],
                                      chart_scale=row['chart_scale']) for row in report['faces']],
        script_sha256=report['script_sha256'], helper_sha256=report['helper_sha256'],
        report_sha256=report_sha256,
    )
    helper = helper or load_helper(Path(__file__).with_name('gmsh_surface_batches.py'))
    return helper.carry_size_fields(dict(source_sha256=binding['source_sha256'],
                mesh_sha256=report['output_mesh_sha256'], source_policy=binding['source_policy'],
                settings=dict(binding['settings']), producer_record=producer,
                lineage=entry, history=[*history, entry], full_mesh_accepted=False), binding)


def directed_loop(lines):
    following = {}
    for a, b in lines:
        a, b = (int(a), int(b))
        if a == b:
            continue
        if a in following:
            raise ValueError('Branched or repeated source face perimeter')
        following[a] = b
    if not following:
        raise ValueError('Source face has no noncollapsed perimeter')
    if set(following) != set(following.values()):
        raise ValueError('Source face perimeter is open or branched')
    start = min(following)
    loop = [start]
    while following[loop[-1]] != start:
        nxt = following[loop[-1]]
        if nxt in loop:
            raise ValueError('Source perimeter is not a simple loop')
        loop.append(nxt)
    if len(loop) != len(following):
        raise ValueError('This local chart requires exactly one source boundary loop')
    return loop

def validate_budgets(faces, maximum_boundary_nodes, maximum_triangles):
    if not 1 <= len(faces) <= 8 or len(set(faces)) != len(faces) or any((isinstance(f, bool) or not isinstance(f, int) or f <= 0 for f in faces)):
        raise ValueError('Select one to eight distinct positive CAD face IDs')
    for value, low, high in ((maximum_boundary_nodes, 3, 8192), (maximum_triangles, 1, 100000)):
        if isinstance(value, bool) or not isinstance(value, int) or (not low <= value <= high):
            raise ValueError('Chart budgets exceeded')

def oriented_perimeter(cells):
    """Integer directed edge balance; cyclic starts never change the result."""
    import numpy as np
    from collections import Counter
    counts = Counter()
    for row in cells:
        for x, y in zip(row, np.roll(row, -1)):
            counts[min(x, y), max(x, y)] += 1 if x < y else -1
    return {key: value for key, value in counts.items() if value}

def source_oriented_triangles(triangles, node_tags, solid_orientation, previous_triangles):
    """Use the source solid winding and preserve any existing oriented rim."""
    import numpy as np
    if isinstance(solid_orientation, bool) or solid_orientation not in (-1, 1):
        raise ValueError('Expected one unambiguous oriented source solid face use')
    native = triangles.copy() if solid_orientation > 0 else triangles[:, [0, 2, 1]].copy()
    rows = np.asarray(node_tags)[native]
    if len(previous_triangles) and oriented_perimeter(rows) != oriented_perimeter(previous_triangles):
        raise ValueError('Original owned face winding disagrees with the source solid oriented face use')
    return (native, rows)

def choose_original_vertex_uv(choices, values, xyz, vertex_points, tolerances, extent):
    """Choose an existing endpoint UV using actual original vertex tolerance.

No UV interpolation, XYZ motion, tolerance enlargement or source editing is
performed. A large chart jump is refused even if periodic values coincide.
    """
    import numpy as np
    choices, values, xyz = (np.asarray(choices, float), np.asarray(values, float), np.asarray(xyz, float))
    vertex_points, tolerances, extent = (np.asarray(vertex_points, float), np.asarray(tolerances, float), np.asarray(extent, float))
    if choices.ndim != 2 or choices.shape[1] != 2 or values.shape != (len(choices), 3) or (xyz.shape != (3,)) or (extent.shape != (2,)) or (vertex_points.ndim != 2) or (vertex_points.shape[1] != 3) or (tolerances.shape != (len(vertex_points),)) or (not len(choices)) or np.any(extent <= 0) or np.any(tolerances <= 0) or (not all((np.isfinite(v).all() for v in (choices, values, xyz, vertex_points, tolerances, extent)))):
        raise ValueError('Invalid original vertex parameter/tolerance data')
    delta = float(np.max(np.abs((choices - choices[0]) / extent)))
    if delta > 0.001:
        raise ValueError('Source UV endpoint difference is too large for a single unambiguous chart')
    roundoff = 128 * np.finfo(float).eps * max(1.0, float(np.abs(xyz).max()))
    matches = np.linalg.norm(vertex_points - xyz, axis=1) <= roundoff
    if not np.any(matches):
        raise ValueError('UV reconciliation is only allowed at an identified unchanged source CAD vertex')
    tolerance = float(tolerances[matches].min())
    residuals = np.linalg.norm(values - xyz, axis=1)
    if residuals.max() > tolerance + roundoff:
        raise ValueError('Source endpoint UV alternatives exceed the original CAD vertex tolerance')
    chosen = int(np.argmin(residuals))
    return (choices[chosen].copy(), dict(original_vertex_tolerance_mm=tolerance, maximum_original_residual_mm=float(residuals.max()), selected_original_residual_mm=float(residuals[chosen]), normalized_UV_spread=delta, selected_parameter_option=chosen, source_vertex_XYZ_unchanged=True))

def physical_metric_chart(parameters, jacobian):
    """Map UV coordinates through the local first fundamental form."""
    import numpy as np
    parameters, jacobian = (np.asarray(parameters, float), np.asarray(jacobian, float))
    if parameters.ndim != 2 or parameters.shape[1] != 2 or len(parameters) < 3 or (jacobian.shape != (3, 2)) or (not np.isfinite(parameters).all()) or (not np.isfinite(jacobian).all()):
        raise ValueError('Invalid physical-metric chart data')
    origin = parameters.mean(0)
    try:
        metric = np.linalg.cholesky(jacobian.T @ jacobian).T
    except np.linalg.LinAlgError as error:
        raise ValueError('Singular source surface Jacobian') from error
    chart = (parameters - origin) @ metric.T
    chords = np.linalg.norm(chart - np.roll(chart, 1, axis=0), axis=1)
    if not np.isfinite(chart).all() or np.any(chords <= 0):
        raise ValueError('Invalid physical-metric chart')
    return (origin, metric, chart, chords)

def maximum_physical_edge(points, triangles, maximum_size):
    """Check actual 3D edges; a constant metric alone cannot guarantee this."""
    import numpy as np
    value = float(np.linalg.norm(points[triangles] - points[np.roll(triangles, 1, axis=1)], axis=2).max())
    if not np.isfinite(maximum_size) or maximum_size <= 0 or (not np.isfinite(value)) or (value > maximum_size * (1 + 1e-12)):
        raise ValueError('A mapped physical triangle edge exceeds the requested global maximum size')
    return value

def require_simple_uv_loop(points):
    """Reject crossings/touches of nonadjacent edges in the binary-float polygon."""
    import numpy as np
    from fractions import Fraction
    points = np.asarray(points, dtype=float)
    if not np.isfinite(points).all():
        raise ValueError('Nonfinite source UV perimeter')
    ends = np.roll(points, -1, axis=0)
    if np.any(np.all(points == ends, axis=1)):
        raise ValueError('Collapsed source UV perimeter segment')
    lower, upper = (np.minimum(points, ends), np.maximum(points, ends))

    def orientation(a, b, c):
        x, y = (b - a, c - a)
        left, right = (float(x[0] * y[1]), float(x[1] * y[0]))
        value = left - right
        error = 16 * np.finfo(float).eps * (abs(left) + abs(right))
        if abs(value) > error:
            return 1 if value > 0 else -1
        ax, ay, bx, by, cx, cy = map(Fraction.from_float, (*a, *b, *c))
        exact = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        return (exact > 0) - (exact < 0)
    checked = 0
    for i, (a, b) in enumerate(zip(points, ends)):
        candidates = np.flatnonzero(np.all(upper[i] >= lower, axis=1) & np.all(upper >= lower[i], axis=1))
        for j in candidates:
            if j <= i + 1 or (i == 0 and j == len(points) - 1):
                continue
            c, d = (points[j], ends[j])
            checked += 1
            if orientation(a, b, c) * orientation(a, b, d) <= 0 and orientation(c, d, a) * orientation(c, d, b) <= 0:
                raise ValueError('Nonadjacent source UV perimeter edges intersect or touch')
    return checked

def original_vertex_tolerances(path):
    """Read original CAD vertex tolerance values; never modify its shape."""
    import numpy as np
    from OCP.BRep import BRep_Tool, BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.STEPControl import STEPControl_Reader
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedMapOfShape
    from OCP.TopoDS import TopoDS, TopoDS_Shape
    if path.suffix.lower() in ('.step', '.stp'):
        reader = STEPControl_Reader()
        if reader.ReadFile(str(path)) != IFSelect_RetDone:
            raise ValueError('Could not read source CAD vertex tolerances')
        reader.TransferRoots()
        shape = reader.OneShape()
    elif path.suffix.lower() in ('.brep', '.brp'):
        shape = TopoDS_Shape()
        if not BRepTools.Read_s(shape, str(path), BRep_Builder()):
            raise ValueError('Could not read source BREP vertex tolerances')
    else:
        raise ValueError('Source vertex tolerance read requires STEP or BREP')
    index = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_VERTEX, index)
    points = []
    tolerances = []
    for i in range(1, index.Extent() + 1):
        vertex = TopoDS.Vertex_s(index.FindKey(i))
        point = BRep_Tool.Pnt_s(vertex)
        points.append([point.X(), point.Y(), point.Z()])
        tolerances.append(BRep_Tool.Tolerance_s(vertex))
    return (np.asarray(points), np.asarray(tolerances))

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'mesh', 'record', 'output'):
        p.add_argument(name, type=Path)
    p.add_argument('--faces', type=int, nargs='+', required=True)
    p.add_argument('--helper', type=Path, default=Path(__file__).with_name('gmsh_surface_batches.py'))
    p.add_argument('--active', type=Path, help='Optional existing supervisor checkpoint record')
    p.add_argument('--seconds', type=float, default=120.0)
    p.add_argument('--maximum-boundary-nodes', type=int, default=8192)
    p.add_argument('--maximum-triangles', type=int, default=100000)
    a = p.parse_args(argv)
    validate_budgets(a.faces, a.maximum_boundary_nodes, a.maximum_triangles)
    for name in ('source', 'mesh', 'record', 'output', 'helper'):
        setattr(a, name, getattr(a, name).resolve())
    h = load_helper(a.helper)
    h.configure_limits(a.seconds)
    import gmsh
    import numpy as np
    from caelab_prep.reconstruction.tet_seed_repair import fixed_facet_sicn_bounds
    from caelab_prep.adapters.pyramid_free_provenance import bind_gmsh_seed
    start = time.monotonic()
    a.output.mkdir(parents=True, exist_ok=False)
    producer_file_sha256 = h.digest(a.record)
    producer = h.load_json(a.record)
    binding = h.normalize_record(producer, a.source, a.mesh)
    binding['producer_file_sha256'] = producer_file_sha256
    if not isinstance(producer.get('history', []), list):
        raise ValueError('Producer history must be a JSON list')
    assert_inputs_unchanged(a.source, a.mesh, a.record, binding, h.digest)
    report = dict(source_sha256=binding['source_sha256'], input_mesh_sha256=binding['initial_mesh_sha256'], source_policy=binding['source_policy'], producer_record=producer, producer_settings=binding['settings'], requested_face_profile='temporary constant physical-metric UV chart, native plane Frontal6, fixed source curve segments', maximum_size_mm=binding['settings']['Mesh.MeshSizeMax'], source_CAD_modified=False, full_mesh_accepted=False, helper_sha256=h.digest(a.helper), script_sha256=h.digest(__file__), faces=[])

    def save(stage, **updates):
        report.update(stage=stage, seconds=time.monotonic() - start, **updates)
        h.atomic_json(a.output / 'report.json', report)
        active = a.active
        if active is not None and active.exists():
            state = h.load_json(active)
            state.update(phase=stage, checkpoint=str(a.output / 'report.json'))
            h.atomic_json(active, state)
    if gmsh.isInitialized():
        raise ValueError('Run this research CLI in its own disposable Gmsh process')
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber('General.NumThreads', 1)
        gmsh.option.setString('Geometry.OCCTargetUnit', 'MM')
        gmsh.model.occ.importShapes(str(a.source), highestDimOnly=True)
        gmsh.model.occ.synchronize()
        domain = h.domain_record(gmsh.model)
        gmsh.merge(str(a.mesh))
        source_model = gmsh.model.getCurrent()
        if any(len(tags) for tags in gmsh.model.mesh.getElements(3)[1]):
            raise ValueError('A surface-only input is required; existing volume elements cannot be retained')
        if h.domain_record(gmsh.model) != domain:
            raise ValueError('Input mesh changes source domain identity')
        if binding['producer_inventory'] is not None and binding['producer_inventory'] != domain['inventory']:
            raise ValueError('Producer domain inventory differs from the original CAD source')
        field_replay = h.restore_meshing_settings(gmsh, binding, a.source)
        report.update(gmsh_version=gmsh.__version__, domain_sha256=sha256(h.encoded(domain)).hexdigest(),
                      size_field_replay=field_replay,
                      temporary_chart_size_field_policy='Original CAD fields retained on the source model; temporary chart uses its separately reported physical-metric profile')
        solid_face_uses = {}
        for _, signed_face in gmsh.model.getBoundary(gmsh.model.getEntities(3), combined=False, oriented=True):
            solid_face_uses.setdefault(abs(signed_face), []).append(1 if signed_face > 0 else -1)
        original = h.fingerprints(gmsh.model)
        all_tags, flat, _ = gmsh.model.mesh.getNodes()
        ordering = np.argsort(all_tags)
        all_tags = all_tags[ordering]
        all_xyz = flat.reshape(-1, 3)[ordering]
        next_tag = int(all_tags.max()) + 1
        source_vertices = None
        for face in a.faces:
            if str(face) not in original['faces']:
                raise ValueError('Unknown source face')
            if len(solid_face_uses.get(face, [])) != 1:
                raise ValueError('Local chart requires one unambiguous oriented source solid face use')
            solid_orientation = solid_face_uses[face][0]
            directed = []
            samples = {}
            signed_lines = []
            for dim, signed_curve in gmsh.model.getBoundary([(2, face)], combined=False, oriented=True):
                curve = abs(signed_curve)
                _, flat = gmsh.model.mesh.getElementsByType(1, curve)
                cells = flat.reshape(-1, 2)
                signed_lines.append((cells.copy(), 1 if signed_curve > 0 else -1))
                directed.extend(cells.tolist() if signed_curve > 0 else cells[:, ::-1].tolist())
                tags, _, parameters = gmsh.model.mesh.getNodes(1, curve, includeBoundary=True, returnParametricCoord=True)
                if len(parameters) != len(tags):
                    raise ValueError('Original curve parameters are missing')
                values = np.asarray(gmsh.model.reparametrizeOnSurface(1, curve, parameters, face)).reshape(-1, 2)
                for tag, uv in zip(tags, values):
                    samples.setdefault(int(tag), []).append(uv)
            loop = directed_loop(directed)
            if not 3 <= len(loop) <= a.maximum_boundary_nodes:
                raise ValueError('Face boundary exceeds chart budget')
            locations = np.searchsorted(all_tags, loop)
            if not np.array_equal(all_tags[locations], loop):
                raise ValueError('Source boundary node missing')
            boundary_xyz = all_xyz[locations]
            params = np.asarray([samples[n][0] for n in loop])
            extent = np.ptp(params, axis=0)
            if np.any(extent <= 0):
                raise ValueError('Degenerate source UV chart')
            spread = max((float(np.max(np.abs((np.asarray(samples[n]) - samples[n][0]) / extent))) for n in loop))
            reconciled = []
            for i, node in enumerate(loop):
                choices = np.asarray(samples[node])
                delta = float(np.max(np.abs((choices - choices[0]) / extent)))
                if delta <= 1e-08:
                    continue
                if source_vertices is None:
                    source_vertices = original_vertex_tolerances(a.source)
                vertex_xyz, tolerances = source_vertices
                values = np.asarray(gmsh.model.getValue(2, face, choices.ravel())).reshape(-1, 3)
                params[i], decision = choose_original_vertex_uv(choices, values, boundary_xyz[i], vertex_xyz, tolerances, extent)
                reconciled.append(dict(source_node=int(node), **decision))
            area = float(np.sum(params[:, 0] * np.roll(params[:, 1], -1) - params[:, 1] * np.roll(params[:, 0], -1)) / 2)
            if area == 0:
                raise ValueError('Source UV perimeter has zero area')
            if area < 0:
                loop = loop[::-1]
                params = params[::-1]
                area = -area
            uv_pairs = require_simple_uv_loop(params)
            locations = np.searchsorted(all_tags, loop)
            boundary_xyz = all_xyz[locations]
            source_value = np.asarray(gmsh.model.getValue(2, face, params.ravel())).reshape(-1, 3)
            boundary_residual = float(np.linalg.norm(source_value - boundary_xyz, axis=1).max())
            uv_origin = params.mean(0)
            jac = np.asarray(gmsh.model.getDerivative(2, face, uv_origin)).reshape(2, 3).T
            uv_origin, metric, chart, chords = physical_metric_chart(params, jac)
            inverse = np.linalg.inv(metric)
            physical_chords = np.linalg.norm(boundary_xyz - np.roll(boundary_xyz, 1, axis=0), axis=1)
            if not np.isfinite(chart).all() or np.any(chords <= 0):
                raise ValueError('Invalid physical-metric chart')
            scale = 1.0 / float(chords.min())
            maximum_h = float(binding['settings']['Mesh.MeshSizeMax'])
            obs = dict(face=face, boundary_nodes=len(loop), original_boundary_UV_to_surface_maximum_mm=boundary_residual, shared_vertex_UV_normalized_spread=spread, metric=metric.tolist(), chart_scale=scale, simple_UV_boundary_audited=True, UV_nonadjacent_edge_AABB_pairs=uv_pairs, original_vertex_UV_reconciliation=reconciled, chart_arc_length=float(chords.sum()), actual_boundary_polyline_length_mm=float(physical_chords.sum()))
            report['faces'].append(obs)
            save('source_chart_ready')
            old_tri = gmsh.model.mesh.getElementsByType(2, face)[1].reshape(-1, 3).copy()
            temporary = f'physical-source-chart-{face}'
            gmsh.model.add(temporary)
            try:
                for i, q in enumerate(chart, 1):
                    size = min(maximum_h, float(chords[i - 1]), float(chords[i % len(chords)]))
                    gmsh.model.geo.addPoint(float(q[0] * scale), float(q[1] * scale), 0.0, size * scale, i)
                lines = [gmsh.model.geo.addLine(i + 1, (i + 1) % len(loop) + 1) for i in range(len(loop))]
                wire = gmsh.model.geo.addCurveLoop(lines)
                plane = gmsh.model.geo.addPlaneSurface([wire])
                gmsh.model.geo.synchronize()
                for line in lines:
                    gmsh.model.mesh.setTransfiniteCurve(line, 2)
                options = {'Mesh.MeshSizeMax': maximum_h * scale, 'Mesh.MeshSizeMin': 0, 'Mesh.MeshSizeFactor': 1., 'Mesh.MeshSizeFromPoints': 1, 'Mesh.MeshSizeFromCurvature': 0, 'Mesh.MeshSizeExtendFromBoundary': 1, 'Mesh.MeshOnlyEmpty': 0, 'Mesh.MeshOnlyVisible': 0, 'Mesh.Algorithm': 6, 'Mesh.RandomFactor': 1e-14, 'Mesh.MaxRetries': 1, 'Mesh.Renumber': 0, 'Mesh.SaveAll': 1, 'Mesh.Binary': 1, 'Mesh.SaveParametric': 1}
                obs['effective_chart_options'] = dict(options)
                for key, value in options.items():
                    gmsh.option.setNumber(key, value)
                save('native_temporary_plane')
                gmsh.model.mesh.generate(2)
                mapping = {}
                for i, node in enumerate(loop, 1):
                    tags, _, _ = gmsh.model.mesh.getNodes(0, i)
                    if len(tags) != 1:
                        raise ValueError('Chart lost a prescribed source boundary point')
                    mapping[int(tags[0])] = i - 1
                if any((len(gmsh.model.mesh.getElementsByType(1, line)[0]) != 1 for line in lines)):
                    raise ValueError('Chart subdivided a source segment')
                interior, coords, _ = gmsh.model.mesh.getNodes(2, plane, includeBoundary=False)
                interior_uv = coords.reshape(-1, 3)[:, :2] / scale @ inverse.T + uv_origin
                native_tri = gmsh.model.mesh.getElementsByType(2, plane)[1].reshape(-1, 3).copy()
                if len(native_tri) > a.maximum_triangles:
                    raise ValueError('Chart triangle budget exceeded')
                mapping.update({int(tag): len(loop) + i for i, tag in enumerate(interior)})
                tri = np.asarray([[mapping[int(tag)] for tag in row] for row in native_tri], np.int64)
                gmsh.write(str(a.output / f'face-{face}-temporary-chart.msh'))
            finally:
                gmsh.model.remove()
                gmsh.model.setCurrent(source_model)
            interior_xyz = np.asarray(gmsh.model.getValue(2, face, interior_uv.ravel())).reshape(-1, 3) if len(interior_uv) else np.empty((0, 3))
            if len(interior_uv) and gmsh.model.isInside(2, face, interior_uv.ravel(), parametric=True) != len(interior_uv):
                raise ValueError('A new chart point is outside the source trimmed face')
            xyz = np.vstack((boundary_xyz, interior_xyz))
            uv = np.vstack((params, interior_uv))
            d = uv[tri[:, 1:]] - uv[tri[:, :1]]
            uv_areas = (d[:, 0, 0] * d[:, 1, 1] - d[:, 0, 1] * d[:, 1, 0]) / 2
            if np.all(uv_areas < 0):
                tri = tri[:, [0, 2, 1]]
                uv_areas = -uv_areas
            if np.any(uv_areas <= 0) or abs(float(uv_areas.sum()) - area) > area * 1e-10:
                raise ValueError('Chart does not preserve the positive source UV domain area')
            deriv = np.asarray(gmsh.model.getDerivative(2, face, uv[tri].mean(1).ravel())).reshape(-1, 2, 3)
            normals = np.cross(deriv[:, 0], deriv[:, 1])
            cross = np.cross(xyz[tri[:, 1]] - xyz[tri[:, 0]], xyz[tri[:, 2]] - xyz[tri[:, 0]])
            aligned = np.einsum('ij,ij->i', normals, cross)
            if not np.isfinite(aligned).all() or np.any(aligned <= 0):
                raise ValueError('New chart triangles fold against source CAD normals')
            actual_maximum_edge = maximum_physical_edge(xyz, tri, maximum_h)
            bounds = fixed_facet_sicn_bounds(xyz, tri)
            remap = np.r_[np.asarray(loop), np.arange(next_tag, next_tag + len(interior_uv))]
            next_tag += len(interior_uv)
            native_triangles, rows = source_oriented_triangles(tri, remap, solid_orientation, old_tri)
            status = h.face_boundary_status(rows, signed_lines, triangle_coordinates=xyz[native_triangles])
            if not status['complete']:
                raise ValueError('Source curve perimeter was not fully preserved: ' + json.dumps(status))
            pending = a.output / f'face-{face}-candidate.npz.pending'
            with pending.open('wb') as stream:
                np.savez_compressed(stream, points=xyz, triangles=native_triangles, intrinsic_uv_triangles=tri, uv=uv, source_boundary_node_tags=np.asarray(loop), fixed_facet_bounds=bounds)
                stream.flush()
                os.fsync(stream.fileno())
            pending.replace(a.output / f'face-{face}-candidate.npz')
            gmsh.model.mesh.clear([(2, face)])
            if len(interior_uv):
                gmsh.model.mesh.addNodes(2, face, remap[len(loop):], interior_xyz.ravel(), interior_uv.ravel())
            gmsh.model.mesh.addElementsByType(face, 2, [], rows.ravel())
            obs.update(triangles=len(tri), interior_nodes=len(interior_uv), minimum_fixed_facet_bound=float(bounds.min()), deficient_fixed_facets=int(np.count_nonzero(bounds < 0.08)), source_perimeter_status=status, source_solid_face_orientation=solid_orientation, native_face_winding_reversed=solid_orientation < 0, actual_maximum_triangle_edge_mm=actual_maximum_edge, actual_triangle_edge_limit_verified=True, minimum_original_normal_alignment=float((aligned / (np.linalg.norm(normals, axis=1) * np.linalg.norm(cross, axis=1))).min()))
            save('private_face_candidate')
        after = h.fingerprints(gmsh.model)
        h.check_preserved(original, original, after, a.faces)
        if h.domain_record(gmsh.model) != domain:
            raise ValueError('Source CAD domain changed')
        for key, value in binding['settings'].items():
            gmsh.option.setNumber(key, value)
        pending = a.output / 'surface.pending.msh'
        assert_inputs_unchanged(a.source, a.mesh, a.record, binding, h.digest)
        gmsh.write(str(pending))
        bind_gmsh_seed(pending, a.source)
        h.verify_serialized_checkpoint(gmsh, a.source, pending, domain, after)
        assert_inputs_unchanged(a.source, a.mesh, a.record, binding, h.digest)
        with pending.open('rb') as stream:
            os.fsync(stream.fileno())
        target = a.output / 'surface.msh'
        pending.replace(target)
        save('surface_candidate_saved', original_0d_1d_unchanged=True, other_owned_oriented_faces_and_parameters_unchanged=True, serialized_reopen_verified=True, output_mesh_sha256=h.digest(target), source_domain_unchanged=True, producer_binding='producer-binding.json')
        output_record = output_producer_record(producer, binding, report, h.digest(a.output / 'report.json'), helper=h)
        h.atomic_json(a.output / 'producer-binding.json', output_record)
        print(json.dumps({k: report[k] for k in ('stage', 'seconds', 'faces', 'full_mesh_accepted')}))
    except BaseException as error:
        save('failed', error_type=type(error).__name__, error=str(error))
        raise
    finally:
        gmsh.finalize()
if __name__ == '__main__':
    main()
