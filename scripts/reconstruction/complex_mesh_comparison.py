"""Screen public, named CAD with the product mesher; retain failed attempts.

Run workers in separate processes so a CAD kernel crash/timeout cannot remove
other cases. CAD tessellation is used only to display the unmodified source.
Measurements and mesh connectivity come from the product API. Input CAD and
large NPZ arrays remain in --work-directory, outside version control.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import hashlib
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
FAMILIES = {"triangles": 3, "quads": 4, "tetrahedra": 4, "hexahedra": 8, "wedges": 6, "pyramids": 5}
METHODS = {"tri": "Tri-Only", "quad-dom": "Quad-Dom · 구조화 끔", "quad-dom-structured": "Quad-Dom · 구조화 켬",
           "quad-only": "Quad-Only · 구조화 끔", "quad-only-structured": "Quad-Only · 구조화 켬", "tet": "CAD Tet"}
STATUS = {"generated": "생성", "partial_display": "CAD 일부 표시 불가", "failed": "실패", "rejected": "조건 불충족", "not_applicable": "형상 조건 불충족", "timeout": "시간 초과", "resource_limit": "메모리 제한", "unsupported": "미지원", "not_run": "미실행"}


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf8")
    temporary.replace(path)


def file_identity(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024), b""): digest.update(block)
    return digest.hexdigest()


class ExecutionContext:
    """Cache identity is private machinery; published tables contain no digests."""

    @staticmethod
    def product_identity():
        files=list((ROOT/"src/caelab_prep/reconstruction").rglob("*.py"))+[Path(__file__)]
        files+=list((ROOT/"native/reconstruction/build").glob("*caelab_reconstruction*"))
        digest=hashlib.sha256()
        for path in sorted(p for p in files if p.is_file()):
            digest.update(str(path.relative_to(ROOT)).encode());digest.update(file_identity(path).encode())
        return digest.hexdigest()

    @staticmethod
    def observe():
        # Resolve the same runtime as mesh_cad in a small disposable process.
        # Its imports/RSS are outside every measured meshing process tree.
        runtime_probe = '''import sys,json,importlib.metadata as metadata
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import numpy,scipy
from scipy.spatial import cKDTree
from caelab_prep.reconstruction.native import quad,surface,tetra
native=quad._api()
tetra._library()
getattr(native,'caelab_surface_separate_batch')
import netgen.config,netgen.occ
names=('numpy','scipy','netgen-mesher','netgen-occt')
distributions={name:metadata.distribution(name) for name in names}
files=[str(d.locate_file(f)) for name,d in distributions.items() if name.startswith('netgen-') for f in (d.files or []) if str(f).endswith(('.dll','.pyd','.so')) or '.so.' in str(f)]
files += [module.__file__ for name,module in list(sys.modules.items()) if name.startswith(('numpy.','scipy.')) and getattr(module,'__file__','') and (str(module.__file__).endswith(('.dll','.pyd','.so')) or '.so.' in str(module.__file__))]
native_path=str(Path(native._name).resolve())
files.append(native_path)
print(json.dumps({'version':netgen.config.version,'package_versions':{name:d.version for name,d in distributions.items()},'module_versions':{'numpy':numpy.__version__,'scipy':scipy.__version__},'python_version':sys.version,'native_library':native_path,'files':files}))'''
        probe = '''import sys,json,subprocess
sys.path.insert(0,sys.argv[1])
from caelab_prep.reconstruction.netgen_fill import _runtime
p,e,prefix=_runtime()
r=subprocess.run([p,'-c',sys.argv[2],sys.argv[1]],env=e,text=True,capture_output=True,timeout=25)
print(json.dumps({'python':p,'prefix':prefix,'returncode':r.returncode,'stdout':r.stdout,'stderr':r.stderr,'environment':{k:e.get(k) for k in ('CAELAB_NETGEN_ROOT','CAELAB_NETGEN_PYTHON','CAELAB_NETGEN_PREFIX','CAELAB_RECONSTRUCTION_LIBRARY','PYTHONPATH','PATH','LD_LIBRARY_PATH','DYLD_LIBRARY_PATH')}}))'''
        try:
            process=subprocess.run([sys.executable,"-c",probe,str(ROOT/"src"),runtime_probe],text=True,capture_output=True,check=True,timeout=30)
        except (OSError,subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
            detail=getattr(exc,"stderr",None) or str(exc)
            raise RuntimeError(f"Mesh runtime preflight could not complete before measurement: {detail}") from exc
        observed=json.loads(process.stdout.strip().splitlines()[-1])
        returncode=observed.pop("returncode")
        stdout,stderr=observed.pop("stdout"),observed.pop("stderr")
        if returncode:
            raise RuntimeError(f"Mesh runtime preflight failed for {observed['python']} (exit {returncode}); no new case was started. Required scipy.spatial, native reconstruction, and Netgen imports must succeed.\n{stderr or stdout}")
        observed["engine"]=json.loads(stdout.strip().splitlines()[-1])
        prefix=Path(observed["prefix"])
        binaries=set(observed["engine"].pop("files"))
        binaries.update(str(p) for p in prefix.rglob("*") if p.is_file() and (p.suffix in (".so",".dll",".pyd") or ".so." in p.name))
        binaries.update((str(Path(sys.executable).resolve()),str(Path(observed["python"]).resolve())))
        observed["binary_identity"]={str(Path(p).resolve()):file_identity(p) for p in sorted(binaries) if Path(p).is_file()}
        observed.update(application_python=str(Path(sys.executable).resolve()),application_python_version=sys.version,
                        product_identity=ExecutionContext.product_identity())
        return observed

    @staticmethod
    def signature(model,method,timeout,memory_bytes,context):
        payload={"source":file_identity(model.path),"path":str(model.path.resolve()),"size_mm":model.size,
                 "method":method,"brep_unit":model.data.get("brep_unit","mm"),"threads":1,
                 "timeout":timeout,"memory_bytes":memory_bytes,"execution":context}
        return hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class Model:
    data: dict

    @property
    def key(self):
        return self.data["id"]

    @property
    def name(self):
        return self.data["name"]

    @property
    def path(self):
        return Path(self.data["path"])

    @property
    def size(self):
        return float(self.data["size_mm"])

    @property
    def camera(self):
        return self.data.get("camera", [25, -55])

    @classmethod
    def read(cls, paths):
        result = {}
        catalog_path=ROOT/"docs/complex-meshing-inputs.json"
        catalog={m["id"]:m for m in json.loads(catalog_path.read_text(encoding="utf8")).get("models",[])} if catalog_path.exists() else {}
        for path in paths:
            payload = json.loads(Path(path).read_text(encoding="utf8"))
            for raw in payload if isinstance(payload, list) else payload["models"]:
                if raw.get("recommended", True) is False:
                    continue
                data = dict(raw)
                data["name"] = data.get("name", data.get("title_ko", data["id"]))
                data["path"] = data.get("path", data.get("source_path"))
                attribution=catalog.get(data["id"],{})
                if attribution.get("source_url")==data.get("source_url"):
                    for key in ("author","attribution","license","license_url"):
                        if key in attribution: data[key]=attribution[key]
                if not data.get("path") or not data.get("size_mm"):
                    raise ValueError(f"Input {data['id']} requires path and a fixed size_mm.")
                result[data["id"]] = cls(data)
        return list(result.values())


class GeometryMetrics:
    """Measured element geometry, preserving poor cells rather than hiding them."""

    @staticmethod
    def triangle_angles(points, cells):
        import numpy as np
        p = points[cells]
        angles = []
        for i in range(3):
            a, b = p[:, (i + 1) % 3] - p[:, i], p[:, (i + 2) % 3] - p[:, i]
            angles.append(np.degrees(np.arctan2(np.linalg.norm(np.cross(a, b), axis=1), np.einsum("ij,ij->i", a, b))))
        return np.min(angles, axis=0) if len(cells) else np.empty(0)

    @staticmethod
    def quad_jacobians(points, cells):
        import numpy as np
        p = points[cells]
        normal = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]) + np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0])
        lengths = np.linalg.norm(normal, axis=1)
        normal = np.divide(normal, lengths[:, None], out=np.zeros_like(normal), where=lengths[:, None] > 0)
        values = []
        for i in range(4):
            a, b = p[:, (i + 1) % 4] - p[:, i], p[:, (i - 1) % 4] - p[:, i]
            denominator = np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1)
            numerator = np.einsum("ij,ij->i", np.cross(a, b), normal)
            values.append(np.divide(numerator, denominator, out=np.zeros_like(numerator), where=denominator > 0))
        return np.min(values, axis=0) if len(cells) else np.empty(0)

    @staticmethod
    def triangle_areas(points, cells):
        import numpy as np
        p = points[cells]
        return np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1) * .5

    @staticmethod
    def differences(expected, actual):
        import numpy as np
        if expected.shape != actual.shape or not np.isfinite(expected).all() or not np.isfinite(actual).all():
            raise ValueError("Nonfinite or incompatible geometry measures.")
        absolute = np.abs(actual - expected)
        relative = np.divide(absolute, np.abs(expected), out=np.zeros_like(absolute), where=expected != 0) * 100
        undefined = (expected == 0) & (actual != 0)
        worst = int(np.argmax(relative)) if len(relative) else None
        return {"cad_total": float(expected.sum()), "mesh_total": float(actual.sum()),
                "total_relative_error_percent": float(abs(actual.sum() - expected.sum()) / abs(expected.sum()) * 100) if expected.sum() else None,
                "maximum_absolute_error": float(absolute.max()) if len(absolute) else None,
                "maximum_relative_error_percent": float(relative.max()) if len(relative) and not undefined.any() else None,
                "worst_relative_error_id": worst, "worst_reference_measure": float(expected[worst]) if worst is not None else None,
                "over_5_percent_ids": np.flatnonzero(relative > 5).tolist(),
                "zero_reference_nonzero_ids": np.flatnonzero(undefined).tolist(),
                "per_region_mesh_measure": actual.tolist()}

    @classmethod
    def evaluate(cls, mesh):
        import numpy as np
        from caelab_prep.reconstruction.native.tetra import quality_values
        p, t, q, v = mesh.points, mesh.triangles, mesh.quads, mesh.tetrahedra
        used = np.unique(np.concatenate([a.ravel() for a in (t, q, v)]))
        angles, jac = cls.triangle_angles(p, t), cls.quad_jacobians(p, q)
        arrays = [p, t, q, v, mesh.face_ids, mesh.quad_face_ids, mesh.body_ids, mesh.boundary_edges]
        result = {"stored_points": len(p), "referenced_nodes": len(used), "triangles": len(t), "quads": len(q), "tetrahedra": len(v),
                  "array_bytes": sum(a.nbytes for a in arrays),
                  "quad_percent": 100 * len(q) / max(1, len(t) + len(q)),
                  "triangle_min_angle_degrees": float(angles.min()) if len(angles) else None,
                  "triangles_below_10_degrees": int((angles < 10).sum()),
                  "triangles_below_001_degrees": int((angles < .01).sum()),
                  "quad_min_scaled_jacobian": float(jac.min()) if len(jac) else None,
                  "quads_below_01_scaled_jacobian": int((jac < .1).sum()),
                  "quads_nonpositive_scaled_jacobian": int((jac <= 0).sum()),
                  "cad_faces": mesh.report["face_count"], "covered_faces": len(set(mesh.face_ids) | set(mesh.quad_face_ids)),
                  "cad_bodies": mesh.report["solid_count"], "covered_bodies": len(set(mesh.body_ids))}
        result["structured_faces"] = sum(bool(item.get("structured")) for item in mesh.report.get("face_diagnostics", {}).values())
        ta = cls.triangle_areas(p, t)
        qa = cls.triangle_areas(p, q[:, [0, 1, 2]]) + cls.triangle_areas(p, q[:, [0, 2, 3]])
        face_area = np.zeros(mesh.report["face_count"])
        np.add.at(face_area, mesh.face_ids, ta)
        np.add.at(face_area, mesh.quad_face_ids, qa)
        result["face_area"] = cls.differences(np.array(mesh.report["cad_face_areas"]), face_area)
        edges = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]], q[:, [0, 1]], q[:, [1, 2]], q[:, [2, 3]], q[:, [3, 0]]])
        unique, counts = np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)
        physical_edges = {tuple(e) for e in np.sort(mesh.boundary_edges, axis=1)}
        result.update(surface_free_edges=int((counts == 1).sum()), surface_nonmanifold_edges=int((counts > 2).sum()),
                      free_edges_not_on_cad_edges=sum(tuple(e) not in physical_edges for e in unique[counts == 1]))
        if len(v):
            vp = p[v]
            volumes = np.einsum("ij,ij->i", np.cross(vp[:, 1] - vp[:, 0], vp[:, 2] - vp[:, 0]), vp[:, 3] - vp[:, 0]) / 6
            quality = quality_values(p, v)
            bodies = np.zeros(mesh.report["solid_count"])
            np.add.at(bodies, mesh.body_ids, volumes)
            result.update(nonpositive_tetrahedra=int((volumes <= 0).sum()), minimum_quality=float(quality.min()),
                          quality_p05=float(np.quantile(quality, .05)), quality_below_02=int((quality < .2).sum()),
                          body_volume=cls.differences(np.array(mesh.report["cad_body_volumes"]), bodies))
        return result


class SourceGeometry:
    """Read every STEP root and tessellate the unchanged shape for viewing only."""

    @staticmethod
    def execute(model, destination):
        import numpy as np
        from OCP.STEPControl import STEPControl_Reader
        from OCP.BRep import BRep_Tool
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.BRepBndLib import BRepBndLib
        from OCP.Bnd import Bnd_Box
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID, TopAbs_REVERSED
        from OCP.TopoDS import TopoDS
        from OCP.TopLoc import TopLoc_Location
        from OCP.BRepCheck import BRepCheck_Analyzer
        if model.path.suffix.lower() in (".brep", ".brp"):
            from OCP.BRep import BRep_Builder
            from OCP.BRepTools import BRepTools
            from OCP.TopoDS import TopoDS_Shape
            if model.data.get("brep_unit", "mm") != "mm":
                raise ValueError("Display BREP must use declared mm coordinates.")
            shape = TopoDS_Shape()
            if not BRepTools.Read_s(shape, str(model.path), BRep_Builder()):
                raise RuntimeError("BREP import failed.")
            roots = transferred = None
            units = "BREP coordinates declared mm; extracted from source CAD without scale change"
        else:
            reader = STEPControl_Reader()
            status = reader.ReadFile(str(model.path))
            if int(status) != 1:
                raise RuntimeError(f"STEP import failed: {status}")
            roots = reader.NbRootsForTransfer()
            transferred = reader.TransferRoots()
            shape = reader.OneShape()
            units = "STEP declared units converted to mm"
            if roots == 0 or transferred != roots:
                raise ValueError(f"Incomplete STEP transfer: {transferred}/{roots} roots.")
        if shape.IsNull():
            raise ValueError("Empty original CAD shape.")
        box = Bnd_Box(); BRepBndLib.Add_s(shape, box)
        bbox = list(box.Get())
        span = max(np.array(bbox[3:]) - bbox[:3])
        BRepMesh_IncrementalMesh(shape, max(span / 1500, .01), False, .2, False)
        points, triangles, face_count, missing = [], [], 0, []
        explorer = TopExp_Explorer(shape, TopAbs_FACE)
        while explorer.More():
            face = TopoDS.Face_s(explorer.Current()); location = TopLoc_Location()
            tess = BRep_Tool.Triangulation_s(face, location)
            if tess is None:
                missing.append(face_count)
            else:
                offset = len(points)
                transform = location.Transformation()
                for i in range(1, tess.NbNodes() + 1):
                    point = tess.Node(i).Transformed(transform)
                    points.append([point.X(), point.Y(), point.Z()])
                for i in range(1, tess.NbTriangles() + 1):
                    cell = [offset + j - 1 for j in tess.Triangle(i).Get()]
                    triangles.append(cell[::-1] if face.Orientation() == TopAbs_REVERSED else cell)
            face_count += 1; explorer.Next()
        if not face_count:
            raise ValueError("Original CAD has no faces to display.")
        solids, volumes = 0, []
        explorer = TopExp_Explorer(shape, TopAbs_SOLID)
        while explorer.More():
            prop = GProp_GProps(); BRepGProp.VolumeProperties_s(explorer.Current(), prop)
            volumes.append(float(prop.Mass())); solids += 1; explorer.Next()
        np.savez_compressed(destination, points=np.asarray(points), triangles=np.asarray(triangles, dtype=np.int64).reshape(-1, 3),
                            **{k: np.empty((0, n), np.int64) for k, n in FAMILIES.items() if k != "triangles"})
        return {"source_roots": roots, "transferred_roots": transferred, "faces": face_count, "solids": solids,
                "bbox_mm": bbox, "cad_body_volumes_mm3": volumes, "volume_mm3": sum(volumes),
                "valid": bool(BRepCheck_Analyzer(shape).IsValid()), "display_missing_faces": missing, "display_complete": not missing,
                "display_triangles": len(triangles), "display_deflection_mm": max(span / 1500, .01),
                "units": units, "geometry_healing": False}


class MeshWorker:
    @staticmethod
    def execute(request):
        import numpy as np
        os.environ.setdefault("PYTHONFAULTHANDLER", "1")
        model = Model(request["model"])
        result = {"model": model.key, "method": request["method"], "actual_source_path": str(model.path), "fallback": False}
        started = time.perf_counter()
        try:
            if request["method"] == "source":
                result["geometry"] = SourceGeometry.execute(model, request["npz_path"])
                missing=result["geometry"]["display_missing_faces"]
                result.update(status="partial_display" if missing else "generated", seconds=time.perf_counter() - started)
                if missing: result["reason"]=f"CAD imported completely; display tessellation missing faces {missing}. Analysis input is unchanged."
            else:
                from caelab_prep.reconstruction.cad_meshing import mesh_cad
                from caelab_prep.reconstruction.netgen_fill import _runtime
                runtime_python, _, runtime_prefix = _runtime()
                result["runtime_configuration"] = {"python": str(runtime_python), "prefix": str(runtime_prefix),
                    "configured_root": os.environ.get("CAELAB_NETGEN_ROOT"), "faulthandler": os.environ.get("PYTHONFAULTHANDLER", "0")}
                write_json(Path(request["result_path"]).with_suffix(".runtime-info"), result["runtime_configuration"])
                print("Resolved CAD runtime: " + json.dumps(result["runtime_configuration"]), flush=True)
                params = {"size": model.size, "dimension": 3 if request["method"] == "tet" else 2,
                          "surface_mode": "tri-only" if request["method"] in ("tri", "tet") else request["method"].removesuffix("-structured"),
                          "structured": request["method"].endswith("-structured"), "threads": 1, "timeout": request["timeout"],
                          "grading": .3, "curvature_safety": 2, "segments_per_edge": 1,
                          "brep_unit": model.data.get("brep_unit", "mm")}
                started = time.perf_counter()
                try:
                    mesh = mesh_cad(model.path, **params)
                finally:
                    result["seconds"] = time.perf_counter() - started
                    write_json(request["marker"], {"seconds": result["seconds"]})
                arrays = {k: getattr(mesh, k) if hasattr(mesh, k) else np.empty((0, n), np.int64) for k, n in FAMILIES.items()}
                arrays.update(points=mesh.points, face_ids=mesh.face_ids, quad_face_ids=mesh.quad_face_ids,
                              body_ids=mesh.body_ids, boundary_edges=mesh.boundary_edges,
                              cad_face_areas=np.asarray(mesh.report["cad_face_areas"]),
                              cad_body_volumes=np.asarray(mesh.report["cad_body_volumes"]))
                np.savez_compressed(request["npz_path"], **arrays)
                metrics = GeometryMetrics.evaluate(mesh)
                if metrics["covered_faces"] != metrics["cad_faces"]:
                    raise ValueError("Original CAD faces are missing.")
                if params["dimension"] == 3 and (not len(mesh.tetrahedra) or metrics["covered_bodies"] != metrics["cad_bodies"]):
                    raise ValueError("Empty volume or original CAD body missing.")
                result.update(status="generated", metrics=metrics, parameters=params, engine=mesh.report["netgen_version"],
                              actual_family="tetrahedra" if params["dimension"] == 3 else "triangles_and_quads")
            result["npz_path"] = request["npz_path"]
        except Exception as error:
            result.update(status="timeout" if isinstance(error, TimeoutError) else "failed", reason=f"{type(error).__name__}: {error}"[-5000:])
            result.setdefault("seconds", time.perf_counter() - started)
        write_json(request["result_path"], result)


class IsolatedRunner:
    """Serial, resumable processes with bounded wall time and sampled tree RSS."""

    def __init__(self, directory, timeout, memory_gib):
        self.directory = Path(directory); self.directory.mkdir(parents=True, exist_ok=True)
        self.timeout, self.memory_bytes = timeout, int(memory_gib * 1024**3)
        self.metadata_path = self.directory / "run-metadata.json"
        self.context=ExecutionContext.observe()
        if self.metadata_path.exists():
            old=json.loads(self.metadata_path.read_text())
            if "execution_context" not in old:
                raise ValueError("Legacy measurements are render-only; use a fresh work directory for new measurements.")
            if old["execution_context"] != self.context or old.get("wall_timeout_seconds") != timeout or old.get("tree_rss_limit_bytes") != self.memory_bytes:
                raise ValueError("Execution runtime, product code, or limits changed; use a fresh work directory.")
        if not self.metadata_path.exists():
            import psutil
            write_json(self.metadata_path, {"started_utc": datetime.now(timezone.utc).isoformat(), "python": platform.python_version(),
                       "platform": platform.platform(), "logical_cpus": os.cpu_count(), "visible_memory_bytes": psutil.virtual_memory().total,
                       "threads_per_case": 1, "repetitions": 1, "wall_timeout_seconds": timeout, "tree_rss_limit_bytes": self.memory_bytes,
                       "rss_sample_interval_seconds": .02,
                       "execution_context": self.context,
                       "timing": "mesh_cad API wall time including worker startup/import/mesh/readback/audit, excluding metric computation and rendering",
                       "rss": "Sum of RSS for dedicated API process and descendants from launch until API return; shared pages may be counted more than once; samples may miss short peaks"})

    def execute(self, model, method):
        import psutil
        key = f"{model.key}--{method}"
        if ExecutionContext.observe()!=self.context:
            raise ValueError("Runtime or product code changed during this batch; use a fresh work directory.")
        if ExecutionContext.product_identity() != self.context["product_identity"]:
            raise ValueError("Product code changed during this batch; use a fresh work directory.")
        signature=ExecutionContext.signature(model,method,self.timeout,self.memory_bytes,self.context)
        result_path = self.directory / f"{key}.json"
        if result_path.exists():
            previous = json.loads(result_path.read_text())
            if previous.get("execution_signature") != signature:
                raise ValueError(f"{key}: source/settings changed; use a new work directory.")
            return previous
        request = {"model": model.data, "method": method, "timeout": self.timeout,"execution_signature":signature,
                   "npz_path": str(self.directory / f"{key}.npz"), "result_path": str(result_path),
                   "marker": str(self.directory / f"{key}.api-done.json")}
        request_path = self.directory / f"{key}.request.json"; write_json(request_path, request)
        Path(request["marker"]).unlink(missing_ok=True)
        environment = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1", PYTHONFAULTHANDLER="1")
        started = time.perf_counter(); peak, samples, last_update = 0, 0, started
        stopped = None
        print(f"RUN {key}", flush=True)
        with (self.directory / f"{key}.log").open("w") as log:
            process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker", str(request_path)],
                                       stdout=log, stderr=log, env=environment, start_new_session=os.name!="nt",
                                       creationflags=0x00000004 if os.name=="nt" else 0)
            tracked={}; group=None
            try:
                if os.name=="nt":
                    from caelab_prep.reconstruction.runner._windows import _WindowsRunGroup,_resume_owned_windows_process
                    group=_WindowsRunGroup(process);_resume_owned_windows_process(process)
                owner = psutil.Process(process.pid)
                while process.poll() is None:
                    try:
                        tree = [owner] + owner.children(recursive=True)
                        tracked.update({child.pid:child for child in tree})
                    except psutil.Error: pass
                    rss=0
                    for child in tracked.values():
                        try: rss+=child.memory_info().rss
                        except psutil.Error: pass
                    if not Path(request["marker"]).exists():
                        peak = max(peak, rss); samples += 1
                    elapsed = time.perf_counter() - started
                    if rss >= self.memory_bytes or elapsed >= self.timeout:
                        stopped = "resource_limit" if rss >= self.memory_bytes else "timeout"
                        break
                    if time.perf_counter() - last_update > 55:
                        print(f"PROGRESS {key}: {elapsed:.0f}s, RSS {rss / 1024**2:.0f} MiB", flush=True)
                        last_update = time.perf_counter()
                    time.sleep(.02)
            finally:
                self.reap(process,tracked,group)
        elapsed = time.perf_counter() - started
        if stopped:
            result = {"model": model.key, "method": method, "status": stopped, "seconds": elapsed,
                      "reason": f"Process limit: {self.timeout}s or {self.memory_bytes / 1024**3:g} GiB tree RSS", "fallback": False}
        elif result_path.exists():
            result = json.loads(result_path.read_text())
        else:
            log_tail = (self.directory / f"{key}.log").read_text(errors="replace")[-2000:]
            result = {"model": model.key, "method": method, "status": "failed", "seconds": elapsed,
                      "reason": f"Worker exited {process.returncode}; {log_tail}", "fallback": False}
        result.update(key=key, peak_tree_rss_bytes=peak, rss_samples=samples, isolated_process_seconds=elapsed,
                      actual_source_path=str(model.path), size_mm=model.size, model_name=model.name,
                      wall_timeout_seconds=self.timeout, tree_rss_limit_bytes=self.memory_bytes,execution_signature=signature)
        runtime_info=result_path.with_suffix(".runtime-info")
        if runtime_info.exists(): result["runtime_configuration"]=json.loads(runtime_info.read_text())
        write_json(result_path, result)
        print(f"DONE {key}: {result['status']} {result['seconds']:.2f}s {peak / 1024**2:.1f} MiB", flush=True)
        return result

    @staticmethod
    def reap(process,tracked,group=None):
        """Clean tracked descendants even if their immediate worker has exited."""
        import psutil
        from caelab_prep.reconstruction.meshing_process import OwnedMeshingProcess
        try:
            try: tracked.update({child.pid:child for child in psutil.Process(process.pid).children(recursive=True)})
            except psutil.Error: pass
            for child in reversed(list(tracked.values())):
                if child.pid==process.pid: continue
                try: child.kill()
                except psutil.Error: pass
        finally:
            OwnedMeshingProcess._reap(process,group)
            psutil.wait_procs([child for child in tracked.values() if child.pid!=process.pid],timeout=2)


def number(value, digits=3):
    if value is None: return "—"
    return f"{value:.{digits}g}" if abs(value) < .01 else f"{value:,.{digits}f}".rstrip("0").rstrip(".")


def external_rows(payload):
    """Preserve external diagnostics while giving tables one explicit API clock."""
    result = []
    for original in payload if isinstance(payload, list) else payload["rows"]:
        row = dict(original)
        if isinstance(row.get("model"), dict):
            row["model_metadata"] = row["model"]
            row["model"] = row.get("model_id", row["model"]["id"])
        row["pipeline_seconds"] = row.get("wall_seconds", row.get("seconds"))
        row["seconds"] = row["api_seconds"] if row.get("api_seconds") is not None else row.get("seconds")
        row["timing_basis"] = "product API" if row.get("api_seconds") is not None else "elapsed until termination"
        row["rss_scope"] = "whole isolated process including extraction; sampled at 100 ms"
        if row.get("result_path"):
            request_path=Path(row["result_path"]).parent/"request.json"
            if request_path.exists(): row["api_timeout_seconds"]=json.loads(request_path.read_text()).get("api_timeout")
        if row.get("error_code")=="mesh_timeout": row["timeout_scope"]="api"
        result.append(row)
    # Checkpoint recovery reconstructs aggregates from per-case files. Keep
    # the displayed option order independent of that filesystem ordering.
    order = {name: index for index, name in enumerate(("prepared_hex", "revolved_hex", "hybrid_hex"))}
    return sorted(result, key=lambda row: (row["model"], order.get(row["method"], len(order))))


def selection_description(model):
    selection = model.data.get("selection")
    if isinstance(selection, str): return selection
    if isinstance(selection, dict):
        name = selection.get("selected_component_name", selection.get("source_name", selection.get("name")))
        if name: return f"원본 조립체에서 이름으로 선택한 완전한 부품 {name}; 면 삭제·치유·단순화 없음"
    return "원본 파일 전체; 면 삭제·치유·단순화 없음"


def display_status(row):
    status = STATUS.get(row["status"], row["status"])
    if row["status"] == "generated" and row.get("boundary_warning"):
        return status + "·폐경계 경고"
    return status


def failure_explanation(row):
    reason = row.get("reason") or "메셔가 결과를 반환하지 않았습니다."
    if row["status"] == "partial_display":
        geometry=row.get("geometry",{}); missing=geometry.get("display_missing_faces",[])
        return f"원본 CAD 읽기는 완료했으나 {len(missing)}개 면의 표시용 삼각분할 실패 (면 ID {missing})"
    if row["status"] == "timeout":
        if row.get("timeout_scope")=="api":
            limit=row.get("api_timeout_seconds")
            return f"{limit:g}초 API 제한 초과" if limit is not None else "메셔 API 실행 제한 초과"
        return f"{row.get('wall_timeout_seconds', 180):g}초 실행 제한 초과"
    if row["status"] == "resource_limit": return "프로세스 트리 메모리 제한 도달"
    if any(fragment in reason for fragment in ("exit -11", "code -11", "Segmentation fault", "SIGSEGV")):
        return "내부 메셔 비정상 종료 (SIGSEGV)"
    translations = {
        "Incomplete CAD surface mesh": "CAD 면 내부의 열린 경계·누락을 발견해 불완전한 메시 반환을 거부함",
        "inverted surface element": "CAD 재투영 뒤 뒤집힌 요소 발견",
        "six-face sweep blocks": "6면체 블록으로 형상을 분할해야 함",
        "complete horizontal circular trim edges": "자동 회전 분할에 필요한 원형 경계 없음",
        "double free or corruption": "내부 메셔 비정상 종료 (double-free 보고)",
        "Incomplete STEP transfer": "원본 CAD의 일부 구성요소를 읽지 못함",
        "Original CAD and mesher CAD face/body counts differ": "원본과 메셔의 면·솔리드 수가 달라 전체 범위 확인 불가",
        "faces are missing": "원본 CAD의 일부 면에 메시가 없음",
        "Empty volume": "체적 요소가 생성되지 않았거나 일부 body 누락",
    }
    for fragment, translated in translations.items():
        if fragment in reason: return translated
    return reason.strip().splitlines()[-1].removeprefix("ValueError: ").removeprefix("RuntimeError: ")[:220]


def compare_original_geometry(rows):
    """Cross-check the mesher's own CAD report against the independent reader."""
    source = {r["model"]: r["geometry"] for r in rows if r["method"] == "source" and r["status"] in ("generated","partial_display")}
    for row in rows:
        if row["method"] == "source" or row["status"] != "generated" or row["model"] not in source: continue
        geometry = source[row["model"]]; metrics = row.setdefault("metrics", {})
        metrics["original_cad_faces"] = geometry["faces"]
        metrics["original_cad_bodies"] = geometry["solids"]
        row["boundary_warning"] = bool(geometry.get("valid") and geometry["solids"] == 1 and
                                       (metrics.get("surface_free_edges", 0) or metrics.get("surface_nonmanifold_edges", 0)))
        if "cad_faces" in metrics and "cad_bodies" in metrics:
            match = metrics["cad_faces"] == geometry["faces"] and metrics["cad_bodies"] == geometry["solids"]
            metrics["original_topology_counts_match"] = match
            if not match:
                row.update(api_status=row["status"], status="failed", reason="Original CAD and mesher CAD face/body counts differ; full input coverage could not be established.")
        mesh_volume = metrics.get("body_volume", {}).get("mesh_total", row.get("mesh_volume"))
        cad_volume = geometry.get("volume_mm3")
        if isinstance(mesh_volume, (int,float)) and cad_volume:
            metrics["original_cad_volume_error_percent"] = abs(mesh_volume - cad_volume) / abs(cad_volume) * 100
            metrics["original_cad_volume_mm3"] = cad_volume
            metrics["total_mesh_volume_mm3"] = mesh_volume


def public_value(value):
    """Publish source identities and numbers, not machine-local scratch paths."""
    if isinstance(value, dict):
        return {key:public_value(item) for key,item in value.items()
                if not (isinstance(item,str) and (item.startswith("/") or (len(item)>2 and item[1:3] in (":/", ":\\"))))
                and key not in ("log_path", "result_path", "npz_path", "actual_source_path", "execution_signature", "binary_identity", "product_identity")}
    if isinstance(value,list): return [public_value(item) for item in value]
    if isinstance(value,str):
        import re
        return re.sub(r"/(?:workspace|tmp|home|opt)/[^\s\"']+", "[local file]", value)
    return value


class ComparisonRenderer:
    def __init__(self, directory):
        import matplotlib
        matplotlib.use("Agg")
        from matplotlib import pyplot as plt, font_manager
        available = {font.name for font in font_manager.fontManager.ttflist}
        for family in ("Noto Sans CJK KR", "Noto Sans CJK JP", "Malgun Gothic",
                       "Apple SD Gothic Neo", "AppleGothic", "NanumGothic",
                       "Noto Sans KR", "Arial Unicode MS"):
            if family in available:
                plt.rcParams["font.family"] = family
                break
        plt.rcParams.update({"axes.unicode_minus": False, "font.size": 10})
        self.plt, self.directory = plt, Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def default_cut_axis(low,high):
        import numpy as np
        extent=np.asarray(high)-np.asarray(low)
        # A mid-thickness cut can hide an entire thin plate. Cut along its
        # longest in-plane extent, retaining the identical frame for all modes.
        return int(np.argmax(extent)) if extent[1] < .1*max(extent) else 1

    @staticmethod
    def display_facets(points, triangles, max_edge):
        """Subdivide only the displayed planar triangles to reduce painter artifacts.

        Every new point is on the same existing display facet. Neither CAD nor
        analysis connectivity changes, and no curved geometry is invented.
        """
        import numpy as np
        facets=points[triangles]; finished=[]; count=0
        for _ in range(5):
            long=np.max(np.linalg.norm(facets-np.roll(facets,1,axis=1),axis=2),axis=1)>max_edge
            if not long.any() or count+len(facets)+3*int(long.sum())>180000: break
            short=facets[~long];finished.append(short);count+=len(short)
            f=facets[long];a,b,c=f[:,0],f[:,1],f[:,2];ab=(a+b)/2;bc=(b+c)/2;ca=(c+a)/2
            facets=np.concatenate([np.stack(x,axis=1) for x in ((a,ab,ca),(ab,b,bc),(ca,bc,c),(ab,bc,ca))])
        finished.append(facets)
        return np.concatenate(finished)

    @staticmethod
    def cut_surface(data, cut_axis, cut_value):
        import numpy as np
        templates = {"tetrahedra": ((0,2,1),(0,1,3),(1,2,3),(2,0,3)),
                     "hexahedra": ((0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)),
                     "wedges": ((0,2,1),(3,4,5),(0,1,4,3),(1,2,5,4),(2,0,3,5)),
                     "pyramids": ((0,3,2,1),(0,1,4),(1,2,4),(2,3,4),(3,0,4))}
        faces = {3: [], 4: []}
        for family, orders in templates.items():
            cells = data[family] if family in data else np.empty((0, FAMILIES[family]), np.int64)
            if not len(cells): continue
            cells = cells[data["points"][cells].mean(axis=1)[:, cut_axis] >= cut_value]
            for order in orders: faces[len(order)].append(cells[:, list(order)])
        result = []
        for size, groups in faces.items():
            if not groups: result.append(np.empty((0, size), np.int64)); continue
            all_faces = np.concatenate(groups)
            _, indices, counts = np.unique(np.sort(all_faces, axis=1), axis=0, return_index=True, return_counts=True)
            result.append(all_faces[indices[counts == 1]])
        return result

    @staticmethod
    def projection_frame(bbox, camera, width, height, padding=.06):
        """Fit all eight box corners in screen space with an orthographic camera."""
        import itertools
        import numpy as np
        bounds = np.asarray(bbox, dtype=float).reshape(2, 3)
        if not np.all(np.isfinite(bounds)) or np.any(bounds[1] < bounds[0]):
            raise ValueError("A finite, ordered CAD bounding box is required for display.")
        elevation, azimuth = np.deg2rad(camera)
        forward = np.array([np.cos(elevation)*np.cos(azimuth), np.cos(elevation)*np.sin(azimuth), np.sin(elevation)])
        right = np.array([-np.sin(azimuth), np.cos(azimuth), 0.])
        up = np.cross(forward, right)
        center = bounds.mean(axis=0)
        corners = np.array(list(itertools.product(*zip(bounds[0], bounds[1])))) - center
        screen = np.column_stack((corners @ right, -(corners @ up)))
        low, high = screen.min(axis=0), screen.max(axis=0)
        extent = np.maximum(high-low, 1e-12)
        scale = min(width*(1-2*padding)/extent[0], height*(1-2*padding)/extent[1])
        offset = np.array([width/2, height/2]) - (low+high)/2*scale
        return center, right, up, forward, scale, offset

    @staticmethod
    def rasterize(points, triangles, quads, *, frame, width, height, source=False, bad_edges=None):
        """Draw every existing facet; only raster pixels and visibility are approximated.

        Unlike mplot3d collections, this keeps no Python artist per facet. Faces
        of different element families share one centroid-depth ordering. This
        painter projection, like the previous renderer, is not a z-buffer and
        may misorder intersecting facets. No mesh vertices or cells are changed.
        """
        import numpy as np
        from PIL import Image, ImageDraw
        center, right, up, forward, scale, offset = frame
        local = np.asarray(points)-center
        screen = np.column_stack((local @ right, -(local @ up)))*scale+offset
        depth = local @ forward
        picture = Image.new("RGB", (width, height), "#f4f7fb")
        drawing = ImageDraw.Draw(picture)
        light = np.array([-.35, -.5, .79]); light /= np.linalg.norm(light)
        groups, depths = [], []
        for cells, color in ((triangles, (136,189,213)), (quads, (236,194,118))):
            if not len(cells):
                continue
            geometry = points[cells[:, :3]]
            normals = np.cross(geometry[:,1]-geometry[:,0], geometry[:,2]-geometry[:,0])
            if cells.shape[1] == 4:
                normals += np.cross(points[cells[:,2]]-points[cells[:,0]], points[cells[:,3]]-points[cells[:,0]])
            strength = np.abs(normals @ light)/np.maximum(np.linalg.norm(normals, axis=1), 1e-30)
            base = np.array((174,189,200) if source else color)
            rgb = np.clip(base[None,:]*(.52+.48*strength[:,None]), 0, 255).astype(np.uint8)
            groups.append((cells, rgb))
            depths.append(depth[cells].mean(axis=1))
        if groups:
            offsets = np.cumsum([0, *[len(cells) for cells, _ in groups]])
            order = np.argsort(np.concatenate(depths), kind="stable")
            # Two families at most; searchsorted keeps one global visibility order.
            family = np.searchsorted(offsets[1:], order, side="right")
            for item, group in zip(order, family):
                index = int(item-offsets[group])
                cells, rgb = groups[group]
                drawing.polygon(screen[cells[index]].reshape(-1).tolist(), fill=tuple(map(int, rgb[index])),
                                outline=None if source else (50,75,91))
        if bad_edges is not None:
            for edge in bad_edges:
                drawing.line(screen[edge].reshape(-1).tolist(), fill=(223,34,34), width=3)
        return picture

    def panel_image(self, row, frame, width, height, cut_axis, cut_value):
        import numpy as np
        with np.load(row["npz_path"]) as saved:
            # Inflate each compressed array once, then release it after this panel.
            keys = ("points", "triangles", "quads", "tetrahedra", "hexahedra", "wedges", "pyramids")
            data = {key:saved[key] for key in keys if key in saved}
            volume = any(len(data.get(key, ())) for key in ("tetrahedra", "hexahedra", "wedges", "pyramids"))
            triangles, quads = self.cut_surface(data, cut_axis, cut_value) if volume else (data["triangles"], data["quads"])
            bad_edges = None
            is_source = row["method"] == "source"
            if not is_source and not volume and row.get("boundary_warning"):
                edges = np.concatenate([triangles[:,[0,1]], triangles[:,[1,2]], triangles[:,[2,0]],
                                        quads[:,[0,1]], quads[:,[1,2]], quads[:,[2,3]], quads[:,[3,0]]])
                unique, counts = np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)
                bad_edges = unique[counts != 2]
            picture = self.rasterize(data["points"], triangles, quads, frame=frame, width=width, height=height,
                                     source=is_source, bad_edges=bad_edges)
        return picture, volume

    def render(self, model, rows, suffix="surface", stage="복구 후 실측 · 원형과 실제 생성 요소 비교"):
        import numpy as np
        import textwrap
        source = next(row for row in rows if row["method"] == "source")
        bbox = source.get("geometry", {}).get("bbox_mm", model.data.get("geometry", {}).get("bbox_mm", [0,0,0,1,1,1]))
        bounds = np.asarray(bbox, dtype=float).reshape(2,3)
        center = bounds.mean(axis=0)
        cut_axis = int(model.data.get("cut_axis", self.default_cut_axis(*bounds)))
        cut_value = float(center[cut_axis])
        # The same full-input frame applies to every candidate, including cuts.
        # Include outlying generated coordinates rather than clipping a bad result.
        display_bounds = bounds.copy()
        for row in rows:
            if row.get("npz_path") and row["status"] in ("generated", "partial_display"):
                with np.load(row["npz_path"]) as data:
                    points = data["points"]
                    display_bounds[0] = np.minimum(display_bounds[0], points.min(axis=0))
                    display_bounds[1] = np.maximum(display_bounds[1], points.max(axis=0))
        width, height = 1400, 1050
        frame = self.projection_frame(display_bounds.reshape(-1), model.camera, width, height, padding=.09)
        source["visualization"] = {"camera":model.camera, "bbox_mm":bbox, "display_bbox_mm":display_bounds.reshape(-1).tolist(),
                                 "cut_axis":cut_axis, "cut_value_mm":cut_value,
                                 "projection":"orthographic; all facets; centroid-depth painter ordering"}
        row_count = (len(rows)+2)//3
        figure_height = 6.7 if row_count == 1 else 5.7 * row_count
        fig, axes = self.plt.subplots(row_count, 3, figsize=(18, figure_height), squeeze=False, facecolor="#f4f7fb")
        for ax in axes.flat:
            ax.set_axis_off()
            ax.set_facecolor("#f4f7fb")
        for ax, row in zip(axes.flat, rows):
            method = row["method"]; is_source = method == "source"
            title = "원본 CAD · 전체 입력" if is_source else METHODS.get(method, row.get("method_title", method))
            ax.set_title(title, fontsize=13, fontweight="bold", pad=8)
            if (row["status"] != "generated" and not (is_source and row["status"] == "partial_display")) or not row.get("npz_path"):
                ax.text(.5,.65,STATUS.get(row["status"],row["status"]),color="#a73535",ha="center",fontsize=20,transform=ax.transAxes)
                ax.text(.5,.45,textwrap.fill(failure_explanation(row),36),ha="center",va="center",transform=ax.transAxes,fontsize=11)
                ax.text(.5,.16,f"관측 {number(row.get('seconds'))}초",ha="center",transform=ax.transAxes)
                continue
            picture, volume = self.panel_image(row, frame, width, height, cut_axis, cut_value)
            ax.imshow(picture)
            if is_source:
                geometry = row["geometry"]
                detail = f"CAD {geometry['faces']:,}면 · {geometry['solids']:,}솔리드\n표시용 테셀레이션 · 해석 메시 아님"
                missing = len(geometry.get("display_missing_faces", []))
                if missing:
                    detail += f"\n원형 표시 {geometry['faces']-missing}/{geometry['faces']}면 · {missing}면 표시 불가"
            else:
                metrics = row.get("metrics", {})
                if volume:
                    detail = " / ".join(f"{label} {int(metrics.get(key,0)):,}" for key,label in (("tetrahedra","Tet"),("hexahedra","Hex"),("wedges","Wedge"),("pyramids","Pyramid")) if metrics.get(key,0)) + "\n실제 내부 요소 절단 표시"
                else:
                    angle = number(metrics.get('triangle_min_angle_degrees')) + ("°" if metrics.get('triangle_min_angle_degrees') is not None else "")
                    detail = f"Tri {metrics.get('triangles',0):,} / Quad {metrics.get('quads',0):,}\n최소각 {angle} · 최소 scaled J {number(metrics.get('quad_min_scaled_jacobian'))}"
                detail += f"\n{number(row.get('seconds'))}초 · RSS {number(row.get('peak_tree_rss_bytes',0)/1024**2,1)} MiB"
                warnings = []
                if row.get("boundary_warning"):
                    warnings.append(f"폐경계 경고 · 자유 모서리 {metrics.get('surface_free_edges',0):,}개")
                tri_bad, quad_bad = metrics.get("triangles_below_10_degrees",0), metrics.get("quads_below_01_scaled_jacobian",0)
                if not volume and (tri_bad or quad_bad):
                    warnings.append(f"품질 주의 · Tri 각도<10° {tri_bad:,} / Quad J<0.1 {quad_bad:,}")
                if warnings:
                    ax.text(.5,.995,"\n".join(warnings),ha="center",va="top",color="#ad3232",fontsize=9,transform=ax.transAxes)
            ax.text(.5,-.035,detail,ha="center",va="top",transform=ax.transAxes,fontsize=10)
        fig.suptitle(f"{model.name}\nh = {model.size:g} mm · 같은 원본·카메라·배율", fontsize=17, fontweight="bold", y=.985)
        footer = stage + " · 파랑: 삼각 면 / 금색: 사각 면"
        if suffix == "volume":
            footer += f" · {['x','y','z'][cut_axis]} = {cut_value:.2f} mm 기준으로 앞쪽 체적 요소를 제거"
        if any(row.get("boundary_warning") for row in rows):
            footer += "\n빨간 선: 전체 연결 경고 위치(가려진 모서리 포함)"
        footer += "\n모든 facet 유지 · 직교 투영 · 면 중심 깊이 순서의 근사 가시성"
        fig.text(.5,.015,footer,ha="center",fontsize=9)
        fig.subplots_adjust(left=.015,right=.985,bottom=.20 if row_count == 1 else .13,
                            top=.83 if row_count == 1 else .89,hspace=.42,wspace=.06)
        filename = f"{model.key}-{suffix}.png"
        fig.savefig(self.directory/filename,dpi=145,facecolor=fig.get_facecolor())
        self.plt.close(fig)
        return filename

    def catalog(self, models, rows):
        import numpy as np
        row_count = (len(models)+2)//3
        fig, axes = self.plt.subplots(row_count,3,figsize=(18,4.7*row_count),squeeze=False,facecolor="#f4f7fb")
        for ax in axes.flat:
            ax.set_axis_off()
            ax.set_facecolor("#f4f7fb")
        width, height = 1200, 900
        for ax, model in zip(axes.flat, models):
            row = next(r for r in rows if r["model"] == model.key and r["method"] == "source")
            ax.set_title(model.name.replace(" · ","\n"),fontweight="bold",fontsize=12,pad=8)
            if row["status"] not in ("generated","partial_display") or not row.get("npz_path"):
                ax.text(.5,.5,"원형 표시 실패",color="#a73535",ha="center",transform=ax.transAxes)
                continue
            geometry = row["geometry"]
            frame = self.projection_frame(geometry["bbox_mm"], model.camera, width, height)
            picture, _ = self.panel_image(row, frame, width, height, 0, 0.)
            ax.imshow(picture)
            detail = f"CAD {geometry['faces']:,}면 · {geometry['solids']:,}솔리드 · h {model.size:g} mm"
            missing = len(geometry.get("display_missing_faces", []))
            if missing:
                detail += f"\n원형 표시 {geometry['faces']-missing}/{geometry['faces']}면 · {missing}면 표시 불가"
            ax.text(.5,-.03,detail,ha="center",va="top",transform=ax.transAxes,color="#a73535" if missing else "#243445",fontsize=11)
        fig.suptitle(f"비교에 사용한 공개 CAD 원형 {len(models)}개",fontsize=20,fontweight="bold",y=.995)
        fig.text(.5,.016,"원본 전체 또는 명시한 조립체 부품 · 모형별 표시 배율은 다름 · 표시용 테셀레이션이며 해석 메시가 아님\n모든 facet 유지 · 직교 투영 · 면 중심 깊이 순서의 근사 가시성",ha="center",fontsize=10)
        fig.subplots_adjust(left=.015,right=.985,bottom=.06,top=.955,hspace=.25,wspace=.06)
        fig.savefig(self.directory/"overview.png",dpi=130,facecolor=fig.get_facecolor())
        self.plt.close(fig)


class ComparisonDocument:
    def __init__(self, destination): self.destination = Path(destination)

    @staticmethod
    def results_overview(models,rows):
        attempts=[r for r in rows if r["method"]!="source"]
        tets=[r for r in attempts if r["method"]=="tet" and r["status"]=="generated"]
        surface=[r for r in attempts if r["method"] in METHODS and r["method"]!="tet" and r["status"]=="generated"]
        hexes=[r for r in attempts if r["method"] not in METHODS and r["status"]=="generated"]
        warnings=[r for r in surface if r.get("boundary_warning")]
        lines=["## 최초 비교 결과", "",
               f"**{len(models)}개 복잡 CAD에서 Tet는 {len(tets)}개 모델에 생성됐고, Hex 경로에서 생성된 결과는 {len(hexes)}개였습니다. 표면 메시 {len(surface)}건이 반환됐지만 그중 {len(warnings)}건에는 폐경계 결함이 있습니다.** 생성됐다는 이유만으로 해석에 바로 사용하면 안 됩니다.", ""]
        for row in warnings:
            m=row["metrics"]
            lines += [f"- **{row.get('model_name',row['model'])} · {METHODS.get(row['method'],row['method'])}:** 자유 모서리 {m.get('surface_free_edges',0):,}개, 3개 이상 공유한 모서리 {m.get('surface_nonmanifold_edges',0):,}개입니다. 면별 최대 면적 차이는 {number(m.get('face_area',{}).get('maximum_relative_error_percent'),2)}%입니다. 닫힌 원본 솔리드를 충실하게 메시화했다고 판단할 수 없습니다."]
        quads=[r for r in surface if r.get("metrics",{}).get("quads",0)]
        if quads:
            worst=min(quads,key=lambda r:r['metrics']['quad_min_scaled_jacobian'])
            lines += [f"- 사각형이 생성된 결과 중 가장 작은 scaled J는 **{number(worst['metrics']['quad_min_scaled_jacobian'])}**였습니다({worst.get('model_name',worst['model'])}). 작은 요소 수나 높은 사각형 비율만으로 품질을 판단하면 안 됩니다."]
        counts={status:sum(r["status"]==status for r in attempts) for status in ("generated","failed","timeout","resource_limit","not_applicable","not_run")}
        lines += ["", f"총 {len(attempts)}조건: 메시 반환 {counts['generated']}건, 실패 {counts['failed']}건, 시간 초과 {counts['timeout']}건, 자원 제한 {counts['resource_limit']}건, 형상 조건 불충족 {counts['not_applicable']}건, 미실행 {counts['not_run']}건입니다. 반환된 메시의 품질·폐경계 경고는 별도로 확인합니다.", "",
                  "아래는 2026-12-01 복구 작업에서 확보한 실측입니다. 이미 완료된 관측은 재사용하고, 실행 환경 누락의 영향을 받은 조건과 결과가 없던 조건만 다시 실행했습니다. 각 모델의 h는 모든 옵션에서 같습니다. 구조화 끔/켬의 결과를 순서대로 표시합니다.", "",
                  "| 모델 | Tri | Quad-Dom 끔 / 켬 | Quad-Only 끔 / 켬 | Tet | 순수 Hex 블록 / 회전 | Hybrid Hex |", "|---|---|---|---|---|---|---|"]
        for model in models:
            lookup={r['method']:r for r in attempts if r['model']==model.key}
            def status(method):
                r=lookup.get(method)
                return display_status(r) if r else "미실행"
            lines.append(f"| {model.name} | {status('tri')} | {status('quad-dom')} / {status('quad-dom-structured')} | {status('quad-only')} / {status('quad-only-structured')} | {status('tet')} | {status('prepared_hex')} / {status('revolved_hex')} | {status('hybrid_hex')} |")
        lines += ["", "시간 제한은 표면/Tet 전체 180초, Hex 내부 API 165초·전체 180초입니다. 형상 조건 불충족은 준비된 블록·회전 분할에 필요한 조건이 없는 경우이며, Hex가 생성된 것으로 세지 않습니다. 이 결과를 다른 크기·형상·솔버의 성능으로 일반화할 수 없습니다.", ""]
        return lines

    @staticmethod
    def supplementary_results(supplements):
        if not supplements: return []
        lines=[f"## 수정 후 추가 확인 {len(supplements)}건", "",
               f"메시 생성 또는 완전성 검사 수정 뒤 아래 {len(supplements)}조건을 같은 원본·h로 다시 실행했습니다. 기존 비교 결과를 덮어쓰거나 생성 건수에 합치지 않았습니다. 실패를 명확하게 거부하도록 바뀐 경우는 메시 생성 자체가 개선된 것으로 세지 않습니다. 시간은 API 호출 기준, RSS는 20 ms 간격으로 API 프로세스와 자식을 합한 관측 최대값입니다.", "",
               "| 모델 | 경로 | 결과 | API 시간 s | 최대 RSS MiB | Tri / Quad | 자유 / 비다양체 모서리 | 최소 scaled J |", "|---|---|---|---:|---:|---:|---:|---:|"]
        for row in supplements:
            m=row.get("metrics",{})
            lines.append(f"| {row.get('model_name',row['model'])} | {METHODS.get(row['method'],row['method'])} | {display_status(row)} | {number(row.get('seconds'))} | {number(row.get('peak_tree_rss_bytes',0)/1024**2,1)} | {m.get('triangles','—')} / {m.get('quads','—')} | {m.get('surface_free_edges','—')} / {m.get('surface_nonmanifold_edges','—')} | {number(m.get('quad_min_scaled_jacobian'))} |")
        lines += [""]
        for row in supplements:
            if row["status"]!="generated":
                lines += [f"- {row.get('model_name',row['model'])}: {failure_explanation(row)}."]
            else:
                if row.get("boundary_warning"):
                    lines += [f"- **{row.get('model_name',row['model'])}: 추가 검사 뒤에도 열린 경계·비다양체 연결이 남아 해석용으로 바로 사용할 수 없습니다.**"]
                m=row.get("metrics",{}); area=m.get("face_area",{})
                lines += [f"- {row.get('model_name',row['model'])} · {METHODS.get(row['method'],row['method'])}: CAD {m.get('covered_faces','—')}/{m.get('cad_faces','—')}면, 전체 면적 차이 {number(area.get('total_relative_error_percent'))}%, 면별 최대 {number(area.get('maximum_relative_error_percent'))}%. 삼각형 최소각 {number(m.get('triangle_min_angle_degrees'))}°, 10° 미만 {m.get('triangles_below_10_degrees','—')}개; scaled J < 0.1 사각형 {m.get('quads_below_01_scaled_jacobian','—')}개입니다."]
                if row.get("comparison_image"):
                    lines += ["",f"![같은 원형·설정의 수정 전후 실제 메시]({row['comparison_image']})",""]
        return lines

    def write(self, models, rows, metadata, supplements=None):
        lines = ["# 복잡한 공개 CAD의 실제 메시 비교", "",
                 "공개된 엔진·전자제품·가전 설계의 원본 CAD를 같은 옵션에 넣었습니다. 각 형상에서 목표 크기를 고정하고 Tri-Only, Quad-Dom·Quad-Only의 구조화 끔/켬, CAD Tet와 Hex 경로를 1회씩 실행합니다. 성공·실패·시간 초과를 모두 남깁니다. 이 자료는 한 환경에서의 초기 실행 확인이며 상용 프로그램과의 동등성이나 해석 적합성을 뜻하지 않습니다.", "",
                 "원본 그림은 CAD 전체 형상을 표시하기 위한 테셀레이션이며, 옆 그림은 제품 API가 생성한 실제 요소 연결입니다. Tet/Hex 그림은 내부 요소를 잘라 보여줍니다. 솔리드 외피 표면 메시를 중립면 쉘 메시로 해석하면 안 됩니다.", "",
                 "![비교에 사용한 전체 공개 CAD 원형](images/complex-meshing/overview.png)", "",
                 "## 실행 범위와 읽는 법", "",
                 f"- 옵션별 1회, 스레드 1개, 표면/Tet 전체 실행 제한 {metadata.get('wall_timeout_seconds',180):g}초, Hex API 165초·전체 180초, 프로세스 트리 RSS 제한 {metadata.get('tree_rss_limit_bytes',2.5*1024**3)/1024**3:g} GiB. 기존 소형 비교의 3회 중앙값과 섞지 않았습니다.",
                 "- 시간은 CAD 메시 API 호출부터 읽기·내부 검사까지의 벽시계 시간입니다. 품질 계산·그림·GUI 채택은 제외합니다. 실패·제한 종료는 중단까지 관측한 시간입니다.",
                 "- RSS는 전용 API 프로세스와 그 자식 프로세스의 사용량을 약 20 ms 간격으로 합한 관측 최대값입니다. 공유 페이지를 중복 계산할 수 있고 짧은 최고점을 놓칠 수 있습니다. Python과 C++ 메모리의 분리값이 아닙니다.",
                 "- Quad 계열은 구조화 매핑 끔/켬을 따로 실행합니다. 같은 h, grading 0.3, curvature safety 2, segments per edge 1을 사용합니다. Quad-Only에도 삼각형과 나쁜 요소가 남을 수 있습니다.",
                 "- Hex 행의 시간도 product API 호출 시간입니다. Hex RSS는 임포트·결과 추출·품질 계산까지 전체 프로세스를 100 ms 간격으로 측정하므로 표면/Tet의 API 종료까지 20 ms 측정과 정확히 같은 범위가 아닙니다. RSS 차이를 엔진 자체의 우열로 읽으면 안 됩니다.",
                 "- 준비된 블록/회전 분할의 순수 Hex는 해당 형상 조건이 필요합니다. 형상 조건 불충족도 실제 호출 결과이며, 원형을 임의 블록이나 원통으로 바꾸지 않았습니다. Hybrid는 Hex·Pyramid·Tet 혼합이며 순수 Hex와 구분합니다.",
                 "- 최소각은 삼각형 내부각, 사각형 scaled J는 면 법선에 대해 정규화한 코너 Jacobian의 최솟값입니다. GUI의 Jacobian 비율과 다른 지표입니다. 최소각 < 10°, scaled J < 0.1은 위치 확인용 경고이며 해석 유효성의 합격선이 아닙니다.",
                 "- Tet 품질은 정규화한 최소 높이/최대 모서리 비율입니다. 1에 가까울수록 좋고, 음수·0 체적은 별도 표시합니다. 면적·체적 오차가 작아도 CAD 거리, 작은 구멍·간극 보존을 보장하지 않습니다.",
                 "- 유효한 닫힌 단일 솔리드인데 표면 요소에 자유 모서리 또는 3개 이상 공유한 모서리가 있으면 **생성·폐경계 경고**로 표시합니다. CAD 면 ID가 모두 있어도 완전하게 닫힌 표면이라는 뜻은 아닙니다. 표면 그림의 빨간 선은 이 연결 경고 위치이며, 체적 그림에서 표시를 위해 자른 경계와 다릅니다.",
                 "- 모델 간 시간은 난이도가 달라 알고리즘 순위로 비교할 수 없습니다. 원본 전체를 유지하며 일부 부품을 추출한 경우에는 입력 설명에 명시합니다.", ""]
        insert=lines.index("![비교에 사용한 전체 공개 CAD 원형](images/complex-meshing/overview.png)")
        lines[insert:insert]=self.results_overview(models,rows)
        if supplements:
            position=lines.index("## 실행 범위와 읽는 법")
            lines[position:position]=self.supplementary_results(supplements)
            position=lines.index("## 최초 비교 결과")
            lines[position:position]=[f"**최근 수정 결과는 [수정 후 추가 확인 {len(supplements)}건](#수정-후-추가-확인-{len(supplements)}건)에 따로 표시했습니다.** 아래 최초 비교의 상태·측정값은 당시 관측 그대로이며, 이후 해결한 조건을 덮어쓰지 않습니다.", ""]
        lines += ["측정은 공유 실행환경에서 기본 표면/Tet, 구조화 표면, Hex를 최대 3개 직렬 작업으로 병행했습니다. 시간이 짧은 단일 측정의 차이를 전용 장비의 반복 성능 결과로 일반화하지 마십시오.", ""]
        for model in models:
            subset = [r for r in rows if r["model"] == model.key]
            source = next((r for r in subset if r["method"] == "source"), {})
            geometry = source.get("geometry", {})
            lines += [f"## {model.name}", "", model.data.get("description", model.data.get("origin_type", "")), "",
                      f"[원본 출처]({model.data.get('source_url','')}) · {model.data.get('license','원본 출처의 배포 조건 확인')} · 목표 크기 **{model.size:g} mm**", "",
                      f"원저작자: {model.data.get('author',model.data.get('attribution','원본 프로젝트의 기여자'))}. [원본 라이선스]({model.data.get('license_url',model.data.get('source_url',''))}). 이 CAD를 표시한 그림에는 원본 CAD의 배포 조건이 적용되며, 프로그램 코드의 라이선스와 구분합니다.", "",
                      f"입력 범위: {selection_description(model)}. CAD {geometry.get('faces','—')}면 / {geometry.get('solids','—')}솔리드. STEP은 기록 단위를 mm로 읽고, 추출 BREP은 원본에서 확인한 mm 좌표를 사용했습니다.", "",
                      model.data.get("sizing_rationale", ""), ""]
            if geometry.get("bbox_mm"):
                b = geometry["bbox_mm"]
                lines += ["외접 상자 크기: " + " × ".join(number(b[i+3]-b[i],2) for i in range(3)) + " mm. 원본 CAD 체적: " + number(geometry.get("volume_mm3"),2) + " mm³.", ""]
            lines += [f"![{model.name} 표면 메시 비교](images/complex-meshing/{model.key}-surface.png)", "",
                      f"![{model.name} 체적 메시 비교](images/complex-meshing/{model.key}-volume.png)", "",
                      "| 옵션 | 결과 | 시간 s | 최대 RSS MiB | 사용/저장 절점 | Tri / Quad | Tet / Hex / Pyramid / Wedge | CAD 면 포함 |", "|---|---|---:|---:|---:|---:|---:|---:|"]
            for r in subset:
                if r["method"] == "source": continue
                m = r.get("metrics", {})
                counts = " / ".join(f"{m.get(k,0):,}" for k in ("triangles","quads")) if m else "—"
                volumes = " / ".join(f"{m.get(k,0):,}" for k in ("tetrahedra","hexahedra","pyramids","wedges")) if m else "—"
                lines.append(f"| {METHODS.get(r['method'],r.get('method_title',r['method']))} | {display_status(r)} | {number(r.get('seconds'))} | {number(r.get('peak_tree_rss_bytes',0)/1024**2,1)} | {m.get('referenced_nodes','—')} / {m.get('stored_points','—')} | {counts} | {volumes} | {m.get('covered_faces','—')} / {m.get('cad_faces','—')} |")
            lines += ["", "| 옵션 | 삼각형 최소각 ° / < 10° 개수 | 사각형 최소 scaled J / < 0.1 개수 | 면적 전체 오차 % / 면별 최대 % | Tet 최소 품질 / 비양수 개수 | 체적 전체 오차 % / body별 최대 % |", "|---|---:|---:|---:|---:|---:|"]
            for r in subset:
                if r["method"] == "source" or r["status"] != "generated": continue
                m=r.get("metrics",{}); area=m.get("face_area",{}); volume=m.get("body_volume",{})
                lines.append(f"| {METHODS.get(r['method'],r.get('method_title',r['method']))} | {number(m.get('triangle_min_angle_degrees'))} / {m.get('triangles_below_10_degrees',0)} | {number(m.get('quad_min_scaled_jacobian'))} / {m.get('quads_below_01_scaled_jacobian',0)} | {number(area.get('total_relative_error_percent'))} / {number(area.get('maximum_relative_error_percent'))} | {number(m.get('minimum_quality'))} / {m.get('nonpositive_tetrahedra','—')} | {number(volume.get('total_relative_error_percent'))} / {number(volume.get('maximum_relative_error_percent'))} |")
            lines += [""]
            generated = [r for r in subset if r["method"] != "source" and r["status"] == "generated"]
            attempted = [r for r in subset if r["method"] != "source"]
            lines += [f"실행한 {len(attempted)}개 경로 중 {len(generated)}개가 메시를 반환했습니다. 품질 경고·면적·체적 오차는 위 표에서 별도로 확인해야 합니다.", ""]
            for r in generated:
                m = r.get("metrics", {})
                if r["method"].startswith("quad-"):
                    lines += [f"- {METHODS.get(r['method'],r['method'])}: 사각형 비율 {number(m.get('quad_percent'),1)}%, 삼각형 최소각 < 10° {m.get('triangles_below_10_degrees',0)}개와 사각형 scaled J < 0.1 {m.get('quads_below_01_scaled_jacobian',0)}개입니다. 구조화 적용면은 {m.get('structured_faces',0)}개입니다."]
            lines += [""]
            for r in subset:
                if r["status"] != "generated":
                    reason = failure_explanation(r).replace("|", "/")
                    lines += [f"- **{METHODS.get(r['method'],r.get('method_title',r['method']))}: {STATUS.get(r['status'],r['status'])}.** {reason[:900]}"]
                elif r["method"] != "source":
                    m=r.get("metrics",{}); bad=m.get("triangles_below_001_degrees",0); noncad=m.get("free_edges_not_on_cad_edges",0); nm=m.get("surface_nonmanifold_edges",0)
                    if bad or noncad or nm or m.get("quads_nonpositive_scaled_jacobian",0):
                        lines += [f"- **{METHODS.get(r['method'],r['method'])} 주의:** 최소각 0.01° 미만 {bad}개, 비양수 사각형 scaled J {m.get('quads_nonpositive_scaled_jacobian',0)}개, CAD 경계에 대응하지 않는 자유 모서리 {noncad}개, 3개 이상 요소가 공유한 모서리 {nm}개. 모서리 수는 연결 상태의 집계이며 다중 부품의 정상 접합도 포함할 수 있습니다. 요소를 자동 삭제하거나 수리하지 않았습니다."]
            lines += [""]
        lines += ["## 재현과 상세 수치", "", "[환경과 원시 수치](images/complex-meshing/measurements.json)에는 면별 면적·body별 체적, 큰 오차의 위치, 입력 이름·출처와 제한 종료를 남겼습니다. 원본 CAD와 대형 메시 배열은 저장소에 포함하지 않습니다.", "",
                  "```bash", ".venv/bin/python scripts/reconstruction/download_complex_mesh_inputs.py \\",
                  "  --output-directory /path/to/complex-inputs", "",
                  "CAELAB_NETGEN_ROOT=/path/to/netgen-runtime .venv/bin/python scripts/reconstruction/complex_mesh_comparison.py \\",
                  "  --manifest /path/to/complex-inputs/complex_inputs_v1.json --work-directory /path/to/results --no-render", "",
                  ".venv/bin/python scripts/reconstruction/complex_hex_comparison.py \\",
                  "  --manifest /path/to/complex-inputs/complex_inputs_v1.json --work-directory /path/to/hex-results", "",
                  ".venv/bin/python scripts/reconstruction/complex_mesh_comparison.py \\",
                  "  --manifest /path/to/complex-inputs/complex_inputs_v1.json --work-directory /path/to/results \\",
                  "  --hex-results /path/to/hex-results/results.json --render-only", "```", "",
                  "측정은 개발 작업과 분리한 고정 소스에서 실행했습니다. 분리된 Netgen 런타임에 SciPy가 누락되어 나온 초기 환경 오류는 이 표에서 제외하고, 의존성을 보완한 뒤 해당 조건만 재실행했습니다. 각 관측의 배치와 원래 실행 환경은 상세 수치에 보존합니다. 입력·실행 제한·제품 코드·선택한 런타임이 바뀌면 새 작업 폴더를 사용해야 합니다. 내부 실행 식별값이 없는 과거 기록은 `--render-only`로 읽기만 가능합니다.", "",
                  "[중단 후 복원 절차](mesh-recovery.md)로 JSON·실제 메시 배열·원형·이미지를 보존하고 새 경로에서 그림만 다시 만들 수 있습니다. [요구사항 대조](validation-coverage.md)의 조립체·중립면·GUI·대형 성능은 별도 검증 축이며, 이 표의 10종을 전체 제품 완료로 해석하지 않습니다.", "",
                  "저장한 NPZ와 개별 결과 JSON이 있어야 그림을 다시 만들 수 있습니다. 분리 실행한 구조화 결과는 `--additional-work-directory`, 별도 수정 후 결과는 `--supplemental-work-directory`로 지정합니다. 공개 수치 JSON만으로 요소 배치를 재구성하지 않습니다.", ""]
        self.destination.write_text("\n".join(lines),encoding="utf8")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--manifest", type=Path, action="append", default=[])
    parser.add_argument("--work-directory", type=Path)
    parser.add_argument("--output-directory", type=Path, default=ROOT / "docs/images/complex-meshing")
    parser.add_argument("--document", type=Path, default=ROOT / "docs/complex-meshing-comparison.md")
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--memory-gib", type=float, default=2.5)
    parser.add_argument("--methods", nargs="+", default=list(METHODS))
    parser.add_argument("--models", nargs="+", help="Run only these model IDs from the same input manifest")
    parser.add_argument("--render-only", action="store_true")
    parser.add_argument("--no-render", action="store_true")
    parser.add_argument("--hex-results", type=Path, action="append", default=[])
    parser.add_argument("--additional-work-directory", type=Path, action="append", default=[],
                        help="Read separately measured modes when rendering; never overwrite their run metadata")
    parser.add_argument("--supplemental-work-directory", type=Path, action="append", default=[],
                        help="Separate post-fix observations; never replace the original comparison matrix")
    args=parser.parse_args()
    if args.worker:
        MeshWorker.execute(json.loads(args.worker.read_text())); return
    if not args.manifest or not args.work_directory: parser.error("--manifest and --work-directory required")
    models=Model.read(args.manifest)
    if args.models: models=[model for model in models if model.key in args.models]
    metadata_path=args.work_directory / "run-metadata.json"
    if args.render_only and not metadata_path.exists(): raise ValueError("Original run metadata missing; cannot reconstruct measured environment.")
    runner=None if args.render_only else IsolatedRunner(args.work_directory,args.timeout,args.memory_gib)
    rows=[]
    for model in models:
        for method in ["source"] + args.methods:
            path=args.work_directory/f"{model.key}--{method}.json"
            if args.render_only:
                if not path.exists():
                    path=next((folder/path.name for folder in args.additional_work_directory if (folder/path.name).exists()),path)
                row=json.loads(path.read_text()) if path.exists() else {"model":model.key,"method":method,"status":"not_run","reason":"No saved execution record."}
                row=dict(row,measurement_batch=path.parent.name)
            else: row=runner.execute(model,method)
            rows.append(row)
        if not args.render_only:
            saved_rows = [json.loads(path.read_text()) for path in sorted(args.work_directory.glob("*--*.json"))
                          if not path.name.endswith((".request.json", ".api-done.json"))]
            write_json(args.work_directory/"measurements.json",saved_rows)
    for path in args.hex_results:
        payload=json.loads(path.read_text()); rows.extend(external_rows(payload))
    compare_original_geometry(rows)
    supplements=[]
    for folder in args.supplemental_work_directory:
        for path in sorted(folder.glob("*--*.json")):
            if path.name.endswith((".request.json",".api-done.json")): continue
            row=json.loads(path.read_text())
            if row.get("method")=="source":continue
            row["measurement_stage"]="after_meshing_repair"
            row["measurement_batch"]=folder.name
            supplements.append(row)
    compare_original_geometry([r for r in rows if r["method"]=="source"]+supplements)
    metadata=json.loads(metadata_path.read_text())
    if not args.no_render:
        renderer=ComparisonRenderer(args.output_directory)
        for model in models:
            subset=[row for row in rows if row["model"]==model.key]
            renderer.render(model,[row for row in subset if row["method"] in ("source","tri","quad-dom","quad-dom-structured","quad-only","quad-only-structured")],"surface")
            renderer.render(model,[row for row in subset if row["method"] in ("source","tet") or row["method"] not in METHODS],"volume")
        renderer.catalog(models,rows)
        for row in supplements:
            if row["status"]!="generated":continue
            model=next(m for m in models if m.key==row["model"])
            source=next(r for r in rows if r["model"]==model.key and r["method"]=="source")
            before=next(r for r in rows if r["model"]==model.key and r["method"]==row["method"])
            display=[source,dict(before,method="before-fix",method_title="원래 관측"),dict(row,method="after-fix",method_title="수정 후")]
            suffix=f"post-fix-{row['method']}-{row['measurement_batch']}"
            renderer.render(model,display,suffix,stage="추가 확인 · 같은 원형·설정 · 생성 요소와 계산 비용 비교")
            row["comparison_image"]=f"images/complex-meshing/{model.key}-{suffix}.png"
        args.output_directory.mkdir(parents=True,exist_ok=True)
        published=[]
        for row in rows:
            clean={k:v for k,v in row.items() if k not in ("npz_path","actual_source_path")}
            if row.get("reason"): clean["reason"]=failure_explanation(row)
            published.append(public_value(clean))
        inputs=[public_value(model.data) for model in models]
        batches={args.work_directory.name:metadata}
        for folder in args.additional_work_directory + args.supplemental_work_directory:
            batch_metadata=folder/"run-metadata.json"
            if batch_metadata.exists():
                batches[folder.name]=json.loads(batch_metadata.read_text())
        extra_public=[]
        for row in supplements:
            clean=dict(row)
            if clean.get("reason"):clean["reason"]=failure_explanation(clean)
            extra_public.append(public_value(clean))
        write_json(args.output_directory/"measurements.json",{"environment":public_value(metadata),"measurement_batches":public_value(batches),"models":inputs,"rows":published,"supplemental_results":extra_public})
        ComparisonDocument(args.document).write(models,rows,metadata,supplements)


if __name__ == "__main__": main()
