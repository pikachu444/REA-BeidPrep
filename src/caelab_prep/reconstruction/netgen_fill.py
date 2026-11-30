"""Standard Netgen fallback for the independent fast tetrahedralizer.

The public, separately installed Netgen runtime runs in an isolated process.
Original surface vertices and every constrained triangle must survive unchanged.
A fast-fill quality refusal is retained in diagnostics; Standard fill does not
pretend to satisfy that separate 0.2 aspect gate.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import numpy as np


def _inside_shell(point, xyz, faces):
    v = xyz[faces] - point
    lengths = np.linalg.norm(v, axis=2)
    if np.any(lengths == 0):
        raise ValueError("Separate boundary components touch at a vertex")
    numerator = np.einsum("ij,ij->i", v[:, 0], np.cross(v[:, 1], v[:, 2]))
    denominator = np.prod(lengths, axis=1)
    denominator += np.einsum("ij,ij->i", v[:, 0], v[:, 1]) * lengths[:, 2]
    denominator += np.einsum("ij,ij->i", v[:, 1], v[:, 2]) * lengths[:, 0]
    denominator += np.einsum("ij,ij->i", v[:, 2], v[:, 0]) * lengths[:, 1]
    return abs(float(np.arctan2(numerator, denominator).sum())) > math.pi


def _surface_regions(xyz, triangles, masks):
    """Orient each body's closed components, including nested cavity shells."""
    bits = sorted({bit for mask in masks for bit in range(64) if int(mask) & (1 << bit)})
    per_body = {}
    body_volumes = {}
    for bit in bits:
        selected = np.flatnonzero([(int(m) & (1 << bit)) != 0 for m in masks])
        edges = defaultdict(list)
        for index in selected:
            face = triangles[index]
            for a, b in zip(face, np.roll(face, -1)):
                edges[tuple(sorted((int(a), int(b))))].append((int(index), 1 if a < b else -1))
        if any(len(uses) != 2 for uses in edges.values()):
            raise ValueError("Standard fill requires closed manifold boundaries per body")
        direction = {}
        components = []
        for seed in selected:
            seed = int(seed)
            if seed in direction:
                continue
            direction[seed] = 1
            pending = deque([seed])
            component = []
            while pending:
                index = pending.popleft()
                component.append(index)
                face = triangles[index]
                for a, b in zip(face, np.roll(face, -1)):
                    sign = 1 if a < b else -1
                    for other, other_sign in edges[tuple(sorted((int(a), int(b))))]:
                        if other == index:
                            continue
                        wanted = -direction[index] * sign * other_sign
                        if other in direction and direction[other] != wanted:
                            raise ValueError("Boundary surface is not orientable")
                        if other not in direction:
                            direction[other] = wanted
                            pending.append(other)
            faces = np.array([triangles[i] if direction[i] == 1 else triangles[i][[0, 2, 1]] for i in component])
            origin = xyz[faces[0, 0]]
            p = xyz[faces] - origin
            volume = float(np.einsum("ij,ij->i", p[:, 0], np.cross(p[:, 1], p[:, 2])).sum() / 6)
            if volume == 0 or not math.isfinite(volume):
                raise ValueError("Boundary component has zero or non-finite volume")
            if volume < 0:
                faces = faces[:, [0, 2, 1]]
            components.append((component, faces, abs(volume)))
        body_volume = 0.
        for number, (indices, faces, volume) in enumerate(components):
            probe = xyz[faces[0, 0]]
            depth = sum(_inside_shell(probe, xyz, other_faces) for j, (_, other_faces, _) in enumerate(components) if j != number)
            if depth % 2:
                faces = faces[:, [0, 2, 1]]
                volume = -volume
            body_volume += volume
            for index, face in zip(indices, faces):
                per_body[index, bit] = face
        if body_volume <= 0:
            raise ValueError("Body boundary has no positive enclosed volume")
        body_volumes[bit + 1] = body_volume
    oriented, domin, domout = [], [], []
    for index, mask in enumerate(masks):
        bodies = [bit for bit in bits if int(mask) & (1 << bit)]
        if not 1 <= len(bodies) <= 2:
            raise ValueError("A surface triangle may separate at most two bodies")
        face = per_body[index, bodies[0]]
        if len(bodies) == 2:
            other = per_body[index, bodies[1]]
            # Cyclic orientation must be opposite for a shared material interface.
            if any(np.array_equal(face, np.roll(other, j)) for j in range(3)):
                raise ValueError("Body regions overlap at a shared interface")
        oriented.append(face.tolist())
        domin.append(bodies[0] + 1)
        domout.append(bodies[1] + 1 if len(bodies) == 2 else 0)
    return oriented, domin, domout, body_volumes


def _runtime():
    root = os.environ.get("CAELAB_NETGEN_ROOT")
    root = Path(root).resolve() if root else None
    python = os.environ.get("CAELAB_NETGEN_PYTHON")
    if not python and root:
        python = str(root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    if not python and getattr(sys,'frozen',False):
        raise RuntimeError('Select a public Netgen Python runtime; the desktop executable is not a Python interpreter.')
    python = python or sys.executable
    prefix_value = os.environ.get("CAELAB_NETGEN_PREFIX")
    prefix = Path(prefix_value).resolve() if prefix_value else root / "patched-install" if root else None
    env = os.environ.copy()
    if prefix:
        sites = sorted((prefix / "lib").glob("python*/site-packages"))
        if not sites:
            raise RuntimeError("Configured Netgen prefix has no Python package")
        env["PYTHONPATH"] = os.pathsep.join(map(str, sites))
        paths = [str(prefix / "lib")]
        if root:
            paths.append(str(root / ".venv" / "lib"))
        # Venv executables link back to their base interpreter; Netgen's shared
        # extension may require that interpreter's libpython at import time.
        paths.append(str(Path(python).resolve().parent.parent / "lib"))
        env["LD_LIBRARY_PATH"] = os.pathsep.join(paths + ([env["LD_LIBRARY_PATH"]] if env.get("LD_LIBRARY_PATH") else []))
        if os.name == "nt":
            env["PATH"] = str(prefix / "bin") + os.pathsep + env.get("PATH", "")
    return python, env, str(prefix) if prefix else "installed Python runtime"


def _audit(xyz, triangles, body_masks, body_volumes, output):
    from .native.tetra import quality_values
    points = np.asarray(output["points"], float)
    cells = np.asarray(output["tetrahedra"], np.int64).reshape(-1, 4)
    regions = np.asarray(output["regions"], np.int64)
    if points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all() or not len(cells):
        raise RuntimeError("Standard fill returned empty or invalid geometry")
    if not np.array_equal(points[:len(xyz)], xyz):
        raise RuntimeError("Standard fill changed original boundary coordinates")
    if np.any(cells < 0) or np.any(cells >= len(points)) or len(regions) != len(cells):
        raise RuntimeError("Standard fill returned invalid connectivity")
    p = points[cells]
    volume = np.linalg.det(np.stack((p[:, 1]-p[:, 0], p[:, 2]-p[:, 0], p[:, 3]-p[:, 0]), axis=1)) / 6
    if np.any(volume == 0) or not np.isfinite(volume).all():
        raise RuntimeError("Standard fill returned degenerate tetrahedra")
    negative = volume < 0
    cells[negative] = cells[negative][:, [1, 0, 2, 3]]
    volumes = np.abs(volume)
    for region, expected in body_volumes.items():
        actual = float(volumes[regions == region].sum())
        if not math.isclose(actual, expected, rel_tol=1e-8, abs_tol=1e-12*max(expected, np.finfo(float).tiny)):
            raise RuntimeError(f"Standard fill body {region} volume differs: {actual} versus {expected}")
    if set(regions) != set(body_volumes):
        raise RuntimeError("Standard fill changed the body inventory")
    counts = Counter(tuple(sorted(face)) for t in cells for face in (t[[0,1,2]], t[[0,1,3]], t[[0,2,3]], t[[1,2,3]]))
    if max(counts.values()) > 2:
        raise RuntimeError("Standard fill returned a nonmanifold tetrahedral face")
    required = {tuple(sorted(f)) for f in triangles}
    if not required <= counts.keys():
        raise RuntimeError("Standard fill did not preserve every input triangle")
    actual_boundary = {face for face, count in counts.items() if count == 1}
    if not actual_boundary <= required:
        raise RuntimeError("Standard fill introduced an unexpected exterior face")
    owners = defaultdict(list)
    for tet, region in zip(cells, regions):
        for face in (tet[[0,1,2]], tet[[0,1,3]], tet[[0,2,3]], tet[[1,2,3]]):
            key = tuple(sorted(face))
            if key in required:
                owners[key].append(int(region))
    for face, mask in zip(triangles, body_masks):
        expected = [bit + 1 for bit in range(64) if int(mask) & (1 << bit)]
        if sorted(owners[tuple(sorted(face))]) != expected:
            raise RuntimeError("Standard fill changed the regions adjacent to a surface triangle")
    qualities = quality_values(points, cells)
    masks = np.array([1 << (int(region)-1) for region in regions], np.uint64)
    return points, cells.astype(np.uint32), masks, {"minimum_quality": float(qualities.min()), "volume": float(volumes.sum()), "surface_coverage": 1., "body_volumes": body_volumes}


def standard_fill(points, triangles, *, masks=None, size=None, growth=1.3, improve=True, fewer_passes=False, extra_passes=0, threads=1, timeout=None, max_points=None):
    """Generate a boundary-preserving volume using public Netgen in a child."""
    from .native.tetra import TetraResult, _points
    xyz = _points(points)
    raw = np.asarray(triangles)
    if raw.ndim != 2 or raw.shape[1] != 3 or raw.dtype.kind not in "iu" or not len(raw) or raw.min() < 0 or raw.max() >= len(xyz):
        raise ValueError("triangles must have nonempty, in-range integer connectivity")
    tri = np.asarray(raw, np.int64)
    if any(len(set(row)) != 3 for row in tri):
        raise ValueError("surface triangle repeats a vertex")
    if len({tuple(sorted(row)) for row in tri}) != len(tri):
        raise ValueError("surface contains a duplicate triangle")
    if masks is None:
        body_masks = np.ones(len(tri), np.uint64)
    else:
        body_masks = np.asarray(masks)
        if body_masks.shape != (len(tri),) or body_masks.dtype.kind not in "iu" or np.any(body_masks <= 0):
            raise ValueError("one positive integer body mask per triangle is required")
    oriented, domin, domout, volumes = _surface_regions(xyz, tri, body_masks)
    size = float(size) if size is not None else float(np.linalg.norm(xyz[tri[:,0]]-xyz[tri[:,1]], axis=1).mean())
    if not math.isfinite(size) or size <= 0 or not math.isfinite(growth) or growth <= 1:
        raise ValueError("Standard fill size and growth must be positive (growth > 1)")
    if isinstance(threads, bool) or not isinstance(threads, int) or threads < 1 or (timeout is not None and (not math.isfinite(timeout) or timeout <= 0)):
        raise ValueError("Invalid Standard fill thread count or timeout")
    if max_points is not None and (isinstance(max_points, bool) or not isinstance(max_points, int) or max_points < len(xyz)):
        raise ValueError("Standard fill point limit must be an integer at least the input point count")
    if isinstance(extra_passes, bool) or not isinstance(extra_passes, int) or extra_passes < 0:
        raise ValueError("Extra improvement passes must be a nonnegative integer")
    python, env, prefix = _runtime()
    request = {"points": xyz.tolist(), "triangles": oriented, "domin": domin, "domout": domout, "size": size, "grading": min(max(growth-1., .05), 1.), "optsteps3d": (3 if fewer_passes else 10) if improve else 0, "extra_passes": extra_passes if improve else 0, "threads": threads, "max_points": max_points}
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="caelab-netgen-") as temporary:
        directory = Path(temporary)
        input_path, output_path = directory / "input.json", directory / "output.json"
        input_path.write_text(json.dumps(request))
        try:
            from .worker_paths import worker_script
            child = subprocess.run([python, str(worker_script('caelab_prep.reconstruction.netgen_fill')), "--worker", str(input_path), str(output_path)], env=env, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Standard fill timed out after {timeout:g} seconds") from exc
        if child.returncode or not output_path.is_file():
            detail = (child.stderr or child.stdout)[-2000:]
            raise RuntimeError(f"Standard fill runtime failed: {detail}")
        output = json.loads(output_path.read_text())
    if "error" in output:
        raise RuntimeError("Standard fill failed: " + output["error"])
    p, cells, region_masks, audit = _audit(xyz, tri, body_masks, volumes, output)
    diagnostics = {"engine": "netgen", "netgen_version": output.get("version"), "runtime_prefix": prefix, "size": size, "grading": request["grading"], "optsteps3d": request["optsteps3d"], "extra_passes": request["extra_passes"], "threads": threads, "fast_quality_gate_applied": False, "seconds": time.perf_counter()-started, **audit}
    return TetraResult(p, cells, region_masks, 0, "Standard Netgen fill completed; original surface preserved.", diagnostics)


def _isolated_fast(points, triangles, masks, options, timeout):
    """Keep native crashes out of the application and retain their refusal."""
    from .native.tetra import TetraResult, _points
    xyz = _points(points)
    if timeout is not None and (not math.isfinite(timeout) or timeout <= 0):
        raise ValueError("Fast fill timeout must be positive or None")
    with tempfile.TemporaryDirectory(prefix="caelab-fastfill-") as temporary:
        directory = Path(temporary)
        source, output = directory / "input.npz", directory / "output.npz"
        metadata = json.dumps(options, default=lambda value: value.item() if isinstance(value, np.generic) else value)
        np.savez(source, points=xyz, triangles=np.asarray(triangles), masks=np.asarray(masks) if masks is not None else np.empty(0, np.uint64), options=metadata)
        env = os.environ.copy()
        from .worker_paths import source_root
        env["PYTHONPATH"] = str(source_root()) + os.pathsep + env.get("PYTHONPATH", "")
        command = [sys.executable, "-m", "caelab_prep.reconstruction.netgen_fill", "--fast-worker", str(source), str(output)]
        try:
            child = subprocess.run(command, env=env, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return TetraResult(xyz.copy(), np.empty((0,4), np.uint32), np.empty(0, np.uint64), 5, f"Fast fill worker timed out after {timeout:g} seconds", {"worker_timeout": True})
        if child.returncode or not output.is_file():
            return TetraResult(xyz.copy(), np.empty((0,4), np.uint32), np.empty(0, np.uint64), 6, f"Fast fill worker failed with exit code {child.returncode}", {"worker_returncode": child.returncode, "worker_error": (child.stderr or child.stdout)[-2000:]})
        with np.load(output, allow_pickle=False) as data:
            result = json.loads(str(data["metadata"]))
            if result.get("invalid_input"):
                raise ValueError(result["message"])
            return TetraResult(data["points"].copy(), data["tetrahedra"].copy(), data["masks"].copy(), result["status"], result["message"], result["diagnostics"])


def fill_with_fallback(points, triangles, *, masks=None, fast_enabled=True, isolate=True, fast_timeout=None, standard_size=None, growth=1.3, improve=True, fewer_passes=False, extra_passes=0, threads=1, timeout=None, **fast_options):
    """Try independent Fast fill, then actual Standard fill on mesher refusal."""
    from .native.tetra import tetrahedralize
    explicit_size = standard_size if standard_size is not None else fast_options.get("refine_h", 0.)
    if explicit_size is not None and (not math.isfinite(explicit_size) or explicit_size < 0):
        raise ValueError("Interior size must be finite and nonnegative")
    if not fast_enabled or explicit_size:
        result = standard_fill(points, triangles, masks=masks, size=explicit_size or None, growth=growth, improve=improve, fewer_passes=fewer_passes, extra_passes=extra_passes, threads=threads, timeout=timeout, max_points=fast_options.get("max_points"))
        result.diagnostics["selection_reason"] = "explicit interior size" if explicit_size else "Standard fill selected or non-triangular source"
        return result
    started = time.perf_counter()
    fast = _isolated_fast(points, triangles, masks, fast_options, fast_timeout) if isolate else tetrahedralize(points, triangles, masks=masks, **fast_options)
    fast.diagnostics.update({"engine": "independent_fast", "isolated": bool(isolate), "seconds": time.perf_counter()-started})
    if fast.success or fast.status == 1:
        return fast
    try:
        fallback = standard_fill(points, triangles, masks=masks, growth=growth, improve=improve, fewer_passes=fewer_passes, extra_passes=extra_passes, threads=threads, timeout=timeout, max_points=fast_options.get("max_points"))
    except (RuntimeError, OSError) as exc:
        raise RuntimeError(f"Fast fill refused: {fast.message}. Standard fallback failed: {exc}") from exc
    fallback.diagnostics.update({"fallback": True, "fast_status": fast.status, "fast_message": fast.message, "fast_diagnostics": fast.diagnostics})
    return fallback


def _worker(input_path, output_path):
    try:
        import netgen
        import pyngcore
        from netgen.meshing import Mesh, MeshPoint, Pnt, FaceDescriptor, Element2D, MeshingParameters, SetMessageImportance
        data = json.loads(Path(input_path).read_text())
        SetMessageImportance(0)
        pyngcore.SetNumThreads(data["threads"])
        mesh = Mesh(dim=3)
        for point in data["points"]:
            mesh.Add(MeshPoint(Pnt(*point)))
        descriptors = {}
        for face, inside, outside in zip(data["triangles"], data["domin"], data["domout"]):
            pair = inside, outside
            if pair not in descriptors:
                identifier = len(descriptors)+1
                descriptors[pair] = mesh.Add(FaceDescriptor(surfnr=identifier, bc=identifier, domin=inside, domout=outside))
            mesh.Add(Element2D(descriptors[pair], [int(v)+1 for v in face]))
        options = {"maxh": data["size"], "grading": data["grading"], "optsteps3d": data["optsteps3d"]}
        with pyngcore.TaskManager():
            parameters = MeshingParameters(**options)
            mesh.GenerateVolumeMesh(parameters)
            for _ in range(data["extra_passes"]):
                mesh.OptimizeVolumeMesh(parameters)
        points = [list(point.p) for point in mesh.Points()]
        if data["max_points"] is not None and len(points) > data["max_points"]:
            raise RuntimeError("Standard fill exceeded the configured point limit")
        cells, regions = [], []
        for element in mesh.Elements3D():
            if len(element.vertices) != 4:
                raise RuntimeError("Standard fill returned an unsupported volume element")
            cells.append([int(vertex.nr)-1 for vertex in element.vertices])
            regions.append(int(element.index))
        result = {"points": points, "tetrahedra": cells, "regions": regions, "version": getattr(netgen, "__version__", "unknown")}
    except Exception as exc:
        result = {"error": str(exc)}
    Path(output_path).write_text(json.dumps(result))


def _fast_worker(input_path, output_path):
    from .native.tetra import tetrahedralize
    with np.load(input_path, allow_pickle=False) as data:
        points = data["points"]
        try:
            result = tetrahedralize(points, data["triangles"], masks=data["masks"] if len(data["masks"]) else None, **json.loads(str(data["options"])))
            metadata = {"status":result.status, "message":result.message, "diagnostics":result.diagnostics}
            np.savez(output_path, points=result.points, tetrahedra=result.tetrahedra, masks=result.body_masks, metadata=json.dumps(metadata))
        except Exception as exc:
            metadata = {"status":6, "message":str(exc), "diagnostics":{"worker_error":type(exc).__name__}, "invalid_input":isinstance(exc, (ValueError, TypeError))}
            np.savez(output_path, points=points, tetrahedra=np.empty((0,4), np.uint32), masks=np.empty(0, np.uint64), metadata=json.dumps(metadata))


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] not in ("--worker", "--fast-worker"):
        raise SystemExit("This module's executable entry is a private Netgen worker")
    (_fast_worker if sys.argv[1] == "--fast-worker" else _worker)(sys.argv[2], sys.argv[3])
