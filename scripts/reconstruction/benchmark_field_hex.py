"""Generate and reopen the field-aligned method on the six pinned HexMe CAD samples."""

import argparse
import hashlib
import json
from pathlib import Path
import time

import gmsh

from caelab_prep.application.field_hex import generate_field_hex_candidate
from caelab_prep.application.generated_mesh_adoption import read_generated_solid_candidate
from caelab_prep.cae_core.errors import PrepError


MANIFEST = Path(__file__).resolve().parents[2] / "docs/research/adaptive-hex/hexme-samples.json"


def initial_size(path):
    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.importShapes(str(path), highestDimOnly=False)
        gmsh.model.occ.synchronize()
        box = gmsh.model.getBoundingBox(-1, -1)
        return max(box[i+3] - box[i] for i in range(3)) / 8
    finally:
        gmsh.finalize()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cad_folder", type=Path, help="Original upstream STEP files")
    parser.add_argument("candidate_folder", type=Path)
    parser.add_argument("result_json", type=Path)
    args = parser.parse_args()
    rows = []
    settings = dict(min_scaled_jacobian=.025, min_tet_sicn=.08, relative_volume_tolerance=.03)
    for sample in json.loads(MANIFEST.read_text(encoding="utf8"))["samples"]:
        cad = sample["assets"]["cad"]
        path = args.cad_folder / cad["name"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != cad["sha256"]:
            raise ValueError(f"Input differs from the pinned HexMe CAD: {sample['id']}")
        size = initial_size(path)
        row = dict(sample=sample["id"], split=sample["split"], category=sample["category"], cad_sha256=digest,
                   requested_size=size)
        rows.append(row)
        started = time.monotonic()
        try:
            candidate = generate_field_hex_candidate(path, args.candidate_folder / sample["id"], size, **settings)
            candidate = read_generated_solid_candidate(candidate.report_path)
        except PrepError as exc:
            row.update(status="rejected", reason=str(exc))
        else:
            report = json.loads(candidate.report_path.read_text(encoding="utf8"))
            row.update(status="accepted", quality=candidate.quality, hex_volume_fraction=candidate.core_audit["hex_volume_fraction"],
                       cad_volume=candidate.cad_volume, mesh_volume=candidate.mesh_volume,
                       relative_volume_error=abs(candidate.cad_volume - candidate.mesh_volume)/candidate.cad_volume,
                       face_audit=candidate.face_audit, core_audit=candidate.core_audit,
                       classified_cad_blocks=len(report["cad_element_signature"]), source_aliases=len(report["source_boundary_aliases"]),
                       sdk_reopen_verified=report["sdk_reopen_verified"], app_reopen_verified=True,
                       mesh_sha256=report["assets"]["msh"]["sha256"])
        row["service_and_reopen_seconds"] = time.monotonic() - started
        print(row["sample"], row["status"], round(row["service_and_reopen_seconds"], 2), flush=True)
    result = {"engine": "Gmsh RTree/Filler3D and HXTCombine with local conforming transition",
              "gmsh": gmsh.__version__, "initial_size": "longest CAD bounding-box side / 8", "limits": settings, "rows": rows}
    args.result_json.parent.mkdir(parents=True, exist_ok=True)
    args.result_json.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
