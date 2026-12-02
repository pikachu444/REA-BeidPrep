"""Evaluate every original HexMe CAD using the normal single-solid hybrid service.

Run from the project root with the CAD dependencies. Supply a checkout of the
authors' workflow at the revision in docs/research/adaptive-hex/hexme-samples.json.
Every case uses the same length rule, quality limits and shared method timeout.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic


def run_one(source, timeout):
    import gmsh
    from caelab_prep.application.adaptive_hybrid_selection import generate_adaptive_hybrid_hex

    start = monotonic()
    row = {"model": source.stem, "original": source.name,
           "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
    try:
        with TemporaryDirectory() as temporary:
            work = Path(temporary)
            cad = source
            gmsh.initialize(readConfigFiles=False, interruptible=False)
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
                if source.suffix.lower() == ".geo":
                    # These 20 pinned upstream inputs construct OCC solids.
                    # Export the exact BREP before calling the STEP/BREP service.
                    gmsh.open(str(source))
                    gmsh.model.occ.synchronize()
                    cad = work / (source.stem + ".brep")
                    gmsh.write(str(cad))
                else:
                    gmsh.model.occ.importShapes(str(source))
                    gmsh.model.occ.synchronize()
                bounds = gmsh.model.getBoundingBox(-1, -1)
                diagonal = math.dist(bounds[:3], bounds[3:])
            finally:
                gmsh.finalize()
            row.update(core_size=diagonal/12, boundary_size=diagonal/20)
            result = generate_adaptive_hybrid_hex(
                cad, work, length_unit="mm", core_size=diagonal/12, boundary_size=diagonal/20,
                min_scaled_jacobian=.025, min_tet_sicn=.08, relative_volume_tolerance=.03,
                timeout=timeout, allow_tet_fallback=False)
            select = result.core_audit["method_selection"]
            quality = result.quality
            row.update(status="mixed", selected=select["selected"], attempts=select["attempts"],
                       elements={name: data["count"] for name, data in quality.items()},
                       hex_fraction=quality["hex8"]["volume"]/result.mesh_volume,
                       scaled_jacobian_min=min(q["minimum_scaled_jacobian"] for q in quality.values()),
                       cad_volume_error=abs(result.mesh_volume/result.cad_volume-1))
    except Exception as error:
        row.update(status="rejected", reason=str(error), attempts=getattr(error, "details", {}).get("attempts", []))
    return dict(row, seconds=round(monotonic()-start, 3))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=120.)
    parser.add_argument("--one", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.one:
        result = run_one(args.one, args.timeout)
        (args.output/(args.one.stem+".json")).write_text(json.dumps(result), encoding="utf8")
        return
    if args.jobs < 1 or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("Choose a positive process count and time budget.")
    root = args.checkout.resolve()
    revision = json.loads((Path(__file__).resolve().parents[2]/"docs/research/adaptive-hex/hexme-samples.json").read_text())["upstream_commit"]
    commit = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    changes = subprocess.check_output(["git", "-C", str(root), "status", "--porcelain", "--", "original"], text=True)
    if commit != revision or changes.strip():
        parser.error("This benchmark requires the unmodified original data at "+revision)
    paths = sorted((root/"original").iterdir())
    args.output.mkdir(exist_ok=True, parents=True)
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    def measure(path):
        destination = args.output/(path.stem+".json")
        command = [sys.executable, str(Path(__file__).resolve()), str(root), str(args.output),
                   "--timeout", str(args.timeout), "--one", str(path)]
        try:
            with TemporaryDirectory() as cwd:
                command[3] = str(args.output.resolve())
                subprocess.run(command, check=True, timeout=args.timeout+40., env=env, cwd=cwd,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        except (subprocess.SubprocessError, OSError) as error:
            destination.write_text(json.dumps({"model":path.stem, "original":path.name,
                                              "status":"interrupted", "reason":str(error)}), encoding="utf8")
        return json.loads(destination.read_text())
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(measure, paths))
    (args.output/"results.json").write_text(json.dumps(dict(
        workflow_revision=revision, settings=dict(core_size="bounding-box diagonal/12", boundary_size="diagonal/20",
        min_scaled_jacobian=.025, min_tet_sicn=.08, volume_tolerance=.03, timeout_seconds=args.timeout,
        workers=args.jobs, allow_tet_fallback=False), cases=results), indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
